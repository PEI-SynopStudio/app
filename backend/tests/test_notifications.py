import uuid

from sqlalchemy import select

from app.core.config import JobErrorCodeEnum, JobStatusEnum, JobTypeEnum
from app.database.models import Notification, Project
from app.services.workflow.jobs import apply_job_event, cancel_job, fail_job, queue_job
from test_clip_proposal_results import transcript  # noqa: F401
from test_clip_renders import approved, request  # noqa: F401
from test_jobs import event_for, make_project, new_job
from test_submission import dispatcher, storage  # noqa: F401
from test_transcription_results import transcription  # noqa: F401


def owned_job(db, user):
    """A queued ingestion in a project of the user."""
    project_id = make_project(db)
    db.get(Project, uuid.UUID(project_id)).owner_id = user.id
    db.commit()
    return queue_job(db, new_job(db, project_id))


def complete(db, job):
    apply_job_event(db, event_for(job))
    apply_job_event(db, event_for(job, status=JobStatusEnum.COMPLETED, step=None, step_progress=100, output={"a": 1}))


def notifications(db):
    db.expire_all()
    return db.scalars(select(Notification)).all()


def test_a_completed_job_notifies_the_owner_of_its_project(db, user):
    job = owned_job(db, user)

    complete(db, job)

    [notification] = notifications(db)
    assert (notification.user_id, notification.project_id, notification.job_id) == (user.id, job.project_id, job.id)
    assert (notification.job_type, notification.outcome) == (JobTypeEnum.INGESTION, JobStatusEnum.COMPLETED)
    assert (notification.read_at, notification.clip_position, notification.email_status) == (None, None, None)


def test_a_job_failed_by_its_worker_notifies_the_owner(db, user):
    job = owned_job(db, user)
    apply_job_event(db, event_for(job))

    apply_job_event(db, event_for(
        job, status=JobStatusEnum.FAILED, step=None, error_code=JobErrorCodeEnum.INTERNAL_ERROR, error_message="Boom"
    ))

    [notification] = notifications(db)
    assert notification.outcome == JobStatusEnum.FAILED


def test_a_job_failed_by_the_api_notifies_the_owner(db, user):
    job = owned_job(db, user)

    fail_job(db, job, JobErrorCodeEnum.TIMEOUT, "stalled")

    [notification] = notifications(db)
    assert notification.outcome == JobStatusEnum.FAILED


def test_a_cancelled_job_notifies_nobody(db, user):
    job = owned_job(db, user)

    cancel_job(db, str(job.project_id), str(job.id), actor=user)

    assert notifications(db) == []


def test_progress_notifies_nobody(db, user):
    job = owned_job(db, user)

    apply_job_event(db, event_for(job))

    assert notifications(db) == []


def test_a_repeated_final_event_notifies_once(db, user):
    job = owned_job(db, user)
    complete(db, job)

    apply_job_event(db, event_for(job, status=JobStatusEnum.COMPLETED, step=None, step_progress=100, output={"a": 1}))

    assert len(notifications(db)) == 1


def test_a_project_without_an_owner_notifies_nobody(db):
    fail_job(db, new_job(db, make_project(db)), JobErrorCodeEnum.INTERNAL_ERROR, "Broker unavailable")

    assert notifications(db) == []


def test_a_render_notification_keeps_the_position_of_its_clip(db, approved, dispatcher):
    clip, object_storage = approved
    job = request(db, clip, object_storage, dispatcher)

    fail_job(db, job, JobErrorCodeEnum.TIMEOUT, "stalled")

    notification = db.scalar(select(Notification).where(Notification.job_id == job.id))
    assert (notification.job_type, notification.outcome, notification.clip_position) == (
        JobTypeEnum.CLIP_RENDER, JobStatusEnum.FAILED, clip.position
    )
