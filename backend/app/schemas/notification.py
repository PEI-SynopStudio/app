import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel

from app.core.config import JobErrorCodeEnum, JobStatusEnum, JobTypeEnum, NotificationEventType


class NotificationResponse(BaseModel):
    """A finished job of one of the user's projects; the frontend writes the message from these fields."""

    id: uuid.UUID
    project_id: uuid.UUID
    project_title: str
    job_type: JobTypeEnum
    # COMPLETED or FAILED.
    outcome: JobStatusEnum
    # Why the job failed, as the job recorded it; None for a completed job.
    error_code: Optional[JobErrorCodeEnum]
    # Position of a render's clip, from 0 ("Clip 1"); None for other jobs.
    clip_position: Optional[int]
    read: bool
    created_at: datetime


class NotificationPage(BaseModel):
    items: List[NotificationResponse]
    # Number of the user's notifications, for the pagination.
    total: int
    # Number of the user's unread notifications, for the bell.
    unread: int
    limit: int
    offset: int


class NotificationSettings(BaseModel):
    """The user's choice of email: one when the transcript is ready and one when the clips are generated."""

    email_enabled: bool


class NotificationEvent(BaseModel):
    """A message of the notifications socket: READY once the server watches, then CREATED for each new one."""

    type: NotificationEventType
    notification: Optional[NotificationResponse] = None


class NotificationEmailMessage(BaseModel):
    """Backend to its email sender: only the ID, so the address and the text are read when the email is sent."""

    notification_id: uuid.UUID
