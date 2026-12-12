from itertools import accumulate
from pathlib import PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import (
    AUDIT_DETAIL_CLIP_ID,
    AUDIT_DETAIL_INTERVALS,
    AUDIT_DETAIL_JOB_ID,
    AUDIT_DETAIL_PARTS,
    AUDIT_DETAIL_SUBTITLES_STYLE,
    ERROR_CLIP_NOT_APPROVED,
    ERROR_CLIP_RENDER_ALREADY_RUNNING,
    ERROR_MEDIA_NOT_READY,
    JOB_ACTIVE_STATUSES,
    JSON_DUMP_MODE,
    RENDER_CONTENT_TYPE,
    RENDER_DOWNLOAD_NAME,
    RENDER_FILE_KEY_FIELD,
    RENDER_MIN_PADDING_SECONDS,
    RENDER_PADDING_PAUSE_SHARE,
    RENDER_PADDING_SECONDS,
    TRANSCRIPT_TIME_DECIMALS,
    AuditAction,
    ClipStatusEnum,
    JobTypeEnum,
    MediaAssetStatus,
    get_settings,
)
from app.database.models import Clip, ClipRender, Job, MediaAsset, Project, Transcript, TranscriptWord, User
from app.schemas.clips import SourceInterval
from app.schemas.job import ClipRenderParams, JobRequestMessage, JobStatusResponseSchema
from app.schemas.render import RenderedPart, RenderPart, RenderSubtitles
from app.schemas.render_api import ClipRenderResponse, RenderedFileResponse
from app.services.audit.audit import record_audit
from app.services.clips.clips import _find_clip
from app.services.clips.subtitles import build_cues, read_interval_words
from app.services.projects.projects import get_project, require_ingestion_allowed
from app.services.storage.object_storage import ObjectStorage
from app.services.video.playback import MediaNotReadyError
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.jobs import ClipRenderAlreadyRunningError, dispatch_job
from app.services.workflow.render_results import discard_clip_render


class ClipNotApprovedError(Exception):
    pass


# Queue the render of an approved clip: both formats, cut from the original with a little padding around each part.
# Source: MS2 FR15 (only approved clips are rendered), FR17; FR18 (the request is audited with the user).
def request_clip_render(
    db: Session,
    object_storage: ObjectStorage,
    dispatcher: JobDispatcher,
    project_id: str,
    clip_id: str,
    actor: Optional[User] = None,
) -> Job:
    """Raises ClipNotApprovedError for a clip that is not approved and ClipRenderAlreadyRunningError while one runs.

    The clip row is locked, so two requests for the same clip cannot both start a render.
    """
    project = require_ingestion_allowed(db, project_id)
    clip = db.get(Clip, _find_clip(db, project, clip_id).id, with_for_update=True, populate_existing=True)
    if clip.status != ClipStatusEnum.APPROVED:
        db.rollback()
        raise ClipNotApprovedError(ERROR_CLIP_NOT_APPROVED.format(clip_id=clip_id))
    render = db.get(ClipRender, clip.id)
    if render is not None and _is_running(db, render):
        db.rollback()
        raise ClipRenderAlreadyRunningError(ERROR_CLIP_RENDER_ALREADY_RUNNING.format(clip_id=clip_id))
    transcript = db.get(Transcript, clip.transcript_id)
    asset = db.get(MediaAsset, transcript.media_asset_id)
    if asset.status != MediaAssetStatus.READY or asset.source_key is None:
        db.rollback()
        raise MediaNotReadyError(ERROR_MEDIA_NOT_READY.format(project_id=project_id))

    intervals = [SourceInterval.model_validate(interval) for interval in clip.intervals]
    parts = _padded_parts(db, transcript, asset, intervals)
    params = ClipRenderParams(
        clip_id=clip.id, intervals=intervals, parts=parts, subtitles=_subtitles(db, project, clip, intervals, parts)
    )
    stored_intervals = [interval.model_dump(mode=JSON_DUMP_MODE) for interval in intervals]
    if render is None:
        render = ClipRender(clip_id=clip.id, project_id=project.id, intervals=stored_intervals)
        db.add(render)
    elif render.intervals != stored_intervals:
        # Files of other intervals are not this clip any more (an edit that skipped discard_clip_render).
        discard_clip_render(db, object_storage, clip, actor)
    job = Job(
        project_id=project.id,
        media_asset_id=asset.id,
        job_type=JobTypeEnum.CLIP_RENDER,
        parameters=params.model_dump(mode=JSON_DUMP_MODE),
    )
    db.add(job)
    db.flush()
    render.job_id, render.intervals = job.id, stored_intervals
    record_audit(
        db,
        project.id,
        AuditAction.CLIP_RENDER_REQUESTED,
        {
            AUDIT_DETAIL_CLIP_ID: str(clip.id),
            AUDIT_DETAIL_JOB_ID: str(job.id),
            AUDIT_DETAIL_SUBTITLES_STYLE: params.subtitles.style.value if params.subtitles else None,
            **params.model_dump(mode=JSON_DUMP_MODE, include={AUDIT_DETAIL_INTERVALS, AUDIT_DETAIL_PARTS}),
        },
        actor=actor,
    )
    db.commit()
    request = JobRequestMessage(
        job_id=job.id,
        project_id=project.id,
        parameters=params,
        source_key=asset.source_key,
        time_offset_seconds=transcript.time_offset_seconds,
    )
    return dispatch_job(db, dispatcher, job, request)


