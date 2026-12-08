import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import AuditAction, JobStatusEnum
from app.database.models import AuditLog, Job, Transcript, TranscriptWord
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
from test_clip_proposal_results import INTERVAL, finish, proposals, start_job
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
    assert snapshot == document().model_dump_json().encode()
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


@pytest.fixture
def proposed(db, stored):
    project_id, object_storage = stored
    transcript = db.scalar(select(Transcript))
    job = start_job(db, transcript)
    finish(db, job, object_storage, proposals(transcript, titles=("Primeiro", "Segundo")))
    return project_id, job


def clip_ids(client, project_id, **params):
    return [clip["id"] for clip in client.get(clips_url(project_id), params=params).json()["clips"]]


def test_the_clips_are_listed_with_the_latest_job_and_the_text_of_their_intervals(client, proposed):
    project_id, job = proposed

    body = client.get(clips_url(project_id)).json()

    assert (body["job"]["job_id"], body["job"]["status"]) == (str(job.id), "completed")
    assert [clip["title"] for clip in body["clips"]] == ["Primeiro", "Segundo"]
    clip = body["clips"][0]
    assert clip["intervals"] == [{**INTERVAL, "text": "Bom dia. Em 2024."}]
    assert (clip["status"], clip["position"], clip["ai_generated"], clip["llm_model"], clip["reviewed_at"]) == (
        "proposed", 0, True, "fake-model", None
    )
    assert clip["options"] == {
        "min_duration_seconds": 15, "max_duration_seconds": 60, "topic": None, "audience": None, "aspect_ratio": "9:16"
    }


def test_a_project_without_proposals_lists_no_clips(client, db, user):
    project_id = own(db, make_project(db), user)

    assert client.get(clips_url(project_id)).json() == {"job": None, "clips": []}


def test_the_clips_can_be_filtered_by_status(client, proposed):
    project_id, _ = proposed
    first, second = clip_ids(client, project_id)
    client.patch(f"{clips_url(project_id)}/{first}", json={"status": "approved"})

    assert clip_ids(client, project_id, status="approved") == [first]
    assert clip_ids(client, project_id, status="proposed") == [second]


def test_a_clip_shows_the_current_words_of_the_transcript(client, proposed, db):
    project_id, _ = proposed
    [clip_id, _] = clip_ids(client, project_id)
    db.scalar(select(TranscriptWord).where(TranscriptWord.position == 1)).text = "dias."
    db.commit()

    clip = client.get(f"{clips_url(project_id)}/{clip_id}").json()

    assert clip["intervals"][0]["text"] == "Bom dias. Em 2024."



def test_a_hyphenated_word_stays_whole_in_the_clip_text(client, proposed, db):
    project_id, _ = proposed
    [clip_id, _] = clip_ids(client, project_id)
    db.scalar(select(TranscriptWord).where(TranscriptWord.position == 0)).text = "Motiva"
    db.scalar(select(TranscriptWord).where(TranscriptWord.position == 1)).text = "-nos."
    db.commit()

    clip = client.get(f"{clips_url(project_id)}/{clip_id}").json()

    assert clip["intervals"][0]["text"] == "Motiva-nos. Em 2024."


@pytest.mark.parametrize("status, action", [
    ("approved", AuditAction.CLIP_APPROVED),
    ("rejected", AuditAction.CLIP_REJECTED),
])
def test_reviewing_a_clip_is_audited(client, proposed, db, user, status, action):
    project_id, _ = proposed
    [clip_id, _] = clip_ids(client, project_id)

    response = client.patch(f"{clips_url(project_id)}/{clip_id}", json={"status": status})

    assert response.status_code == 200
    assert response.json()["status"] == status
    assert response.json()["reviewed_at"] is not None
    [entry] = db.scalars(select(AuditLog).where(AuditLog.action == action)).all()
    assert entry.details == {"clip_id": clip_id, "previous_status": "proposed"}
    assert entry.actor_hash == actor_hash(user.id)


def test_a_review_with_the_current_status_changes_nothing(client, proposed, db):
    project_id, _ = proposed
    [clip_id, _] = clip_ids(client, project_id)
    url = f"{clips_url(project_id)}/{clip_id}"
    first = client.patch(url, json={"status": "approved"}).json()

    again = client.patch(url, json={"status": "approved"})

    assert again.status_code == 200
    assert again.json()["reviewed_at"] == first["reviewed_at"]
    assert len(db.scalars(select(AuditLog).where(AuditLog.action == AuditAction.CLIP_APPROVED)).all()) == 1


@pytest.mark.parametrize("body", [{}, {"status": "proposed"}, {"status": "published"}, {"status": "approved", "title": "x"}])
def test_invalid_reviews_are_rejected(client, proposed, body):
    project_id, _ = proposed
    [clip_id, _] = clip_ids(client, project_id)

    assert client.patch(f"{clips_url(project_id)}/{clip_id}", json=body).status_code == 422


def test_a_clip_of_another_project_is_not_found(client, proposed, db, user):
    project_id, _ = proposed
    [clip_id, _] = clip_ids(client, project_id)
    other = own(db, make_project(db), user)

    for url in (f"{clips_url(other)}/{clip_id}", f"{clips_url(project_id)}/{uuid.uuid4()}"):
        assert client.get(url).status_code == 404
        assert client.patch(url, json={"status": "approved"}).status_code == 404


def test_the_topics_are_listed_in_order(client, proposed):
    project_id, _ = proposed

    [topic] = client.get(f"/projects/{project_id}/topics").json()

    assert {key: topic[key] for key in ("position", "first_sentence", "last_sentence", "start", "end", "title")} == {
        "position": 0, "first_sentence": 0, "last_sentence": 1, "start": 1.0, "end": 2.65, "title": "Abertura"
    }
    assert (topic["ai_generated"], topic["llm_provider"], topic["llm_model"]) == (True, "fake", "fake-model")


def test_the_snapshot_keeps_the_speakers_of_the_words(client, stored, dispatcher, db):
    project_id, object_storage = stored
    words = db.scalars(select(TranscriptWord).order_by(TranscriptWord.position)).all()
    for word, speaker in zip(words, ("SPEAKER_01", "SPEAKER_01", "SPEAKER_02", None)):
        word.speaker = speaker
    db.commit()

    client.post(clips_url(project_id), json=CLIPS_BODY)

    [request] = dispatcher.requests
    snapshot = TranscriptDocument.model_validate_json(object_storage.objects[(project_id, request.transcript_key)])
    assert [word.speaker for segment in snapshot.segments for word in segment.words] == [
        "SPEAKER_01", "SPEAKER_01", "SPEAKER_02", None,
    ]
