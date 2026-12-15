# SynopStudio – Architecture

> Sources: MS2 architecture diagram (`SynopStudio_developmentdiagram`), MS2 Elaboration report (FR02 pipeline, NFRs), MS3 report §1.2 (component licence audit), domain model (`SynopStudio_DomainModel`).
> This document describes the target design. Parts already in the MVP say **Built**; the others are still planned.

## 1. Overview

SynopStudio is a web application that turns long recordings (lectures, seminars, political debates, streams) into short clips for social media. A user uploads a video and optional context documents; an asynchronous AI pipeline transcribes, identifies speakers, segments by topic and proposes clips; the user reviews and edits them through a synchronized transcript, explicitly approves them, and exports them.

Core architectural principles (from the requirements):

- **Asynchronous processing.** Long jobs never block the API. The backend publishes jobs to a message broker and workers consume them.
- **Modular, replaceable components.** Transcription, LLM, captioning and reframing can be replaced independently (at least 5 deployable modules).
- **Open models, no provider lock-in.** LLM modules are open and swappable across at least 2 providers through configuration only.
- **Documented API.** At least 95% of endpoints documented with OpenAPI 3.x.
- **Traceability.** Every clip, caption and AI decision can be traced back to the original recording and logged.

## 2. Components

```
Browser (React)
   │  HTTPS (TLS 1.2+, 1.3 preferred; HTTP :80 redirects)
Reverse proxy (Traefik) ──auth.<host>──► Identity provider (Keycloak)
   │  <host>/        → Frontend                 ▲ OpenID Connect sign-in (internal URL)
   │  <host>/api     → Backend                  │
   │  media.<host>   → Object storage (signed links, read-only)
   │  REST · WebSocket                          │
Backend (FastAPI) ──────────────────────────────┘
   │  ├─ REST routers (API)
   │  ├─ WebSockets (progress events to the UI)
   │  └─ Business logic: Projects · Media and Upload · Transcripts · Segments · Clips · Editing
   │
   ├── PostgreSQL (relational data)
   ├── Object storage, S3-compatible (SeaweedFS): videos, audio, proxies, clips
   │
   └── AMQP ⇄ Message broker (RabbitMQ) ⇄ Workers
                                            ├─ Ingestion (ingestion-worker)
                                            ├─ Audio and Speech (speech-worker)
                                            ├─ AI and Summarization, with highlight scoring (clip-worker) ⇄ LLM server (Ollama or an OpenAI-compatible API)
                                            ├─ Video Rendering and Reframing (render-worker)
                                            └─ Document Parsing (planned)
                                            (workers read/write object storage directly)

External APIs ──events and data──► Backend
   (Email · Video sources · AI models)
```

| Component | Technology | Responsibility |
| --- | --- | --- |
| Frontend | React | Web interface: projects, transcript editor, timeline, clip review, export |
| Reverse proxy | Traefik | Single entry point over HTTPS: frontend, API and WebSocket on one origin, signed media links and the identity provider's sign-in pages on their own hosts (§2.1) |
| Identity provider | Keycloak | Accounts, sign-in with a password or Google, password policy and lockout. The backend signs users in through OpenID Connect and keeps its own session cookie |
| Backend | FastAPI (Python) | REST API, WebSocket notifications, business logic, publishing jobs and consuming results |
| Message broker | RabbitMQ (AMQP) | Job queue between backend and workers; workers publish results back |
| Workers | Python services | Long-running media and AI processing (see §3) |
| LLM server | Ollama (Qwen3 8B on the VM) or any OpenAI-compatible API | Serves the language model to the clip worker; chosen by configuration only (`backend/app/core/llm.toml`, `LLM_*`) |
| Relational database | PostgreSQL | Projects, metadata, transcripts, segments, clips, audit records |
| Object storage | SeaweedFS (S3 API) | Raw media, normalized audio, proxy videos, keyframes, rendered clips |
| External APIs | — | Email notifications (SMTP), video sources (YouTube, Vimeo), external AI models through an OpenAI-compatible API (optional) |

### 2.1 Entry point (Traefik)

Traefik (`traefik:v3.7.20`, T4.36) is the only service published outside development. Routes come from Docker labels
in `docker-compose.yml`; TLS settings from `traefik/dynamic/tls.yml`. The dashboard is off.

| Browser address | Goes to | Notes |
| --- | --- | --- |
| `https://<APP_HOST>/` | Frontend (Vite dev server) | Hot reload through 443 (`HMR_CLIENT_PORT`) |
| `https://<APP_HOST>/api/...` | Backend | `/api` stripped by Traefik; uvicorn's `UVICORN_ROOT_PATH=/api` keeps `/api/docs` working; includes the progress WebSocket |
| `https://<MEDIA_HOST>/...` | SeaweedFS S3 API | GET and HEAD only: the browser reads signed links (`S3_PUBLIC_ENDPOINT_URL`); writes stay inside the Docker network |
| `https://<AUTH_HOST>/realms/`, `/resources/` | Keycloak | Sign-in, sign-up and account pages; the admin console stays on `127.0.0.1:8080` |

