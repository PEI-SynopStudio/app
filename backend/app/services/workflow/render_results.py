import uuid
from pathlib import PurePosixPath
from typing import Any, Callable, Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from app.core.config import (
    AUDIT_CLIP_RENDER_COMPLETED_FIELDS,
    AUDIT_DETAIL_CLIP_ID,
    AUDIT_DETAIL_ERROR_CODE,
    AUDIT_DETAIL_JOB_ID,
    AUDIT_DETAIL_KEYS,
    EXPORT_METADATA_FILE,
    EXPORT_SUBTITLES_FILE,
    JSON_DUMP_MODE,
    RENDER_FILE_KEY_FIELD,
    AuditAction,
    ClipStatusEnum,
    JobStatusEnum,
    JobTypeEnum,
)
from app.database.base import utc_now
from app.database.models import Clip, ClipRender, Job, User
from app.schemas.clips import SourceInterval
from app.schemas.job import ClipRenderParams
from app.schemas.render import ClipRenderOutput
from app.services.audit.audit import record_audit
from app.services.storage.object_storage import ObjectStorage


# Keep the files of a finished render while its clip is still approved as rendered; audit every outcome (FR15, FR18).
# Source: MS2 FR17, FR18; architecture §2 (workers report results, the API persists them).
def record_clip_render_outcome(
    db: Session, job: Job, open_object_storage: Optional[Callable[[], ObjectStorage]] = None
) -> None:
    """open_object_storage is required for completed renders: the files of the replaced render are removed."""
    if job.job_type != JobTypeEnum.CLIP_RENDER:
        return
    params = ClipRenderParams.model_validate(job.parameters)
    if job.status == JobStatusEnum.COMPLETED:
        _record_success(db, job, params, open_object_storage())
    elif job.status == JobStatusEnum.FAILED:
        record_audit(
            db,
            job.project_id,
            AuditAction.CLIP_RENDER_FAILED,
            {
                AUDIT_DETAIL_CLIP_ID: str(params.clip_id),
                AUDIT_DETAIL_JOB_ID: str(job.id),
                AUDIT_DETAIL_ERROR_CODE: job.error_code.value,
            },
        )


# Remove the stored files of a clip's render; the caller commits.
# Source: MS2 FR15 (nothing rendered stays without approval); T4.19 calls it when an edit changes an approved clip.
def discard_clip_render(
    db: Session, object_storage: ObjectStorage, clip: Clip, actor: Optional[User] = None
) -> None:
    """Call it whenever a clip stops being approved or its intervals change; a clip without files is left alone."""
    render = db.get(ClipRender, clip.id)
    if render is None or not render.files:
        return
    _discard(db, object_storage, clip.project_id, clip.id, render.job_id, render.files, actor)
    render.files = render.parts = render.rendered_at = None

# Where the files exported with a render go: in the folder of its MP4 files, so they are removed together.
# Source: T4.24 (FR19), T4.22; MS2 FR15 (nothing rendered or exported stays without approval).
def export_file_key(files: Sequence[Dict[str, Any]], name: str) -> str:
    """The key of the exported file with this name, next to the given rendered files (all in one folder)."""
    return str(PurePosixPath(files[0][RENDER_FILE_KEY_FIELD]).parent / name)


def export_file_keys(files: Sequence[Dict[str, Any]]) -> List[str]:
    """The keys of every file that can be exported with the given rendered files, for each of their folders."""
    folders = dict.fromkeys(PurePosixPath(file[RENDER_FILE_KEY_FIELD]).parent for file in files)
    return [str(folder / name) for folder in folders for name in (EXPORT_SUBTITLES_FILE, EXPORT_METADATA_FILE)]


def _record_success(db: Session, job: Job, params: ClipRenderParams, object_storage: ObjectStorage) -> None:
    output = ClipRenderOutput.model_validate(job.output)
    new_files = [file.model_dump(mode=JSON_DUMP_MODE) for file in output.files]
    clip = db.get(Clip, params.clip_id, with_for_update=True)
    render = db.get(ClipRender, params.clip_id)
    if render is None or not _still_approved(clip, params.intervals):
        _discard(db, object_storage, job.project_id, params.clip_id, job.id, new_files)
        return
    if render.files:
        _delete(object_storage, job.project_id, render.files)
    render.files = new_files
    render.parts = [part.model_dump(mode=JSON_DUMP_MODE) for part in output.parts]
    render.rendered_at = utc_now()
    record_audit(
        db,
        job.project_id,
        AuditAction.CLIP_RENDER_COMPLETED,
        {
            AUDIT_DETAIL_CLIP_ID: str(params.clip_id),
            AUDIT_DETAIL_JOB_ID: str(job.id),
            **output.model_dump(mode=JSON_DUMP_MODE, include=AUDIT_CLIP_RENDER_COMPLETED_FIELDS),
        },
    )


def _still_approved(clip: Optional[Clip], intervals: Sequence[SourceInterval]) -> bool:
    if clip is None or clip.status != ClipStatusEnum.APPROVED:
        return False
    return [SourceInterval.model_validate(interval) for interval in clip.intervals] == list(intervals)


def _discard(
    db: Session,
    object_storage: ObjectStorage,
    project_id: uuid.UUID,
    clip_id: uuid.UUID,
    job_id: Optional[uuid.UUID],
    files: List[Dict[str, Any]],
    actor: Optional[User] = None,
) -> None:
    """Objects first: if the storage fails, nothing is committed and the change can be repeated."""
    _delete(object_storage, project_id, files)
    record_audit(
        db,
        project_id,
        AuditAction.CLIP_RENDER_DISCARDED,
        {
            AUDIT_DETAIL_CLIP_ID: str(clip_id),
            AUDIT_DETAIL_JOB_ID: str(job_id) if job_id is not None else None,
            AUDIT_DETAIL_KEYS: [file[RENDER_FILE_KEY_FIELD] for file in files],
        },
        actor=actor,
    )


def _delete(object_storage: ObjectStorage, project_id: uuid.UUID, files: Sequence[Dict[str, Any]]) -> None:
    """The exported subtitles and metadata go with the videos; deleting files never exported does nothing."""
    for key in [file[RENDER_FILE_KEY_FIELD] for file in files] + export_file_keys(files):
        object_storage.delete(str(project_id), key)
