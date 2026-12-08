import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import (
    ERROR_FILE_NAME_CONTROL_CHARACTERS,
    AuditAction,
    JobErrorCodeEnum,
    MediaAssetStatus,
    get_settings,
)
from app.database.base import utc_now
from app.database.models import AuditLog, Job, MediaAsset, UploadSession
from app.main import app
from app.services.auth.auth import actor_hash
from app.services.storage.local import LocalStorage, get_storage
from app.services.storage.object_storage import get_object_storage
from app.services.workflow.jobs import fail_job
from app.services.workflow.rabbitmq import get_dispatcher
from conftest import sign_in
from in_memory_object_storage import InMemoryObjectStorage, UnavailableObjectStorage
from in_process_dispatcher import InProcessDispatcher

CHUNK_SIZE = 4096
JOIN_TIMEOUT_SECONDS = 60
PROJECT_BODY = {
    "title": "Debate",
    "author": "University of Aveiro",
    "speakers": ["Ana"],
    "recording_date": "2026-10-01",
    "license_type": "creative_commons",
    "copyright_notice": "CC BY 4.0",
    "authorship_confirmed": True,
}


@pytest.fixture(autouse=True)
def small_chunks(monkeypatch):
    monkeypatch.setenv("UPLOAD_CHUNK_SIZE_BYTES", str(CHUNK_SIZE))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / "media")


@pytest.fixture
def object_storage():
    return InMemoryObjectStorage()


@pytest.fixture
def live(storage, object_storage, db_override, session_factory, user):
    """Client wired to the real dispatcher; yields (client, dispatcher, published events)."""
    events = []
    dispatcher = InProcessDispatcher(storage, object_storage, session_factory, publish_event=events.append)
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_object_storage] = lambda: object_storage
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    yield sign_in(TestClient(app), session_factory, user), dispatcher, events
    dispatcher.join(JOIN_TIMEOUT_SECONDS)
    app.dependency_overrides.clear()


def new_project(client, licence=True):
    response = client.post("/projects", json={**PROJECT_BODY, "licence_confirmed": licence})
    return response.json()["id"]


def start(client, project_id, file_name="Lecture 1.mp4", size_bytes=10_000, content_type="video/mp4"):
    return client.post(
        f"/projects/{project_id}/uploads",
        json={"file_name": file_name, "size_bytes": size_bytes, "content_type": content_type},
    )


def put_chunk(client, project_id, upload_id, index, data):
    return client.put(
        f"/projects/{project_id}/uploads/{upload_id}/chunks/{index}",
        files={"chunk": ("blob", data, "application/octet-stream")},
    )


def upload_all(client, project_id, data, file_name="Lecture 1.mp4"):
    """Send a whole file in chunks, last chunk first (order must not matter); return the upload ID."""
    upload_id = start(client, project_id, file_name=file_name, size_bytes=len(data)).json()["upload_id"]
    chunks = [data[offset:offset + CHUNK_SIZE] for offset in range(0, len(data), CHUNK_SIZE)]
    for index in reversed(range(len(chunks))):
        assert put_chunk(client, project_id, upload_id, index, chunks[index]).status_code == 204
    return upload_id


def test_start_upload_returns_chunk_plan(live):
    client, _, _ = live
    project_id = new_project(client)

    response = start(client, project_id, size_bytes=10_000)

    assert response.status_code == 201
    body = response.json()
    assert (body["chunk_size"], body["total_chunks"]) == (CHUNK_SIZE, 3)
    assert body["missing_chunks"] == [0, 1, 2]


@pytest.mark.parametrize("file_name, size_bytes, content_type, message", [
    ("notes.pdf", 10_000, "application/pdf", "extension 'pdf'"),
    ("talk", 10_000, None, "extension ''"),
    ("talk.mp4", 10_000, "image/png", "MIME type"),
    ("talk.mp4", 0, "video/mp4", "empty"),
    ("talk.mp4", 21 * 1024**3, "video/mp4", "exceeds the upload limit"),
])
def test_start_upload_rejects_declared_file(live, file_name, size_bytes, content_type, message):
    client, _, _ = live

    response = start(client, new_project(client), file_name, size_bytes, content_type)

    assert response.status_code == 422
    assert message in response.json()["detail"]


