import asyncio
import logging
import uuid

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractIncomingMessage
from aio_pika.exceptions import CONNECTION_EXCEPTIONS
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import (
    EMAIL_MAX_ATTEMPTS,
    EMAIL_RETRY_SECONDS,
    EVENT_CONSUMER_PREFETCH,
    LOG_EMAIL_GIVEN_UP,
    LOG_EMAIL_REQUEST_INVALID,
    LOG_EMAIL_RETRY,
    LOG_EMAIL_SENDER_FAILED,
    LOG_EMAIL_SENDER_UNAVAILABLE,
    LOG_EMAIL_SENT,
    NotificationEmailStatus,
    Settings,
)
from app.database.models import Notification, Project, User
from app.schemas.notification import NotificationEmailMessage
from app.services.notifications.email import EmailNotSentError, Mailer, build_email
from app.services.workflow.rabbitmq import declare_notification_emails_queue

logger = logging.getLogger(__name__)


# Send the email of one notification at most once and record how it went; the job is never changed.
# Source: T4.39 (a failed send is retried and never changes the job's status; a job never sends more than one email;
# deleting a project or the account stops its emails).
def send_notification_email(db: Session, mailer: Mailer, settings: Settings, notification_id: uuid.UUID) -> bool:
    """Returns True when the send failed and should be tried again.

    The row stays locked while the email is sent, so two API instances never send the same one.
    A notification that is gone (its project or account was deleted), no longer pending, or whose user turned the
    email off since, sends nothing.
    """
    notification = db.get(Notification, notification_id, with_for_update=True)
    if notification is None or notification.email_status != NotificationEmailStatus.PENDING:
        db.rollback()
        return False
    user = db.get(User, notification.user_id)
    if not user.email_notifications:
        notification.email_status = None
        db.commit()
        return False
    message = build_email(notification, user, db.get(Project, notification.project_id), settings)
    try:
        mailer.send(message)
    except EmailNotSentError:
        notification.email_attempts += 1
        retry = notification.email_attempts < EMAIL_MAX_ATTEMPTS
        if retry:
            logger.warning(LOG_EMAIL_RETRY, notification_id, notification.email_attempts)
        else:
            notification.email_status = NotificationEmailStatus.FAILED
            logger.error(LOG_EMAIL_GIVEN_UP, notification_id, notification.email_attempts)
        db.commit()
        return retry
    notification.email_status = NotificationEmailStatus.SENT
    db.commit()
    logger.info(LOG_EMAIL_SENT, notification_id)
    return False


# Take the email requests from their queue, one at a time, and send them.
# Source: T4.39 (emails are sent asynchronously through RabbitMQ); architecture §2.
class NotificationEmailSender:
    """Runs inside the API process, like the transcription trigger: it reads the notification, its user and project."""

    def __init__(self, url: str, session_factory: sessionmaker[Session], mailer: Mailer, settings: Settings) -> None:
        self._url = url
        self._session_factory = session_factory
        self._mailer = mailer
        self._settings = settings

    async def run(self) -> None:
        """Runs until cancelled, connecting again whenever the connection is lost."""
        while True:
            try:
                connection = await aio_pika.connect(self._url)
                lost = asyncio.Event()
                connection.close_callbacks.add(lambda *_: lost.set())
                async with connection:
                    await self.open(await connection.channel())
                    await lost.wait()
            except CONNECTION_EXCEPTIONS as exc:
                logger.warning(LOG_EMAIL_SENDER_UNAVAILABLE, exc)
            await asyncio.sleep(EMAIL_RETRY_SECONDS)

    async def open(self, channel: AbstractChannel) -> None:
        await channel.set_qos(prefetch_count=EVENT_CONSUMER_PREFETCH)
        _, queue = await declare_notification_emails_queue(channel)
        await queue.consume(self.handle)

    async def handle(self, message: AbstractIncomingMessage) -> None:
        """Acknowledged once the email was sent or given up; back in the queue, after a pause, to be tried again."""
        try:
            request = NotificationEmailMessage.model_validate_json(message.body)
        except ValidationError:
            logger.error(LOG_EMAIL_REQUEST_INVALID, message.message_id)
            await message.reject(requeue=False)
            return

        try:
            retry = await asyncio.to_thread(self.send, request.notification_id)
        except (SQLAlchemyError, *CONNECTION_EXCEPTIONS) as exc:
            logger.warning(LOG_EMAIL_SENDER_UNAVAILABLE, exc)
            retry = True
        except Exception:
            logger.exception(LOG_EMAIL_SENDER_FAILED, request.notification_id)
            await message.reject(requeue=False)
            return
        if retry:
            await asyncio.sleep(EMAIL_RETRY_SECONDS)
            await message.nack(requeue=True)
        else:
            await message.ack()

    def send(self, notification_id: uuid.UUID) -> bool:
        with self._session_factory() as db:
            return send_notification_email(db, self._mailer, self._settings, notification_id)
