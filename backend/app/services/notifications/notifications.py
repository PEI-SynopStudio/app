from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import NOTIFIED_JOB_STATUSES, JobTypeEnum
from app.database.models import Clip, Job, Notification, Project
from app.schemas.job import ClipRenderParams


# Create the notification of a job that completed or failed, in the transaction that ends the job.
# Source: T4.39 (a notification for each finished job of the user's projects; none for a cancelled one).
def record_job_notification(db: Session, job: Job) -> Optional[Notification]:
    """Called with every change of a job; the caller commits. Returns the new notification, or None.

    Nothing is created for an active or cancelled job, for a project without an owner (service tests, scripts)
    or when the job already has its notification.
    """
    if job.status not in NOTIFIED_JOB_STATUSES:
        return None
    project = db.get(Project, job.project_id)
    if project is None or project.owner_id is None:
        return None
    if db.scalar(select(Notification.id).where(Notification.job_id == job.id)) is not None:
        return None
    notification = Notification(
        user_id=project.owner_id,
        project_id=project.id,
        job_id=job.id,
        job_type=job.job_type,
        outcome=job.status,
        clip_position=_clip_position(db, job),
    )
    db.add(notification)
    return notification


def _clip_position(db: Session, job: Job) -> Optional[int]:
    """The position of a render's clip (0 is "Clip 1", as in the download names); None for other jobs or a clip that is gone."""
    if job.job_type != JobTypeEnum.CLIP_RENDER:
        return None
    clip = db.get(Clip, ClipRenderParams.model_validate(job.parameters).clip_id)
    return clip.position if clip is not None else None
