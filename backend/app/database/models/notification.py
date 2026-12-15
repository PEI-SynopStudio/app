import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import (
    DB_ON_DELETE_CASCADE,
    FK_JOB_ID,
    FK_PROJECT_ID,
    FK_USER_ID,
    NOTIFICATION_EMAIL_NO_ATTEMPTS,
    NOTIFICATIONS_USER_CREATED_INDEX,
    TABLE_NOTIFICATIONS,
    JobStatusEnum,
    JobTypeEnum,
    NotificationEmailStatus,
)
from app.database.base import Base, enum_type, utc_now


class Notification(Base):
    """A job of one of the user's projects that completed or failed (T4.39), shown on the dashboard.

    The message is not stored: the frontend writes it from job_type, outcome, clip_position and the job's error code.
    It goes with its user, project or job (ON DELETE CASCADE); nothing of it is kept after a deletion.
    """

    __tablename__ = TABLE_NOTIFICATIONS
    __table_args__ = (Index(NOTIFICATIONS_USER_CREATED_INDEX, "user_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_USER_ID, ondelete=DB_ON_DELETE_CASCADE))
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_PROJECT_ID, ondelete=DB_ON_DELETE_CASCADE), index=True)
    # One notification per job, even when its final event arrives twice.
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_JOB_ID, ondelete=DB_ON_DELETE_CASCADE), unique=True)
    job_type: Mapped[JobTypeEnum] = mapped_column(enum_type(JobTypeEnum))
    # COMPLETED or FAILED; a cancelled job has no notification.
    outcome: Mapped[JobStatusEnum] = mapped_column(enum_type(JobStatusEnum))
    # The rendered clip's position when the notification was created: generating clips again may replace that clip.
    clip_position: Mapped[Optional[int]]
    read_at: Mapped[Optional[datetime]]
    email_status: Mapped[Optional[NotificationEmailStatus]] = mapped_column(enum_type(NotificationEmailStatus))
    email_attempts: Mapped[int] = mapped_column(default=NOTIFICATION_EMAIL_NO_ATTEMPTS)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
