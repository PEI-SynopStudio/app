import pytest
from sqlalchemy import select

from app.core.config import JobStatusEnum, JobTypeEnum, NotificationEmailStatus, get_settings
from app.database.models import Job, Notification, Project, User
from app.services.notifications.email import EmailNotSentError, SmtpMailer, build_email
from app.services.notifications.notifications import record_job_notification
from test_api_audit import make_project


@pytest.fixture
def smtp(monkeypatch):
    """SMTP configured, so the emails the user asked for are pending."""
    monkeypatch.setenv("SMTP_HOST", "mail.example.com")
    monkeypatch.setenv("APP_PUBLIC_URL", "https://app.example.com/")
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


def wants_email(db, user, enabled=True):
    db.get(User, user.id).email_notifications = enabled
    db.commit()


def finished(db, user, job_type, status=JobStatusEnum.COMPLETED):
    """A job of a project of the user that has just ended, and its notification."""
    job = Job(project_id=make_project(db, user), job_type=job_type, status=status, parameters={})
    db.add(job)
    db.flush()
    notification = record_job_notification(db, job)
    db.commit()
    return notification


@pytest.mark.parametrize("job_type", [JobTypeEnum.TRANSCRIPTION, JobTypeEnum.CLIP_PROPOSAL])
def test_a_finished_transcription_or_clip_generation_is_emailed(db, user, smtp, job_type):
    wants_email(db, user)

    assert finished(db, user, job_type).email_status == NotificationEmailStatus.PENDING


@pytest.mark.parametrize("job_type, status", [
    (JobTypeEnum.INGESTION, JobStatusEnum.COMPLETED),
    (JobTypeEnum.CLIP_RENDER, JobStatusEnum.COMPLETED),
    (JobTypeEnum.TRANSCRIPTION, JobStatusEnum.FAILED),
    (JobTypeEnum.CLIP_PROPOSAL, JobStatusEnum.FAILED),
])
def test_other_endings_are_never_emailed(db, user, smtp, job_type, status):
    wants_email(db, user)

    assert finished(db, user, job_type, status).email_status is None


def test_nothing_is_emailed_until_the_user_turns_it_on(db, user, smtp):
    assert finished(db, user, JobTypeEnum.TRANSCRIPTION).email_status is None


def test_nothing_is_emailed_without_smtp(db, user, monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    get_settings.cache_clear()
    wants_email(db, user)

    try:
        notification = finished(db, user, JobTypeEnum.TRANSCRIPTION)
    finally:
        get_settings.cache_clear()

    assert notification.email_status is None
    assert db.scalar(select(Notification)) is not None


def test_the_email_has_the_project_and_its_link_only(db, user, smtp):
    notification = finished(db, user, JobTypeEnum.CLIP_PROPOSAL)
    project = db.get(Project, notification.project_id)
    project.title = "Debate\nBcc: someone@example.com"

    message = build_email(notification, db.get(User, user.id), project, smtp)

    assert message["To"] == "owner@example.com"
    assert message["Subject"] == 'Clip proposals for "Debate Bcc: someone@example.com" are ready'
    assert message["Bcc"] is None
    body = message.get_content()
    assert f"Open the project: https://app.example.com/app/projects/{project.id}" in body
    assert "The clip proposals are ready" in body


def test_a_server_that_cannot_be_reached_raises_email_not_sent(db, user, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", "1")
    monkeypatch.setenv("SMTP_STARTTLS", "false")
    get_settings.cache_clear()
    try:
        settings = get_settings()
    finally:
        get_settings.cache_clear()
    notification = finished(db, user, JobTypeEnum.TRANSCRIPTION)
    message = build_email(notification, db.get(User, user.id), db.get(Project, notification.project_id), settings)

    with pytest.raises(EmailNotSentError):
        SmtpMailer(settings).send(message)
