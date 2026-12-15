import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import main as main_module
from app.core.config import AuditAction, JobStatusEnum, JobTypeEnum, LicenseType
from app.core.exceptions import JobDispatchError
from app.database.models import AuditLog, Job
from app.main import app
from app.schemas.job import IngestionParams
from app.schemas.project import ProjectCreate
from app.services.auth.auth import actor_hash
from app.services.projects.projects import create_project
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.jobs import create_ingestion_job, queue_job
from app.services.workflow.rabbitmq import get_dispatcher
from conftest import sign_in
from app.services.workflow.progress_hub import JobProgressHub, get_progress_hub

SAMPLE_URL = "https://www.youtube.com/watch?v=9bZkp7q19f0"


class RecordingDispatcher(JobDispatcher):
    """Keeps the cancellations the API sends to the workers; reachable=False acts as a broker that is down."""

    def __init__(self):
        self.cancelled = []
        self.reachable = True

    def dispatch(self, request):
        raise AssertionError("No job is submitted in these tests")

    def cancel(self, job_id):
        if not self.reachable:
            raise JobDispatchError("broker down")
        self.cancelled.append(job_id)


@pytest.fixture
def dispatcher():
    return RecordingDispatcher()


@pytest.fixture
def client(db_override, session_factory, user, dispatcher):
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    yield sign_in(TestClient(app), session_factory, user)
    app.dependency_overrides.clear()


@pytest.fixture
def anonymous(db_override):
    """A browser with no session."""
    yield TestClient(app)
    app.dependency_overrides.clear()


def queued_job(db, owner=None):
    project = create_project(db, ProjectCreate(
        title="Debate",
        author="University of Aveiro",
        speakers=["Ana"],
        recording_date=date(2026, 10, 1),
        license_type=LicenseType.CREATIVE_COMMONS,
        copyright_notice="CC BY 4.0",
        licence_confirmed=True,
        authorship_confirmed=True,
    ), owner)
    params = IngestionParams(source_url=SAMPLE_URL)
    return queue_job(db, create_ingestion_job(db, str(project.id), params, SAMPLE_URL))


def cancellations(db, project_id):
    query = select(AuditLog).where(AuditLog.project_id == project_id, AuditLog.action == AuditAction.JOB_CANCELLED)
    return list(db.scalars(query))


def test_job_can_be_read(client, db, user):
    job = queued_job(db, user)

    response = client.get(f"/projects/{job.project_id}/jobs/{job.id}")

    assert response.status_code == 200
    assert (response.json()["job_id"], response.json()["status"]) == (str(job.id), "queued")


def test_unknown_job_is_not_found(client, db, user):
    assert client.get(f"/projects/{queued_job(db, user).project_id}/jobs/{uuid.uuid4()}").status_code == 404


def test_job_of_another_project_is_not_found(client, db, user):
    assert client.get(f"/projects/{uuid.uuid4()}/jobs/{queued_job(db, user).id}").status_code == 404


def test_invalid_job_id_is_rejected(client, db, user):
    assert client.get(f"/projects/{queued_job(db, user).project_id}/jobs/not-a-uuid").status_code == 422


def test_restarting_the_api_leaves_the_jobs_alone(session_factory, db, monkeypatch):
    """The jobs run in the workers, which do not restart with the API."""
    job = queued_job(db)
    monkeypatch.setattr(main_module, "get_session_factory", lambda: session_factory)

    with TestClient(app):
        pass

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatusEnum.QUEUED
    

def test_job_can_be_cancelled_and_notifies_watchers(client, db, user):
    hub = JobProgressHub()
    app.dependency_overrides[get_progress_hub] = lambda: hub
    job = queued_job(db, user)
    with hub.watch(job.project_id) as updates:
        response = client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel")
        update = updates.get_nowait()
        
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert (update.job_id, update.status) == (job.id, JobStatusEnum.CANCELLED)


def test_cancelling_finished_job_conflicterror(client, db, user):
    job = queued_job(db, user)
    assert client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel").status_code == 200
    
    second = client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel")
    assert second.status_code == 409


def test_cancelling_unknown_job_notfounderror(client, db, user):
    job = queued_job(db, user)
    assert client.post(f"/projects/{job.project_id}/jobs/{uuid.uuid4()}/cancel").status_code == 404