def test_start_upload_accepts_missing_mime_type(live):
    client, _, _ = live

    assert start(client, new_project(client), "Debate.MKV", content_type=None).status_code == 201


def test_start_upload_without_licence_is_forbidden(live):
    client, _, _ = live

    assert start(client, new_project(client, licence=False)).status_code == 403


def test_start_upload_for_unknown_project_is_not_found(live):
    client, _, _ = live

    assert start(client, str(uuid.uuid4())).status_code == 404


def test_a_storage_failure_when_starting_creates_nothing(live, db):
    client, _, _ = live
    project_id = new_project(client)
    app.dependency_overrides[get_object_storage] = UnavailableObjectStorage

    assert start(client, project_id).status_code == 503

    assert db.scalar(select(MediaAsset)) is None


def test_a_chunk_that_cannot_be_stored_is_reported(live):
    client, _, _ = live
    project_id = new_project(client)
    upload_id = start(client, project_id, size_bytes=10_000).json()["upload_id"]
    app.dependency_overrides[get_object_storage] = UnavailableObjectStorage

    assert put_chunk(client, project_id, upload_id, 0, b"x" * CHUNK_SIZE).status_code == 503


def test_chunks_are_tracked_and_can_be_resent(live):
    client, _, _ = live
    project_id = new_project(client)
    upload_id = start(client, project_id, size_bytes=10_000).json()["upload_id"]

    put_chunk(client, project_id, upload_id, 1, b"a" * CHUNK_SIZE)
    put_chunk(client, project_id, upload_id, 1, b"b" * CHUNK_SIZE)  # retry replaces it

    progress = client.get(f"/projects/{project_id}/uploads/{upload_id}").json()
    assert progress["missing_chunks"] == [0, 2]


@pytest.mark.parametrize("index, size, message", [
    (0, CHUNK_SIZE - 1, "must be 4096 bytes"),
    (0, CHUNK_SIZE + 1, "must be 4096 bytes"),
    (2, CHUNK_SIZE, "must be 1808 bytes"),  # the last chunk holds the remainder
    (3, 10, "out of range"),
])
def test_wrong_chunk_is_rejected(live, index, size, message):
    client, _, _ = live
    project_id = new_project(client)
    upload_id = start(client, project_id, size_bytes=10_000).json()["upload_id"]

    response = put_chunk(client, project_id, upload_id, index, b"x" * size)

    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert client.get(f"/projects/{project_id}/uploads/{upload_id}").json()["missing_chunks"] == [0, 1, 2]


@pytest.mark.parametrize("upload_id, code", [(str(uuid.uuid4()), 404), ("not-a-uuid", 422)])
def test_unknown_or_invalid_upload_id(live, upload_id, code):
    client, _, _ = live

    assert put_chunk(client, new_project(client), upload_id, 0, b"x").status_code == code


def test_complete_with_missing_chunks_is_conflict(live):
    client, _, _ = live
    project_id = new_project(client)
    upload_id = start(client, project_id, size_bytes=10_000).json()["upload_id"]
    put_chunk(client, project_id, upload_id, 0, b"x" * CHUNK_SIZE)

    response = client.post(f"/projects/{project_id}/uploads/{upload_id}/complete")

    assert response.status_code == 409
    assert "2 chunk(s) missing, starting at index 1" in response.json()["detail"]


def test_chunked_upload_is_assembled_and_ingested(live, object_storage, make_sample):
    """FR02 acceptance: a chunked upload is assembled and ingested asynchronously, end to end."""
    client, dispatcher, events = live
    project_id = new_project(client)
    data = make_sample(tone=True).read_bytes()
    upload_id = upload_all(client, project_id, data)

    accepted = client.post(f"/projects/{project_id}/uploads/{upload_id}/complete")
    dispatcher.join(JOIN_TIMEOUT_SECONDS)
    body = client.get(f"/projects/{project_id}/ingestion").json()

    assert accepted.status_code == 202
    assert accepted.json()["status"] == "queued"
    assert body["job"]["status"] == "completed"
    assert body["metadata"]["source"] == "Lecture 1.mp4"
    assert object_storage.objects[(project_id, f"source/{upload_id}.mp4")] == data
    assert object_storage.open_uploads == {}
    assert len(events) == 1


