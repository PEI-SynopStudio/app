import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import TRANSCRIPT_WORD_MAX_LENGTH, AuditAction, JobErrorCodeEnum
from app.core.exceptions import JobDispatchError
from app.database.models import AuditLog, Project
from app.main import app
from app.schemas.job import TranscriptionParams
from app.services.auth.auth import actor_hash
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.jobs import apply_job_event, create_transcription_job, fail_job, queue_job
from app.services.workflow.rabbitmq import get_dispatcher
from conftest import add_user, sign_in
from test_submission import dispatcher, finished_asset, make_project, storage  # noqa: F401
from test_transcription_results import DIARIZED, TRANSCRIPT_KEY, completed, labelled, transcription  # noqa: F401


class UnreachableBroker(JobDispatcher):
    def dispatch(self, request):
        raise JobDispatchError("The job could not be queued; please try again.")


def own(db, project_id, user):
    """Give the project to the signed-in test user, so the API lets the client reach it."""
    db.get(Project, uuid.UUID(project_id)).owner_id = user.id
    db.commit()
    return project_id


def word_url(project_id, position):
    return f"/projects/{project_id}/transcript/words/{position}"


def corrections(db, project_id):
    """The word corrections recorded in the audit log for one project."""
    query = select(AuditLog).where(
        AuditLog.project_id == uuid.UUID(project_id), AuditLog.action == AuditAction.TRANSCRIPT_WORD_CORRECTED
    )
    return list(db.scalars(query))


@pytest.fixture
def client(db_override, dispatcher, session_factory, user):
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    yield sign_in(TestClient(app), session_factory, user)
    app.dependency_overrides.clear()


@pytest.fixture
def failed(db, storage, user):
    project_id = own(db, make_project(db), user)
    asset, _ = finished_asset(db, storage, project_id)
    job = queue_job(db, create_transcription_job(db, project_id, TranscriptionParams(media_id=asset.id), asset.id))
    fail_job(db, job, JobErrorCodeEnum.MODEL_UNAVAILABLE, "no weights")
    return project_id, asset


@pytest.fixture
def stored(db, transcription, user):
    job, object_storage = transcription
    apply_job_event(db, completed(job), lambda: object_storage)
    return own(db, str(job.project_id), user)


@pytest.fixture
def diarized(db, transcription, user):
    """A finished transcript with speakers, stored the way T4.8 stores them: SPEAKER_01 says 'Bom dia.', SPEAKER_02 'Em'."""
    job, object_storage = transcription
    object_storage.objects[(str(job.project_id), TRANSCRIPT_KEY)] = (
        labelled("SPEAKER_01", "SPEAKER_01", "SPEAKER_02", None).model_dump_json().encode()
    )
    apply_job_event(db, completed(job, **DIARIZED), lambda: object_storage)
    return own(db, str(job.project_id), user)


def test_the_whole_transcript_is_returned_with_its_models(client, stored):
    response = client.get(f"/projects/{stored}/transcript")

    assert response.status_code == 200
    body = response.json()
    assert (body["ai_generated"], body["language"], body["model_revision"], body["word_count"]) == (True, "pt", "a" * 40, 4)
    assert [segment["text"] for segment in body["segments"]] == ["Bom dia.", "Em 2024."]
    assert [(word["text"], word["aligned"]) for word in body["segments"][1]["words"]] == [("Em", True), ("2024.", False)]


def test_each_word_has_its_position_and_no_speaker_without_diarization(client, stored):
    body = client.get(f"/projects/{stored}/transcript").json()

    words = [word for segment in body["segments"] for word in segment["words"]]
    assert [(word["position"], word["text"], word["speaker"]) for word in words] == [
        (0, "Bom", None),
        (1, "dia.", None),
        (2, "Em", None),
        (3, "2024.", None),
    ]


def test_a_time_range_keeps_the_positions_of_the_whole_transcript(client, stored):
    body = client.get(f"/projects/{stored}/transcript?start=1.8").json()

    assert [word["position"] for word in body["segments"][0]["words"]] == [2, 3]


@pytest.mark.parametrize(
    "query, texts",
    [
        ("start=1.8", ["Em 2024."]),
        ("end=1.8", ["Bom dia."]),
        ("start=1.5&end=2.1", ["Bom dia.", "Em 2024."]),
        ("start=3", []),
    ],
)
def test_a_time_range_returns_the_segments_that_overlap_it(client, stored, query, texts):
    response = client.get(f"/projects/{stored}/transcript?{query}")

    assert [segment["text"] for segment in response.json()["segments"]] == texts


