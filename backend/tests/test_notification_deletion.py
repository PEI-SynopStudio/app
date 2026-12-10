import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import NotificationEmailStatus, get_settings
from app.database.models import Notification
from app.main import app
from app.services.notifications.email_sender import send_notification_email
from app.services.storage.local import LocalStorage, get_storage
from app.services.storage.object_storage import get_object_storage
from conftest import add_user, sign_in
from in_memory_object_storage import InMemoryObjectStorage
from test_api_audit import make_project
from test_api_notifications import add_notification
from test_notification_email_sender import FakeMailer


@pytest.fixture
def client(db_override, identity_provider, tmp_path, session_factory, user):
    """Signed in just now, so the account can be deleted without signing in again."""
    app.dependency_overrides[get_storage] = lambda: LocalStorage(tmp_path / "media")
    app.dependency_overrides[get_object_storage] = lambda: InMemoryObjectStorage()
    yield sign_in(TestClient(app), session_factory, user)
    app.dependency_overrides.clear()


def notifications_of(db, user):
    db.expire_all()
    return db.scalars(select(Notification).where(Notification.user_id == user.id)).all()


def test_deleting_a_project_removes_its_notifications_only(client, db, user):
    deleted, kept = make_project(db, user), make_project(db, user)
    add_notification(db, user, deleted)
    kept_id = add_notification(db, user, kept)

    assert client.delete(f"/projects/{deleted}").status_code == 204

    assert [str(notification.id) for notification in notifications_of(db, user)] == [kept_id]


def test_deleting_the_account_removes_all_its_notifications(client, db, user, session_factory):
    other = add_user(session_factory, subject="subject-2", email="other@example.com", name="Other")
    add_notification(db, user, make_project(db, user))
    add_notification(db, other, make_project(db, other))

    assert client.delete("/auth/me").status_code == 204

    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == user.id)) == 0
    assert len(notifications_of(db, other)) == 1


def test_an_email_still_queued_when_the_account_is_deleted_is_not_sent(client, db, user):
    notification_id = add_notification(db, user, make_project(db, user))
    db.get(Notification, notification_id).email_status = NotificationEmailStatus.PENDING
    db.commit()

    assert client.delete("/auth/me").status_code == 204

    mailer = FakeMailer()
    db.expire_all()
    assert send_notification_email(db, mailer, get_settings(), notification_id) is False
    assert mailer.sent == []
