import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import (
    AUDIT_DETAIL_CLIP_ID,
    AUDIT_DETAIL_PREVIOUS_STATUS,
    CLIP_REVIEW_AUDIT_ACTIONS,
    ERROR_CLIP_NOT_FOUND,
    ERROR_CLIPS_TRANSCRIPT_NOT_READY,
    ERROR_INVALID_CLIP_ID,
    ClipStatusEnum,
)
from app.database.base import utc_now
from app.database.models import Clip, Job, Project, Topic, TranscriptWord, User
from app.schemas.clip_api import ClipListResponse, ClipResponse, ClipStatusUpdate, TopicResponse
from app.schemas.clips import ClipOptions
from app.schemas.job import JobStatusResponseSchema
from app.services.audit.audit import record_audit
from app.services.clips.sentences import join_words
from app.services.projects.projects import get_project, require_ingestion_allowed
from app.services.storage.object_storage import ObjectStorage
from app.services.transcripts.transcripts import TranscriptNotFoundError, read_transcript
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.jobs import latest_clip_proposal_job
from app.services.workflow.render_results import discard_clip_render
from app.services.workflow.submission import submit_clip_proposal


class ClipsTranscriptNotReadyError(Exception):
    pass


class ClipNotFoundError(LookupError):
    pass


def request_clip_proposal(
    db: Session,
    object_storage: ObjectStorage,
    dispatcher: JobDispatcher,
    project_id: str,
    options: ClipOptions,
    actor: Optional[User] = None,
) -> Job:
    require_ingestion_allowed(db, project_id)
    try:
        transcript = read_transcript(db, project_id)
    except TranscriptNotFoundError as exc:
        raise ClipsTranscriptNotReadyError(ERROR_CLIPS_TRANSCRIPT_NOT_READY.format(project_id=project_id)) from exc
    return submit_clip_proposal(db, object_storage, dispatcher, project_id, transcript, options, actor=actor)


def list_clips(db: Session, project_id: str, status: Optional[ClipStatusEnum] = None) -> ClipListResponse:
    project = get_project(db, project_id)
    query = select(Clip).where(Clip.project_id == project.id)
    if status is not None:
        query = query.where(Clip.status == status)
    clips = list(db.scalars(query.order_by(Clip.position, Clip.created_at)))
    job = latest_clip_proposal_job(db, project.id)
    return ClipListResponse(
        job=JobStatusResponseSchema.model_validate(job) if job is not None else None,
        clips=_responses(db, clips),
    )


def get_clip(db: Session, project_id: str, clip_id: str) -> ClipResponse:
    [response] = _responses(db, [_find_clip(db, get_project(db, project_id), clip_id)])
    return response


def review_clip(
    db: Session,
    object_storage: ObjectStorage,
    project_id: str,
    clip_id: str,
    update: ClipStatusUpdate,
    actor: Optional[User] = None,
) -> ClipResponse:
    """A clip that stops being approved loses its rendered files (FR15)."""
    project = get_project(db, project_id)
    clip = _find_clip(db, project, clip_id)
    if clip.status != update.status:
        if clip.status == ClipStatusEnum.APPROVED:
            discard_clip_render(db, object_storage, clip, actor)
        record_audit(
            db,
            project.id,
            CLIP_REVIEW_AUDIT_ACTIONS[update.status],
            {AUDIT_DETAIL_CLIP_ID: str(clip.id), AUDIT_DETAIL_PREVIOUS_STATUS: clip.status.value},
            actor=actor,
        )
        clip.status = update.status
        clip.reviewed_at = utc_now()
        db.commit()
    [response] = _responses(db, [clip])
    return response


def list_topics(db: Session, project_id: str) -> List[TopicResponse]:
    project = get_project(db, project_id)
    topics = db.scalars(select(Topic).where(Topic.project_id == project.id).order_by(Topic.position))
    return [
        TopicResponse.model_validate({**_columns(topic), "start": topic.start_seconds, "end": topic.end_seconds})
        for topic in topics
    ]


def _responses(db: Session, clips: List[Clip]) -> List[ClipResponse]:
    words = _words(db, clips)
    return [
        ClipResponse.model_validate({
            **_columns(clip),
            "intervals": [_interval(clip, interval, words) for interval in clip.intervals],
        })
        for clip in clips
    ]


def _interval(clip: Clip, interval: Dict[str, Any], words: Dict[Tuple[uuid.UUID, int], str]) -> Dict[str, Any]:
    positions = range(interval["first_word"], interval["last_word"] + 1)
    text = join_words(words[(clip.transcript_id, position)] for position in positions)
    return {**interval, "text": text}


def _words(db: Session, clips: List[Clip]) -> Dict[Tuple[uuid.UUID, int], str]:
    ranges = [
        and_(
            TranscriptWord.transcript_id == clip.transcript_id,
            TranscriptWord.position.between(interval["first_word"], interval["last_word"]),
        )
        for clip in clips
        for interval in clip.intervals
    ]
    if not ranges:
        return {}
    query = select(TranscriptWord.transcript_id, TranscriptWord.position, TranscriptWord.text).where(or_(*ranges))
    return {(transcript_id, position): text for transcript_id, position, text in db.execute(query)}


def _columns(row: Any) -> Dict[str, Any]:
    return {column.key: getattr(row, column.key) for column in row.__table__.columns}


def _find_clip(db: Session, project: Project, clip_id: str) -> Clip:
    clip = db.get(Clip, _parse_clip_id(clip_id))
    if clip is None or clip.project_id != project.id:
        raise ClipNotFoundError(ERROR_CLIP_NOT_FOUND.format(clip_id=clip_id))
    return clip


def _parse_clip_id(clip_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(clip_id)
    except (ValueError, AttributeError, TypeError):
        raise ValueError(ERROR_INVALID_CLIP_ID.format(clip_id=clip_id))