def test_the_sentences_point_to_their_words(client, stored):
    sentences = client.get(f"/projects/{stored}/transcript").json()["sentences"]

    assert [
        (sentence["index"], sentence["first_word"], sentence["last_word"], sentence["text"], sentence["speaker"])
        for sentence in sentences
    ] == [(0, 0, 1, "Bom dia.", None), (1, 2, 3, "Em 2024.", None)]
    assert [time for sentence in sentences for time in (sentence["start"], sentence["end"])] == pytest.approx(
        [1.0, 1.65, 2.0, 2.65]
    )


@pytest.mark.parametrize(
    "query, indexes",
    [
        ("start=1.8", [1]),
        ("end=1.8", [0]),
        ("start=1.5&end=2.1", [0, 1]),
        ("start=3", []),
    ],
)
def test_a_time_range_returns_the_sentences_that_overlap_it_with_their_numbers(client, stored, query, indexes):
    response = client.get(f"/projects/{stored}/transcript?{query}")

    assert [sentence["index"] for sentence in response.json()["sentences"]] == indexes


def test_the_speakers_are_listed_in_order_without_names(client, diarized):
    body = client.get(f"/projects/{diarized}/transcript").json()

    assert (body["diarization_status"], body["speaker_count"]) == ("done", 2)
    assert body["speakers"] == [
        {"label": "SPEAKER_01", "name": None, "position": 0, "word_count": 2},
        {"label": "SPEAKER_02", "name": None, "position": 1, "word_count": 1},
    ]


def test_words_and_sentences_carry_the_speaker_label(client, diarized):
    body = client.get(f"/projects/{diarized}/transcript").json()

    words = [word for segment in body["segments"] for word in segment["words"]]
    assert [word["speaker"] for word in words] == ["SPEAKER_01", "SPEAKER_01", "SPEAKER_02", None]
    assert [(sentence["index"], sentence["speaker"]) for sentence in body["sentences"]] == [
        (0, "SPEAKER_01"),
        (1, "SPEAKER_02"),
    ]


def test_a_time_range_keeps_every_speaker(client, diarized):
    body = client.get(f"/projects/{diarized}/transcript?start=1.8").json()

    assert [segment["text"] for segment in body["segments"]] == ["Em 2024."]
    assert [speaker["label"] for speaker in body["speakers"]] == ["SPEAKER_01", "SPEAKER_02"]


def test_a_transcript_without_diarization_has_no_speakers(client, stored):
    body = client.get(f"/projects/{stored}/transcript").json()

    assert (body["diarization_status"], body["speaker_count"], body["speakers"]) == ("disabled", 0, [])


@pytest.mark.parametrize("query", ["start=2&end=1", "start=2&end=2", "start=-1"])
def test_an_invalid_range_is_rejected(client, stored, query):
    assert client.get(f"/projects/{stored}/transcript?{query}").status_code == 422


def test_a_project_without_transcript_is_not_found(client, db, user):
    project_id = own(db, make_project(db), user)

    response = client.get(f"/projects/{project_id}/transcript")

    assert response.status_code == 404
    assert "no transcript yet" in response.json()["detail"]


def test_an_unknown_project_is_not_found(client):
    assert client.get(f"/projects/{uuid.uuid4()}/transcript").status_code == 404


def test_an_invalid_project_id_is_rejected(client):
    assert client.get("/projects/not-a-uuid/transcript").status_code == 422


def test_a_failed_transcription_can_be_started_again(client, dispatcher, failed):
    project_id, asset = failed

    response = client.post(f"/projects/{project_id}/transcription")

    assert response.status_code == 202
    assert (response.json()["job_type"], response.json()["status"]) == ("transcription", "queued")
    [request] = dispatcher.requests
    assert (request.parameters.media_id, request.audio_key) == (asset.id, "audio/audio.wav")


def test_a_second_request_while_one_is_running_is_conflict(client, failed):
    project_id, _ = failed
    client.post(f"/projects/{project_id}/transcription")

    response = client.post(f"/projects/{project_id}/transcription")

    assert response.status_code == 409


def test_a_video_already_transcribed_is_conflict(client, stored):
    response = client.post(f"/projects/{stored}/transcription")

    assert response.status_code == 409
    assert "already transcribed" in response.json()["detail"]


def test_a_project_without_licence_is_forbidden(client, db, storage, user):
    project_id = own(db, make_project(db, licence=False), user)
    finished_asset(db, storage, project_id)

    assert client.post(f"/projects/{project_id}/transcription").status_code == 403


