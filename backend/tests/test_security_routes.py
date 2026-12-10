# T4.29: every API route needs a session, and another user's project answers like a missing one (MS3 §1.1.6).
# The routes are read from the app itself, so a route added later is checked without changing this file.
import importlib
import pkgutil
import re
import uuid

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient

import app.api as api_package
from app.core.config import (
    ACCOUNT_ROUTE,
    AUTH_ROUTE_PREFIX,
    CALLBACK_ROUTE,
    ERROR_PROJECT_NOT_FOUND,
    HEALTH_ROUTE,
    LOGIN_ROUTE,
    LOGOUT_ROUTE,
    NOTIFICATIONS_ROUTE_PREFIX,
    NOTIFICATIONS_WS_ROUTE,
    PROGRESS_WS_ROUTE,
    PROJECTS_ROUTE_PREFIX,
    REGISTER_ROUTE,
)
from app.main import app
from app.services.storage.local import LocalStorage, get_storage
from app.services.storage.object_storage import get_object_storage
from app.services.workflow.rabbitmq import get_dispatcher
from conftest import add_user, sign_in
from in_memory_object_storage import InMemoryObjectStorage
from test_auth import PROJECT_BODY

# The only routes that answer without a session, each with its reason.
PUBLIC_ROUTES = {
    ("GET", HEALTH_ROUTE): "health check of the proxy and of CI",
    ("GET", AUTH_ROUTE_PREFIX + LOGIN_ROUTE): "starts the sign-in",
    ("GET", AUTH_ROUTE_PREFIX + REGISTER_ROUTE): "starts the sign-up",
    ("GET", AUTH_ROUTE_PREFIX + CALLBACK_ROUTE): "end of the sign-in; checks the login cookie and the state",
    ("POST", AUTH_ROUTE_PREFIX + LOGOUT_ROUTE): "signing out without a session is harmless and succeeds",
    ("GET", AUTH_ROUTE_PREFIX + ACCOUNT_ROUTE): "only a redirect to the Keycloak account page, which signs in itself",
}
# Each WebSocket is checked in its own tests: the progress one in test_progress_ws.py (close codes 4401 and 4404),
# the notifications one in test_notifications_ws.py (4401; it watches the user, not a project, so it has no 4404).
CHECKED_WEBSOCKETS = {
    PROJECTS_ROUTE_PREFIX + PROGRESS_WS_ROUTE,
    NOTIFICATIONS_ROUTE_PREFIX + NOTIFICATIONS_WS_ROUTE,
}



# The app's own routes plus those of every router in app/api (app.routes only lists included routers wrapped).
def all_routes():
    routes = list(app.routes)
    for module in pkgutil.iter_modules(api_package.__path__):
        router = getattr(importlib.import_module(f"{api_package.__name__}.{module.name}"), "router", None)
        if isinstance(router, APIRouter):
            routes.extend(router.routes)
    return routes


ROUTES = sorted(
    (method, route.path) for route in all_routes() if isinstance(route, APIRoute) for method in route.methods
)
PRIVATE_ROUTES = [route for route in ROUTES if route not in PUBLIC_ROUTES]
PROJECT_ROUTES = [route for route in ROUTES if "{project_id}" in route[1]]
PATH_PARAMETER = re.compile(r"\{(\w+)\}")


def route_id(route):
    return " ".join(route)


# The path with every parameter set: the given project, chunk 0, and new UUIDs for everything else.
def fill(path, project_id):

    def value(match):
        name = match.group(1)
        if name == "project_id":
            return project_id
        if name == "index":
            return "0"
        return str(uuid.uuid4())

    return PATH_PARAMETER.sub(value, path)


# A browser with no session; storage and queue are stand-ins, and no request may get as far as using them.
@pytest.fixture
def client(db_override, identity_provider, tmp_path):
    app.dependency_overrides[get_storage] = lambda: LocalStorage(tmp_path / "media")
    app.dependency_overrides[get_object_storage] = InMemoryObjectStorage
    app.dependency_overrides[get_dispatcher] = lambda: None
    yield TestClient(app, follow_redirects=False)
    app.dependency_overrides.clear()


@pytest.mark.parametrize("route", PRIVATE_ROUTES, ids=route_id)
def test_every_route_needs_a_session(client, route):
    method, path = route

    response = client.request(method, fill(path, str(uuid.uuid4())), json={})

    assert response.status_code == 401


@pytest.mark.parametrize("route", sorted(PUBLIC_ROUTES), ids=route_id)
def test_public_routes_answer_without_a_session(client, route):
    method, path = route

    assert client.request(method, path).status_code != 401


@pytest.mark.parametrize("route", PROJECT_ROUTES, ids=route_id)
def test_another_users_project_answers_like_a_missing_one(client, session_factory, user, route):
    method, path = route
    project_id = sign_in(client, session_factory, user).post(PROJECTS_ROUTE_PREFIX, json=PROJECT_BODY).json()["id"]
    other = add_user(session_factory, subject="subject-2", email="other@example.com", name="Other")
    stranger = sign_in(TestClient(app, follow_redirects=False), session_factory, other)

    response = stranger.request(method, fill(path, project_id), json={})

    assert response.status_code == 404
    assert response.json()["detail"] == ERROR_PROJECT_NOT_FOUND.format(project_id=project_id)


# A renamed route must not leave its old exemption behind.
def test_the_public_list_names_only_existing_routes():
    assert set(PUBLIC_ROUTES) <= set(ROUTES)
    assert len(ROUTES) > len(PUBLIC_ROUTES)
    assert PROJECT_ROUTES


# A router added outside app/api would be missing from ROUTES; the OpenAPI schema still lists it.
def test_every_documented_route_is_checked():
    assert set(app.openapi()["paths"]) <= {path for _, path in ROUTES}


def test_every_websocket_route_is_checked():
    websockets = {route.path for route in all_routes() if isinstance(route, APIWebSocketRoute)}

    assert websockets == CHECKED_WEBSOCKETS, "test the new WebSocket's 4401 (and 4404) closes, then add it here"
