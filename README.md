# SynopStudio

A web application that turns long recordings (lectures, debates, conferences) into short clips for social media,
through an asynchronous AI pipeline with mandatory human review: import the video, transcribe it with speaker
identification, generate clip proposals traceable to the original, approve them, render them in 16:9 and 9:16 with
subtitles and export them.

Documentation: `docs/requirements.md` (requirements and what the MVP does for each one), `docs/architecture.md`
(architecture), `docs/llm-contract.md` and `docs/speaker-contract.md` (clip generation and speakers),
`docs/security-checks.md` (security checks), `docs/evaluation-dataset.md` (evaluation dataset) and `AGENTS.md` (code
structure and commands).

## Local start

1. Copy the example configuration (once) and adjust what you need:

   ```bash
   cp .env.example .env
   ```

   Without a `.env` the application also starts, with the defaults of `docker-compose.yml`.

2. Generate the self-signed certificate (once; it stays in `traefik/certs/`, out of git):

   ```bash
   sh traefik/generate-dev-cert.sh
   ```

3. Start everything and, the first time, download the language model (about 5 GB, kept in the `ollama_models` volume):

   ```bash
   docker compose up --build
   docker compose exec ollama ollama pull qwen3:8b
   ```

   Without this model, clip generation fails with "model unavailable". On a laptop, use the smaller model instead:
   `LLM_PROFILE=ollama-small` in `.env` and `docker compose exec ollama ollama pull qwen3:1.7b` (section "LLM (Ollama)").
   The first transcription downloads the speech models into the `speech_models` volume and takes longer.

4. Open https://localhost, https://media.localhost, https://auth.localhost and https://localhost:8443 once each and
   accept the certificate warning (Advanced → Continue). With the `.env` from `.env.example`, sign-in goes through
   https://localhost:8443. Without accepting `media.localhost`, videos do not play: the browser does not show the
   warning inside a `<video>`.

What to expect on a new machine:

- Docker needs enough memory for the language model: give Docker Desktop at least 12 GB of RAM for `qwen3:8b`, or use
  the smaller `qwen3:1.7b`. Everything runs on CPU, so a long video takes a while to transcribe and to turn into clips.
- Speaker identification is off until it is configured (section "Transcription and speakers"). Without it, the
  transcript has no speaker labels and everything else works.
- The "Google" button on the sign-in page only works after the setup in "Sign-in with Google". Signing up with an
  email and a password works without it.

Delete everything:

```bash
docker compose down -v
```

### Addresses

Traefik is the only entry point (T4.36): HTTPS on port 443 (TLS 1.2 at least, TLS 1.3 when the browser supports it),
and port 80 only redirects to HTTPS.

| Address | Service |
| --- | --- |
| https://localhost | Frontend (Vite, with hot reload) |
| https://localhost/api | Backend (FastAPI), including the WebSockets `/api/projects/{id}/progress` and `/api/notifications/ws`; documentation at https://localhost/api/docs |
| https://media.localhost | Signed links to the videos and the waveform (SeaweedFS; GET and HEAD only) |
| https://auth.localhost | Sign-in, sign-up and account pages (Keycloak; only `/realms/` and `/resources/`) |
| http://localhost:8080/admin | Keycloak admin console (outside Traefik) |
| http://localhost:8025 | Mailpit: the emails the app sends in development (nothing leaves the machine) |

In development, `docker-compose.override.yml` (loaded automatically) also publishes the port of each service, on
`127.0.0.1` only: Vite 5173, backend 8000, Postgres 5432, RabbitMQ 5672 and 15672 (interface), SeaweedFS 8333, Ollama
11434, Mailpit 8025 (interface) and 1025 (SMTP). This is what the tests use.

### After switching to HTTPS (or changing `APP_PUBLIC_URL`)

- The values in `.env` override those in `docker-compose.yml`. If your `.env` came from an older `.env.example`, update
  `APP_PUBLIC_URL`, `SESSION_COOKIE_SECURE`, `S3_PUBLIC_ENDPOINT_URL` and `KEYCLOAK_PUBLIC_URL` (or delete those lines).
- Keycloak only replaces `${APP_PUBLIC_URL}` in the realm the first time it imports it. With an older Keycloak
  database, sign-in fails with "Invalid redirect uri" until the realm is imported again. This deletes the users of the
  `synopstudio` realm (`MSYS_NO_PATHCONV=1` is only needed in Git Bash on Windows):

  ```bash
  MSYS_NO_PATHCONV=1 docker compose exec keycloak sh -c 'K=/opt/keycloak/bin/kcadm.sh; $K config credentials --server http://localhost:8080 --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" && $K delete realms/synopstudio'
  docker compose restart keycloak
  ```

  An alternative that deletes all data: `docker compose down -v`.