- **TLS:** minimum TLS 1.2 with ECDHE-AEAD suites; TLS 1.3 is negotiated whenever the browser supports it. Port 80 only
  redirects to HTTPS. Local development and the project VM use a self-signed certificate (`traefik/generate-dev-cert.sh`,
  kept out of git); Let's Encrypt replaces it once the VM has a domain (README).
- **One origin:** the frontend and the API share `https://<APP_HOST>`, so the session cookie (`Secure`, `HttpOnly`,
  `SameSite=Lax`) needs no CORS.
- **Forwarded headers:** Traefik has a fixed address on the `synopstudio` network (`TRAEFIK_IP`). uvicorn
  (`FORWARDED_ALLOW_IPS`) and Keycloak (`KC_PROXY_TRUSTED_ADDRESSES`) trust `X-Forwarded-*` from that address only, so
  sessions and sign-in events store the client's IP; Traefik drops forwarded headers that clients send.
- **Limits:** Traefik's read timeout is raised to 600 s (`TRAEFIK_READ_TIMEOUT`) so 8 MB upload chunks on slow links
  are not cut; Traefik sets no body size limit.
- **Development vs. VM:** `docker-compose.override.yml`, loaded automatically in development, also publishes each
  service's port on `127.0.0.1`. The VM runs `docker compose -f docker-compose.yml`, which publishes only 80 and 443.

### Backend business-logic modules

| Module | Main data (database models) | Related requirements |
| --- | --- | --- |
| Projects | Project, ProjectDocument | FR01, FR03 |
| Media and Upload | MediaAsset, AudioTrack, UploadSession | FR02 |
| Transcripts | Transcript, TranscriptSegment, TranscriptWord, TranscriptSpeaker | FR04, FR05, FR13 |
| Segments | Topic | FR07 |
| Clips | Clip, ClipRender | FR09–FR11, FR15–FR17, FR19 |
| Jobs | Job | FR02 outputs, NFR Performance |
| Audit | AuditLog | FR18 |
| Accounts and notifications | User, AuthSession, Notification | MS3 §1.1, §1.4 |

## 3. Workers and libraries

Each worker is a service in `docker-compose.yml`, built from the backend image. FFmpeg is used through PyAV, which bundles the FFmpeg libraries, and yt-dlp through its Python API; the `ffmpeg`, `ffprobe` and `yt-dlp` executables are never called directly.

| Worker | Job | Libraries / models |
| --- | --- | --- |
| Ingestion (`ingestion-worker`) | Fetch or assemble the source, inspect it, extract audio, create proxy, waveform and keyframes | PyAV (FFmpeg libraries), yt-dlp Python API (authorised link import only) |
| Audio and Speech (`speech-worker`) | Word-level transcription, word alignment and speaker diarization | faster-whisper `large-v3-turbo` (CTranslate2, int8 on CPU), wav2vec2 alignment (Portuguese model), pyannote `speaker-diarization-community-1` when `DIARIZATION_ENABLED=true` |
| AI and Summarization (`clip-worker`) | Topic segmentation, subject criterion, clip candidates with rationale, validation, rating and ranking (highlight scoring, T4.15) | LangChain behind `LLMProvider`; Qwen3 8B on Ollama (VM), Qwen3 1.7B (laptops) or any OpenAI-compatible server |
| Video Rendering and Reframing (`render-worker`) | Cut approved clips into 16:9 and 9:16 MP4 (centre crop) with subtitles burned in the project's caption style. Reframing that follows the speaker and effects are planned | PyAV (FFmpeg libraries), Pillow (subtitle text) |
| Document Parsing | Planned: extract text, headings and acronyms from context documents and build the project lexicon | pypdf, python-pptx, python-docx |

## 4. Main processing flow

1. **Create project (FR01).** User registers title, authorship, speakers, date, licence and copyright notice. The pipeline cannot start without a valid licence and authorship confirmation.
2. **Ingest video (FR02).**
   - Direct upload: client checks extension and MIME type; chunked multipart upload to staging object storage.
   - Authorised link: backend validates the URL and access; the Ingestion worker fetches audio and video (up to 1080p) straight to storage. Only for videos the creator owns or is authorised to use, in line with the source platform's terms.
   - Optional start/end timecodes for partial ingestion.
   - Inspection with PyAV: headers, corrupted packets, variable frame rate, at least one audio track. Failures set project status to `Ingestion Failed` with error details.
   - Audio normalized to 16 kHz, 16-bit mono PCM WAV; waveform and volume profile generated.
   - Lightweight proxy (e.g. 720p H.264) and keyframe index for browser playback.
   - Technical metadata saved; an event triggers transcription.
   - Progress messages pushed to the UI ("Downloading from URL", "Extracting Audio").
   - The user can cancel a running ingestion: the backend marks the job cancelled and broadcasts it to the workers; the Ingestion worker stops at its next progress report and removes the job's files.
