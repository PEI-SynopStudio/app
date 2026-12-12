import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.storage.object_storage import get_object_storage
from app.services.workflow.rabbitmq import get_dispatcher
from conftest import sign_in
from test_clip_renders import approved, complete, transcript  # noqa: F401
from test_clip_renders import request as request_render
from test_submission import dispatcher, make_project, storage  # noqa: F401
from test_transcription_results import transcription  # noqa: F401


@pytest.fixture
def client(db_override, dispatcher, session_factory, user, approved):
    _, object_storage = approved
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    app.dependency_overrides[get_object_storage] = lambda: object_storage
    yield sign_in(TestClient(app), session_factory, user)
    app.dependency_overrides.clear()


def export_url(clip, clip_id=None):
    return f"/projects/{clip.project_id}/clips/{clip_id or clip.id}/export"


def test_a_rendered_approved_clip_is_exported(client, approved, db, dispatcher):
    clip, object_storage = approved
    complete(db, request_render(db, clip, object_storage, dispatcher), object_storage)

    response = client.get(export_url(clip))

    body = response.json()
    assert response.status_code == 200
    assert [file["name"] for file in body["files"]] == [
        "clip-1-landscape.mp4", "clip-1-portrait.mp4", "clip-1-subtitles.vtt", "clip-1-metadata.json"
    ]
    assert all("key" not in file for file in body["files"])
    assert all(file["download_url"].endswith(f"&download={file['name']}") for file in body["files"])
    assert body["expires_in_seconds"] == 3600


def test_a_clip_not_rendered_yet_is_a_conflict(client, approved):
    clip, _ = approved

    response = client.get(export_url(clip))

    assert (response.status_code, response.json()["detail"]) == (
        409, f"Clip {clip.id} has no video files yet; it can be exported once its render finishes."
    )


def test_a_rejected_clip_is_not_exported(client, approved):
    clip, _ = approved
    client.patch(f"/projects/{clip.project_id}/clips/{clip.id}", json={"status": "rejected"})

    response = client.get(export_url(clip))

    assert (response.status_code, response.json()["detail"]) == (
        409, f"Clip {clip.id} is not approved; only approved clips are exported."
    )


@pytest.mark.parametrize("clip_id,code", [(str(uuid.uuid4()), 404), ("not-a-uuid", 422)])
def test_an_unknown_clip_is_refused(client, approved, clip_id, code):
    clip, _ = approved

    assert client.get(export_url(clip, clip_id)).status_code == code


def test_another_users_project_is_not_found(client, db, approved):
    clip, _ = approved
    other = make_project(db)

    assert client.get(f"/projects/{other}/clips/{clip.id}/export").status_code == 404