def _is_running(db: Session, render: ClipRender) -> bool:
    job = db.get(Job, render.job_id) if render.job_id is not None else None
    return job is not None and job.status in JOB_ACTIVE_STATUSES


def _padded_parts(
    db: Session, transcript: Transcript, asset: MediaAsset, intervals: List[SourceInterval]
) -> List[RenderPart]:
    """Each interval grows by up to RENDER_PADDING_SECONDS at both ends, inside the video and never past the given
    share of the pause to the next word outside it, so no sound of a word left out is heard."""
    words = _neighbour_words(db, transcript, intervals)
    video_start = transcript.time_offset_seconds
    video_end = video_start + asset.duration_seconds if asset.duration_seconds else None
    parts = []
    for interval in intervals:
        before, after = words.get(interval.first_word - 1), words.get(interval.last_word + 1)
        room_before = (interval.start - before[1]) * RENDER_PADDING_PAUSE_SHARE if before else interval.start - video_start
        if after:
            room_after = (after[0] - interval.end) * RENDER_PADDING_PAUSE_SHARE
        else:
            room_after = video_end - interval.end if video_end is not None else RENDER_PADDING_SECONDS
        parts.append(RenderPart(
            start=round(interval.start - _padding(room_before), TRANSCRIPT_TIME_DECIMALS),
            end=round(interval.end + _padding(room_after), TRANSCRIPT_TIME_DECIMALS),
        ))
    return parts


def _padding(room: float) -> float:
    return max(RENDER_MIN_PADDING_SECONDS, min(RENDER_PADDING_SECONDS, room))


def _subtitles(
    db: Session, project: Project, clip: Clip, intervals: List[SourceInterval], parts: List[RenderPart]
) -> Optional[RenderSubtitles]:
    """The cues to burn in the project's caption style, or None for a project without subtitles.

    The render plays the parts one after the other, so each starts in the clip where the ones before it end; the
    render's own starts differ from these by at most an audio sample per part.
    """
    if project.caption_style is None:
        return None
    starts = accumulate((part.end - part.start for part in parts[:-1]), initial=0.0)
    planned = [
        RenderedPart(start=part.start, end=part.end, output_start=round(start, TRANSCRIPT_TIME_DECIMALS))
        for part, start in zip(parts, starts)
    ]
    words = read_interval_words(db, clip.transcript_id, intervals)
    return RenderSubtitles(style=project.caption_style, cues=build_cues(planned, words))


def _neighbour_words(
    db: Session, transcript: Transcript, intervals: List[SourceInterval]
) -> Dict[int, Tuple[float, float]]:
    """Start and end of the word just before and just after each interval, by position."""
    positions = {position for interval in intervals for position in (interval.first_word - 1, interval.last_word + 1)}
    query = select(TranscriptWord.position, TranscriptWord.start_seconds, TranscriptWord.end_seconds).where(
        TranscriptWord.transcript_id == transcript.id, TranscriptWord.position.in_(positions)
    )
    return {position: (start, end) for position, start, end in db.execute(query)}


def read_clip_render(db: Session, object_storage: ObjectStorage, project_id: str, clip_id: str) -> ClipRenderResponse:
    """A clip never rendered has no job and no files; files are only listed while the clip is approved as rendered.

    Each file comes with signed, temporary links (MS3 §1.1.6), to play it and to download it.
    """
    clip = _find_clip(db, get_project(db, project_id), clip_id)
    render = db.get(ClipRender, clip.id)
    if render is None:
        return ClipRenderResponse(
            clip_id=clip.id, job=None, files=[], parts=[], rendered_at=None, expires_in_seconds=None
        )
    job = db.get(Job, render.job_id) if render.job_id is not None else None
    current = clip.status == ClipStatusEnum.APPROVED and render.intervals == clip.intervals and render.files
    expires = get_settings().s3_signed_url_ttl_seconds
    return ClipRenderResponse(
        clip_id=clip.id,
        job=JobStatusResponseSchema.model_validate(job) if job is not None else None,
        files=[_linked(object_storage, clip, file, expires) for file in render.files] if current else [],
        parts=render.parts if current else [],
        rendered_at=render.rendered_at if current else None,
        expires_in_seconds=expires if current else None,
    )


def _linked(object_storage: ObjectStorage, clip: Clip, file: Dict[str, Any], expires: int) -> RenderedFileResponse:
    project_id, key = str(clip.project_id), file[RENDER_FILE_KEY_FIELD]
    name = RENDER_DOWNLOAD_NAME.format(number=clip.position + 1, file=PurePosixPath(key).name)
    return RenderedFileResponse(
        **file,
        url=object_storage.signed_url(project_id, key, RENDER_CONTENT_TYPE, expires),
        download_url=object_storage.signed_url(project_id, key, RENDER_CONTENT_TYPE, expires, download_name=name),
    )