3. **Parse context documents (FR03).** PDF, PPTX, DOCX, TXT → keyword and entity lexicon per project. **Built:** the API accepts and stores the documents (`/projects/{id}/documents`). Text extraction and the lexicon are planned, and the project form does not send the files yet.
4. **Transcribe and diarize (FR04, FR05).** Word- and sentence-level timestamps; default European Portuguese, extensible to other languages; acoustic context profile tags. **Built** (T4.7, T4.8): Portuguese transcription with aligned word times and speaker diarization. The project's language is not passed to the transcription yet, and acoustic profile tags are not used.
5. **Refine terminology (FR06).** Low-confidence words compared against the project lexicon. Planned.
6. **Segment and index (FR07, FR08).** Topics, scenes and interventions; natural-language semantic search. **Built:** topic segmentation inside clip generation (T4.12), not shown to the user yet. Search is planned.
7. **Propose clips (FR09–FR11).** User sets duration, theme, audience and format; AI proposes clips prioritising rigor and completeness, each with a rationale, exact source intervals and context-loss warnings. **Built** (T4.13–T4.16): with a subject, a criterion of what counts is written once and candidates and clips rated below it are dropped. The format chosen does not change the render, which always produces both.
8. **Review and edit (FR12–FR15).** Transcript-based editing, confidence highlighting, reframing, mandatory explicit approval. **Built:** word and speaker-name corrections (T4.9, T4.10), low-confidence words underlined, approve and reject on the proposals page. The clip editor (T4.19) and reframing beyond the centre crop are planned.
9. **Generate metadata and render (FR16, FR17).** AI titles on every proposal; AI descriptions and tags are planned (T4.23); rendering with captions and effects. The render is requested per approved clip (`POST /projects/{id}/clips/{clip_id}/render`); the worker cuts the exact source intervals, padded by up to 0.1 s of silence, into a 16:9 and a 9:16 MP4 stored in object storage. A clip that stops being approved loses its files. When the project has a caption style, the job carries the clip's subtitle cues and the worker burns them into both files (T4.22); the text is the transcript at render time.
10. **Export (FR19).** Social-media presets, batch download, separate subtitle files (WebVTT), publishing metadata. Built so far (T4.24): `GET /projects/{id}/clips/{clip_id}/export` gives signed, temporary links to the two MP4 files of an approved, rendered clip, its WebVTT subtitles and its `metadata.json` (source intervals, AI marking, approval, licence); the text files are written next to the MP4 files and removed with them. The export page shows the political advertising and electoral period notice (MS3 §1.3.3). Each export also has the clip's WebVTT subtitles (T4.22): the transcript word for word, timed from the start of the clip, with line and cue lengths set in `config.py`; the app's player shows them from `GET /projects/{id}/clips/{clip_id}/subtitles` over the files without burned-in subtitles. Social-media presets and batch download are still to do.
11. **Audit (FR18).** Every AI recommendation and user change is logged throughout. The project history page shows the log to its owner (T4.25).

## 5. Cross-cutting constraints

| Area | Constraint | Source |
| --- | --- | --- |
| Performance | UI actions < 200 ms; job submission < 5 s; 1 h recording → publishable clips in ≤ 15 min; videos up to 4 h | NFR Performance |
| Accuracy | Word timestamps and clip traceability ±100 ms; diarization ≥ 90% for up to 6 speakers | NFR Accuracy |
| Security | TLS 1.3 in transit (Traefik: TLS 1.2 minimum, 1.3 preferred); AES-256 at rest; licence confirmation on 100% of projects | NFR Security |
| Audit | Audit logs kept ≥ 12 months; rationale and source references for 100% of AI decisions | NFR Security; MS3 §1.4.3 |
| Data deletion | Deleting a project or account removes videos, documents, transcripts and clips; only billing and licence/editorial audit records remain (12 months) | MS3 §1.4.3 |
| AI transparency | AI-generated text labelled and marked in a machine-readable way (C2PA under evaluation) | MS3 §1.3.1, §1.3.4 |
| Licensing | Project released under Apache-2.0; no code copied from SupoClip (AGPL-3.0), used only as a design reference | MS3 §1.2 |

## 6. Open points (to confirm with the team)

- GPU requirements for workers. Transcription and the LLM run on CPU on the project VM; a GPU would shorten both.
- Jobs are not retried automatically: a job that fails or goes silent ends as failed (error code `timeout` for silence) and the user submits it again. Queue names and message formats of all four workers are in `backend/app/core/config.py` and `backend/app/schemas/job.py`.
- AES-256 at rest (NFR Security) covers the media and the transcript files in SeaweedFS. The encryption keys stay in the same volume as the data, PostgreSQL (which also holds the transcript words) is not encrypted, and the files of a running job are not encrypted.
- Signed media links (MS3 §1.1.6) are only given to the project's owner, but anyone holding a link can use it until it expires (`S3_SIGNED_URL_TTL_SECONDS`).
- A domain for the project VM, so Traefik can use a Let's Encrypt certificate instead of the self-signed one.
- The VM still runs the development servers (Vite, `uvicorn --reload`, bind mounts, Keycloak `start-dev`); a production build is not defined yet.
- The waveform is read with a plain `fetch()` from the media host; any request that needs a CORS preflight is refused, since the media router only allows GET and HEAD.
- Rendering ignores rotation metadata (phone videos), as the proxy does, and copies the whole original to the worker for each render (several GB for a 4 h video).