def test_upload_can_be_limited_to_a_time_range(live, make_sample):
    client, dispatcher, _ = live
    project_id = new_project(client)
    upload_id = upload_all(client, project_id, make_sample(seconds=10, tone=True, gop_size=50).read_bytes())

    accepted = client.post(
        f"/projects/{project_id}/uploads/{upload_id}/complete", json={"start_time": "00:03", "end_time": "00:07"}
    )
    dispatcher.join(JOIN_TIMEOUT_SECONDS)
    body = client.get(f"/projects/{project_id}/ingestion").json()

    assert accepted.status_code == 202
    assert body["job"]["status"] == "completed"
    assert 4 <= body["metadata"]["duration_seconds"] <= 7.5


def test_an_invalid_time_range_is_refused_before_the_job(live):
    client, _, _ = live
    project_id = new_project(client)
    upload_id = upload_all(client, project_id, b"x" * 10_000)

    response = client.post(
        f"/projects/{project_id}/uploads/{upload_id}/complete", json={"start_time": "00:07", "end_time": "00:03"}
    )

    assert response.status_code == 422
    assert client.get(f"/projects/{project_id}/uploads/{upload_id}").status_code == 200


def test_renamed_non_video_file_fails_inspection(live):
    """Extension and MIME only pass the first check; the content is still inspected (FR02 step 3)."""
    client, dispatcher, _ = live
    project_id = new_project(client)
    upload_id = upload_all(client, project_id, b"not a video" * 1000, file_name="fake.mp4")

    client.post(f"/projects/{project_id}/uploads/{upload_id}/complete")
    dispatcher.join(JOIN_TIMEOUT_SECONDS)

    job = client.get(f"/projects/{project_id}/ingestion").json()["job"]
    assert (job["status"], job["error_code"]) == ("failed", "corrupted_media")


def test_complete_can_be_retried_after_conflict(live, db, monkeypatch):
    client, dispatcher, _ = live
    project_id = new_project(client)
    first = upload_all(client, project_id, b"x" * 10_000)
    second = upload_all(client, project_id, b"y" * 10_000)
    monkeypatch.setattr(dispatcher, "dispatch", lambda request: None)  # the first job stays active
    client.post(f"/projects/{project_id}/uploads/{first}/complete")

    refused = client.post(f"/projects/{project_id}/uploads/{second}/complete")
    fail_job(db, db.scalar(select(Job)), JobErrorCodeEnum.INTERNAL_ERROR, "Stopped")
    retried = client.post(f"/projects/{project_id}/uploads/{second}/complete")

    assert (refused.status_code, retried.status_code) == (409, 202)


def test_start_upload_registers_the_asset_and_the_audit_entry(live, db):
    client, _, _ = live
    project_id = new_project(client)

    upload_id = start(client, project_id, file_name="Debate.mp4").json()["upload_id"]

    asset = db.scalar(select(MediaAsset))
    assert (str(asset.project_id), asset.file_name, asset.status) == (
        project_id, "Debate.mp4", MediaAssetStatus.UPLOADING
    )
    assert db.get(UploadSession, uuid.UUID(upload_id)).expires_at > utc_now()
    actions = db.scalars(select(AuditLog.action).where(AuditLog.project_id == uuid.UUID(project_id))).all()
    assert AuditAction.UPLOAD_STARTED in actions


