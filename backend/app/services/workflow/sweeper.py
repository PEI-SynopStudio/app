import asyncio
import logging
from typing import Callable, List, Optional

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import LOG_SWEEP_DONE, LOG_SWEEP_FAILED, LOG_SWEEP_PURGE_FAILED, get_settings
from app.schemas.job import JobStatusResponseSchema
from app.services.audit.audit import purge_expired_audit_entries
from app.services.auth.auth import purge_expired_sessions
from app.services.notifications.hub import NotificationHub, notify_watchers
from app.services.storage.object_storage import ObjectStorage, ObjectStorageError
from app.services.video.uploads import purge_expired_uploads
from app.services.workflow.jobs import sweep_stalled_jobs
from app.services.workflow.progress_hub import JobProgressHub

logger = logging.getLogger(__name__)


# Periodically close the jobs whose worker went silent, remove the uploads that were abandoned,
# delete the sign-in sessions that expired and the audit entries past their 12 months.
# Source: MS2 FR02 – Step 3 ('Ingestion Failed' with details); project plan decision 7 (no retries, periodic sweep);
# MS3 §1.1.2 (session data kept only while needed); MS3 §1.4.3 (audit records kept for 12 months).
async def run_periodic_sweep(
    session_factory: sessionmaker[Session],
    open_object_storage: Callable[[], ObjectStorage],
    hub: JobProgressHub,
    notification_hub: Optional[NotificationHub] = None,
) -> None:
    """Runs until cancelled. Waits first: events queued while the API was down must be applied before judging a job."""
    while True:
        await asyncio.sleep(get_settings().sweep_interval_seconds)
        try:
            stalled = await asyncio.to_thread(sweep_once, session_factory, open_object_storage)
            for update in stalled:
                hub.publish(update)
            if notification_hub is not None:
                await notify_watchers(notification_hub, session_factory, [update.job_id for update in stalled])
        except Exception:
            # The next round tries again; a failed sweep must not end the task.
            logger.exception(LOG_SWEEP_FAILED)


def sweep_once(
    session_factory: sessionmaker[Session], open_object_storage: Callable[[], ObjectStorage]
) -> List[JobStatusResponseSchema]:
    """Returns the new state of the jobs it failed, for the clients watching them."""
    with session_factory() as db:
        stalled = sweep_stalled_jobs(db)
        sessions = purge_expired_sessions(db)
        audit_entries = purge_expired_audit_entries(db)
        # A storage outage must not hide the jobs just failed from the clients watching them.
        try:
            expired = purge_expired_uploads(db, open_object_storage())
        except ObjectStorageError:
            logger.exception(LOG_SWEEP_PURGE_FAILED)
            expired = 0
    if stalled or expired or sessions or audit_entries:
        logger.info(LOG_SWEEP_DONE, len(stalled), expired, sessions, audit_entries)
    return stalled
