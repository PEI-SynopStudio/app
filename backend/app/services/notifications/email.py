import smtplib
import ssl
import uuid
from email.message import EmailMessage
from typing import Protocol

from app.core.config import EMAIL_BODY, EMAIL_EVENTS, EMAIL_SUBJECTS, ERROR_EMAIL_NOT_SENT, PROJECT_PAGE_PATH, Settings
from app.database.models import Notification, Project, User


class EmailNotSentError(RuntimeError):
    pass


class Mailer(Protocol):
    """Sends one email; raises EmailNotSentError when the server does not take it."""

    def send(self, message: EmailMessage) -> None: ...


# Write the email of a notification: what finished, in which project, and the link to it.
# Source: T4.39 (one email per finished transcription or clip generation; a link to the project and no transcript
# text or media links).
def build_email(notification: Notification, user: User, project: Project, settings: Settings) -> EmailMessage:
    """The title goes on one line: a header with a line break would be refused, or could add headers of its own."""
    title = " ".join(project.title.split())
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = user.email
    message["Subject"] = EMAIL_SUBJECTS[notification.job_type].format(title=title)
    message.set_content(EMAIL_BODY.format(
        name=user.name,
        event=EMAIL_EVENTS[notification.job_type],
        title=title,
        link=project_link(settings, project.id),
    ))
    return message


def project_link(settings: Settings, project_id: uuid.UUID) -> str:
    return settings.app_public_url.rstrip("/") + PROJECT_PAGE_PATH.format(project_id=project_id)


class SmtpMailer:
    """Sends through the SMTP server of the settings, one connection per email: they are few and far apart."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def send(self, message: EmailMessage) -> None:
        settings = self._settings
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds) as smtp:
                if settings.smtp_starttls:
                    smtp.starttls(context=ssl.create_default_context())
                if settings.smtp_username:
                    smtp.login(settings.smtp_username, settings.smtp_password)
                smtp.send_message(message)
        except (smtplib.SMTPException, OSError) as exc:  # a timeout or a refused connection is an OSError
            raise EmailNotSentError(ERROR_EMAIL_NOT_SENT) from exc
