import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import AspectRatioEnum, JobStatusEnum, JobTypeEnum
from app.database.models import Job
from app.main import app
from app.schemas.clips import SourceInterval
from app.services.storage.object_storage import get_object_storage
from app.services.workflow import render_pipeline
from app.services.workflow.jobs import apply_job_event
from app.services.workflow.rabbitmq import get_dispatcher
from app.services.workflow.render_pipeline import run_clip_render
from conftest import sign_in
from test_api_transcripts import UnreachableBroker
from test_clip_renders import approved, finish, proposals, render_keys, start_job, transcript  # noqa: F401
from test_submission import dispatcher, make_project, storage  # noqa: F401
from test_transcription_results import transcription  # noqa: F401
from timed_media import frame_numbers, shown_number, source_time, write_timed_video

# NFR Accuracy: a rendered part may start and end at most this far from the stored interval.
TRACEABILITY_SECONDS = 0.1


@pytest.fixture
def client(db_override, dispatcher, session_factory, user, approved):
    _, object_storage = approved
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    app.dependency_overrides[get_object_storage] = lambda: object_storage
    yield sign_in(TestClient(app), session_factory, user)
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def small_sizes(monkeypatch):
    monkeypatch.setattr(
        render_pipeline, "RENDER_SIZES", {AspectRatioEnum.LANDSCAPE: (320, 180), AspectRatioEnum.PORTRAIT: (180, 320)}
    )


def render_url(clip):
    return f"/projects/{clip.project_id}/clips/{clip.id}/render"


def run_worker(db, storage, object_storage, request):
    """What the render worker does with the queued job, with its events applied as the API's consumer does."""
    return run_clip_render(storage, object_storage, request, lambda event: apply_job_event(db, event, lambda: object_storage))


def test_an_approved_clip_is_rendered_end_to_end_within_100_ms_of_its_intervals(
    client, approved, dispatcher, db, storage, tmp_path
):
    clip, object_storage = approved
    source = write_timed_video(tmp_path / "source.mp4", 4)
    object_storage.objects[(str(clip.project_id), "source/old.mp4")] = source.read_bytes()

    response = client.post(render_url(clip))
    [request] = dispatcher.requests
    final = run_worker(db, storage, object_storage, request)

    assert (response.status_code, response.json()["job_type"], final.status) == (
        202, JobTypeEnum.CLIP_RENDER.value, JobStatusEnum.COMPLETED
    )
    body = client.get(render_url(clip)).json()
    assert (body["job"]["status"], body["job"]["progress"]) == ("completed", 100.0)
    assert [file["aspect_ratio"] for file in body["files"]] == ["16:9", "9:16"]
    assert all("key" not in file for file in body["files"])
    landscape = body["files"][0]
    assert landscape["url"].endswith("landscape.mp4?type=video/mp4&expires=3600")
    assert landscape["download_url"].endswith("&download=clip-1-landscape.mp4")
    assert body["expires_in_seconds"] == 3600
    [interval] = [SourceInterval.model_validate(item) for item in clip.intervals]
    [part] = body["parts"]
    assert interval.start - TRACEABILITY_SECONDS <= part["start"] <= interval.start
    assert interval.end <= part["end"] <= interval.end + TRACEABILITY_SECONDS
    rendered = tmp_path / "rendered.mp4"
    rendered.write_bytes(object_storage.objects[(str(clip.project_id), final.output["files"][0]["key"])])
    parts, starts = [(part["start"], part["end"])], [part["output_start"]]
    for time, number in frame_numbers(rendered):
        assert number == shown_number(source_time(parts, starts, time))


def test_a_clip_never_rendered_has_no_job_and_no_files(client, approved):
    clip, _ = approved

    body = client.get(render_url(clip)).json()

    assert body == {
        "clip_id": str(clip.id), "job": None, "files": [], "parts": [], "rendered_at": None, "expires_in_seconds": None
    }


def test_rejecting_a_rendered_clip_removes_its_files(client, approved, dispatcher, db, storage, tmp_path):
    clip, object_storage = approved
    object_storage.objects[(str(clip.project_id), "source/old.mp4")] = write_timed_video(
        tmp_path / "source.mp4", 4
    ).read_bytes()
    client.post(render_url(clip))
    run_worker(db, storage, object_storage, dispatcher.requests[0])

    client.patch(f"/projects/{clip.project_id}/clips/{clip.id}", json={"status": "rejected"})

    body = client.get(render_url(clip)).json()
    assert (body["files"], body["job"]["status"]) == ([], "completed")
    assert render_keys(object_storage) == []


def test_a_clip_that_is_not_approved_is_refused(client, approved, dispatcher):
    clip, _ = approved
    client.patch(f"/projects/{clip.project_id}/clips/{clip.id}", json={"status": "rejected"})

    assert client.post(render_url(clip)).status_code == 409
    assert dispatcher.requests == []


def test_a_clip_renders_once_at_a_time(client, approved):
    clip, _ = approved

    assert client.post(render_url(clip)).status_code == 202
    assert client.post(render_url(clip)).status_code == 409


@pytest.mark.parametrize("clip_id,code", [(str(uuid.uuid4()), 404), ("not-a-uuid", 422)])
def test_an_unknown_clip_is_refused(client, approved, clip_id, code):
    clip, _ = approved

    assert client.post(f"/projects/{clip.project_id}/clips/{clip_id}/render").status_code == code
    assert client.get(f"/projects/{clip.project_id}/clips/{clip_id}/render").status_code == code


def test_another_users_project_is_not_found(client, db, approved):
    clip, _ = approved
    other = make_project(db)

    assert client.post(f"/projects/{other}/clips/{clip.id}/render").status_code == 404


def test_a_broker_failure_fails_the_job(client, approved, db):
    clip, _ = approved
    app.dependency_overrides[get_dispatcher] = lambda: UnreachableBroker()

    assert client.post(render_url(clip)).status_code == 503
    assert db.scalar(select(Job.status).where(Job.job_type == JobTypeEnum.CLIP_RENDER)) == JobStatusEnum.FAILED