def test_upload_and_its_ingestion_record_who_did_them(live, db, user, monkeypatch):
    client, dispatcher, _ = live
    project_id = new_project(client)
    upload_id = upload_all(client, project_id, b"x" * 10_000)
    monkeypatch.setattr(dispatcher, "dispatch", lambda request: None)

    client.post(f"/projects/{project_id}/uploads/{upload_id}/complete")

    query = select(AuditLog.action, AuditLog.actor_hash).where(
        AuditLog.action.in_([AuditAction.UPLOAD_STARTED, AuditAction.INGESTION_REQUESTED])
    )
    assert set(db.execute(query).all()) == {
        (AuditAction.UPLOAD_STARTED, actor_hash(user.id)),
        (AuditAction.INGESTION_REQUESTED, actor_hash(user.id)),
    }


def test_upload_of_another_project_is_not_found(live):
    client, _, _ = live
    upload_id = start(client, new_project(client)).json()["upload_id"]

    assert client.get(f"/projects/{new_project(client)}/uploads/{upload_id}").status_code == 404


def test_complete_leaves_the_assembly_to_the_job(live, object_storage, db, monkeypatch):
    """Endpoints never block (FR02): a multi-GB file is not assembled inside the request."""
    client, dispatcher, _ = live
    project_id = new_project(client)
    upload_id = upload_all(client, project_id, b"x" * 10_000)
    monkeypatch.setattr(dispatcher, "dispatch", lambda request: None)

    response = client.post(f"/projects/{project_id}/uploads/{upload_id}/complete")

    assert response.status_code == 202
    assert object_storage.objects == {}
    assert len(object_storage.open_uploads) == 1
    assert client.get(f"/projects/{project_id}/uploads/{upload_id}").status_code == 404
    assert db.scalar(select(MediaAsset)).status == MediaAssetStatus.PROCESSING


# Names that try to escape the project folder or pass for HTML or a device: kept as text, never used as a key.
STORED_FILE_NAMES = {
    "parent-folders": "../../etc/passwd.mp4",
    "windows-path": "..\\..\\Windows\\System32\\talk.mp4",
    "absolute-path": "/etc/cron.d/talk.mp4",
    "html": "<script>alert(1)</script>.mp4",
    "windows-device": "CON.mp4",
}
# Names with control characters, which can cut the name short or fake lines in logs: refused at once.
REFUSED_FILE_NAMES = {
    "nul-byte": "talk\x00.mp4",
    "terminal-escape": "\x1b[31mtalk.mp4",
}


@pytest.mark.parametrize("file_name", STORED_FILE_NAMES.values(), ids=STORED_FILE_NAMES.keys())
def test_a_malicious_file_name_never_reaches_a_storage_key(live, object_storage, file_name):
    # T4.29: the video is stored under the upload's own ID; the name is only kept as text.
    client, _, _ = live

    response = start(client, new_project(client), file_name=file_name)

    assert response.status_code == 201
    upload_id = response.json()["upload_id"]
    assert [key for _, key, _ in object_storage.open_uploads] == [f"source/{upload_id}.mp4"]


@pytest.mark.parametrize("file_name", REFUSED_FILE_NAMES.values(), ids=REFUSED_FILE_NAMES.keys())
def test_a_file_name_with_control_characters_is_refused(live, object_storage, db, file_name):
    client, _, _ = live

    response = start(client, new_project(client), file_name=file_name)

    assert response.status_code == 422
    assert response.json()["detail"] == ERROR_FILE_NAME_CONTROL_CHARACTERS
    assert object_storage.open_uploads == {}
    assert db.scalar(select(MediaAsset)) is None


def test_a_cut_off_video_fails_inspection(live, make_sample):
    # T4.29: a real video cut in half has no index left, so the job fails instead of ingesting part of it.
    client, dispatcher, _ = live
    project_id = new_project(client)
    data = make_sample(tone=True).read_bytes()
    upload_id = upload_all(client, project_id, data[: len(data) // 2])

    client.post(f"/projects/{project_id}/uploads/{upload_id}/complete")
    dispatcher.join(JOIN_TIMEOUT_SECONDS)

    job = client.get(f"/projects/{project_id}/ingestion").json()["job"]
    assert (job["status"], job["error_code"]) == ("failed", JobErrorCodeEnum.CORRUPTED_MEDIA)
