# T4.29: sign-in is blocked for 15 minutes after 5 wrong passwords (MS3 §1.1.6); Keycloak's brute force detection
# does the blocking. The first test reads the realm file; the second signs up and signs in through the running stack
# (Traefik, Keycloak and the API) and runs only when TEST_PUBLIC_URL is set.
import json
import os
import socket
import ssl
import uuid
from html.parser import HTMLParser
from pathlib import Path

import httpx
import pytest

REPOSITORY = Path(__file__).resolve().parents[2]
REALM_FILE = Path(os.environ.get("TEST_REALM_FILE", REPOSITORY / "keycloak" / "import" / "synopstudio-realm.json"))
PUBLIC_URL = os.environ.get("TEST_PUBLIC_URL")  # e.g. https://localhost
# Where localhost and *.localhost are sent: Traefik, at 127.0.0.1 from this machine or 172.30.0.10 from a container.
PUBLIC_ADDRESS = os.environ.get("TEST_PUBLIC_ADDRESS", "127.0.0.1")
CA_FILE = os.environ.get("TEST_TLS_CA_FILE", str(REPOSITORY / "traefik" / "certs" / "local.crt"))
API_PREFIX = "/api"
FAILED_ATTEMPTS = 5
LOCK_SECONDS = 15 * 60


def realm():
    if not REALM_FILE.exists():
        pytest.skip(f"the realm file is not at {REALM_FILE}; set TEST_REALM_FILE")
    return json.loads(REALM_FILE.read_text(encoding="utf-8"))


def test_the_realm_blocks_sign_in_after_five_failures():
    settings = realm()

    assert settings["bruteForceProtected"] is True
    assert settings["failureFactor"] == FAILED_ATTEMPTS
    assert settings["waitIncrementSeconds"] == settings["maxFailureWaitSeconds"] == LOCK_SECONDS
    # Never a permanent lock (anyone could lock a known email for good), and no extra lock for quick attempts:
    # the rule is only the 5 failures.
    assert settings["permanentLockout"] is False
    assert settings["quickLoginCheckMilliSeconds"] == 0
    messages = settings["localizationTexts"]["en"]
    assert "5 failed attempts" in messages["invalidUserMessage"]
    assert "15 minutes" in messages["accountTemporarilyDisabledMessage"]


# The forms of a page, with the fields a browser would send (submit buttons left out).
class Forms(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and attrs.get("action"):
            self.forms.append((attrs["action"], {}))
        elif tag == "input" and self.forms and attrs.get("name") and attrs.get("type") != "submit":
            self.forms[-1][1][attrs["name"]] = attrs.get("value") or ""


# Fill in the first form of the page and send it, like pressing its button.
def submit(browser, page, **fields):
    parser = Forms()
    parser.feed(page.text)
    action, values = parser.forms[0]
    return browser.post(action, data={**values, **fields})


# localhost and *.localhost lead to Traefik, so the test goes through the same entry point as a browser.
@pytest.fixture
def public_hosts(monkeypatch):
    resolve = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        if host == "localhost" or str(host).endswith(".localhost"):
            host = PUBLIC_ADDRESS
        return resolve(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def new_browser():
    return httpx.Client(verify=ssl.create_default_context(cafile=CA_FILE),follow_redirects=True, timeout=30)


@pytest.mark.stack
@pytest.mark.skipif(not PUBLIC_URL, reason="needs the running stack; set TEST_PUBLIC_URL, e.g. https://localhost")
def test_sign_in_is_blocked_after_five_wrong_passwords(public_hosts):
    messages = realm()["localizationTexts"]["en"]
    email = f"lockout-{uuid.uuid4().hex[:8]}@example.test"
    password = uuid.uuid4().hex
    with new_browser() as owner, new_browser() as attacker:
        # The owner signs up through the real pages and accepts the terms; the account is deleted at the end.
        page = owner.get(f"{PUBLIC_URL}{API_PREFIX}/auth/register")
        page = submit(
            owner, page, email=email, firstName="Lockout", lastName="Test",
            password=password, **{"password-confirm": password},
        )
        submit(owner, page, accept="")
        assert owner.get(f"{PUBLIC_URL}{API_PREFIX}/auth/me").json()["email"] == email
        try:
            page = attacker.get(f"{PUBLIC_URL}{API_PREFIX}/auth/login")
            for _ in range(FAILED_ATTEMPTS):
                page = submit(attacker, page, username=email, password="not-the-password")
                assert messages["invalidUserMessage"] in page.text

            page = submit(attacker, page, username=email, password=password)

            assert messages["accountTemporarilyDisabledMessage"] in page.text
            assert attacker.get(f"{PUBLIC_URL}{API_PREFIX}/auth/me").status_code == 401
        finally:
            assert owner.delete(f"{PUBLIC_URL}{API_PREFIX}/auth/me").status_code == 204
