import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import AuditAction, JobStatusEnum
from app.database.models import AuditLog, Job, Transcript
from app.main import app
from app.schemas.clips import ClipOptions
from app.schemas.job import ClipProposalParams, IngestionParams
from app.schemas.transcript import TranscriptDocument
from app.services.auth.auth import actor_hash
from app.services.storage.object_storage import get_object_storage
from app.services.workflow.jobs import ClipProposalAlreadyRunningError, apply_job_event, create_ingestion_job
from app.services.workflow.rabbitmq import get_dispatcher
from conftest import sign_in
from in_memory_object_storage import UnavailableObjectStorage
from test_api_transcripts import UnreachableBroker, own
from test_submission import dispatcher, make_project, storage  # noqa: F401
from test_transcription_results import completed, document, transcription  # noqa: F401

CLIPS_BODY = {"min_duration_seconds": 20, "max_duration_seconds": 45, "topic": "inflação"}


@pytest.fixture
def client(db_override, dispatcher, session_factory, user, transcription):
    _, object_storage = transcription
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    app.dependency_overrides[get_object_storage] = lambda: object_storage
    yield sign_in(TestClient(app), session_factory, user)
    app.dependency_overrides.clear()


@pytest.fixture
def stored(db, transcription, user):
    job, object_storage = transcription
    apply_job_event(db, completed(job), lambda: object_storage)
    return own(db, str(job.project_id), user), object_storage


def clips_url(project_id):
    return f"/projects/{project_id}/clips"


def test_requesting_clips_queues_a_job_with_a_snapshot_of_the_transcript(client, stored, dispatcher, db):
    project_id, object_storage = stored

    response = client.post(clips_url(project_id), json=CLIPS_BODY)

    assert response.status_code == 202
    body = response.json()
    assert (body["job_type"], body["status"]) == ("clip_proposal", "queued")
    transcript = db.scalar(select(Transcript))
    [request] = dispatcher.requests
    assert request.parameters == ClipProposalParams(transcript_id=transcript.id, options=ClipOptions(**CLIPS_BODY))
    assert request.transcript_key == f"clips/{body['job_id']}/transcript.json"
    snapshot = object_storage.objects[(project_id, request.transcript_key)]
    assert TranscriptDocument.model_validate_json(snapshot) == document()
    assert db.get(Job, uuid.UUID(body["job_id"])).media_asset_id == transcript.media_asset_id


def test_requesting_clips_is_audited(client, stored, db, user):
    project_id, _ = stored

    job_id = client.post(clips_url(project_id), json=CLIPS_BODY).json()["job_id"]

    entry = db.scalar(select(AuditLog).where(AuditLog.action == AuditAction.CLIP_PROPOSAL_REQUESTED))
    assert entry.details == {
        "job_id": job_id,
        "transcript_id": str(db.scalar(select(Transcript.id))),
        "options": {**CLIPS_BODY, "audience": None, "aspect_ratio": "9:16"},
    }
    assert entry.actor_hash == actor_hash(user.id)


def test_clips_need_a_finished_transcript(client, db, user, dispatcher):
    project_id = own(db, make_project(db), user)

    assert client.post(clips_url(project_id), json=CLIPS_BODY).status_code == 409
    assert dispatcher.requests == []


def test_clips_need_a_confirmed_licence(client, db, user):
    project_id = own(db, make_project(db, licence=False), user)

    assert client.post(clips_url(project_id), json=CLIPS_BODY).status_code == 403


def test_another_users_project_is_not_found(client, db):
    assert client.post(clips_url(make_project(db)), json=CLIPS_BODY).status_code == 404


def test_only_one_clip_proposal_runs_at_a_time(client, stored):
    project_id, _ = stored

    assert client.post(clips_url(project_id), json=CLIPS_BODY).status_code == 202
    assert client.post(clips_url(project_id), json=CLIPS_BODY).status_code == 409


@pytest.mark.parametrize("body", [
    {"min_duration_seconds": 60, "max_duration_seconds": 30},
    {"min_duration_seconds": 1},
    {"aspect_ratio": "1:1"},
    {"speed": 2},
])
def test_invalid_options_are_rejected(client, stored, body):
    project_id, _ = stored

    assert client.post(clips_url(project_id), json=body).status_code == 422


def test_a_broker_failure_fails_the_job(client, stored, db):
    project_id, _ = stored
    app.dependency_overrides[get_dispatcher] = lambda: UnreachableBroker()

    assert client.post(clips_url(project_id), json=CLIPS_BODY).status_code == 503
    assert db.scalar(select(Job.status).where(Job.job_type == "clip_proposal")) == JobStatusEnum.FAILED


def test_a_storage_failure_fails_the_job_before_it_is_queued(client, stored, db, dispatcher):
    project_id, _ = stored
    app.dependency_overrides[get_object_storage] = lambda: UnavailableObjectStorage()

    assert client.post(clips_url(project_id), json=CLIPS_BODY).status_code == 503
    assert db.scalar(select(Job.status).where(Job.job_type == "clip_proposal")) == JobStatusEnum.FAILED
    assert dispatcher.requests == []


def test_a_new_video_is_refused_while_clips_are_proposed(client, stored, db):
    project_id, _ = stored
    client.post(clips_url(project_id), json=CLIPS_BODY)
    url = "https://www.youtube.com/watch?v=abc"

    with pytest.raises(ClipProposalAlreadyRunningError):
        create_ingestion_job(db, project_id, IngestionParams(source_url=url), url)