## Transcription and speakers

Transcription runs in the `speech-worker` with faster-whisper (`large-v3-turbo`, on CPU) and word alignment with
wav2vec2. Speaker identification (pyannote) is off by default. To turn it on:

1. On Hugging Face, accept the conditions of the `pyannote/speaker-diarization-community-1` model and create a read
   token.
2. In `.env`: `DIARIZATION_ENABLED=true` and `HF_TOKEN=<token>`.
3. `docker compose up -d speech-worker`, so the worker reads the new variables.

The token is only needed for the first download: afterwards the model stays in the `speech_models` volume and
`HF_TOKEN` can be left empty. Never commit a real token.

## Sign-in with Google

Sign-in with Google goes through Keycloak and the backend does not change. Google refuses `auth.localhost`, so in
development Keycloak also answers at https://localhost:8443.

1. In the Google Cloud Console, create an OAuth client of type "Web application" with the authorised redirect URI
   `https://localhost:8443/realms/synopstudio/broker/google/endpoint`.
2. In `.env`: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `KEYCLOAK_PUBLIC_URL=https://localhost:8443`.
3. Open https://localhost:8443 once and accept the certificate.
4. Import the realm again (section above): Keycloak only reads these variables when it imports the realm.

On the VM, the redirect URI uses the VM's `KEYCLOAK_PUBLIC_URL`, and Google only accepts it with `localhost` or a
public domain.

## Notification emails

