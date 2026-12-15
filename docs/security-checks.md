# SynopStudio – Security checks (T4.29)

> Sources: MS3 §1.1.6 (security requirements), T4.29 acceptance criteria. Results from 2026-12-08, branch `feature/security-checks`; route counts of checks 1 and 2 updated on 2026-12-09 (T4.25 added `GET /projects/{id}/audit`) on 2026-12-10 (T4.39 added the `/notifications` routes and `WS /notifications/ws`) and on 2026-12-12 (T4.24 added `GET /projects/{id}/clips/{clip_id}/export`, T4.22 added `GET /projects/{id}/clips/{clip_id}/subtitles`).

Each check runs automatically: the pytest ones with the backend tests, the rest in the CI workflow (`.github/workflows/ci.yml`).

## 1. Results

| # | Check | Where | Result |
| --- | --- | --- | --- |
| 1 | Every API route answers 401 without a session, except the public ones (§2) | `tests/test_security_routes.py` | Pass: 42 routes |
| 2 | Every route of a project answers 404 "Project not found" for another user's project, as for a missing one | `tests/test_security_routes.py` | Pass: 30 routes |
| 3 | The progress WebSocket closes with 4401 without a session and 4404 for another user's project; the notifications WebSocket closes with 4401 without a session and sends only the user's own notifications | `tests/test_progress_ws.py`, `tests/test_notifications_ws.py` | Pass |
| 4 | Wrong file type refused before the upload (extension, MIME type) | `tests/test_api_uploads.py`, `tests/test_api_documents.py` | Pass |
| 5 | Corrupted video (renamed text file, real video cut in half): the ingestion job fails with `corrupted_media` | `tests/test_api_uploads.py` | Pass |
| 6 | Malicious file names (`../../etc/passwd`, Windows paths, absolute paths, HTML, `CON`) are kept only as text; files are stored under a key the server chooses | `tests/test_api_uploads.py`, `tests/test_api_documents.py` | Pass |
| 7 | File names with control characters (NUL, terminal escapes) refused with 422 | `tests/test_api_uploads.py`, `tests/test_api_documents.py` | Pass after a fix (§3) |
| 8 | The realm blocks sign-in for 15 minutes after 5 wrong passwords, never permanently | `tests/test_security_lockout.py` | Pass |
| 9 | On the running stack: 5 wrong passwords, then the right one shows "Too many failed sign-in attempts" and gives no session | `tests/test_security_lockout.py` (CI job `stack`) | Pass |
| 10 | `npm audit --audit-level=high` | CI job `frontend` | Pass: 0 vulnerabilities |
| 11 | `pip-audit` on every package of the backend image | CI job `backend-tests` | Pass after a fix (§3); `torch` not auditable (§4) |
| 12 | HTTP redirects to HTTPS (301) | CI job `stack` | Pass |
| 13 | TLS 1.0 and 1.1 refused by Traefik; TLS 1.2 and 1.3 accepted | CI job `stack` | Pass |
| 14 | Only Traefik (80, 443) is reachable from other machines; every other port is bound to 127.0.0.1, with and without the development override | CI job `stack` (`.github/scripts/check_published_ports.py`) | Pass |

The routes are read from the app itself, so a route added later is checked without changing the tests; a test also fails if the OpenAPI schema lists a route the checks missed.

## 2. Public routes

| Route | Why it needs no session |
| --- | --- |
| `GET /health` | Health check of Traefik and CI |
| `GET /auth/login`, `GET /auth/register` | Start the sign-in and the sign-up (redirect to Keycloak) |
| `GET /auth/callback` | End of the sign-in; checks its own login cookie and the state |
| `POST /auth/logout` | Signing out without a session is harmless and succeeds |
| `GET /auth/account` | Only a redirect to the Keycloak account page, which signs in itself |
| `/docs`, `/redoc`, `/openapi.json` | API documentation required by the NFRs (OpenAPI 3.x); lists the routes, holds no data |

## 3. Problems found and fixed

- **Control characters in file names.** A video file name with a NUL byte reached PostgreSQL, which refused it; the user saw the database driver's message. Both uploads now refuse names with control characters (Unicode category `Cc`) before anything is saved, with a clear message.
- **pip in the backend image.** `pip` 25.0.1 from the `python:3.12-slim` base image had 12 known vulnerabilities. The Dockerfile now upgrades pip before installing the requirements.

## 4. Known exceptions

- **`torch` is not audited.** The CPU build comes from PyTorch's own package index, not PyPI, so `pip-audit` cannot look it up. Its security advisories are followed on PyTorch's releases.
- **Invisible formatting characters are allowed in file names** (for example the right-to-left override, U+202E). Refusing the whole category would also refuse emoji names; a file name is only shown as text, never run or used as a path.
- **HTML in file names is stored as text.** React escapes it on display.
- **The realm file is imported only once.** Keycloak imports `keycloak/import/synopstudio-realm.json` only when the realm does not exist yet, so a running Keycloak can differ from the file; the live check (#9) tests the deployed settings.

## 5. How to run

Unit and API checks (#1–#8) run with the backend tests (AGENTS.md "Commands"). The realm check needs the realm file in the container:

```
docker compose run --rm -T -v ./keycloak/import:/realm:ro -e TEST_REALM_FILE=/realm/synopstudio-realm.json ... backend sh -c "... python -m pytest ..."
```

Live lockout check (#9), with the stack up (`docker compose up -d`) and the development certificate in `traefik/certs/`:

```
docker compose run --rm -T --no-deps -l traefik.enable=false -v ./keycloak/import:/realm:ro -v ./traefik/certs/local.crt:/certs/local.crt:ro -e TEST_REALM_FILE=/realm/synopstudio-realm.json -e TEST_TLS_CA_FILE=/certs/local.crt -e TEST_PUBLIC_URL=https://localhost -e TEST_PUBLIC_ADDRESS=172.30.0.10 -e TEST_DATABASE_URL=postgresql+psycopg2://pei:pei@postgres:5432/pei_test backend sh -c "pip install -q --root-user-action=ignore -r requirements-dev.txt && python -m pytest -q -p no:cacheprovider -m 'not llm' --ignore=tests/test_llm_real.py tests/test_security_lockout.py"
```

`-l traefik.enable=false` matters whenever a test container is started with `docker compose run backend` while the stack is up: the container copies the backend's Traefik labels, and Traefik would send some requests to it (random 502s). The live check signs up a `lockout-…@example.test` account and deletes it at the end.

The audits, HTTPS and port checks (#10–#14) are steps of `.github/workflows/ci.yml`; each one is a plain command that can also be run by hand.
