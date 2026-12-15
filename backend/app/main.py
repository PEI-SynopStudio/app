import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import (
    audit,
    auth,
    clips,
    documents,
    exports,
    ingestion,
    jobs,
    notifications,
    progress,
    projects,
    renders,
    transcripts,
    uploads,
)
from app.api.errors import identity_provider_unavailable, storage_unavailable
from app.core.config import APP_LOGGER_NAME, APP_TITLE, HEALTH_OK, HEALTH_ROUTE, LOG_FORMAT, get_settings
from app.database.session import get_session_factory
from app.services.auth.identity_provider import IdentityProviderError
from app.services.notifications.email import SmtpMailer
from app.services.notifications.email_sender import NotificationEmailSender
from app.services.notifications.hub import get_notification_hub
from app.services.storage.object_storage import ObjectStorageError, get_object_storage
from app.services.workflow.event_consumer import JobEventConsumer
from app.services.workflow.progress_hub import get_progress_hub
from app.services.workflow.rabbitmq import get_dispatcher
from app.services.workflow.sweeper import run_periodic_sweep
from app.services.workflow.transcription_trigger import TranscriptionTrigger


def _configure_logging() -> None:
    """Show the application's INFO logs (e.g. published events); uvicorn configures only its own loggers."""
    logger = logging.getLogger(APP_LOGGER_NAME)
    logger.setLevel(get_settings().log_level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        logger.addHandler(handler)


@asynccontextmanager
async def _lifespan(_: FastAPI):
    settings = get_settings()
    hub = get_progress_hub()
    notification_hub = get_notification_hub()
    tasks = [
        asyncio.create_task(
            JobEventConsumer(
                settings.rabbitmq_url,
                get_session_factory(),
                hub,
                get_object_storage,
                notification_hub,
                send_emails=settings.email_enabled,
            ).run()
        ),
        asyncio.create_task(run_periodic_sweep(get_session_factory(), get_object_storage, hub, notification_hub)),
        asyncio.create_task(TranscriptionTrigger(get_settings().rabbitmq_url, get_session_factory(), get_dispatcher()).run()),
    ]
    # Without SMTP no email is ever pending, so the sender is not started.
    if settings.email_enabled:
        tasks.append(asyncio.create_task(
            NotificationEmailSender(settings.rabbitmq_url, get_session_factory(), SmtpMailer(settings), settings).run()
        ))
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


_configure_logging()
app = FastAPI(title=APP_TITLE, lifespan=_lifespan)
app.add_exception_handler(ObjectStorageError, storage_unavailable)
app.add_exception_handler(IdentityProviderError, identity_provider_unavailable)
app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(ingestion.router)
app.include_router(uploads.router)
app.include_router(jobs.router)
app.include_router(progress.router)
app.include_router(clips.router)
app.include_router(renders.router)
app.include_router(exports.router)
app.include_router(documents.router)
app.include_router(transcripts.router)
app.include_router(audit.router)
app.include_router(notifications.router)

@app.get(HEALTH_ROUTE)
def health():
    return {"status": HEALTH_OK}
