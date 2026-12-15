import uuid
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import AuditAction, LicenseType
from app.database.base import utc_now
from app.database.models import AuditLog
from app.main import app
from app.schemas.project import ProjectCreate
from app.services.auth.auth import actor_hash
from app.services.projects.projects import create_project
from app.services.storage.local import LocalStorage, get_storage
from app.services.storage.object_storage import get_object_storage
from conftest import add_user, sign_in
from in_memory_object_storage import InMemoryObjectStorage


@pytest.fixture
def client(db_override, session_factory, user, tmp_path):
    app.dependency_overrides[get_storage] = lambda: LocalStorage(tmp_path / "media")
    app.dependency_overrides[get_object_storage] = lambda: InMemoryObjectStorage()
    yield sign_in(TestClient(app), session_factory, user)
    app.dependency_overrides.clear()


@pytest.fixture
def anonymous(db_override):
    """A browser with no session."""
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_project(db, owner):
    """Its creation records project.created and licence.confirmed, both made by the owner."""
    return create_project(db, ProjectCreate(
        title="Debate",
        author="University of Aveiro",
        speakers=["Ana"],
        recording_date=date(2026, 10, 1),
        license_type=LicenseType.CREATIVE_COMMONS,
        copyright_notice="CC BY 4.0",
        licence_confirmed=True,
        authorship_confirmed=True,
    ), owner).id


def add_entry(db, project_id, action, age=timedelta(0)):
    """An entry without a user, made `age` ago."""
    db.add(AuditLog(project_id=project_id, action=action, details={}, created_at=utc_now() - age))
    db.commit()


def history(client, project_id, **query):
    response = client.get(f"/projects/{project_id}/audit", params=query)
    assert response.status_code == 200
    return response.json()


def test_the_history_is_in_chronological_order(client, db, user):
    project_id = make_project(db, user)
    add_entry(db, project_id, AuditAction.CLIP_APPROVED, age=timedelta(days=1))
    add_entry(db, project_id, AuditAction.TOPICS_GENERATED, age=timedelta(days=2))

    items = history(client, project_id)["items"]

    assert [item["action"] for item in items[:2]] == ["topics.generated", "clip.approved"]
    assert {item["action"] for item in items[2:]} == {"project.created", "licence.confirmed"}
    times = [datetime.fromisoformat(item["created_at"]) for item in items]
    assert times == sorted(times)


def test_each_entry_says_whether_the_user_the_ai_or_the_system_made_it(client, db, user):
    project_id = make_project(db, user)
    add_entry(db, project_id, AuditAction.CLIP_PROPOSED)
    add_entry(db, project_id, AuditAction.CLIP_RENDER_FAILED)

    actors = {item["action"]: item["actor"] for item in history(client, project_id)["items"]}

    assert actors == {
        "project.created": "user",
        "licence.confirmed": "user",
        "clip.proposed": "ai",
        "clip_render.failed": "system",
    }


def test_the_users_hash_is_never_shown(client, db, user):
    project_id = make_project(db, user)

    response = client.get(f"/projects/{project_id}/audit")

    assert actor_hash(user.id) not in response.text
    assert all("actor_hash" not in item for item in response.json()["items"])


def test_an_entry_shows_its_details(client, db, user):
    project_id = make_project(db, user)

    [created] = [item for item in history(client, project_id)["items"] if item["action"] == "project.created"]

    assert created["details"] == {"title": "Debate"}


def test_the_history_comes_in_pages(client, db, user):
    project_id = make_project(db, user)
    for days in (3, 2, 1):
        add_entry(db, project_id, AuditAction.CLIP_APPROVED, age=timedelta(days=days))

    whole = history(client, project_id)
    page = history(client, project_id, limit=2, offset=1)

    assert (whole["total"], page["total"]) == (5, 5)
    assert (page["limit"], page["offset"]) == (2, 1)
    assert [item["id"] for item in page["items"]] == [item["id"] for item in whole["items"][1:3]]


def test_only_the_projects_own_entries_are_shown(client, db, user):
    project_id = make_project(db, user)
    other_id = make_project(db, user)
    add_entry(db, other_id, AuditAction.CLIP_APPROVED)

    page = history(client, project_id)

    assert page["total"] == 2
    assert "clip.approved" not in {item["action"] for item in page["items"]}


@pytest.mark.parametrize("query", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
def test_invalid_pages_are_rejected(client, db, user, query):
    project_id = make_project(db, user)

    assert client.get(f"/projects/{project_id}/audit", params=query).status_code == 422


def test_an_invalid_project_id_is_rejected(client):
    assert client.get("/projects/not-a-uuid/audit").status_code == 422


def test_the_history_needs_a_signed_in_user(anonymous, db, user):
    assert anonymous.get(f"/projects/{make_project(db, user)}/audit").status_code == 401


def test_the_history_of_another_users_project_is_not_found(client, db, session_factory):
    other = add_user(session_factory, subject="subject-2", email="other@example.com", name="Other")

    assert client.get(f"/projects/{make_project(db, other)}/audit").status_code == 404


def test_the_history_of_an_unknown_project_is_not_found(client):
    assert client.get(f"/projects/{uuid.uuid4()}/audit").status_code == 404


def test_a_deleted_projects_history_is_kept_but_not_shown(client, db, user):
    project_id = make_project(db, user)

    assert client.delete(f"/projects/{project_id}").status_code == 204

    assert client.get(f"/projects/{project_id}/audit").status_code == 404
    kept = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.project_id == project_id))
    assert kept == 3  # project.created, licence.confirmed, project.deleted
