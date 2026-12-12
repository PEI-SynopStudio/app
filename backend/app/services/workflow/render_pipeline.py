import logging
import threading
from pathlib import PurePosixPath
from typing import List, Optional, Sequence, Tuple

from app.core.config import (
    ERROR_CLIP_RENDER_INTERNAL,
    ERROR_RENDER_SOURCE_KEY_MISSING,
    ERROR_STORAGE_UNAVAILABLE,
    JSON_DUMP_MODE,
    LOG_CLIP_RENDER_CANCELLED,
    LOG_CLIP_RENDER_COMPLETED,
    LOG_CLIP_RENDER_FAILED,
    LOG_RENDER_DISCARD_FAILED,
    PROGRESS_MAX,
    PROGRESS_MIN,
    RENDER_FILE_NAMES,
    RENDER_SIZES,
    RENDER_SOURCE_FILE,
    RENDERS_DIR,
    TRANSCRIPT_TIME_DECIMALS,
    VIDEO_START_SECONDS,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
)
from app.core.exceptions import JobCancelledError, MediaRejectedError
from app.schemas.job import JobRequestMessage, JobUpdateEventSchema
from app.schemas.render import ClipRenderOutput, RenderedFile, RenderedPart, RenderPart
from app.services.storage.local import LocalStorage
from app.services.storage.object_storage import ObjectStorage, ObjectStorageError
from app.services.video.burn import SubtitleBurner
from app.services.video.ingestion import ProgressCallback
from app.services.video.render import RenderResult, RenderTarget, render_clip
from app.services.workflow.ingestion_pipeline import EventEmitter, _throttled

logger = logging.getLogger(__name__)


# Fetch the original video, cut the approved clip into one MP4 per format and store the files; each step is a job event.
# Source: MS2 FR17; FR11 (exact parts of the original); architecture §2 (workers read and write object storage).
def run_clip_render(
    storage: LocalStorage,
    object_storage: ObjectStorage,
    request: JobRequestMessage,
    emit: EventEmitter,
    cancelled: Optional[threading.Event] = None,
) -> Optional[JobUpdateEventSchema]:
    """Blocking: call it from a worker, never from an endpoint. Returns the final event.

    The parts are in seconds of the original recording; the source file starts at `request.time_offset_seconds`.
    Failures end in a failed event like ingestion's; unexpected errors are re-raised after it. Once `cancelled` is
    set, the job stops at its next frame or step, removes its local and stored files and returns None.
    """
    project_id = str(request.project_id)
    params = request.parameters
    scratch = (RENDERS_DIR, str(request.job_id))
    stored: List[str] = []

    def check_cancelled() -> None:
        if cancelled is not None and cancelled.is_set():
            raise JobCancelledError()

    def publish(**fields) -> JobUpdateEventSchema:
        event = JobUpdateEventSchema(job_id=request.job_id, attempt=request.attempt, **fields)
        emit(event)
        return event

    def advance(step: JobStepProcessingEnum) -> ProgressCallback:
        """Announce a step; its progress callback checks the cancellation on every call, before the throttle."""
        check_cancelled()
        publish(status=JobStatusEnum.PROCESSING, step=step, step_progress=PROGRESS_MIN)
        report = _throttled(lambda percent: publish(status=JobStatusEnum.PROCESSING, step=step, step_progress=percent))

        def forward(percent: float) -> None:
            check_cancelled()
            report(percent)

        return forward

    def clean_up() -> None:
        storage.delete_dir(project_id, *scratch)
        _discard(object_storage, project_id, stored, request)

    def fail(code: JobErrorCodeEnum, message: str) -> JobUpdateEventSchema:
        clean_up()
        return publish(status=JobStatusEnum.FAILED, step_progress=PROGRESS_MIN, error_code=code, error_message=message)

    try:
        advance(JobStepProcessingEnum.INITIALIZING)
        if not request.source_key:
            raise ValueError(ERROR_RENDER_SOURCE_KEY_MISSING)
        targets = _targets(storage, project_id, scratch)

        advance(JobStepProcessingEnum.DOWNLOADING_MEDIA)
        source_path = storage.path(project_id, *scratch, RENDER_SOURCE_FILE + PurePosixPath(request.source_key).suffix)
        object_storage.get_file(project_id, request.source_key, source_path)

        report = advance(JobStepProcessingEnum.RENDERING_CLIP)
        burner = SubtitleBurner(params.subtitles.cues, params.subtitles.style) if params.subtitles else None
        result = render_clip(
            source_path, _in_source(params.parts, request.time_offset_seconds), targets, report, burner
        )

        report = advance(JobStepProcessingEnum.PERSISTING_RESULTS)
        output = _store(object_storage, request, targets, result, stored, report)
        # The files are stored, but a job cancelled meanwhile must not report completed.
        check_cancelled()
        advance(JobStepProcessingEnum.CLEANING_UP)
    except JobCancelledError:
        logger.info(LOG_CLIP_RENDER_CANCELLED, request.job_id)
        clean_up()
        return None
    except MediaRejectedError as exc:
        return fail(exc.code, str(exc))
    except (ValueError, FileNotFoundError) as exc:
        return fail(JobErrorCodeEnum.INVALID_SOURCE, str(exc))
    except RuntimeError as exc:
        return fail(JobErrorCodeEnum.CORRUPTED_MEDIA, str(exc))
    except ObjectStorageError:
        logger.exception(LOG_CLIP_RENDER_FAILED, project_id)
        return fail(JobErrorCodeEnum.INTERNAL_ERROR, ERROR_STORAGE_UNAVAILABLE)
    except Exception:
        logger.exception(LOG_CLIP_RENDER_FAILED, project_id)
        fail(JobErrorCodeEnum.INTERNAL_ERROR, ERROR_CLIP_RENDER_INTERNAL)
        raise

    storage.delete_dir(project_id, *scratch)
    logger.info(LOG_CLIP_RENDER_COMPLETED, request.job_id, len(output.parts), result.duration_seconds, len(output.files))
    return publish(status=JobStatusEnum.COMPLETED, step_progress=PROGRESS_MAX, output=output.model_dump(mode=JSON_DUMP_MODE))


