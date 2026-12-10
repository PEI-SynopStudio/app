import asyncio
import time

import aio_pika
import pytest

from app.core.config import EMAIL_MAX_ATTEMPTS, JobStatusEnum, JobTypeEnum, NotificationEmailStatus
from app.database.models import Job, Notification, Project
from app.schemas.notification import NotificationEmailMessage
from app.services.notifications import email_sender
from app.services.notifications.email import EmailNotSentError
from app.services.notifications.email_sender import NotificationEmailSender, send_notification_email
from app.services.workflow import rabbitmq as rabbitmq_module
from test_event_consumer import queues  # noqa: F401
from test_notification_email import finished, smtp, wants_email  # noqa: F401
from test_rabbitmq import TEST_RABBITMQ_URL

WAIT_SECONDS = 20


class FakeMailer:
    """Keeps what it sends; the first `failures` sends fail as an SMTP server that is down."""

    def __init__(self, failures=0):
        self.sent = []
        self._failures = failures

    def send(self, message):
        if self._failures:
            self._failures -= 1
            raise EmailNotSentError("down")
        self.sent.append(message)


@pytest.fixture
def pending(db, user, smtp):
    """A pending email: the transcript of a project of a user who asked for emails is ready."""
    wants_email(db, user)
    return finished(db, user, JobTypeEnum.TRANSCRIPTION)


def stored(db, notification):
    db.expire_all()
    return db.get(Notification, notification.id)


def test_a_pending_email_is_sent_once(db, smtp, pending):
    mailer = FakeMailer()

    assert send_notification_email(db, mailer, smtp, pending.id) is False
    assert send_notification_email(db, mailer, smtp, pending.id) is False

    assert len(mailer.sent) == 1
    assert stored(db, pending).email_status == NotificationEmailStatus.SENT


def test_a_failed_send_is_tried_again_then_given_up_without_touching_the_job(db, smtp, pending):
    mailer = FakeMailer(failures=EMAIL_MAX_ATTEMPTS)

    retries = [send_notification_email(db, mailer, smtp, pending.id) for _ in range(EMAIL_MAX_ATTEMPTS)]

    assert retries == [True] * (EMAIL_MAX_ATTEMPTS - 1) + [False]
    notification = stored(db, pending)
    assert (notification.email_status, notification.email_attempts) == (NotificationEmailStatus.FAILED, EMAIL_MAX_ATTEMPTS)
    assert db.get(Job, notification.job_id).status == JobStatusEnum.COMPLETED
    assert mailer.sent == []


def test_a_deleted_project_sends_no_email(db, smtp, pending):
    db.delete(db.get(Project, pending.project_id))
    db.commit()
    mailer = FakeMailer()

    assert send_notification_email(db, mailer, smtp, pending.id) is False
    assert mailer.sent == []


def test_turning_the_email_off_drops_a_pending_one(db, user, smtp, pending):
    wants_email(db, user, enabled=False)
    mailer = FakeMailer()

    send_notification_email(db, mailer, smtp, pending.id)

    assert mailer.sent == []
    assert stored(db, pending).email_status is None


def test_the_sender_takes_its_requests_from_the_queue(queues, session_factory, db, smtp, pending, monkeypatch):
    monkeypatch.setattr(email_sender, "EMAIL_RETRY_SECONDS", 0.05)
    mailer = FakeMailer(failures=1)
    request = NotificationEmailMessage(notification_id=pending.id).model_dump_json().encode()

    async def run():
        connection = await aio_pika.connect(TEST_RABBITMQ_URL)
        async with connection:
            await NotificationEmailSender(TEST_RABBITMQ_URL, session_factory, mailer, smtp).open(await connection.channel())
            exchange, _ = await rabbitmq_module.declare_notification_emails_queue(await connection.channel())
            await exchange.publish(aio_pika.Message(body=request), rabbitmq_module.NOTIFICATION_EMAIL_ROUTING_KEY)
            deadline = time.monotonic() + WAIT_SECONDS
            while not mailer.sent:
                assert time.monotonic() < deadline, "the sender did not send the email in time"
                await asyncio.sleep(0.05)

    asyncio.run(run())

    assert stored(db, pending).email_status == NotificationEmailStatus.SENT
    assert len(mailer.sent) == 1
