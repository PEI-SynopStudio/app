import logging
import uuid
from dataclasses import fields
from datetime import timedelta
from typing import Callable, List, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import (
    AUDIT_DETAIL_JOB_ID,
    AUDIT_DETAIL_JOB_TYPE,
    AUDIT_DETAIL_OPTIONS,
    AUDIT_DETAIL_SOURCE,
    AUDIT_DETAIL_TRANSCRIPT_ID,
    ERROR_CLIP_PROPOSAL_ALREADY_RUNNING,
    ERROR_INGESTION_ALREADY_RUNNING,
    ERROR_INGESTION_DURING_CLIP_PROPOSAL,
    ERROR_INGESTION_DURING_RENDER,
    ERROR_INGESTION_DURING_TRANSCRIPTION,
    ERROR_TRANSCRIPTION_ALREADY_RUNNING,
    ERROR_INVALID_JOB_ID,
    ERROR_JOB_QUEUED_STALLED,
    ERROR_JOB_STALLED,
    ERROR_JOB_DISPATCH_FAILED,
    JOB_ACTIVE_CLIP_PROPOSAL_INDEX,
    JOB_ACTIVE_INGESTION_INDEX,
    JOB_ACTIVE_STATUSES,
    JOB_ACTIVE_TRANSCRIPTION_INDEX,
    JSON_DUMP_MODE,
    LOG_JOB_EVENT_REJECTED,
    LOG_JOB_DISPATCH_FAILED,
    ApplyOutcome,
    AuditAction,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
    JobTypeEnum,
    get_settings,
)
from app.core.exceptions import JobNotFoundError
from app.database.base import utc_now
from app.database.models import Job, User
from app.schemas.job import (
    ClipProposalParams,
    IngestionParams,
    JobRequestMessage,
    JobStatusResponseSchema,
    JobUpdateEventSchema,
    TranscriptionParams,
)
from app.services.audit.audit import record_audit
from app.services.notifications.notifications import record_job_notification
from app.services.projects.projects import require_ingestion_allowed
from app.services.storage.object_storage import ObjectStorage
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.clip_proposal_results import record_clip_proposal_outcome
from app.services.workflow.ingestion_results import record_ingestion_outcome
from app.services.workflow.render_results import record_clip_render_outcome
from app.services.workflow.transcription_results import record_transcription_outcome
from app.services.workflow.state_machine import ApplyResult, JobSnapshot, apply_event, change_status

logger = logging.getLogger(__name__)


class IngestionAlreadyRunningError(Exception):
    pass


class TranscriptionAlreadyRunningError(Exception):
    pass


class ClipProposalAlreadyRunningError(Exception):
    pass


class ClipRenderAlreadyRunningError(Exception):
    pass