def test_a_project_without_a_finished_video_is_not_found(client, db, user):
    project_id = own(db, make_project(db), user)

    assert client.post(f"/projects/{project_id}/transcription").status_code == 404


def test_an_unreachable_broker_answers_503(client, failed):
    project_id, _ = failed
    app.dependency_overrides[get_dispatcher] = UnreachableBroker

    assert client.post(f"/projects/{project_id}/transcription").status_code == 503


def test_the_transcript_needs_a_signed_in_user(client, stored, db):
    client.cookies.clear()

    assert client.get(f"/projects/{stored}/transcript").status_code == 401
    assert client.post(f"/projects/{stored}/transcription").status_code == 401
    assert client.patch(word_url(stored, 0), json={"text": "Olá"}).status_code == 401
    assert corrections(db, stored) == []


def test_another_users_project_is_not_found(client, db, session_factory, stored):
    other = add_user(session_factory, subject="subject-2", email="other@example.com", name="Other")
    own(db, stored, other)

    assert client.get(f"/projects/{stored}/transcript").status_code == 404
    assert client.post(f"/projects/{stored}/transcription").status_code == 404
    assert client.patch(word_url(stored, 0), json={"text": "Olá"}).status_code == 404
    assert corrections(db, stored) == []


def test_the_request_is_recorded_with_the_user(client, db, user, failed):
    project_id, _ = failed

    client.post(f"/projects/{project_id}/transcription")

    query = select(AuditLog).where(AuditLog.action == AuditAction.TRANSCRIPTION_REQUESTED)
    entry = db.scalars(query.order_by(AuditLog.created_at.desc())).first()
    assert entry.actor_hash == actor_hash(user.id)


def test_correcting_a_word_changes_only_its_text(client, stored):
    before = client.get(f"/projects/{stored}/transcript").json()["segments"][1]["words"][1]

    response = client.patch(word_url(stored, 3), json={"text": " 2025. "})

    assert response.status_code == 200
    assert response.json() == {**before, "text": "2025."}
    body = client.get(f"/projects/{stored}/transcript").json()
    assert body["segments"][1]["words"][1] == {**before, "text": "2025."}
    assert (body["segments"][1]["text"], body["sentences"][1]["text"]) == ("Em 2025.", "Em 2025.")


def test_a_correction_is_recorded_with_the_old_and_the_new_text(client, stored, db, user):
    transcript_id = client.get(f"/projects/{stored}/transcript").json()["id"]

    client.patch(word_url(stored, 1), json={"text": "dia!"})

    [entry] = corrections(db, stored)
    assert entry.actor_hash == actor_hash(user.id)
    assert entry.details == {"transcript_id": transcript_id, "word_position": 1, "old_text": "dia.", "new_text": "dia!"}


def test_the_same_text_records_nothing(client, stored, db):
    response = client.patch(word_url(stored, 0), json={"text": "Bom"})

    assert (response.status_code, response.json()["text"]) == (200, "Bom")
    assert corrections(db, stored) == []


def test_removing_a_full_stop_joins_two_sentences_but_keeps_the_words(client, stored):
    client.patch(word_url(stored, 1), json={"text": "dia"})

    body = client.get(f"/projects/{stored}/transcript").json()
    assert [(sentence["first_word"], sentence["last_word"], sentence["text"]) for sentence in body["sentences"]] == [
        (0, 3, "Bom dia Em 2024.")
    ]
    words = [word for segment in body["segments"] for word in segment["words"]]
    assert [word["position"] for word in words] == [0, 1, 2, 3]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"text": ""},
        {"text": "   "},
        {"text": "two words"},
        {"text": "x" * (TRANSCRIPT_WORD_MAX_LENGTH + 1)},
        {"text": "dia", "start": 9.0},
    ],
)
def test_invalid_corrections_are_rejected(client, stored, db, body):
    assert client.patch(word_url(stored, 1), json=body).status_code == 422
    assert corrections(db, stored) == []


def test_a_negative_position_is_rejected(client, stored):
    assert client.patch(word_url(stored, -1), json={"text": "dia"}).status_code == 422


def test_a_word_outside_the_transcript_is_not_found(client, stored):
    response = client.patch(word_url(stored, 4), json={"text": "dia"})

    assert response.status_code == 404
    assert "no word at position 4" in response.json()["detail"]


def test_a_correction_needs_a_transcript(client, db, user):
    project_id = own(db, make_project(db), user)

    response = client.patch(word_url(project_id, 0), json={"text": "dia"})

    assert response.status_code == 404
    assert "no transcript yet" in response.json()["detail"]
