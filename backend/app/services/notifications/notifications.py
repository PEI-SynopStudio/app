import uuid
from typing import List, Optional, Sequence, Tuple

from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import (
    EMAILED_NOTIFICATIONS,
    ERROR_INVALID_NOTIFICATION_ID,
    ERROR_NOTIFICATION_NOT_FOUND,
    NOTIFICATION_LIST_DEFAULT_LIMIT,
    NOTIFICATION_LIST_MIN_OFFSET,
    NOTIFIED_JOB_STATUSES,
    JobTypeEnum,
    NotificationEmailStatus,
    get_settings,
)
from app.database.base import utc_now
from app.database.models import Clip, Job, Notification, Project, User
from app.schemas.job import ClipRenderParams
from app.schemas.notification import NotificationPage, NotificationResponse, NotificationSettings


class NotificationNotFoundError(LookupError):
    pass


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
        email_status=_email_status(job, db.get(User, project.owner_id)),
    )
    db.add(notification)
    return notification


def _email_status(job: Job, owner: User) -> Optional[NotificationEmailStatus]:
    """PENDING when this ending is emailed, its owner turned the email on and SMTP is configured; None otherwise."""
    wanted = (job.job_type, job.status) in EMAILED_NOTIFICATIONS and owner.email_notifications
    return NotificationEmailStatus.PENDING if wanted and get_settings().email_enabled else None


def _clip_position(db: Session, job: Job) -> Optional[int]:
    """The position of a render's clip (0 is "Clip 1", as in the download names).

    None for other jobs, a clip that is gone or parameters without a clip: this runs in the transaction that ends
    the job, and a notification must never stop a job from ending.
    """
    if job.job_type != JobTypeEnum.CLIP_RENDER:
        return None
    try:
        clip_id = ClipRenderParams.model_validate(job.parameters).clip_id
    except ValidationError:
        return None
    clip = db.get(Clip, clip_id)
    return clip.position if clip is not None else None


# List the user's notifications, newest first, with the counts the bell and the pagination need.
# Source: T4.39 (the list opens newest first; each user sees only their own).
def list_notifications(
    db: Session,
    user: User,
    *,
    limit: int = NOTIFICATION_LIST_DEFAULT_LIMIT,
    offset: int = NOTIFICATION_LIST_MIN_OFFSET,
) -> NotificationPage:
    """Notifications with the same time keep a fixed order (by id), so no page repeats or skips one."""
    total, unread = db.execute(
        select(func.count(), func.count().filter(Notification.read_at.is_(None))).where(Notification.user_id == user.id)
    ).one()
    rows = db.execute(
        _with_details()
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = [_response(notification, title, error_code) for notification, title, error_code in rows]
    return NotificationPage(items=items, total=total, unread=unread, limit=limit, offset=offset)


def mark_read(db: Session, user: User, notification_id: str) -> None:
    """Opening a notification reads it; one already read keeps the time it was first read."""
    notification = _own_notification(db, user, notification_id)
    if notification.read_at is None:
        notification.read_at = utc_now()
        db.commit()


def mark_all_read(db: Session, user: User) -> None:
    db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=utc_now())
    )
    db.commit()


def delete_notification(db: Session, user: User, notification_id: str) -> None:
    db.delete(_own_notification(db, user, notification_id))
    db.commit()


def delete_read_notifications(db: Session, user: User) -> None:
    """The unread notifications stay, so nothing the user has not seen is lost."""
    db.execute(delete(Notification).where(Notification.user_id == user.id, Notification.read_at.is_not(None)))
    db.commit()


def read_settings(user: User) -> NotificationSettings:
    return NotificationSettings(email_enabled=user.email_notifications)


def update_settings(db: Session, user: User, settings: NotificationSettings) -> NotificationSettings:
    user.email_notifications = settings.email_enabled
    db.commit()
    return read_settings(user)


def job_notifications(db: Session, job_ids: Sequence[uuid.UUID]) -> List[Tuple[uuid.UUID, NotificationResponse]]:
    """The notifications of these jobs with the user each belongs to, for that user's open sockets."""
    if not job_ids:
        return []
    rows = db.execute(_with_details().where(Notification.job_id.in_(job_ids)))
    return [(notification.user_id, _response(notification, title, code)) for notification, title, code in rows]


def pending_emails(db: Session, job_id: uuid.UUID) -> List[uuid.UUID]:
    """The notifications of the job whose email is still waiting to be sent."""
    query = select(Notification.id).where(
        Notification.job_id == job_id, Notification.email_status == NotificationEmailStatus.PENDING
    )
    return list(db.scalars(query))


def _with_details():
    """A notification with what its message needs: the project's title and why the job failed."""
    return (
        select(Notification, Project.title, Job.error_code)
        .join(Project, Project.id == Notification.project_id)
        .join(Job, Job.id == Notification.job_id)
    )


def _own_notification(db: Session, user: User, notification_id: str) -> Notification:
    """Someone else's notification answers like a missing one, so its existence is not revealed (MS3 §1.1.6)."""
    try:
        parsed_id = uuid.UUID(notification_id)
    except (ValueError, AttributeError, TypeError):
        raise ValueError(ERROR_INVALID_NOTIFICATION_ID.format(notification_id=notification_id))
    notification = db.get(Notification, parsed_id)
    if notification is None or notification.user_id != user.id:
        raise NotificationNotFoundError(ERROR_NOTIFICATION_NOT_FOUND.format(notification_id=notification_id))
    return notification


def _response(notification: Notification, project_title: str, error_code) -> NotificationResponse:
    return NotificationResponse(
        id=notification.id,
        project_id=notification.project_id,
        project_title=project_title,
        job_type=notification.job_type,
        outcome=notification.outcome,
        error_code=error_code,
        clip_position=notification.clip_position,
        read=notification.read_at is not None,
        created_at=notification.created_at,
    )