# Create the job; the licence check, the one-active-job rule and the audit entry share one transaction.
# Source: MS2 FR01 – Acceptance Criteria; FR02 – Outputs (asynchronous processing); FR18.
def create_ingestion_job(
    db: Session,
    project_id: str,
    params: IngestionParams,
    source: str,
    media_asset_id: Optional[uuid.UUID] = None,
    actor: Optional[User] = None,
) -> Job:
    """Raises IngestionAlreadyRunningError when the project already has an active ingestion.

    Raises TranscriptionAlreadyRunningError while the current video is being transcribed: its worker still reads the audio.
    """
    project = require_ingestion_allowed(db, project_id)
    _require_no_active_transcription(db, project.id)
    _require_no_active_clip_proposal(db, project.id)
    _require_no_active_render(db, project.id)
    job = Job(
        project_id=project.id,
        media_asset_id=media_asset_id,
        job_type=JobTypeEnum.INGESTION,
        parameters=params.model_dump(mode=JSON_DUMP_MODE),
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if exc.orig.diag.constraint_name == JOB_ACTIVE_INGESTION_INDEX:
            raise IngestionAlreadyRunningError(
                ERROR_INGESTION_ALREADY_RUNNING.format(project_id=project_id)
            ) from exc
        raise
    record_audit(
        db,
        project.id,
        AuditAction.INGESTION_REQUESTED,
        {AUDIT_DETAIL_JOB_ID: str(job.id), AUDIT_DETAIL_SOURCE: source},
        actor=actor,
    )
    db.commit()
    return job


def create_transcription_job(
    db: Session,
    project_id: str,
    params: TranscriptionParams,
    media_asset_id: uuid.UUID,
    actor: Optional[User] = None,
) -> Job:
    project = require_ingestion_allowed(db, project_id)
    job = Job(
        project_id=project.id,
        media_asset_id=media_asset_id,
        job_type=JobTypeEnum.TRANSCRIPTION,
        parameters=params.model_dump(mode=JSON_DUMP_MODE),
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if exc.orig.diag.constraint_name == JOB_ACTIVE_TRANSCRIPTION_INDEX:
            raise TranscriptionAlreadyRunningError(
                ERROR_TRANSCRIPTION_ALREADY_RUNNING.format(project_id=project_id)
            ) from exc
        raise
    record_audit(
        db, project.id, AuditAction.TRANSCRIPTION_REQUESTED, {AUDIT_DETAIL_JOB_ID: str(job.id)}, actor=actor
    )
    db.commit()
    return job


def create_clip_proposal_job(
    db: Session,
    project_id: str,
    params: ClipProposalParams,
    media_asset_id: uuid.UUID,
    actor: Optional[User] = None,
) -> Job:
    project = require_ingestion_allowed(db, project_id)
    job = Job(
        project_id=project.id,
        media_asset_id=media_asset_id,
        job_type=JobTypeEnum.CLIP_PROPOSAL,
        parameters=params.model_dump(mode=JSON_DUMP_MODE),
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if exc.orig.diag.constraint_name == JOB_ACTIVE_CLIP_PROPOSAL_INDEX:
            raise ClipProposalAlreadyRunningError(
                ERROR_CLIP_PROPOSAL_ALREADY_RUNNING.format(project_id=project_id)
            ) from exc
        raise
    record_audit(
        db,
        project.id,
        AuditAction.CLIP_PROPOSAL_REQUESTED,
        {
            AUDIT_DETAIL_JOB_ID: str(job.id),
            AUDIT_DETAIL_TRANSCRIPT_ID: str(params.transcript_id),
            AUDIT_DETAIL_OPTIONS: params.options.model_dump(mode=JSON_DUMP_MODE),
        },
        actor=actor,
    )
    db.commit()
    return job


def get_job(db: Session, project_id: str, job_id: str) -> Job:
    try:
        job = db.get(Job, uuid.UUID(job_id))
    except (ValueError, AttributeError, TypeError):
        raise ValueError(ERROR_INVALID_JOB_ID.format(job_id=job_id))
    if job is None or str(job.project_id) != project_id:
        raise JobNotFoundError()
    return job

def latest_project_job(db: Session, project_id: uuid.UUID) -> Optional[Job]:
    query = (
        select(Job)
        .where(Job.project_id == project_id)
        .order_by(Job.created_at.desc())
    )
    return db.scalars(query).first()


def list_project_jobs(db: Session, project_id: uuid.UUID) -> List[Job]:
    query = (
        select(Job)
        .where(Job.project_id == project_id)
        .order_by(Job.created_at.desc())
    )
    return list(db.scalars(query).all())

def latest_ingestion_job(db: Session, project_id: uuid.UUID) -> Optional[Job]:
    query = (
        select(Job)
        .where(Job.project_id == project_id, Job.job_type == JobTypeEnum.INGESTION)
        .order_by(Job.created_at.desc())
    )
    return db.scalars(query).first()


def latest_transcription_job(db: Session, project_id: uuid.UUID) -> Optional[Job]:
    query = (
        select(Job)
        .where(Job.project_id == project_id, Job.job_type == JobTypeEnum.TRANSCRIPTION)
        .order_by(Job.created_at.desc())
    )
    return db.scalars(query).first()


def latest_clip_proposal_job(db: Session, project_id: uuid.UUID) -> Optional[Job]:
    query = (
        select(Job)
        .where(Job.project_id == project_id, Job.job_type == JobTypeEnum.CLIP_PROPOSAL)
        .order_by(Job.created_at.desc())
    )
    return db.scalars(query).first()


def queue_job(db: Session, job: Job) -> Job:
    """Committed before publishing, so a worker event never arrives while the job is still pending."""
    return _change_status(db, job, JobStatusEnum.QUEUED)

def dispatch_job(db: Session, dispatcher: JobDispatcher, job: Job, request: JobRequestMessage) -> Job:
    queue_job(db, job)
    try:
        dispatcher.dispatch(request)
    except Exception:
        logger.exception(LOG_JOB_DISPATCH_FAILED, job.id)
        fail_job(db, job, JobErrorCodeEnum.INTERNAL_ERROR, ERROR_JOB_DISPATCH_FAILED)
        raise
    return job

def fail_job(db: Session, job: Job, error_code: JobErrorCodeEnum, error_message: str) -> Job:
    return _change_status(db, job, JobStatusEnum.FAILED, error_code, error_message)

# Cancel an active job and record who cancelled it, in one transaction.
# Source: T4.5 (button to cancel a running job); T4.25 (a cancellation is recorded with the user); FR18.
def cancel_job(db: Session, project_id: str, job_id: str, actor: Optional[User] = None) -> Job:
    """A job that has already ended raises InvalidStateTransitionError (409) and records nothing."""
    try:
        parsed_id = uuid.UUID(job_id)
    except (ValueError, AttributeError, TypeError):
        raise ValueError(ERROR_INVALID_JOB_ID.format(job_id=job_id))

    job = db.get(Job, parsed_id, with_for_update=True)
    if job is None or str(job.project_id) != project_id:
        raise JobNotFoundError()

    _set_status(db, job, JobStatusEnum.CANCELLED)
    record_audit(
        db,
        job.project_id,
        AuditAction.JOB_CANCELLED,
        {AUDIT_DETAIL_JOB_ID: str(job.id), AUDIT_DETAIL_JOB_TYPE: job.job_type.value},
        actor=actor,
    )
    db.commit()
    return job


# Apply a worker event to the stored job, one event at a time per job.
# Source: architecture §2 (workers publish results, the backend persists them); T3.13 job state machine.
def apply_job_event(
    db: Session, event: JobUpdateEventSchema, open_object_storage: Optional[Callable[[], ObjectStorage]] = None
) -> ApplyResult:
    """The row lock makes concurrent events of the same job wait for each other.

    open_object_storage is required for the events of transcription jobs, whose transcript is read from storage.
    """
    job = db.get(Job, event.job_id, with_for_update=True)
    if job is None:
        raise JobNotFoundError()

    result = apply_event(_snapshot(job), event)
    if result.outcome == ApplyOutcome.APPLIED:
        _store(job, result.job)
        record_ingestion_outcome(db, job)
        record_transcription_outcome(db, job, open_object_storage)
        record_clip_proposal_outcome(db, job, open_object_storage)
        record_clip_render_outcome(db, job, open_object_storage)
        record_job_notification(db, job)
    elif result.outcome == ApplyOutcome.REJECTED:
        logger.warning(LOG_JOB_EVENT_REJECTED, event.job_id, result.reason)
    db.commit()
    return result


# Fail the running jobs whose worker went silent, so they do not block their projects forever.
# Source: MS2 FR02 – Step 3 ('Ingestion Failed' with details); project plan decision 7 (periodic sweep, no retries).
def sweep_stalled_jobs(db: Session) -> List[JobStatusResponseSchema]:
    """Sweeps active jobs (pending, queued or processing) past their time limit. Returns the new state of the failed jobs."""
    failed = []
    for job_id in db.scalars(select(Job.id).where(Job.status.in_(JOB_ACTIVE_STATUSES))).all():
        # Locked and read again, so an event that arrives in the meantime is not overwritten.
        job = db.get(Job, job_id, with_for_update=True, populate_existing=True)
        if job is not None and job.status in JOB_ACTIVE_STATUSES and _has_stalled(job):
            message = ERROR_JOB_STALLED if job.status == JobStatusEnum.PROCESSING else ERROR_JOB_QUEUED_STALLED
            failed.append(JobStatusResponseSchema.model_validate(fail_job(db, job, JobErrorCodeEnum.TIMEOUT, message)))
        else:
            db.commit()
    return failed


def _require_no_active_transcription(db: Session, project_id: uuid.UUID) -> None:
    active = select(Job.id).where(
        Job.project_id == project_id,
        Job.job_type == JobTypeEnum.TRANSCRIPTION,
        Job.status.in_(JOB_ACTIVE_STATUSES),
    )
    if db.scalar(active.limit(1)) is not None:
        db.rollback()
        raise TranscriptionAlreadyRunningError(ERROR_INGESTION_DURING_TRANSCRIPTION.format(project_id=project_id))


def _require_no_active_clip_proposal(db: Session, project_id: uuid.UUID) -> None:
    active = select(Job.id).where(
        Job.project_id == project_id,
        Job.job_type == JobTypeEnum.CLIP_PROPOSAL,
        Job.status.in_(JOB_ACTIVE_STATUSES),
    )
    if db.scalar(active.limit(1)) is not None:
        db.rollback()
        raise ClipProposalAlreadyRunningError(ERROR_INGESTION_DURING_CLIP_PROPOSAL.format(project_id=project_id))


def _require_no_active_render(db: Session, project_id: uuid.UUID) -> None:
    """A render reads the video a new ingestion would delete."""
    active = select(Job.id).where(
        Job.project_id == project_id,
        Job.job_type == JobTypeEnum.CLIP_RENDER,
        Job.status.in_(JOB_ACTIVE_STATUSES),
    )
    if db.scalar(active.limit(1)) is not None:
        db.rollback()
        raise ClipRenderAlreadyRunningError(ERROR_INGESTION_DURING_RENDER.format(project_id=project_id))


def _has_stalled(job: Job) -> bool:
    settings = get_settings()
    if job.status != JobStatusEnum.PROCESSING:
        limit = settings.job_queued_stalled_after_seconds
    elif job.step == JobStepProcessingEnum.DOWNLOADING_MEDIA:
        limit = settings.job_download_stalled_after_seconds
    else:
        limit = settings.job_stalled_after_seconds
    return utc_now() - (job.last_event_at or job.updated_at) > timedelta(seconds=limit)


def _change_status(
    db: Session,
    job: Job,
    target: JobStatusEnum,
    error_code: Optional[JobErrorCodeEnum] = None,
    error_message: Optional[str] = None,
) -> Job:
    _set_status(db, job, target, error_code, error_message)
    db.commit()
    return job


def _set_status(
    db: Session,
    job: Job,
    target: JobStatusEnum,
    error_code: Optional[JobErrorCodeEnum] = None,
    error_message: Optional[str] = None,
) -> None:
    """Changes the job and what it means for its project; the caller commits."""
    _store(job, change_status(_snapshot(job), target, utc_now(), error_code, error_message))
    record_ingestion_outcome(db, job)
    record_transcription_outcome(db, job)
    record_clip_proposal_outcome(db, job)
    record_clip_render_outcome(db, job)
    record_job_notification(db, job)


def _snapshot(job: Job) -> JobSnapshot:
    return JobSnapshot(**{field.name: getattr(job, field.name) for field in fields(JobSnapshot)})


def _store(job: Job, snapshot: JobSnapshot) -> None:
    for field in fields(JobSnapshot):
        setattr(job, field.name, getattr(snapshot, field.name))