def test_cancelling_with_invalid_jobid_rejectederror(client, db, user):
    job = queued_job(db, user)
    assert client.post(f"/projects/{job.project_id}/jobs/not-a-uuid/cancel").status_code == 422


def test_cancelling_tells_the_workers(client, db, user, dispatcher):
    job = queued_job(db, user)

    client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel")

    assert dispatcher.cancelled == [job.id]


def test_refused_cancellation_tells_no_worker(client, db, user, dispatcher):
    job = queued_job(db, user)
    client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel")

    assert client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel").status_code == 409
    assert dispatcher.cancelled == [job.id]


def test_unreachable_broker_still_cancels_the_job(client, db, user, dispatcher, caplog):
    dispatcher.reachable = False
    job = queued_job(db, user)

    response = client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert "could not be sent to the workers" in caplog.text

def test_project_jobs_are_listed_newest_first(client, db, user):
    first = queued_job(db, user)
    client.post(f"/projects/{first.project_id}/jobs/{first.id}/cancel")
    second = queue_job(
        db, create_ingestion_job(db, str(first.project_id), IngestionParams(source_url=SAMPLE_URL), SAMPLE_URL)
    )

    response = client.get(f"/projects/{first.project_id}/jobs")
    assert response.status_code == 200
    assert [job["job_id"] for job in response.json()] == [str(second.id), str(first.id)]
    
def test_listing_jobs_of_unknown_project_is_not_found(client):
    assert client.get(f"/projects/{uuid.uuid4()}/jobs").status_code == 404
    
def test_listing_jobs_of_project_without_jobs_returns_empty_list(client, db, user):
    project = create_project(db, ProjectCreate(
        title="Empty",
        author="University of Aveiro",
        speakers=["Ana"],
        recording_date=date(2026, 10, 1),
        license_type=LicenseType.CREATIVE_COMMONS,
        copyright_notice="CC BY 4.0",
        licence_confirmed=True,
        authorship_confirmed=True,
    ), user)
    response = client.get(f"/projects/{project.id}/jobs")
    assert response.status_code == 200
    assert response.json() == []
    
def test_listing_jobs_with_invalid_project_id_is_rejected(client):
    assert client.get("/projects/not-a-uuid/jobs").status_code == 422

def test_jobs_need_a_signed_in_user(anonymous, db, user):
    job = queued_job(db, user)

    assert anonymous.get(f"/projects/{job.project_id}/jobs").status_code == 401
    assert anonymous.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel").status_code == 401
    db.expire_all()
    assert db.get(Job, job.id).status == JobStatusEnum.QUEUED


def test_jobs_of_a_project_the_user_does_not_own_are_not_found(client, db):
    job = queued_job(db)  # no owner: not the signed-in user's project

    assert client.get(f"/projects/{job.project_id}/jobs").status_code == 404
    assert client.get(f"/projects/{job.project_id}/jobs/{job.id}").status_code == 404
    assert client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel").status_code == 404
    db.expire_all()
    assert db.get(Job, job.id).status == JobStatusEnum.QUEUED


def test_a_cancellation_is_recorded_with_the_user(client, db, user):
    job = queued_job(db, user)

    client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel")

    [entry] = cancellations(db, job.project_id)
    assert entry.details == {"job_id": str(job.id), "job_type": "ingestion"}
    assert entry.actor_hash == actor_hash(user.id)


def test_cancelling_a_transcription_is_recorded_too(client, db, user):
    project_id = queued_job(db, user).project_id
    job = Job(project_id=project_id, job_type=JobTypeEnum.TRANSCRIPTION, status=JobStatusEnum.QUEUED, parameters={})
    db.add(job)
    db.commit()

    assert client.post(f"/projects/{project_id}/jobs/{job.id}/cancel").status_code == 200

    [entry] = cancellations(db, project_id)
    assert (entry.details["job_type"], entry.actor_hash) == ("transcription", actor_hash(user.id))


def test_a_refused_cancellation_records_nothing(client, db, user):
    job = queued_job(db, user)
    client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel")

    assert client.post(f"/projects/{job.project_id}/jobs/{job.id}/cancel").status_code == 409
    assert len(cancellations(db, job.project_id)) == 1