In development, emails go to Mailpit (http://localhost:8025) and nothing leaves the machine. On the VM, SMTP is set in
`.env` (the `SMTP_*` variables, with an example in `.env.example`). With an empty `SMTP_HOST` no email is sent, and the
notifications inside the application keep working.

## Project VM

Without `docker-compose.override.yml`, only Traefik is exposed (80 and 443):

```bash
sh traefik/generate-dev-cert.sh IP:<vm-ip>
docker compose -f docker-compose.yml up -d --build
```

- The VM's `.env` turns on speaker identification (`DIARIZATION_ENABLED=true`) and uses the `ollama-qwen` profile
  (Qwen3 8B).
- Keycloak console (bound to `127.0.0.1:8080` on the VM): `ssh -L 8080:127.0.0.1:8080 <vm>` and open
  http://localhost:8080/admin.
- The `*.localhost` names only work on the machine itself. To connect from another computer, choose names that point to
  the VM (DNS or the `hosts` file of each computer), put them in `.env` (`APP_HOST`, `MEDIA_HOST`, `AUTH_HOST`,
  `APP_PUBLIC_URL`, `S3_PUBLIC_ENDPOINT_URL`, `KEYCLOAK_PUBLIC_URL`) and generate the certificate with them, for example
  `sh traefik/generate-dev-cert.sh DNS:pei.local DNS:media.pei.local DNS:auth.pei.local`. Then import the realm again
  (section above).
- Once the VM has a domain, replace the self-signed certificate with Let's Encrypt: add
  `--certificatesresolvers.le.acme.tlschallenge=true`, `--certificatesresolvers.le.acme.email=<email>` and
  `--certificatesresolvers.le.acme.storage=/letsencrypt/acme.json` to the `traefik` command (with a volume on
  `/letsencrypt`), and the label `traefik.http.routers.<name>.tls.certresolver=le` to each router. Port 443 must be
  open to the Internet.
- The VM still runs the development servers (Vite, `uvicorn --reload`, mounted folders); a production image is left for
  another task.

## Tests

The backend tests run in Docker (no Python or ffmpeg needed on the host), with the supporting services running:

```bash
docker compose up -d postgres rabbitmq seaweedfs mailpit
docker compose build backend
docker compose run --rm -l traefik.enable=false -e TEST_DATABASE_URL=postgresql+psycopg2://pei:pei@postgres:5432/pei_test -e TEST_RABBITMQ_URL=amqp://pei:pei@rabbitmq:5672/ -e TEST_S3_ENDPOINT_URL=http://seaweedfs:8333 -e TEST_SMTP_HOST=mailpit -e TEST_MAILPIT_URL=http://mailpit:8025 backend sh -c "pip install -q --root-user-action=ignore -r requirements-dev.txt && timeout 600 python -m pytest -q -p no:cacheprovider --ignore=tests/test_download.py"
```

Frontend (type check, build and lint):

```bash
docker compose run --rm --no-deps frontend sh -c "npm run build && npm run lint"
```

The same tests run in CI on every pull request. The commands for the separate tests (YouTube download, real model, real
diarization) are in `AGENTS.md`, section "Commands".

## LLM (Ollama)

The LLM layer (`backend/app/services/llm/`) talks to an Ollama server or to an OpenAI-compatible server (vLLM,
llama.cpp, LM Studio). The provider and the model are chosen by configuration only: profiles in
`backend/app/core/llm.toml` and the `LLM_*` variables (see `.env.example`). Precedence: environment variable > profile >
default value in `config.py`.

| Profile | Provider | Model | Use |
| --- | --- | --- | --- |
| `ollama-qwen` (default) | Ollama | `qwen3:8b` | Project VM |
| `ollama-small` | Ollama | `qwen3:1.7b` | Laptops |
| `openai-compatible` | OpenAI-compatible | `Qwen/Qwen3-8B` | vLLM or another server; needs `LLM_API_KEY` |

To use an external model with an API key on an OpenAI-compatible service, set `LLM_PROFILE=openai-compatible`,
`LLM_BASE_URL=<API address>`, `LLM_MODEL=<model>` and `LLM_API_KEY=<key>` in `.env`, and restart the `clip-worker`. It
has been tested with Qwen3.8 27B. With an external API, the transcript text is sent to the provider: it is personal data
(GDPR), which is why the MVP uses the local model.

The `ollama` service of `docker-compose.yml` runs Ollama in a container. The `ollama-*` profiles already point to it
(`http://ollama:11434`), so on laptops `.env` only needs `LLM_PROFILE=ollama-small`. The model is downloaded once per
machine and stays in the `ollama_models` volume (`docker compose down -v` deletes it too):

    docker compose exec ollama ollama pull qwen3:1.7b   # laptop
    docker compose exec ollama ollama pull qwen3:8b     # VM

To use Ollama on the host instead of the container (for example on macOS, where the container does not use the GPU),
start with `docker compose up --scale ollama=0` (port 11434 is already taken by the host's Ollama) and follow these
steps:

1. Install Ollama: https://ollama.com/download
2. Download the profile's model: `ollama pull qwen3:1.7b` (laptop) or `ollama pull qwen3:8b` (VM).
3. Connect the containers to the host's Ollama (`docker info` shows which of the two cases is yours):
   - Docker Desktop (Linux, macOS or Windows): `host.docker.internal` already reaches Ollama on `127.0.0.1`; nothing
     needs to change.
   - Docker Engine on Linux, without Docker Desktop: Ollama must listen on `0.0.0.0` (`sudo systemctl edit ollama`, add
     `Environment="OLLAMA_HOST=0.0.0.0"` in the `[Service]` section and `sudo systemctl restart ollama`) and the
     container needs `--add-host=host.docker.internal:host-gateway` (or `extra_hosts` in the compose file). Port 11434
     is then open on the local network: use it only on trusted networks or block the port in the firewall.
4. In the containers: `LLM_PROFILE=ollama-small` and `LLM_BASE_URL=http://host.docker.internal:11434`.

Optional test with the real model (marker `llm`; never runs in CI). The `app-backend` image is the one that
`docker compose build backend` creates from the `app` folder. With Docker Engine on Linux, add
`--add-host=host.docker.internal:host-gateway`:

```bash
docker run --rm -v "$PWD/backend:/app" -w /app -e PYTHONDONTWRITEBYTECODE=1 -e TEST_LLM_PROFILE=ollama-small -e LLM_BASE_URL=http://host.docker.internal:11434 app-backend sh -c "pip install -q --root-user-action=ignore -r requirements-dev.txt && python -m pytest -q -p no:cacheprovider -m llm tests/test_llm_real.py"
```

Each LLM call writes one INFO line (prompt and version, model, attempts, seconds, tokens). The texts of the prompts and
the replies contain the transcript (personal data) and only appear with `LLM_LOG_CONTENT=true` and the logger at DEBUG
(`LOG_LEVEL=DEBUG`); use this only with the test lecture.

## Evaluation dataset

The reference dataset for the AI evaluation lives in the team's shared folder, never in git: three recordings with
documented permission (a lecture, a debate, a conference), 5 minutes of each transcribed by hand with who speaks when,
and 5 good clips per recording. The format, the transcription rules and what counts as a good clip are in
`docs/evaluation-dataset.md`; the model to copy is `backend/tests/data/evaluation/example_annotation.json`.

After annotating, validate the annotations from `backend/` with the virtual environment active. The test also checks
that each file is named after the recording's `id` and that its permission document exists in the `permissions/`
folder:

```bash
EVALUATION_DATASET_DIR=<shared folder>/evaluation-dataset/annotations python -m pytest tests/test_evaluation_dataset.py
```
