from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import JobErrorCodeEnum, JobStatusEnum, JobTypeEnum
from app.database.base import utc_now
from app.database.models import Job, Notification
from app.main import app
from conftest import add_user, sign_in
from test_api_audit import make_project


@pytest.fixture
def client(db_override, session_factory, user):
    yield sign_in(TestClient(app), session_factory, user)
    app.dependency_overrides.clear()


@pytest.fixture
def other(session_factory):
    return add_user(session_factory, subject="subject-2", email="other@example.com", name="Other")


def add_notification(db, user, project_id, *, outcome=JobStatusEnum.COMPLETED, job_type=JobTypeEnum.INGESTION,
                     error_code=None, clip_position=None, read=False, age=timedelta(0)):
    """A finished job of the project and its notification, created `age` ago."""
    job = Job(project_id=project_id, job_type=job_type, status=outcome, parameters={}, error_code=error_code)
    db.add(job)
    db.flush()
    notification = Notification(
        user_id=user.id, project_id=project_id, job_id=job.id, job_type=job_type, outcome=outcome,
        clip_position=clip_position, read_at=utc_now() if read else None, created_at=utc_now() - age,
    )
    db.add(notification)
    db.commit()
    return str(notification.id)


def listing(client, **query):
    response = client.get("/notifications", params=query)
    assert response.status_code == 200
    return response.json()


def test_the_list_is_newest_first_with_the_unread_count(client, db, user):
    project_id = make_project(db, user)
    older = add_notification(db, user, project_id, read=True, age=timedelta(hours=1))
    newer = add_notification(db, user, project_id)

    page = listing(client)

    assert [item["id"] for item in page["items"]] == [newer, older]
    assert (page["total"], page["unread"]) == (2, 1)
    assert page["items"][0]["project_title"] == "Debate"


def test_each_user_sees_only_their_own(client, db, user, other):
    add_notification(db, other, make_project(db, other))

    assert listing(client)["items"] == []


def test_a_failed_job_shows_its_error_code_and_a_render_its_clip(client, db, user):
    project_id = make_project(db, user)
    add_notification(db, user, project_id, outcome=JobStatusEnum.FAILED, job_type=JobTypeEnum.CLIP_RENDER,
                     error_code=JobErrorCodeEnum.TIMEOUT, clip_position=2)

    [item] = listing(client)["items"]

    assert (item["outcome"], item["error_code"], item["clip_position"]) == ("failed", "timeout", 2)


def test_opening_a_notification_marks_it_read(client, db, user):
    notification_id = add_notification(db, user, make_project(db, user))

    assert client.post(f"/notifications/{notification_id}/read").status_code == 204
    assert client.post(f"/notifications/{notification_id}/read").status_code == 204

    page = listing(client)
    assert (page["unread"], page["items"][0]["read"]) == (0, True)


def test_someone_elses_notification_answers_404(client, db, other):
    notification_id = add_notification(db, other, make_project(db, other))

    assert client.post(f"/notifications/{notification_id}/read").status_code == 404
    assert client.delete(f"/notifications/{notification_id}").status_code == 404
    db.expire_all()
    assert db.get(Notification, notification_id) is not None


def test_mark_all_as_read_clears_the_count(client, db, user):
    project_id = make_project(db, user)
    add_notification(db, user, project_id)
    add_notification(db, user, project_id)

    assert client.post("/notifications/read-all").status_code == 204

    assert listing(client)["unread"] == 0


def test_deleting_a_notification_removes_it(client, db, user):
    notification_id = add_notification(db, user, make_project(db, user))

    assert client.delete(f"/notifications/{notification_id}").status_code == 204

    assert listing(client)["total"] == 0


def test_deleting_the_read_notifications_keeps_the_unread(client, db, user, other):
    project_id = make_project(db, user)
    unread = add_notification(db, user, project_id)
    add_notification(db, user, project_id, read=True)
    add_notification(db, other, make_project(db, other), read=True)

    assert client.delete("/notifications/read").status_code == 204

    assert [item["id"] for item in listing(client)["items"]] == [unread]
    db.expire_all()
    assert db.scalar(select(Notification).where(Notification.user_id == other.id)) is not None


def test_the_email_setting_is_off_until_the_user_turns_it_on(client):
    assert client.get("/notifications/settings").json() == {"email_enabled": False}

    response = client.patch("/notifications/settings", json={"email_enabled": True})

    assert response.json() == {"email_enabled": True}
    assert client.get("/notifications/settings").json() == {"email_enabled": True}
