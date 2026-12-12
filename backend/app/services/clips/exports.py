import io
from pathlib import PurePosixPath
from typing import Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.core.config import (
    ERROR_CLIP_EXPORT_NOT_APPROVED,
    ERROR_CLIP_NOT_RENDERED,
    EXPORT_AI_GENERATED_FIELDS,
    EXPORT_METADATA_CONTENT_TYPE,
    EXPORT_METADATA_FILE,
    EXPORT_METADATA_INDENT,
    EXPORT_SUBTITLES_CONTENT_TYPE,
    EXPORT_SUBTITLES_FILE,
    EXPORT_TEXT_ENCODING,
    RENDER_CONTENT_TYPE,
    RENDER_DOWNLOAD_NAME,
    TRANSCRIPT_TIME_DECIMALS,
    AspectRatioEnum,
    ClipStatusEnum,
    ExportFileKindEnum,
    get_settings,
)
from app.database.models import Clip, ClipRender, Project, Transcript
from app.schemas.clips import SourceInterval
from app.schemas.export import ClipExportMetadata, ExportAIMarking, ExportInterval, ExportSource, ExportVideo
from app.schemas.export_api import ClipExportResponse, ExportFileResponse
from app.schemas.render import RenderedFile, RenderedPart
from app.services.clips.clips import _find_clip
from app.services.clips.renders import ClipNotApprovedError
from app.services.clips.sentences import join_words
from app.services.clips.subtitles import build_cues, read_interval_words, write_webvtt
from app.services.projects.projects import get_project
from app.services.storage.object_storage import ObjectStorage
from app.services.workflow.render_results import export_file_key


class ClipNotRenderedError(Exception):
    pass


# Export an approved clip: its two MP4 files, its WebVTT subtitles and its metadata.json, each with a signed link.
# Source: MS2 FR15 (only approved clips are exported), FR16, FR19; MS3 §1.1.6 (signed, time-limited links), §1.3.4.
def read_clip_export(
    db: Session, object_storage: ObjectStorage, project_id: str, clip_id: str
) -> ClipExportResponse:
    """Raises ClipNotApprovedError for a clip that is not approved and ClipNotRenderedError before its render finishes.

    The subtitles and the metadata are written again on every call, next to the MP4 files: they always hold the
    transcript as it is now, and they are removed with the files when the render is replaced or discarded.
    """
    project, clip, render = _rendered_clip(db, project_id, clip_id)
    intervals = [SourceInterval.model_validate(interval) for interval in clip.intervals]
    parts = [RenderedPart.model_validate(part) for part in render.parts]
    videos = [RenderedFile.model_validate(file) for file in render.files]
    words = read_interval_words(db, clip.transcript_id, intervals)
    texts = [join_words(word.text for word in interval_words) for interval_words in words]
    subtitles_key = export_file_key(render.files, EXPORT_SUBTITLES_FILE)
    metadata_key = export_file_key(render.files, EXPORT_METADATA_FILE)
    language = db.get(Transcript, clip.transcript_id).language
    metadata = build_export_metadata(project, clip, render, language, texts, _download_name(clip, subtitles_key))
    subtitles_bytes = write_webvtt(build_cues(parts, words)).encode(EXPORT_TEXT_ENCODING)
    metadata_bytes = metadata.model_dump_json(indent=EXPORT_METADATA_INDENT).encode(EXPORT_TEXT_ENCODING)
    object_storage.put_stream(str(project.id), subtitles_key, io.BytesIO(subtitles_bytes))
    object_storage.put_stream(str(project.id), metadata_key, io.BytesIO(metadata_bytes))

    expires = get_settings().s3_signed_url_ttl_seconds
    files = [
        _file(object_storage, clip, ExportFileKindEnum.VIDEO, video.key, RENDER_CONTENT_TYPE, video.size_bytes,
              expires, video.aspect_ratio)
        for video in videos
    ] + [
        _file(object_storage, clip, ExportFileKindEnum.SUBTITLES, subtitles_key, EXPORT_SUBTITLES_CONTENT_TYPE,
              len(subtitles_bytes), expires),
        _file(object_storage, clip, ExportFileKindEnum.METADATA, metadata_key, EXPORT_METADATA_CONTENT_TYPE,
              len(metadata_bytes), expires),
    ]
    return ClipExportResponse(
        clip_id=clip.id,
        number=clip.position + 1,
        title=clip.title,
        files=files,
        rendered_at=render.rendered_at,
        expires_in_seconds=expires,
    )

