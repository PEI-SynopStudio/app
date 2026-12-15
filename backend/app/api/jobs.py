import asyncio
import logging
from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_project_access
from app.api.errors import SERVICE_ERRORS, http_error
from app.core.config import (
    JOB_CANCEL_ROUTE,
    JOB_ROUTE,
    JOBS_ROUTE_TAG,
    LOG_JOB_CANCEL_NOT_SENT,
    PROJECT_JOB_ROUTE,
    PROJECTS_ROUTE_PREFIX,
)
from app.core.exceptions import JobDispatchError
from app.database.models import Project, User
from app.database.session import get_db
from app.schemas.job import JobStatusResponseSchema
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.jobs import get_job, cancel_job, list_project_jobs
from app.services.workflow.progress_hub import JobProgressHub, get_progress_hub
from app.services.workflow.rabbitmq import get_dispatcher

logger = logging.getLogger(__name__)

router = APIRouter(prefix=PROJECTS_ROUTE_PREFIX, tags=[JOBS_ROUTE_TAG])

@router.get(PROJECT_JOB_ROUTE, response_model=List[JobStatusResponseSchema])
def read_project_jobs(project: Project = Depends(require_project_access), db: Session = Depends(get_db)):
    try:
        return list_project_jobs(db, project.id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc



# Return the current state of one job: progress, result or failure details.
# Source: T3.13 job status; MS2 FR02 – Outputs (progress).
@router.get(JOB_ROUTE, response_model=JobStatusResponseSchema, dependencies=[Depends(require_project_access)])
def read_job(project_id: str, job_id: str, db: Session = Depends(get_db)):
    try:
        return get_job(db, project_id, job_id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc


# Cancel an active job, notify the clients and tell the workers to stop it.
# Source: T4.5 (button to cancel the running ingestion); T3.13 job state machine.
@router.post(JOB_CANCEL_ROUTE, response_model=JobStatusResponseSchema, dependencies= [Depends(require_project_access)])
async def cancel_project_job(
    project_id: str,
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    hub: JobProgressHub = Depends(get_progress_hub),
    dispatcher: JobDispatcher = Depends(get_dispatcher),
):
    """Async so the hub is used from the event loop; the database and broker work run in threads.

    The database decides: a cancellation the workers never hear still holds, because the backend rejects the
    events of a cancelled job; the worker only runs on until the job ends.
    """
    try:
        job = await asyncio.to_thread(cancel_job, db, project_id, job_id, user)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc

    response = JobStatusResponseSchema.model_validate(job)
    hub.publish(response)
    try:
        await asyncio.to_thread(dispatcher.cancel, response.job_id)
    except JobDispatchError:
        logger.warning(LOG_JOB_CANCEL_NOT_SENT, response.job_id)
    return response