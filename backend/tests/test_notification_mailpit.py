import os
import uuid

import httpx
import pytest

from app.core.config import JobTypeEnum, NotificationEmailStatus, get_settings
from app.database.models import Notification, Project
from app.services.notifications.email import SmtpMailer
from app.services.notifications.email_sender import send_notification_email
from test_notification_email import finished, wants_email

TEST_SMTP_HOST = os.environ.get("TEST_SMTP_HOST", "localhost")
TEST_SMTP_PORT = os.environ.get("TEST_SMTP_PORT", "1025")
TEST_MAILPIT_URL = os.environ.get("TEST_MAILPIT_URL", "http://localhost:8025")
MAILPIT_TIMEOUT_SECONDS = 5


def mailpit_is_running():
    try:
        return httpx.get(f"{TEST_MAILPIT_URL}/api/v1/info", timeout=MAILPIT_TIMEOUT_SECONDS).is_success
    except httpx.HTTPError:
        return False


@pytest.fixture
def mailpit(monkeypatch):
    """The SMTP settings of development: Mailpit, no STARTTLS and no password."""
    if not mailpit_is_running():
        pytest.skip("Mailpit is not available; run 'docker compose up -d mailpit' first")
    monkeypatch.setenv("SMTP_HOST", TEST_SMTP_HOST)
    monkeypatch.setenv("SMTP_PORT", TEST_SMTP_PORT)
    monkeypatch.setenv("SMTP_STARTTLS", "false")
    monkeypatch.setenv("APP_PUBLIC_URL", "https://app.example.com")
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


def received(token):
    """The emails Mailpit holds whose subject has the token, with their text."""
    search = httpx.get(
        f"{TEST_MAILPIT_URL}/api/v1/search", params={"query": f"subject:{token}"}, timeout=MAILPIT_TIMEOUT_SECONDS
    )
    search.raise_for_status()
    return [
        httpx.get(f"{TEST_MAILPIT_URL}/api/v1/message/{item['ID']}", timeout=MAILPIT_TIMEOUT_SECONDS).json()
        for item in search.json()["messages"]
    ]


def test_the_email_reaches_the_smtp_server_with_the_project_link_only(db, user, mailpit):
    wants_email(db, user)
    notification = finished(db, user, JobTypeEnum.TRANSCRIPTION)
    project = db.get(Project, notification.project_id)
    token = uuid.uuid4().hex  # this run's email only, even when Mailpit holds others
    project.title = f"Debate {token}"
    db.commit()

    assert send_notification_email(db, SmtpMailer(mailpit), mailpit, notification.id) is False

    [email] = received(token)
    assert email["Subject"] == f'The transcript of "Debate {token}" is ready'
    assert [to["Address"] for to in email["To"]] == ["owner@example.com"]
    assert f"https://app.example.com/app/projects/{project.id}" in email["Text"]
    db.expire_all()
    assert db.get(Notification, notification.id).email_status == NotificationEmailStatus.SENT