# The WebVTT of an approved, rendered clip for the app's player: the transcript as it is now, timed on the clip.
# Source: MS2 FR15 (word for word), FR17; MS3 §1.3.4 (WebVTT); T4.22.
def read_clip_subtitles(db: Session, project_id: str, clip_id: str) -> str:
    """Raises ClipNotApprovedError and ClipNotRenderedError as read_clip_export does; nothing is stored."""
    _, clip, render = _rendered_clip(db, project_id, clip_id)
    intervals = [SourceInterval.model_validate(interval) for interval in clip.intervals]
    parts = [RenderedPart.model_validate(part) for part in render.parts]
    return write_webvtt(build_cues(parts, read_interval_words(db, clip.transcript_id, intervals)))


def _rendered_clip(db: Session, project_id: str, clip_id: str) -> Tuple[Project, Clip, ClipRender]:
    """An approved clip with a finished render of its current intervals."""
    project = get_project(db, project_id)
    clip = _find_clip(db, project, clip_id)
    if clip.status != ClipStatusEnum.APPROVED:
        raise ClipNotApprovedError(ERROR_CLIP_EXPORT_NOT_APPROVED.format(clip_id=clip_id))
    render = db.get(ClipRender, clip.id)
    if render is None or not render.files or render.intervals != clip.intervals:
        raise ClipNotRenderedError(ERROR_CLIP_NOT_RENDERED.format(clip_id=clip_id))
    return project, clip, render


# Describe an exported clip: where each part comes from in the original, and what the AI wrote.
# Source: MS2 FR11 (exact source intervals), FR16 (machine-readable AI marking), FR19; MS3 §1.3.1, §1.4.1.
def build_export_metadata(
    project: Project, clip: Clip, render: ClipRender, language: str, texts: Sequence[str], subtitles_file: str
) -> ClipExportMetadata:
    """`texts[i]` is what is said in the clip's interval i; render must be the clip's finished render."""
    intervals = [SourceInterval.model_validate(interval) for interval in clip.intervals]
    parts = [RenderedPart.model_validate(part) for part in render.parts]
    videos = [RenderedFile.model_validate(file) for file in render.files]
    return ClipExportMetadata(
        clip_id=clip.id,
        number=clip.position + 1,
        title=clip.title,
        rationale=clip.rationale,
        duration_seconds=clip.duration_seconds,
        approved_at=clip.reviewed_at,
        rendered_at=render.rendered_at,
        source=ExportSource(
            project_id=project.id,
            title=project.title,
            author=project.author,
            speakers=project.speakers,
            recording_date=project.recording_date,
            license_type=project.license_type,
            copyright_notice=project.copyright_notice,
            language=language,
        ),
        intervals=[_interval(interval, part, text) for interval, part, text in zip(intervals, parts, texts)],
        ai=ExportAIMarking(
            ai_generated=clip.ai_generated,
            generated_fields=list(EXPORT_AI_GENERATED_FIELDS) if clip.ai_generated else [],
            provider=clip.llm_provider,
            model=clip.llm_model,
            prompt_versions=clip.prompt_versions,
        ),
        videos=[
            ExportVideo(
                aspect_ratio=video.aspect_ratio,
                file_name=_download_name(clip, video.key),
                width=video.width,
                height=video.height,
                frame_rate=video.frame_rate,
                duration_seconds=video.duration_seconds,
            )
            for video in videos
        ],
        subtitles_file=subtitles_file,
    )


def _interval(interval: SourceInterval, part: RenderedPart, text: str) -> ExportInterval:
    offset = part.output_start - part.start
    return ExportInterval(
        **interval.model_dump(),
        text=text,
        video_start=round(interval.start + offset, TRANSCRIPT_TIME_DECIMALS),
        video_end=round(interval.end + offset, TRANSCRIPT_TIME_DECIMALS),
    )


def _file(
    object_storage: ObjectStorage,
    clip: Clip,
    kind: ExportFileKindEnum,
    key: str,
    content_type: str,
    size_bytes: int,
    expires: int,
    aspect_ratio: Optional[AspectRatioEnum] = None,
) -> ExportFileResponse:
    name = _download_name(clip, key)
    return ExportFileResponse(
        kind=kind,
        aspect_ratio=aspect_ratio,
        name=name,
        content_type=content_type,
        size_bytes=size_bytes,
        download_url=object_storage.signed_url(
            str(clip.project_id), key, content_type, expires, download_name=name
        ),
    )


def _download_name(clip: Clip, key: str) -> str:
    """clip-3-portrait.mp4, clip-3-subtitles.vtt: the clip's number, then the stored file's name."""
    return RENDER_DOWNLOAD_NAME.format(number=clip.position + 1, file=PurePosixPath(key).name)