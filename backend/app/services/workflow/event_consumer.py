import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Callable, List, Optional, Tuple, Union

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractIncomingMessage
from aio_pika.exceptions import CONNECTION_EXCEPTIONS
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import (
    BROKER_CONTENT_TYPE,
    EVENT_CONSUMER_PREFETCH,
    EVENT_CONSUMER_RETRY_SECONDS,
    LOG_EVENT_CONSUMER_UNAVAILABLE,
    LOG_EVENT_INVALID,
    LOG_EVENT_NOT_APPLIED,
    LOG_EVENT_UNKNOWN_JOB,
    MEDIA_INGESTED_EVENT,
    NOTIFICATION_EMAIL_ROUTING_KEY,
    NOTIFIED_JOB_STATUSES,
    TRANSCRIPT_READY_EVENT,
    ApplyOutcome,
    JobStatusEnum,
    JobTypeEnum,
)
from app.core.exceptions import JobNotFoundError
from app.database.models import Job, Transcript
from app.schemas.job import JobStatusResponseSchema, JobUpdateEventSchema
from app.schemas.notification import NotificationEmailMessage
from app.services.notifications.hub import NotificationHub, notify_watchers
from app.services.notifications.notifications import pending_emails
from app.services.storage.object_storage import ObjectStorage, ObjectStorageError
from app.services.video.metadata import IngestionOutput
from app.services.workflow.jobs import apply_job_event
from app.services.workflow.progress_hub import JobProgressHub
from app.services.workflow.rabbitmq import (
    declare_event_queue,
    declare_media_events_exchange,
    declare_notification_emails_queue,
)

logger = logging.getLogger(__name__)


class MediaIngestedEvent(BaseModel):
    """Published when ingestion completes; triggers transcription and diarization (FR04, FR05)."""
    event: str = MEDIA_INGESTED_EVENT
    job_id: uuid.UUID
    project_id: uuid.UUID
    # Paths relative to the project directory, so consumers do not depend on the storage backend.
    audio_path: str
    proxy_path: str
    occurred_at: datetime


class TranscriptReadyEvent(BaseModel):
    event: str = TRANSCRIPT_READY_EVENT
    job_id: uuid.UUID
    project_id: uuid.UUID
    media_asset_id: uuid.UUID
    transcript_id: uuid.UUID
    occurred_at: datetime


Announcement = Union[MediaIngestedEvent, TranscriptReadyEvent]