def _targets(storage: LocalStorage, project_id: str, scratch: Tuple[str, ...]) -> List[RenderTarget]:
    return [
        RenderTarget(
            aspect_ratio=ratio, width=width, height=height, path=storage.path(project_id, *scratch, RENDER_FILE_NAMES[ratio])
        )
        for ratio, (width, height) in RENDER_SIZES.items()
    ]


def _in_source(parts: Sequence[RenderPart], offset: float) -> List[RenderPart]:
    """Seconds of the original recording become seconds of the source file, which starts at `offset`."""
    return [
        RenderPart(start=max(VIDEO_START_SECONDS, part.start - offset), end=part.end - offset) for part in parts
    ]


def _store(
    object_storage: ObjectStorage,
    request: JobRequestMessage,
    targets: Sequence[RenderTarget],
    result: RenderResult,
    stored: List[str],
    report: ProgressCallback,
) -> ClipRenderOutput:
    """Each file gets a key of its own job, so a new render never overwrites the files another one reports."""
    project_id, params = str(request.project_id), request.parameters
    files = []
    for sent, target in enumerate(targets, start=1):
        key = PurePosixPath(RENDERS_DIR, str(params.clip_id), str(request.job_id), target.path.name).as_posix()
        object_storage.put_file(project_id, key, target.path)
        stored.append(key)
        files.append(RenderedFile(
            aspect_ratio=target.aspect_ratio,
            key=key,
            width=target.width,
            height=target.height,
            frame_rate=result.frame_rate,
            duration_seconds=round(result.duration_seconds, TRANSCRIPT_TIME_DECIMALS),
            size_bytes=target.path.stat().st_size,
            subtitles_style=params.subtitles.style if params.subtitles else None,
        ))
        report(PROGRESS_MAX * sent / len(targets))
    parts = [
        RenderedPart(start=part.start, end=part.end, output_start=round(start, TRANSCRIPT_TIME_DECIMALS))
        for part, start in zip(params.parts, result.part_starts)
    ]
    return ClipRenderOutput(clip_id=params.clip_id, files=files, parts=parts)


def _discard(object_storage: ObjectStorage, project_id: str, keys: Sequence[str], request: JobRequestMessage) -> None:
    """A failed or cancelled job leaves no files behind; if the storage is failing too, that is only logged."""
    try:
        for key in keys:
            object_storage.delete(project_id, key)
    except ObjectStorageError:
        logger.exception(LOG_RENDER_DISCARD_FAILED, request.job_id)
