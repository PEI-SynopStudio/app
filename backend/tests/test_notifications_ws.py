import uuid

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import WS_CLOSE_NOT_AUTHENTICATED, JobStatusEnum, JobTypeEnum, NotificationEventType
from app.database.base import utc_now
from app.database.session import get_session_factory
from app.main import app
from app.schemas.notification import NotificationEvent, NotificationResponse
from app.services.notifications.hub import NotificationHub, get_notification_hub
from conftest import sign_in


@pytest.fixture
def hub():
    return NotificationHub()


@pytest.fixture
def client(session_factory, hub, user):
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_notification_hub] = lambda: hub
    with TestClient(app) as test_client:
        yield sign_in(test_client, session_factory, user)
    app.dependency_overrides.clear()


def created(title="Debate"):
    return NotificationEvent(type=NotificationEventType.CREATED, notification=NotificationResponse(
        id=uuid.uuid4(), project_id=uuid.uuid4(), project_title=title, job_type=JobTypeEnum.INGESTION,
        outcome=JobStatusEnum.COMPLETED, error_code=None, clip_position=None, read=False, created_at=utc_now(),
    ))


def test_the_socket_says_when_it_is_watching(client):
    with client.websocket_connect("/notifications/ws") as websocket:
        assert websocket.receive_json() == {"type": "ready", "notification": None}


def test_a_new_notification_reaches_its_user(client, hub, user):
    with client.websocket_connect("/notifications/ws") as websocket:
        websocket.receive_json()
        client.portal.call(hub.publish, user.id, created())

        message = websocket.receive_json()

    assert (message["type"], message["notification"]["project_title"]) == ("created", "Debate")


def test_another_users_notification_is_not_sent(client, hub, user):
    with client.websocket_connect("/notifications/ws") as websocket:
        websocket.receive_json()
        client.portal.call(hub.publish, uuid.uuid4(), created("Someone else's"))
        client.portal.call(hub.publish, user.id, created("Mine"))

        assert websocket.receive_json()["notification"]["project_title"] == "Mine"


def test_the_socket_needs_a_signed_in_user(client):
    client.cookies.clear()

    with client.websocket_connect("/notifications/ws") as websocket:
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == WS_CLOSE_NOT_AUTHENTICATED