# Apply the events of the workers to the database and announce the finished ingestions and transcriptions.
# Source: architecture §2 (workers publish results, the backend persists them); MS2 FR02 – Outputs (event triggers transcription).
class JobEventConsumer:
    """Runs inside the API process; prefetch 1 applies the events strictly in the order they were published."""

    def __init__(
        self,
        url: str,
        session_factory: sessionmaker[Session],
        hub: JobProgressHub,
        open_object_storage: Optional[Callable[[], ObjectStorage]] = None,
        notification_hub: Optional[NotificationHub] = None,
        send_emails: bool = False,
    ) -> None:
        self._url = url
        self._session_factory = session_factory
        self._hub = hub
        self._open_object_storage = open_object_storage
        self._notification_hub = notification_hub
        # Only with SMTP configured; otherwise no email is ever pending.
        self._send_emails = send_emails

    async def run(self) -> None:
        """Runs until cancelled, connecting again whenever the connection is lost.

        A plain connection: a robust one cannot be cancelled while it connects, which would hang the API shutdown.
        """
        while True:
            try:
                connection = await aio_pika.connect(self._url)
                lost = asyncio.Event()
                connection.close_callbacks.add(lambda *_: lost.set())
                async with connection:
                    await self.open(await connection.channel())
                    await lost.wait()
            except CONNECTION_EXCEPTIONS as exc:
                logger.warning(LOG_EVENT_CONSUMER_UNAVAILABLE, exc)
            await asyncio.sleep(EVENT_CONSUMER_RETRY_SECONDS)

    async def open(self, channel: AbstractChannel) -> None:
        await channel.set_qos(prefetch_count=EVENT_CONSUMER_PREFETCH)
        self._media_events = await declare_media_events_exchange(channel)
        if self._send_emails:
            self._notification_emails, _ = await declare_notification_emails_queue(channel)
        _, queue = await declare_event_queue(channel)
        await queue.consume(self.handle)

    async def handle(self, message: AbstractIncomingMessage) -> None:
        """Acknowledged only after the database commit and the announcement of a finished job."""
        try:
            event = JobUpdateEventSchema.model_validate_json(message.body)
        except ValidationError:
            logger.error(LOG_EVENT_INVALID, message.message_id)
            await message.reject(requeue=False)
            return

        try:
            update, announcement = await asyncio.to_thread(self._apply, event)
            if update is not None:
                self._hub.publish(update)
            if announcement is not None:
                await self._announce(announcement)
            # Last, so a failure here cannot hold back the announcement that starts the next job.
            if self._notification_hub is not None and update is not None and update.status in NOTIFIED_JOB_STATUSES:
                await notify_watchers(self._notification_hub, self._session_factory, [update.job_id])
            # The event's status, not the update: a final event delivered again also queues what its first delivery could not.
            if self._send_emails and event.status in NOTIFIED_JOB_STATUSES:
                await self._queue_emails(event.job_id)
        except JobNotFoundError:
            # The project was deleted while its job was running.
            logger.warning(LOG_EVENT_UNKNOWN_JOB, event.job_id)
            await message.reject(requeue=False)
        except (SQLAlchemyError, ObjectStorageError, *CONNECTION_EXCEPTIONS) as exc:
            # Temporary: back in the queue, and the state machine ignores what was already applied.
            logger.warning(LOG_EVENT_CONSUMER_UNAVAILABLE, exc)
            await asyncio.sleep(EVENT_CONSUMER_RETRY_SECONDS)
            await message.nack(requeue=True)
        except Exception:
            # Retrying cannot fix a bug; the sweep eventually closes a job that loses its final event.
            logger.exception(LOG_EVENT_NOT_APPLIED, event.job_id)
            await message.reject(requeue=False)
        else:
            await message.ack()

    def _apply(self, event: JobUpdateEventSchema) -> Tuple[Optional[JobStatusResponseSchema], Optional[Announcement]]:
        """Returns the new state to show, if it changed, and the event to announce.

        A repeated completed event announces again; consumers use the job ID.
        """
        with self._session_factory() as db:
            result = apply_job_event(db, event, self._open_object_storage)
            job = db.get(Job, event.job_id)
            update = JobStatusResponseSchema.model_validate(job) if result.outcome == ApplyOutcome.APPLIED else None
            completed = event.status == JobStatusEnum.COMPLETED and result.job.status == JobStatusEnum.COMPLETED
            if not completed:
                return update, None
            if result.job.job_type == JobTypeEnum.TRANSCRIPTION:
                return update, self._transcript_ready(db, job)
            if result.job.job_type != JobTypeEnum.INGESTION:
                return update, None
            output = IngestionOutput.model_validate(result.job.output)
            return update, MediaIngestedEvent(
                job_id=event.job_id,
                project_id=job.project_id,
                audio_path=output.audio_key,
                proxy_path=output.proxy_key,
                occurred_at=datetime.now(timezone.utc),
            )

    @staticmethod
    def _transcript_ready(db: Session, job: Job) -> Optional[TranscriptReadyEvent]:
        transcript = db.scalar(select(Transcript).where(Transcript.job_id == job.id))
        if transcript is None:
            return None
        return TranscriptReadyEvent(
            job_id=job.id,
            project_id=job.project_id,
            media_asset_id=transcript.media_asset_id,
            transcript_id=transcript.id,
            occurred_at=datetime.now(timezone.utc),
        )

    async def _queue_emails(self, job_id: uuid.UUID) -> None:
        """Hand the job's pending emails to the email sender; a repeated request is harmless, it sends only pending ones."""
        for notification_id in await asyncio.to_thread(self._pending_emails, job_id):
            message = aio_pika.Message(
                body=NotificationEmailMessage(notification_id=notification_id).model_dump_json().encode(),
                content_type=BROKER_CONTENT_TYPE,
                message_id=str(notification_id),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            )
            await self._notification_emails.publish(message, NOTIFICATION_EMAIL_ROUTING_KEY)

    def _pending_emails(self, job_id: uuid.UUID) -> List[uuid.UUID]:
        with self._session_factory() as db:
            return pending_emails(db, job_id)

    async def _announce(self, event: Announcement) -> None:
        message = aio_pika.Message(
            body=event.model_dump_json().encode(),
            content_type=BROKER_CONTENT_TYPE,
            message_id=str(event.job_id),
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self._media_events.publish(message, event.event)
