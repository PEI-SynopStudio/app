from __future__ import annotations
import os
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple

# --- Defaults for environment-dependent settings ---
DEFAULT_MEDIA_ROOT = "/data/media"
DEFAULT_RABBITMQ_URL = "amqp://pei:pei@rabbitmq:5672/"
DEFAULT_S3_ENDPOINT_URL = "http://seaweedfs:8333"
DEFAULT_S3_ACCESS_KEY = "pei"
DEFAULT_S3_SECRET_KEY = "pei"
DEFAULT_S3_BUCKET = "synopstudio-media"

# The address browsers use; signatures cover the host, so it cannot be the internal service name.
DEFAULT_S3_PUBLIC_ENDPOINT_URL = "http://localhost:8333"
DEFAULT_S3_SIGNED_URL_TTL_SECONDS = 3600
DEFAULT_ALLOWED_SOURCE_DOMAINS = "youtube.com,youtu.be,vimeo.com"
DEFAULT_ALLOWED_EXTENSIONS = "mp4,mov,mkv,webm,avi"
DEFAULT_ALLOWED_VIDEO_CODECS = "h264,hevc,vp9,av1"
DEFAULT_ALLOWED_AUDIO_CODECS = "aac,mp3,opus,pcm_s16le,pcm_s24le,pcm_s32le,pcm_f32le"
DEFAULT_MAX_DURATION_SECONDS = 4 * 3600
DEFAULT_MAX_UPLOAD_BYTES = 20 * 1024**3
DEFAULT_UPLOAD_CHUNK_SIZE_BYTES = 8 * 1024**2
DEFAULT_UPLOAD_SESSION_TTL_SECONDS = 7 * 24 * 3600
DEFAULT_SWEEP_INTERVAL_SECONDS = 60
DEFAULT_JOB_STALLED_AFTER_SECONDS = 30 * 60
# A download of a time range reports no progress, and a 4 h range can take as long as the video itself.
DEFAULT_JOB_DOWNLOAD_STALLED_AFTER_SECONDS = 5 * 3600
DEFAULT_JOB_QUEUED_STALLED_AFTER_SECONDS = 6 * 3600


# Supporting documents (FR03): the formats the requirement names, and the limits of the New Project form.
DEFAULT_ALLOWED_DOCUMENT_EXTENSIONS = "pdf,pptx,docx,txt"
DEFAULT_MAX_DOCUMENT_BYTES = 50 * 1024**2
DEFAULT_MAX_DOCUMENTS_PER_PROJECT = 10

DEFAULT_LOG_LEVEL = "INFO"
LIST_SEPARATOR = ","
DEFAULT_WHISPER_MODEL = "large-v3-turbo"
DEFAULT_WHISPER_DEVICE = "cpu"
DEFAULT_WHISPER_COMPUTE_TYPE = "int8"
DEFAULT_SPEECH_CPU_THREADS = 4
DEFAULT_SPEECH_MODELS_DIR = "/data/models"
# Words the speech model was less sure of than this are underlined in the transcript panel (FR13).
DEFAULT_LOW_CONFIDENCE_THRESHOLD = 0.5
DEFAULT_LANGUAGE = "pt"
DEFAULT_DATABASE_URL = "postgresql+psycopg2://pei:pei@postgres:5432/pei"
DEFAULT_DATABASE_ECHO = "false"
ENV_TRUE_VALUE = "true"
# A session in use renews itself after half of this, so it never expires while the user waits (WCAG 2.2.1).
DEFAULT_SESSION_TTL_SECONDS = 7 * 24 * 3600
# Local development runs over plain HTTP; behind TLS, set SESSION_COOKIE_SECURE=true.
DEFAULT_SESSION_COOKIE_SECURE = "false"

DEFAULT_KEYCLOAK_PUBLIC_URL = "http://localhost:8080"
DEFAULT_KEYCLOAK_INTERNAL_URL = "http://keycloak:8080"
DEFAULT_KEYCLOAK_REALM = "synopstudio"
DEFAULT_KEYCLOAK_CLIENT_ID = "synopstudio-backend"
DEFAULT_KEYCLOAK_CLIENT_SECRET = "pei-dev-client-secret"
DEFAULT_APP_PUBLIC_URL = "http://localhost:5173"
DEFAULT_API_PUBLIC_PATH = "/api"
DEFAULT_IDP_TIMEOUT_SECONDS = 10
DEFAULT_LOGIN_REQUEST_TTL_SECONDS = 10 * 60
DEFAULT_REAUTH_MAX_AGE_SECONDS = 5 * 60
# SMTP of the notification emails (T4.39); without SMTP_HOST no email is sent.
DEFAULT_SMTP_PORT = 587
DEFAULT_SMTP_STARTTLS = "true"
DEFAULT_SMTP_FROM = "SynopStudio <no-reply@localhost>"
DEFAULT_SMTP_TIMEOUT_SECONDS = 10

# --- Storage layout ---
PROJECTS_DIR = "projects"

# --- Object storage: SeaweedFS through its S3 API (architecture §2) ---
S3_SERVICE_NAME = "s3"
S3_REGION = "us-east-1"  # SeaweedFS ignores it, but request signatures need one
S3_SIGNATURE_VERSION = "s3v4"
S3_ADDRESSING_STYLE = "path"
S3_RETRY_MODE = "standard"
# SeaweedFS can report itself healthy a few seconds before its filer and volumes are ready.
S3_MAX_ATTEMPTS = 10
S3_KEY_SEPARATOR = "/"
S3_BUCKET_EXISTS_CODES = ("BucketAlreadyOwnedByYou", "BucketAlreadyExists")
S3_NO_SUCH_UPLOAD_CODE = "NoSuchUpload"
S3_FIRST_PART_NUMBER = 1  # the chunks are numbered from 0, the parts of a multipart upload from 1
# Limits of the S3 API: every part except the last must reach the minimum, or joining them fails.
S3_MIN_PART_SIZE_BYTES = 5 * 1024**2
S3_MAX_PARTS = 10000
ERROR_S3_CHUNK_PLAN = (
    "UPLOAD_CHUNK_SIZE_BYTES={size} does not fit the S3 limits: at least {minimum} bytes and at most {parts} chunks per upload."
)
ERROR_S3_CHUNKED_UPLOAD_FAILED = "Could not handle the chunked upload of {key!r}."
ERROR_S3_GET_FAILED = "Could not read the object {key!r}."
ERROR_S3_BUCKET_FAILED = "Could not create the object storage bucket {bucket!r}."
ERROR_S3_PUT_FAILED = "Could not store the object {key!r}."
ERROR_S3_DELETE_FAILED = "Could not delete the object {key!r}."
ERROR_S3_DELETE_PROJECT_FAILED = "Could not delete the objects of project {project_id}."
ERROR_STORAGE_UNAVAILABLE = "The storage service is unavailable; please try again."
LOG_STORAGE_UNAVAILABLE = "Object storage request failed"
ERROR_MEDIA_NOT_READY = "Project {project_id} has no finished video yet."
PROXY_CONTENT_TYPE = "video/mp4"
WAVEFORM_CONTENT_TYPE = "application/json"

# --- Error messages ---
ERROR_INVALID_PROJECT_ID = "Invalid project ID: {project_id!r}"
ERROR_PROJECT_NOT_FOUND = "Project not found: {project_id}"
ERROR_PROJECT_BUSY = "Project {project_id} cannot be deleted while a job is running."
ERROR_LICENCE_NOT_CONFIRMED = (
    "Ingestion refused: the project licence and authorship must be confirmed first."
)
ERROR_NOT_AUTHENTICATED = "Sign in to continue."
ERROR_ACCOUNT_BUSY = "The account cannot be deleted while an ingestion is running in one of its projects."
ERROR_IDENTITY_PROVIDER_UNAVAILABLE = "The sign-in service is unavailable; please try again."
LOG_IDENTITY_PROVIDER_UNAVAILABLE = "Identity provider request failed"
LOG_IDENTITY_PROVIDER_LOGOUT_FAILED = "Could not end the identity provider session"
LOG_LOGIN_REJECTED = "Sign-in rejected: %s"

# --- Project documents ---
JSON_DUMP_MODE = "json"
PROJECT_TITLE_MIN_LENGTH = 1
PROJECT_TITLE_MAX_LENGTH = 300
PROJECT_FIELD_MIN_LENGTH = 1
PROJECT_MIN_SPEAKERS = 1


PROJECT_DESCRIPTION_MAX_LENGTH = 2000
PROJECT_LIST_MIN_LIMIT = 1
PROJECT_LIST_DEFAULT_LIMIT = 50
PROJECT_LIST_MAX_LIMIT = 100
PROJECT_LIST_MIN_OFFSET = 0
# Fields a PATCH may set to null (description: no prompt; caption_style: no subtitles).
PROJECT_NULLABLE_FIELDS = ("description", "caption_style")
ERROR_FIELD_NOT_NULLABLE = "{field} cannot be null."

# --- Clips (FR10, FR11, FR12; US18, US21) ---
ERROR_INVALID_CLIP_ID = "Invalid clip ID: {clip_id!r}"
ERROR_CLIP_NOT_FOUND = "Clip not found: {clip_id}"

# --- Supporting documents (FR03, US08) ---
DOCUMENT_KEY_FORMAT = "documents/{document_id}.{extension}"
FILE_TYPE_MAX_LENGTH = 16
ERROR_INVALID_DOCUMENT_ID = "Invalid document ID: {document_id!r}"
ERROR_DOCUMENT_NOT_FOUND = "Document not found: {document_id}"
ERROR_DOCUMENT_NAME = "File rejected: the file name must have between {minimum} and {maximum} characters."
ERROR_DOCUMENT_LIMIT = "File rejected: a project can have at most {limit} supporting documents."

# --- API ---
APP_TITLE = "PEI API"
# Only the application's own loggers ("app.*"); uvicorn and the media libraries keep their settings.
APP_LOGGER_NAME = "app"
LOG_FORMAT = "%(levelname)s:     %(name)s - %(message)s"
HEALTH_ROUTE = "/health"
HEALTH_OK = "ok"
ROUTE_ROOT = ""

PROJECTS_ROUTE_PREFIX = "/projects"
PROJECTS_ROUTE_TAG = "projects"
PROJECT_ID_ROUTE = "/{project_id}"

INGESTION_ROUTE_TAG = "ingestion"
URL_INGESTION_ROUTE = "/{project_id}/ingestions/url"
INGESTION_STATUS_ROUTE = "/{project_id}/ingestion"

MEDIA_ROUTE = "/{project_id}/media"
URL_MAX_LENGTH = 2048
TIMECODE_MAX_LENGTH = 16

ERROR_INGESTION_NOT_STARTED = "No ingestion has been started for project {project_id}."

UPLOADS_ROUTE = "/{project_id}/uploads"
UPLOAD_ROUTE = "/{project_id}/uploads/{upload_id}"
UPLOAD_CHUNK_ROUTE = "/{project_id}/uploads/{upload_id}/chunks/{index}"
UPLOAD_COMPLETE_ROUTE = "/{project_id}/uploads/{upload_id}/complete"

JOBS_ROUTE_TAG = "jobs"
PROJECT_JOB_ROUTE = "/{project_id}/jobs"
JOB_ROUTE = "/{project_id}/jobs/{job_id}"
JOB_CANCEL_ROUTE= "/{project_id}/jobs/{job_id}/cancel"
PROGRESS_WS_ROUTE = "/{project_id}/progress"
TRANSCRIPTS_ROUTE_TAG = "transcripts"
TRANSCRIPT_ROUTE = "/{project_id}/transcript"
TRANSCRIPTION_ROUTE = "/{project_id}/transcription"
ERROR_TRANSCRIPT_NOT_FOUND = "Project {project_id} has no transcript yet."
ERROR_TRANSCRIPT_RANGE = "end must be after start."
ERROR_TRANSCRIPT_ALREADY_EXISTS = "The video of project {project_id} is already transcribed."

CLIPS_ROUTE_TAG = "clips"
CLIPS_ROUTE = "/{project_id}/clips"
CLIP_ROUTE = "/{project_id}/clips/{clip_id}"
TOPICS_ROUTE = "/{project_id}/topics"

DOCUMENTS_ROUTE_TAG = "documents"
DOCUMENTS_ROUTE = "/{project_id}/documents"
DOCUMENT_ROUTE = "/{project_id}/documents/{document_id}"

AUDIT_ROUTE_TAG = "audit"
AUDIT_ROUTE = "/{project_id}/audit"


# Application close codes start at 4000; 4404 mirrors the HTTP 404.
WS_CLOSE_PROJECT_NOT_FOUND = 4404
WS_CLOSE_NOT_AUTHENTICATED = 4401
AUTH_ROUTE_PREFIX = "/auth"
AUTH_ROUTE_TAG = "auth"
REGISTER_ROUTE = "/register"
LOGIN_ROUTE = "/login"
LOGOUT_ROUTE = "/logout"
LOGOUT_ALL_ROUTE = "/logout-all"
ME_ROUTE = "/me"
CALLBACK_ROUTE = "/callback"
ACCOUNT_ROUTE = "/account"
USER_AGENT_HEADER = "user-agent"
SESSION_COOKIE_NAME = "synopstudio_session"
LOGIN_COOKIE_NAME = "synopstudio_login"
SESSION_COOKIE_PATH = "/"
# Lax: the cookie is not sent with requests that other sites start (forms, scripts, images).
SESSION_COOKIE_SAMESITE = "lax"
ASGI_WEBSOCKET_DISCONNECT = "websocket.disconnect"
PROGRESS_QUEUE_SIZE = 1
FILE_NAME_MIN_LENGTH = 1
FILE_NAME_MAX_LENGTH = 255
CONTROL_CHARACTER_CATEGORY = "Cc"  # Unicode category of NUL, line breaks, tabs and terminal escapes
CONTENT_TYPE_MAX_LENGTH = 100


# --- Ingestion pipeline: per-project file layout ---
SOURCE_DIR = "source"
AUDIO_DIR = "audio"
PROXY_DIR = "proxy"
ANALYSIS_DIR = "analysis"
DOWNLOAD_FILE = "original.mp4"
AUDIO_FILE = "audio.wav"
PROXY_FILE = "proxy.mp4"
WAVEFORM_FILE = "waveform.json"
KEYFRAMES_FILE = "keyframes.json"
ERROR_INVALID_STAGED_FILE = "Invalid staged file name: {name!r}"
CUT_FILE_PREFIX = "cut-"
ERROR_CUT_FAILED = "Failed to cut the requested time range: {details}"
ERROR_INTERNAL = "Unexpected error during ingestion; see the worker logs."
LOG_INGESTION_FAILED = "Ingestion failed for project %s"
LOG_UPLOAD_DISCARD_FAILED = "Could not discard the rejected upload of project %s"
LOG_INGESTION_CANCELLED = "Ingestion job %s cancelled; its working files were removed"

# --- Job dispatch and events ---
MEDIA_INGESTED_EVENT = "media.ingested"
ERROR_INGESTION_ALREADY_RUNNING = "An ingestion is already running for project {project_id}."
ERROR_TRANSCRIPTION_ALREADY_RUNNING = "A transcription is already running for project {project_id}."
ERROR_INGESTION_DURING_TRANSCRIPTION = "The video of project {project_id} cannot be replaced while it is being transcribed."
LOG_JOB_DISPATCH_FAILED = "Job %s could not be dispatched"
LOG_JOB_CANCEL_NOT_SENT = "Cancellation of job %s could not be sent to the workers; the job stays cancelled"
ERROR_JOB_DISPATCH_FAILED = "The job could not be queued; please try again."
ERROR_JOB_CANCEL_NOT_SENT = "The cancellation could not be sent to the workers."

# --- RabbitMQ: one durable queue per job type, bound to the jobs exchange (architecture §2) ---
JOBS_EXCHANGE = "jobs"
JOBS_QUEUE_FORMAT = "jobs.{job_type}"
JOB_EVENTS_EXCHANGE = "job_events"
JOB_EVENTS_QUEUE = "jobs.events"
JOB_EVENTS_ROUTING_KEY = "job.update"
DEAD_LETTER_EXCHANGE = "jobs.dlx"
DEAD_LETTER_QUEUE = "jobs.dlq"
DEAD_LETTER_EXCHANGE_ARG = "x-dead-letter-exchange"
QUEUE_MAX_LENGTH_ARG = "x-max-length"
QUEUE_MESSAGE_TTL_ARG = "x-message-ttl"
DEAD_LETTER_MAX_LENGTH = 1000
DEAD_LETTER_TTL_MS = 7*24*3600*1000
MEDIA_EVENTS_EXCHANGE = "media_events"
MEDIA_INGESTED_QUEUE = "media.ingested"
TRANSCRIPT_READY_EVENT = "transcript.ready"
TRANSCRIPT_READY_QUEUE = "transcript.ready"
# Fanout: every worker hears every cancellation and stops the job if it is the one it runs or still has queued.
JOB_CANCELLATIONS_EXCHANGE = "job_cancellations"
# A fanout exchange ignores the routing key; aio-pika still needs one.
FANOUT_ROUTING_KEY = ""
EVENT_CONSUMER_PREFETCH = 1
EVENT_CONSUMER_RETRY_SECONDS = 5.0
LOG_EVENT_CONSUMER_UNAVAILABLE = "Job event consumer cannot reach the broker or the database, retrying: %s"
LOG_EVENT_INVALID = "Invalid job event discarded: %s"
LOG_EVENT_UNKNOWN_JOB = "Event for unknown job %s discarded"
LOG_EVENT_NOT_APPLIED = "Event of job %s could not be applied"
LOG_MEDIA_EVENT_INVALID = "Invalid media event discarded: %s"
LOG_TRIGGER_UNAVAILABLE = "Transcription trigger cannot reach the broker or the database, retrying: %s"
LOG_TRANSCRIPTION_ALREADY_REQUESTED = "Transcription of ingestion job %s already requested; event ignored"
LOG_TRANSCRIPTION_NOT_STARTED = "Transcription of ingestion job %s not started: %s"
LOG_TRANSCRIPTION_NO_VIDEO = "Ingestion job %s has no video left to transcribe; event ignored"
LOG_TRIGGER_FAILED = "Media event of ingestion job %s could not be handled"
ERROR_JOB_STALLED = "The job stopped reporting progress; please submit it again."
LOG_SWEEP_DONE = (
    "Sweep closed %d stalled job(s), %d abandoned upload(s), %d expired session(s), %d expired audit entry(ies)"
)
ERROR_JOB_QUEUED_STALLED = "The job never started processing; please submit it again."
LOG_SWEEP_FAILED = "Periodic sweep failed"
LOG_SWEEP_PURGE_FAILED = "Abandoned uploads could not be removed"
BROKER_CONTENT_TYPE = "application/json"
# Below the 5 s the NFR allows for a job submission.
BROKER_PUBLISH_TIMEOUT_SECONDS = 3.0
WORKER_POLL_INTERVAL_SECONDS = 1.0
# Long enough for the broker to restart; after that the job is abandoned and the sweep marks it as timeout.
WORKER_EVENT_RETRY_SECONDS = 60.0
WORKER_EVENT_RETRY_INTERVAL_SECONDS = 1.0
LOG_WORKER_BROKER_UNAVAILABLE = "Broker unavailable, retrying: %s"
LOG_WORKER_INVALID_MESSAGE = "Invalid job message discarded: %s"
LOG_WORKER_JOB_CRASHED = "Job %s crashed in the worker"
LOG_WORKER_JOB_CANCELLED = "Stopping job %s: it was cancelled"
WORKER_CANCELLED_JOBS_MEMORY = 1000

# --- Chunked upload (FR02 step 1) ---
EXTENSION_SEPARATOR = "."
# MIME types browsers report for the allowed containers; an empty type is accepted (the server inspects content).
ALLOWED_UPLOAD_MIME_TYPES = (
    "video/mp4",
    "video/quicktime",
    "video/x-matroska",
    "video/webm",
    "video/x-msvideo",
    "video/avi",
    "video/msvideo",
)
ERROR_UNSUPPORTED_EXTENSION = "File rejected: extension {extension!r} is not supported (allowed: {allowed})."
ERROR_UNSUPPORTED_MIME_TYPE = "File rejected: MIME type {content_type!r} is not a supported video type."
ERROR_UPLOAD_EMPTY = "File rejected: the file is empty."
ERROR_FILE_NAME_CONTROL_CHARACTERS = "File rejected: the file name must not contain control characters."
ERROR_UPLOAD_TOO_LARGE = "File rejected: {size} bytes exceeds the upload limit of {limit} bytes."
ERROR_INVALID_UPLOAD_ID = "Invalid upload ID: {upload_id!r}"
ERROR_UPLOAD_NOT_FOUND = "Upload not found: {upload_id}"
ERROR_CHUNK_INDEX_OUT_OF_RANGE = "Chunk index {index} is out of range (0 to {last})."
ERROR_CHUNK_SIZE_MISMATCH = "Chunk {index} must be {expected} bytes, got {actual}."
ERROR_UPLOAD_INCOMPLETE = "Upload incomplete: {count} chunk(s) missing, starting at index {first}."


# --- yt-dlp (remote download) ---
YTDLP_MAX_HEIGHT = 1080
YTDLP_FORMAT_TEMPLATE = "bv*[height<={max_height}]+ba/b[height<={max_height}]"
YTDLP_FORMAT_SORT = ("vcodec:h264", "lang", "quality", "res", "fps", "hdr:12", "acodec:aac")
YTDLP_OUTPUT_CONTAINER = "mp4"
YTDLP_OUTPUT_TEMPLATE = "{stem}.%(ext)s"
YTDLP_REMUXER = "FFmpegVideoRemuxer"
YTDLP_DOWNLOADING_STATUS = "downloading"
YTDLP_FINISHED_STATUS = "finished"
ERROR_DOWNLOAD_FAILED = "Failed to download video with yt-dlp: {details}"

# --- Remote sources: URL validation and yt-dlp probe ---
ALLOWED_URL_SCHEMES = ("http", "https")
DOMAIN_SEPARATOR = "."
ALLOWED_AVAILABILITY = ("public", "unlisted")
REJECTED_LIVE_STATUSES = ("is_live", "is_upcoming", "post_live")
ERROR_INVALID_URL = "Invalid URL: only http and https links are accepted."
ERROR_DOMAIN_NOT_ALLOWED = "Source domain not allowed: {domain}"
ERROR_VIDEO_UNAVAILABLE = "Video is not accessible: {details}"
ERROR_VIDEO_NOT_PUBLIC = (
    "Video rejected: only public or unlisted videos can be imported (availability: {availability})."
)
ERROR_VIDEO_IS_LIVE = "Video rejected: live or upcoming streams can only be imported after they have ended."
ERROR_DURATION_UNKNOWN = "Video rejected: its duration could not be determined."
ERROR_DURATION_EXCEEDED = "Video rejected: duration {duration:.0f} s exceeds the limit of {limit} s."
ERROR_INVALID_TIMECODE = "Invalid timecode: {value!r}"
ERROR_INVALID_TIME_RANGE = (
    "Invalid time range: start ({start:.0f} s) must be before end ({end:.0f} s), "
    "and end must not exceed the video duration ({duration:.0f} s)."
)
VIDEO_START_SECONDS = 0.0

# --- Media inspection and audio normalization (PyAV) ---
STREAM_TYPE_AUDIO = "audio"
STREAM_TYPE_VIDEO = "video"
MEDIA_WRITE_MODE = "w"
AUDIO_SAMPLE_RATE = 16000
AUDIO_LAYOUT = "mono"
AUDIO_CHANNELS = 1
AUDIO_SAMPLE_FORMAT = "s16"
AUDIO_CODEC = "pcm_s16le"
AUDIO_CONTAINER = "wav"
ERROR_FILE_NOT_FOUND = "File not found: {path}"
ERROR_UNREADABLE_MEDIA = "Corrupted or unreadable media file: {details}"
ERROR_NO_AUDIO_STREAM = "Video rejected: does not contain any decodable audio stream."
ERROR_AUDIO_EXTRACTION_FAILED = "Failed to extract normalized audio: {details}"

# --- Supported formats (FR02 whitelist, checked on the server) ---
# PyAV reports the demuxer as a comma-separated list, e.g. "mov,mp4,m4a,3gp,3g2,mj2".
ALLOWED_CONTAINER_FORMATS = ("mov", "mp4", "matroska", "webm", "avi")
ERROR_UNSUPPORTED_CONTAINER = "Video rejected: container format {format_name!r} is not supported."
ERROR_UNSUPPORTED_VIDEO_CODEC = "Video rejected: video codec {codec!r} is not supported."
ERROR_UNSUPPORTED_AUDIO_CODEC = "Video rejected: audio codec {codec!r} is not supported."

# --- Packet scan during inspection (FR02 step 3) ---
# H.264 and HEVC reorder at most 16 frames; packets are put in presentation order inside this window.
VFR_REORDER_WINDOW = 32
# Consecutive frame intervals are irregular when they differ by more than this share of the shorter one
# and by more than the rounding of the timestamps (millisecond containers, also after a remux to MP4).
VFR_INTERVAL_TOLERANCE = 0.05
VFR_TIMESTAMP_ROUNDING_SECONDS = 0.0015
# Below this share of irregular intervals the source has dropped frames, not a variable frame rate.
VFR_MIN_IRREGULAR_SHARE = 0.02
TRUNCATION_TOLERANCE_SECONDS = 1.0
ERROR_CORRUPTED_PACKETS = "Video rejected: {count} corrupted packet(s) found in the file."
ERROR_TRUNCATED_MEDIA = "Video rejected: the file is incomplete, {missing:.1f} s of its declared duration are missing."

# --- Silence detection on the normalized WAV ---
SILENCE_THRESHOLD_DBFS = -50.0
SILENCE_WINDOW_SECONDS = 1
PCM_SAMPLE_TYPECODE = "h"
PCM_FULL_SCALE = 32768
DECIBEL_FACTOR = 20
DECIBEL_BASE = 10
WAV_READ_MODE = "rb"
WAV_BYTE_ORDER = "little"
ERROR_SILENT_AUDIO = (
    "Video rejected: the audio track is silent (no window louder than {threshold} dBFS)."
)

# --- Waveform and volume profile on the normalized WAV (FR02 step 4) ---
WAVEFORM_WINDOW_SECONDS = 0.1
WAVEFORM_DECIMALS = 4

# --- Technical metadata (FR02 step 6) ---
ASPECT_RATIO_FORMAT = "{numerator}:{denominator}"


class SourceType(str, Enum):
    UPLOAD = "upload"
    URL = "url"

# --- Proxy video (PyAV) ---
# Demuxers whose packets have no presentation time of their own, only the decode order.
CONTAINERS_WITHOUT_PRESENTATION_TIMES = ("avi",)
PROXY_MAX_HEIGHT = 720
EVEN_DIMENSION = 2
PROXY_CONTAINER = "mp4"
PROXY_MUXER_OPTIONS = {"movflags": "+faststart"}
PROXY_VIDEO_CODEC = "libx264"
PROXY_PIXEL_FORMAT = "yuv420p"
# sc_threshold 0: no extra keyframes at scene changes, so the spacing stays regular.
PROXY_VIDEO_OPTIONS = {"preset": "veryfast", "crf": "26", "sc_threshold": "0"}
PROXY_KEYFRAME_INTERVAL_SECONDS = 2.0
KEYFRAME_TIME_DECIMALS = 3
PROXY_AUDIO_CODEC = "aac"
PROXY_AUDIO_BITRATE = 128_000
PROXY_AUDIO_SAMPLE_FORMAT = "fltp"
PROXY_AUDIO_FRAME_SIZE = 1024
ERROR_NO_VIDEO_STREAM = "Video rejected: does not contain any video stream."
ERROR_PROXY_FAILED = "Failed to generate proxy video: {details}"
ERROR_KEYFRAME_INDEX_FAILED = "Failed to build the keyframe index: {details}"

# --- Speech processing: faster-whisper and wav2vec2 ---
# Library defaults made explicit, so every transcript records the exact parameters it was made with.
WHISPER_BEAM_SIZE = 5
WHISPER_NO_SPEECH_THRESHOLD = 0.6
WHISPER_COMPRESSION_RATIO_THRESHOLD = 2.4
WHISPER_LOG_PROB_THRESHOLD = -1.0
WHISPER_CONDITION_ON_PREVIOUS_TEXT = False
WHISPER_VAD_PARAMETERS = {
    "threshold": 0.5,
    "min_speech_duration_ms": 0,
    "min_silence_duration_ms": 2000,
    "speech_pad_ms": 400,
}
TRANSCRIPTION_WINDOW_SECONDS = 600
ALIGNMENT_MODELS = {
    "pt": "jonatasgrosman/wav2vec2-large-xlsr-53-portuguese",
}
LANGUAGE_SUBTAG_SEPARATOR = "-"
ALIGNMENT_MODEL_FILES = ("*.json", "*.safetensors", "pytorch_model.bin")
ERROR_SPEECH_MODEL_UNAVAILABLE = "Speech model {model!r} could not be loaded: {details}"
ERROR_NO_ALIGNMENT_MODEL = "No alignment model is configured for language {language!r}."
LOG_SPEECH_MODEL_LOADED = "Speech model %s loaded (revision %s)"
CONFIDENCE_MIN = 0.0
CONFIDENCE_MAX = 1.0
TRANSCRIPT_COUNT_MIN = 0
SEGMENT_MIN_WORDS = 1
ERROR_TRANSCRIPT_TIME_ORDER = "Invalid interval: end ({end:.3f} s) is before start ({start:.3f} s)."
TRANSCRIPTION_CUT_SEARCH_SECONDS = 5.0
TRANSCRIPTION_CUT_FRAME_SECONDS = 0.02
TRANSCRIPTION_CUT_PAUSE_SECONDS = 0.2
PCM_NUMPY_DTYPE = "<i2"
PCM_SAMPLE_WIDTH_BYTES = 2
ERROR_UNEXPECTED_WAV_FORMAT = (
    "Expected a {rate} Hz mono 16-bit WAV, got {actual_rate} Hz, {channels} channel(s), "
    "{width}-byte samples: {path}"
)
WHISPER_MAX_IDENTICAL_SEGMENTS = 2
ERROR_TRANSCRIPTION_FAILED = "faster-whisper could not transcribe the audio: {details}"
ALIGNMENT_PAD_SECONDS = 0.5
ERROR_ALIGNMENT_FAILED = "wav2vec2 could not align the words: {details}"
TRANSCRIPT_TIME_DECIMALS = 3
ERROR_NO_SPEECH_DETECTED = "No speech was detected in the audio."
SPEECH_DIR = "speech"
TRANSCRIPT_DIR = "transcript"
TRANSCRIPT_FILE = "transcript.json"
DIARIZATION_FILE = "diarization.json"
FIRST_SPEAKER_NUMBER = 1
SPEAKER_LABEL_FORMAT = "SPEAKER_{number:02d}"
SPEAKER_LABEL_PATTERN = r"^SPEAKER_\d{2}$"
SPEAKER_LABEL_MAX_LENGTH = 16
DIARIZATION_MAX_GAP_SECONDS = 0.5
DIARIZATION_EXTRA_SPEAKERS = 2
DIARIZATION_MAX_SPEAKERS = 10
PARAMETER_DIARIZATION_MAX_GAP_SECONDS = "diarization_max_gap_seconds"
PARAMETER_MAX_SPEAKERS = "max_speakers"
LOG_DIARIZATION_FAILED = "Speaker diarization failed for project %s; the transcript is kept without speakers"
DEFAULT_DIARIZATION_ENABLED = "false"
DEFAULT_DIARIZATION_MODEL = "pyannote/speaker-diarization-community-1"
ERROR_DIARIZATION_MODEL_UNAVAILABLE = "The diarization model {model!r} could not be loaded: {details}"
ERROR_DIARIZATION_FAILED = "The diarization model could not find the speakers: {details}"
LOG_DIARIZATION_MODEL_UNAVAILABLE = "Diarization model unavailable at start-up; transcripts are kept without speakers"
TABLE_TRANSCRIPT_SPEAKERS = "transcript_speakers"
ERROR_TRANSCRIPT_SPEAKER_MISMATCH = (
    "The stored transcript has {speakers} speaker(s) on {words} word(s), "
    "but the worker reported {expected_speakers} and {expected_words}."
)


class DiarizationStatusEnum(str, Enum):
    DONE = "done"
    DISABLED = "disabled"
    FAILED = "failed"


PARAMETER_WINDOW_SECONDS = "window_seconds"
PARAMETER_CUT_SEARCH_SECONDS = "cut_search_seconds"
PARAMETER_CUT_PAUSE_SECONDS = "cut_pause_seconds"
PARAMETER_MAX_IDENTICAL_SEGMENTS = "max_identical_segments"
PARAMETER_ALIGNMENT_PAD_SECONDS = "alignment_pad_seconds"
ERROR_AUDIO_KEY_MISSING = "The job has no audio to transcribe."
ERROR_TRANSCRIPTION_INTERNAL = "Unexpected error during transcription; see the worker logs."
LOG_TRANSCRIPTION_FAILED = "Transcription failed for project %s"


# --- Asynchronous jobs (T3.13) ---
class JobTypeEnum(str, Enum):
    """The pipeline a job runs."""
    INGESTION = "ingestion"
    TRANSCRIPTION = "transcription"
    CLIP_PROPOSAL = "clip_proposal"
    CLIP_RENDER = "clip_render"


class JobStatusEnum(str, Enum):
    """Global state machine of an asynchronous job."""
    PENDING = "pending"  # persisted in the database
    QUEUED = "queued"  # handed to the broker
    PROCESSING = "processing"  # running in a worker
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobStepProcessingEnum(str, Enum):
    """Granular steps reported to the interface."""
    INITIALIZING = "initializing"  # creating the worker's temporary workspace
    DOWNLOADING_MEDIA = "downloading_media"
    INSPECTING_MEDIA = "inspecting_media"
    EXTRACTING_AUDIO = "extracting_audio"
    GENERATING_PROXY = "generating_proxy"  # proxy video and keyframes
    TRANSCRIBING = "transcribing"
    DIARIZING = "diarizing"  # who spoke when
    SEGMENTING_TOPICS = "segmenting_topics"
    UNDERSTANDING_REQUEST = "understanding_request"  # turning the requested subject into a criterion
    PROPOSING_CLIPS = "proposing_clips"
    VALIDATING_CLIPS = "validating_clips"  # no LLM: sentence numbers become exact word times
    RANKING_CLIPS = "ranking_clips"
    RENDERING_CLIP = "rendering_clip"  # cutting the approved clip and encoding its video files
    PERSISTING_RESULTS = "persisting_results"  # sending artefacts to storage and the database
    CLEANING_UP = "cleaning_up"  # removing temporary files
    FINISHED = "finished"


class JobErrorCodeEnum(str, Enum):
    """Stable error codes; the UI maps them to messages."""
    INVALID_SOURCE = "invalid_source"
    SOURCE_UNAVAILABLE = "source_unavailable"
    DURATION_LIMIT_EXCEEDED = "duration_limit_exceeded"
    CORRUPTED_MEDIA = "corrupted_media"
    NO_AUDIO_TRACK = "no_audio_track"
    UNSUPPORTED_FORMAT = "unsupported_format"
    SILENT_AUDIO = "silent_audio"
    INTERNAL_ERROR = "internal_error"
    TIMEOUT = "timeout"
    NO_SPEECH_DETECTED = "no_speech_detected"
    MODEL_UNAVAILABLE = "model_unavailable"
    LLM_INVALID_RESPONSE = "llm_invalid_response"


class AcousticProfileEnum(str, Enum):
    """Acoustic context profile of a recording (FR04)."""
    LECTURE = "lecture"
    DEBATE = "debate"
    CONFERENCE = "conference"
    INTERVIEW = "interview"


ERROR_CODE_APP = "app_error"
ERROR_CODE_JOB_NOT_FOUND = "job_not_found"
ERROR_CODE_INVALID_TRANSITION = "invalid_state_transition"
ERROR_CODE_JOB_TERMINAL = "job_already_terminal"
ERROR_CODE_STALE_ATTEMPT = "stale_job_attempt"
ERROR_CODE_INVALID_STEP = "invalid_step"
ERROR_JOB_NOT_FOUND = "Job not found"
ERROR_INVALID_JOB_ID = "Invalid job ID: {job_id!r}"
ERROR_INVALID_TRANSITION = "Invalid transition: {current} -> {target}"
ERROR_JOB_ALREADY_TERMINAL = "Job is already in a final status ({status})."
ERROR_STALE_JOB_ATTEMPT = "Event from a past attempt ignored ({event_attempt} < {current_attempt})."
ERROR_INVALID_STEP = "Step '{step}' does not belong to pipeline '{job_type}'."
ERROR_JOB_SOURCE_REQUIRED = "Provide exactly one of source_url or media_id."
ERROR_JOB_TIME_ORDER = "time_end must be after time_start."
ERROR_EVENT_CODE_REQUIRED = "error_code is required when status=failed."
ERROR_EVENT_CODE_NOT_ALLOWED = "error_code is only allowed when status=failed."
ERROR_TIMECODE_SECONDS = "Seconds must be below 60: {value}"
ERROR_TIMECODE_MINUTES = "Minutes must be below 60: {value}"
TIMECODE_SEPARATOR = ":"
TIMECODE_PART_PATTERN = r"\d+(?:\.\d{1,3})?"
TIMECODE_PART_COUNTS = (1, 2, 3)
TIMECODE_HMS_PARTS = 3
SEXAGESIMAL_BASE = 60
LANGUAGE_CODE_PATTERN = r"^[a-z]{2}(-[A-Z]{2})?$"
PROGRESS_MIN = 0.0
PROGRESS_MAX = 100.0
FIRST_JOB_ATTEMPT = 1
# Progress messages shown to the user for each step of a pipeline (FR02 and FR04 outputs).
JOB_STEP_MESSAGES = {
    JobTypeEnum.INGESTION: {
        JobStepProcessingEnum.INITIALIZING: "Preparing the video",
        JobStepProcessingEnum.DOWNLOADING_MEDIA: "Downloading from URL",
        JobStepProcessingEnum.INSPECTING_MEDIA: "Inspecting media",
        JobStepProcessingEnum.EXTRACTING_AUDIO: "Extracting audio",
        JobStepProcessingEnum.GENERATING_PROXY: "Generating preview video",
        JobStepProcessingEnum.PERSISTING_RESULTS: "Saving technical metadata",
        JobStepProcessingEnum.CLEANING_UP: "Cleaning up temporary files",
        JobStepProcessingEnum.FINISHED: "Ingestion completed",
    },
    JobTypeEnum.TRANSCRIPTION: {
        JobStepProcessingEnum.INITIALIZING: "Preparing the transcription",
        JobStepProcessingEnum.TRANSCRIBING: "Transcribing the speech",
        JobStepProcessingEnum.DIARIZING: "Identifying the speakers",
        JobStepProcessingEnum.PERSISTING_RESULTS: "Saving the transcript",
        JobStepProcessingEnum.CLEANING_UP: "Cleaning up temporary files",
        JobStepProcessingEnum.FINISHED: "Transcription completed",
    },
    JobTypeEnum.CLIP_PROPOSAL: {
        JobStepProcessingEnum.INITIALIZING: "Reading the transcript",
        JobStepProcessingEnum.SEGMENTING_TOPICS: "Finding the topics",
        JobStepProcessingEnum.UNDERSTANDING_REQUEST: "Understanding the request",
        JobStepProcessingEnum.PROPOSING_CLIPS: "Selecting clip candidates",
        JobStepProcessingEnum.VALIDATING_CLIPS: "Checking the clips against the transcript",
        JobStepProcessingEnum.RANKING_CLIPS: "Ranking the clips",
        JobStepProcessingEnum.PERSISTING_RESULTS: "Saving the proposals",
        JobStepProcessingEnum.CLEANING_UP: "Cleaning up temporary files",
        JobStepProcessingEnum.FINISHED: "Clip proposals ready",
    },
    JobTypeEnum.CLIP_RENDER: {
        JobStepProcessingEnum.INITIALIZING: "Preparing the render",
        JobStepProcessingEnum.DOWNLOADING_MEDIA: "Reading the original video",
        JobStepProcessingEnum.RENDERING_CLIP: "Rendering the clip",
        JobStepProcessingEnum.PERSISTING_RESULTS: "Saving the video files",
        JobStepProcessingEnum.CLEANING_UP: "Cleaning up temporary files",
        JobStepProcessingEnum.FINISHED: "Clip rendered",
    },
}
PROGRESS_DECIMALS = 2
# Every progress event is a database write, so a step reports at most once per interval.
PROGRESS_EMIT_INTERVAL_SECONDS = 2.0
# A job only reaches 100% when the worker reports it as completed.
JOB_RUNNING_PROGRESS_CAP = 99.0
# Share of the total progress (start, end) covered by each step of a pipeline.
JOB_STEP_WEIGHTS = {
    JobTypeEnum.INGESTION: {
        JobStepProcessingEnum.INITIALIZING: (0.0, 5.0),
        JobStepProcessingEnum.DOWNLOADING_MEDIA: (5.0, 45.0),
        JobStepProcessingEnum.INSPECTING_MEDIA: (45.0, 50.0),
        JobStepProcessingEnum.EXTRACTING_AUDIO: (50.0, 70.0),
        JobStepProcessingEnum.GENERATING_PROXY: (70.0, 90.0),
        JobStepProcessingEnum.PERSISTING_RESULTS: (90.0, 95.0),
        JobStepProcessingEnum.CLEANING_UP: (95.0, 100.0),
        JobStepProcessingEnum.FINISHED: (100.0, 100.0),
    },
    JobTypeEnum.TRANSCRIPTION: {
        JobStepProcessingEnum.INITIALIZING: (0.0, 5.0),
        JobStepProcessingEnum.TRANSCRIBING: (5.0, 65.0),
        JobStepProcessingEnum.DIARIZING: (65.0, 90.0),
        JobStepProcessingEnum.PERSISTING_RESULTS: (90.0, 95.0),
        JobStepProcessingEnum.CLEANING_UP: (95.0, 100.0),
        JobStepProcessingEnum.FINISHED: (100.0, 100.0),
    },
    JobTypeEnum.CLIP_PROPOSAL: {
        JobStepProcessingEnum.INITIALIZING: (0.0, 5.0),
        JobStepProcessingEnum.SEGMENTING_TOPICS: (5.0, 35.0),
        JobStepProcessingEnum.UNDERSTANDING_REQUEST: (35.0, 40.0),
        JobStepProcessingEnum.PROPOSING_CLIPS: (40.0, 75.0),
        JobStepProcessingEnum.VALIDATING_CLIPS: (75.0, 80.0),
        JobStepProcessingEnum.RANKING_CLIPS: (80.0, 90.0),
        JobStepProcessingEnum.PERSISTING_RESULTS: (90.0, 95.0),
        JobStepProcessingEnum.CLEANING_UP: (95.0, 100.0),
        JobStepProcessingEnum.FINISHED: (100.0, 100.0),
    },
    JobTypeEnum.CLIP_RENDER: {
        JobStepProcessingEnum.INITIALIZING: (0.0, 2.0),
        JobStepProcessingEnum.DOWNLOADING_MEDIA: (2.0, 15.0),
        JobStepProcessingEnum.RENDERING_CLIP: (15.0, 90.0),
        JobStepProcessingEnum.PERSISTING_RESULTS: (90.0, 98.0),
        JobStepProcessingEnum.CLEANING_UP: (98.0, 100.0),
        JobStepProcessingEnum.FINISHED: (100.0, 100.0),
    },
}
# The statuses a worker is allowed to report; pending and queued belong to the API.
WORKER_REPORTABLE_STATUSES = (
    JobStatusEnum.PROCESSING,
    JobStatusEnum.COMPLETED,
    JobStatusEnum.FAILED,
    JobStatusEnum.CANCELLED,
)


class ApplyOutcome(str, Enum):
    APPLIED = "applied"
    IGNORED = "ignored"
    REJECTED = "rejected"


EVENT_REJECTED_STATUS = "Workers cannot report status {status}."
EVENT_REJECTED_UNKNOWN_ATTEMPT = "Event from an unknown attempt."
EVENT_IGNORED_PAST_ATTEMPT = "Event from a past attempt."
EVENT_IGNORED_JOB_FINISHED = "Job already finished ({status})."
EVENT_IGNORED_OUT_OF_ORDER = "Event older than the most recent one."
EVENT_IGNORED_EARLIER_STEP = "Step precedes the current one."
EVENT_IGNORED_LOWER_PROGRESS = "Progress is below the current one."
EVENT_IGNORED_NO_CHANGE = "Event changes nothing."


# --- Database models (FR01, FR02) ---
class LicenseType(str, Enum):
    CREATIVE_COMMONS = "creative_commons"
    INSTITUTIONAL_PERMISSION = "institutional_permission"
    PUBLIC_DEBATE_RIGHTS = "public_debate_rights"


class ProjectStatus(str, Enum):
    DRAFT = "draft"
    INGESTING = "ingesting"
    INGESTED = "ingested"
    INGESTION_FAILED = "ingestion_failed"
    TRANSCRIBING = "transcribing"
    TRANSCRIBED = "transcribed"
    TRANSCRIPTION_FAILED = "transcription_failed"


class AspectRatio(str, Enum):
    """Frame of the clips (FR09, FR14); the values are the ones the interface shows."""
    VERTICAL = "9:16"
    SQUARE = "1:1"
    PORTRAIT = "4:5"
    LANDSCAPE = "16:9"


class Language(str, Enum):
    """Languages the AI transcribes from and translates into."""
    PT_PT = "pt-PT"
    EN = "en"
    ES = "es"


class CaptionStyle(str, Enum):
    """Look of the burned-in subtitles (FR17); a project without subtitles has none."""
    CLASSIC = "classic"
    BOLD = "bold"
    BOXED = "boxed"
    MINIMAL = "minimal"


# Defaults of the New Project form.
DEFAULT_ASPECT_RATIO = AspectRatio.VERTICAL
DEFAULT_PROJECT_LANGUAGE = Language.PT_PT
DEFAULT_CAPTION_STYLE = CaptionStyle.CLASSIC




class MediaAssetStatus(str, Enum):
    UPLOADING = "uploading"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


TABLE_PROJECTS = "projects"
TABLE_MEDIA_ASSETS = "media_assets"
TABLE_AUDIO_TRACKS = "audio_tracks"
TABLE_CLIPS = "clips"
TABLE_PROJECT_DOCUMENTS = "project_documents"
FK_PROJECT_ID = f"{TABLE_PROJECTS}.id"
FK_MEDIA_ASSET_ID = f"{TABLE_MEDIA_ASSETS}.id"
DB_ON_DELETE_CASCADE = "CASCADE"
DB_ON_DELETE_RESTRICT = "RESTRICT"
DB_DELETE_ORPHAN_CASCADE = "all, delete-orphan"
DB_NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
ENUM_COLUMN_LENGTH = 64
PROJECT_AUTHOR_MAX_LENGTH = 300
STORAGE_KEY_MAX_LENGTH = 1024
STORAGE_UPLOAD_ID_MAX_LENGTH = 1024
CONTAINER_NAME_MAX_LENGTH = 128
CODEC_NAME_MAX_LENGTH = 64
ASPECT_RATIO_MAX_LENGTH = 32
TABLE_UPLOAD_SESSIONS = "upload_sessions"
TABLE_JOBS = "jobs"
TABLE_AUDIT_LOG = "audit_log"
DB_ON_DELETE_SET_NULL = "SET NULL"
TABLE_TRANSCRIPTS = "transcripts"
TABLE_TRANSCRIPT_SEGMENTS = "transcript_segments"
TABLE_TRANSCRIPT_WORDS = "transcript_words"
FK_JOB_ID = f"{TABLE_JOBS}.id"
FK_TRANSCRIPT_ID = f"{TABLE_TRANSCRIPTS}.id"
FK_TRANSCRIPT_SEGMENT_ID = f"{TABLE_TRANSCRIPT_SEGMENTS}.id"
TRANSCRIPT_SEGMENTS_TIME_INDEX = "ix_transcript_segments_transcript_id_start_seconds"
TRANSCRIPT_WORDS_TIME_INDEX = "ix_transcript_words_transcript_id_start_seconds"
LANGUAGE_CODE_MAX_LENGTH = 16
MODEL_NAME_MAX_LENGTH = 255
MODEL_REVISION_MAX_LENGTH = 64
# A new ingestion replaces the assets in these statuses; uploads still in progress are kept.
REPLACEABLE_ASSET_STATUSES = (MediaAssetStatus.READY, MediaAssetStatus.FAILED)
JOB_ACTIVE_STATUSES = (JobStatusEnum.PENDING, JobStatusEnum.QUEUED, JobStatusEnum.PROCESSING)
JOB_ACTIVE_INGESTION_INDEX = "uq_jobs_one_active_ingestion_per_project"
JOB_ACTIVE_TRANSCRIPTION_INDEX = "uq_jobs_one_active_transcription_per_project"
JOB_ACTIVE_CLIP_PROPOSAL_INDEX = "uq_jobs_one_active_clip_proposal_per_project"
ACTOR_HASH_MAX_LENGTH = 64
ERROR_AUDIT_LOG_IMMUTABLE = "Audit log entries cannot be changed or deleted."

# --- Accounts and sessions (MS3 §1.1.2, §1.1.6, §1.4.1) ---
TABLE_USERS = "users"
TABLE_AUTH_SESSIONS = "auth_sessions"
FK_USER_ID = f"{TABLE_USERS}.id"
# The longest address SMTP accepts (RFC 5321).
EMAIL_MAX_LENGTH = 254
USER_NAME_MAX_LENGTH = 120
SESSION_TOKEN_BYTES = 32
# SHA-256 as hex.
TOKEN_HASH_LENGTH = 64
# Share of the lifetime after which a session in use gets a new full lifetime.
SESSION_RENEW_FRACTION = 0.5
# IPv6 in text form.
IP_ADDRESS_MAX_LENGTH = 45
USER_AGENT_MAX_LENGTH = 512
# OpenID Connect identifiers ("sub", "sid") are at most 255 ASCII characters (OIDC Core 1.0 §2).
SUBJECT_MAX_LENGTH = 255
IDP_SESSION_ID_MAX_LENGTH = 255


class AgeGroup(str, Enum):
    """Age declared at registration; under 13 has no value, so it cannot register (MS3 §1.4.1)."""

    ADULT = "adult"
    MINOR_WITH_GUARDIAN_CONSENT = "minor_with_guardian_consent"

# --- Sign-in through Keycloak: OpenID Connect authorization code flow with PKCE (RFC 6749, RFC 7636) ---
OIDC_SCOPES = "openid profile email"
OIDC_RESPONSE_TYPE = "code"
OIDC_GRANT_AUTHORIZATION_CODE = "authorization_code"
OIDC_GRANT_CLIENT_CREDENTIALS = "client_credentials"
PKCE_METHOD = "S256"
# Keycloak signs ID tokens with RS256 unless the realm is changed; any other algorithm is refused.
ID_TOKEN_ALGORITHMS = ("RS256",)
# Random bytes behind state, nonce and the PKCE verifier; 64 bytes give an 86-character verifier (43–128 allowed).
LOGIN_STATE_BYTES = 32
LOGIN_NONCE_BYTES = 32
PKCE_VERIFIER_BYTES = 64
# prompt=create opens the registration page (Keycloak 26.1+); prompt=login with max_age=0 forces a new password entry.
OIDC_PROMPT_CREATE = "create"
OIDC_PROMPT_LOGIN = "login"
OIDC_REAUTH_MAX_AGE = "0"


class LoginProvider(str, Enum):
    """External sign-ins offered next to email and password (?provider= on /auth/login and /auth/register).

    Each value is the alias of an identity provider in the Keycloak realm, sent as kc_idp_hint.
    """

    GOOGLE = "google"


# Keycloak paths, relative to KEYCLOAK_PUBLIC_URL or KEYCLOAK_INTERNAL_URL.
KEYCLOAK_ISSUER_PATH = "/realms/{realm}"
KEYCLOAK_DISCOVERY_PATH = "/realms/{realm}/.well-known/openid-configuration"
KEYCLOAK_ACCOUNT_PATH = "/realms/{realm}/account"
KEYCLOAK_ADMIN_USER_PATH = "/admin/realms/{realm}/users/{user_id}"
KEYCLOAK_ADMIN_USER_LOGOUT_PATH = "/admin/realms/{realm}/users/{user_id}/logout"
KEYCLOAK_ADMIN_SESSION_PATH = "/admin/realms/{realm}/sessions/{session_id}"

# ID token claims read by the backend; age_group and roles come from the mappers in the realm file.
CLAIM_SUBJECT = "sub"
CLAIM_EMAIL = "email"
CLAIM_NAME = "name"
CLAIM_NONCE = "nonce"
CLAIM_SESSION_ID = "sid"
CLAIM_AUTH_TIME = "auth_time"
CLAIM_AGE_GROUP = "age_group"
CLAIM_ROLES = "roles"
ADMIN_ROLE = "admin"

# After a failed sign-in the browser goes back to the frontend login page with ?error=<code>.
FRONTEND_LOGIN_PATH = "/login"
FRONTEND_DEFAULT_NEXT_PATH = "/app"
LOGIN_ERROR_QUERY_PARAM = "error"


class LoginErrorCode(str, Enum):
    """Why a sign-in did not finish; the frontend shows a message for each code."""

    LOGIN_FAILED = "login_failed"
    LOGIN_CANCELLED = "login_cancelled"
    AGE_GROUP_MISSING = "age_group_missing"
    IDENTITY_PROVIDER_UNAVAILABLE = "identity_provider_unavailable"


# Code the frontend reads on a 403 to start a fresh sign-in before deleting the account.
REAUTHENTICATION_REQUIRED_CODE = "reauthentication_required"

# Claims every ID token must carry; a token without one of them is refused.
ID_TOKEN_REQUIRED_CLAIMS = ("exp", "iat", "iss", "aud", "sub", "nonce", "auth_time")
# Base64url without padding, as PKCE requires (RFC 7636 §4.2).
BASE64_PADDING = "="
# The service-account token is renewed this long before it expires, so no Admin API call carries an expired one.
ADMIN_TOKEN_REFRESH_MARGIN_SECONDS = 30
AUTHORIZATION_HEADER = "Authorization"
# Since Keycloak 26.8.2 the Admin API only accepts tokens with this scope (its audience check).
KEYCLOAK_ADMIN_API_SCOPE = "kc-admin-api"
BEARER_TOKEN_FORMAT = "Bearer {token}"
# Characters left as they are when a value becomes one URL path segment: none, so "/" and ".." cannot change the path.
URL_SEGMENT_SAFE_CHARACTERS = ""
# Why a sign-in was refused; only logged, the browser gets a LoginErrorCode.
LOGIN_REASON_CODE_REFUSED = "Keycloak refused the authorization code"
LOGIN_REASON_MISSING_ID_TOKEN = "the token response has no ID token"
LOGIN_REASON_INVALID_ID_TOKEN = "the ID token is invalid: {error}"
LOGIN_REASON_UNKNOWN_KEY = "the ID token is signed with an unknown key"
LOGIN_REASON_NONCE_MISMATCH = "the ID token nonce does not match the sign-in"
LOGIN_REASON_MISSING_EMAIL = "the ID token has no email"
LOGIN_REASON_AGE_GROUP = "the account has no valid age group"
LOGIN_REASON_ACCOUNT_CONFLICT = "another account already has this email or subject"
LOGIN_REASON_STATE_MISMATCH = "the callback does not belong to a sign-in started in this browser"
LOGIN_REASON_RETURNED_ERROR = "Keycloak returned the error {error!r}"
# Where to go after signing in: only a path on this site, so the login cannot redirect to another one.
NEXT_QUERY_PARAM = "next"
NEXT_PATH_PREFIX = "/"
# Browsers read a backslash as "/", so a backslash after the first "/" would leave the site like "//".
NEXT_PATH_FORBIDDEN_CHARACTERS = "\\"

class AuditAction(str, Enum):
    PROJECT_CREATED = "project.created"
    LICENCE_CONFIRMED = "licence.confirmed"
    UPLOAD_STARTED = "upload.started"
    INGESTION_REQUESTED = "ingestion.requested"
    INGESTION_COMPLETED = "ingestion.completed"
    INGESTION_CANCELLED = "ingestion.cancelled"
    INGESTION_FAILED = "ingestion.failed"
    TRANSCRIPTION_REQUESTED = "transcription.requested"
    TRANSCRIPTION_COMPLETED = "transcription.completed"
    TRANSCRIPTION_FAILED = "transcription.failed"
    CLIP_PROPOSAL_REQUESTED = "clip_proposal.requested"
    CLIP_PROPOSAL_COMPLETED = "clip_proposal.completed"
    CLIP_PROPOSAL_FAILED = "clip_proposal.failed"
    TOPICS_GENERATED = "topics.generated"
    CLIP_PROPOSED = "clip.proposed"
    CLIP_APPROVED = "clip.approved"
    CLIP_REJECTED = "clip.rejected"
    PROJECT_DELETED = "project.deleted"
    PROJECT_UPDATED = "project.updated"
    DOCUMENT_ADDED = "document.added"
    DOCUMENT_REMOVED = "document.removed"
    CLIP_CREATED = "clip.created"
    CLIP_UPDATED = "clip.updated"
    CLIP_DELETED = "clip.deleted"
    CLIP_RENDER_REQUESTED = "clip_render.requested"
    CLIP_RENDER_COMPLETED = "clip_render.completed"
    CLIP_RENDER_FAILED = "clip_render.failed"
    CLIP_RENDER_DISCARDED = "clip_render.discarded"
    TRANSCRIPT_WORD_CORRECTED = "transcript.word_corrected"
    TRANSCRIPT_SPEAKER_RENAMED = "transcript.speaker_renamed"
    JOB_CANCELLED = "job.cancelled"


# How long audit entries are kept (MS3 §1.4.3). Must match interval '12 months' in migration 0002,
# whose trigger refuses to delete younger entries.
AUDIT_RETENTION_MONTHS = 12

# --- Audit history (T4.25; FR18) ---
AUDIT_LIST_MIN_LIMIT = 1
AUDIT_LIST_DEFAULT_LIMIT = 50
AUDIT_LIST_MAX_LIMIT = 100
AUDIT_LIST_MIN_OFFSET = 0


class AuditActorEnum(str, Enum):
    """Who made an audit entry, as the history shows it; the user's hash is never shown (MS3 §1.1.3)."""
    USER = "user"
    AI = "ai"
    SYSTEM = "system"


# Entries without a user that hold an AI output: the transcript, the topics and the clip proposals.
AUDIT_AI_ACTIONS = frozenset({
    AuditAction.TRANSCRIPTION_COMPLETED,
    AuditAction.TOPICS_GENERATED,
    AuditAction.CLIP_PROPOSED,
    AuditAction.CLIP_PROPOSAL_COMPLETED,
})
# Project fields copied to the audit log, which outlives the project (MS3 §1.4.3).
AUDIT_PROJECT_FIELDS = {"title"}
AUDIT_LICENCE_FIELDS = {"author", "license_type", "copyright_notice", "licence_confirmed", "authorship_confirmed"}
AUDIT_DETAIL_FILE_NAME = "file_name"
AUDIT_DETAIL_SIZE_BYTES = "size_bytes"
AUDIT_DETAIL_JOB_ID = "job_id"
AUDIT_DETAIL_JOB_TYPE = "job_type"
AUDIT_DETAIL_SOURCE = "source"
AUDIT_DETAIL_ERROR_CODE = "error_code"
AUDIT_DETAIL_CLIP_ID = "clip_id"
AUDIT_DETAIL_DOCUMENT_ID = "document_id"
AUDIT_DETAIL_CHANGES = "changes"
AUDIT_TRANSCRIPTION_FIELDS = {
    "language",
    "model_name",
    "model_revision",
    "alignment_model_name",
    "alignment_model_revision",
    "word_count",
    "diarization_status",
    "diarization_model_name",
    "diarization_model_revision",
    "speaker_count",
}
ERROR_TRANSCRIPT_COUNT_MISMATCH = (
    "The stored transcript holds {segments} segment(s) and {words} word(s), "
    "but the worker reported {expected_segments} and {expected_words}."
)
# Fields of a finished ingestion that are copied to its media asset (FR02 step 6).
ASSET_METADATA_FIELDS = (
    "container",
    "duration_seconds",
    "size_bytes",
    "width",
    "height",
    "aspect_ratio",
    "frame_rate",
    "is_vfr",
    "video_codec",
    "audio_codec",
    "sample_rate",
    "channels",
    "source_key",
    "proxy_key",
    "keyframes_key",
)
LOG_JOB_EVENT_REJECTED = "Event rejected for job %s: %s"


# --- Clip generation – shared (docs/llm-contract.md, section 15.1) ---
class AspectRatioEnum(str, Enum):
    """Format a clip is proposed for (FR09)."""
    LANDSCAPE = "16:9"
    PORTRAIT = "9:16"


class ClipStatusEnum(str, Enum):
    """Review status; only approved clips are rendered or exported (FR15)."""
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"


class ClipWarningEnum(str, Enum):
    CONTEXT_LOSS = "context_loss"  # joins parts of the original that are not consecutive (FR11)
    DURATION_ADJUSTED = "duration_adjusted"  # sentences added or removed to fit the requested duration


class DiscardReasonEnum(str, Enum):
    """Why validation or ranking dropped a candidate."""
    UNKNOWN_SENTENCE = "unknown_sentence"
    TOO_SHORT = "too_short"
    TOO_LONG = "too_long"
    FABRICATED_QUOTE = "fabricated_quote"
    DUPLICATE = "duplicate"
    BELOW_RANK = "below_rank"
    OFF_SUBJECT = "off_subject"  # the model rated it as not about the requested subject


class ScoreCriterionEnum(str, Enum):
    """Rated from 1 to 5 by the LLM (T4.15); rigour comes before engagement (FR10)."""
    COMPLETENESS = "completeness"
    RIGOUR = "rigour"
    STANDALONE = "standalone"  # understandable out of context
    TOPIC_MATCH = "topic_match"


class LLMRoleEnum(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class LlmProviderEnum(str, Enum):
    """Kind of LLM server, chosen by configuration only (NFR Maintainability)."""
    OLLAMA = "ollama"
    OPENAI_COMPATIBLE = "openai_compatible"


# Sentence, word, topic and clip positions start at 0, like transcript_words.position.
FIRST_POSITION = 0
# Clip duration range and default (NFR Performance: 5–180 s, 15–60 s by default).
CLIP_MIN_SECONDS = 5
CLIP_MAX_SECONDS = 180
CLIP_DEFAULT_MIN_SECONDS = 15
CLIP_DEFAULT_MAX_SECONDS = 60
CLIP_TOPIC_MAX_LENGTH = 200
CLIP_AUDIENCE_MAX_LENGTH = 200
CLIP_TITLE_MAX_LENGTH = 120
CLIP_RATIONALE_MAX_LENGTH = 600
CHAPTER_TITLE_MAX_LENGTH = 120
CHAPTER_SUMMARY_MAX_LENGTH = 600
# Criterion of a requested subject (docs/llm-contract.md section 8.2): what counts as the subject and what does not.
# Items beyond the maximum are ignored rather than rejected, so a long reply costs no retry.
SUBJECT_CRITERION_MAX_ITEMS = 5
SUBJECT_CRITERION_ITEM_MAX_LENGTH = 200
# Reasons the model writes before a rating, so it reads the excerpt before it rates it.
SUBJECT_REASON_MAX_LENGTH = 300
RATING_REASON_MAX_LENGTH = 300
# Most separate parts of the original one proposed clip may join.
CLIP_MAX_RANGES = 3
RATING_MIN = 1
RATING_MAX = 5
SCORE_MIN = 0.0
SCORE_MAX = 1.0
ERROR_RANGE_ORDER = "Invalid sentence range: last ({last}) is before first ({first})."
ERROR_CLIP_DURATION_ORDER = "max_duration_seconds must not be below min_duration_seconds."
CLIPS_DIR = "clips"
CLIP_TRANSCRIPT_FILE = "transcript.json"
CLIP_PROPOSALS_FILE = "proposals.json"
PROMPT_TOPIC_SEGMENTATION = "topic_segmentation"
PROMPT_CLIP_CANDIDATES = "clip_candidates"
PROMPT_CLIP_RATING = "clip_rating"
PROMPT_SUBJECT_CRITERION = "subject_criterion"
PROMPT_CLIP_METADATA = "clip_metadata"  # reserved for T4.23


# --- LLM layer (docs/llm-contract.md, section 15.2) ---
APP_DIR = Path(__file__).resolve().parents[1]
# Prompt texts: {name}.system.txt and {name}.user.txt, written with the steps that use them (T4.12, T4.13, T4.15).
PROMPTS_DIR = APP_DIR / "prompts"
PROMPT_SYSTEM_SUFFIX = ".system.txt"
PROMPT_USER_SUFFIX = ".user.txt"
PROMPT_FILE_ENCODING = "utf-8"
# A prompt's version is the start of the SHA-256 of its two files, joined by the separator.
PROMPT_VERSION_LENGTH = 12
PROMPT_VERSION_SEPARATOR = b"\0"
# Control characters and line breaks in user text become one space, so the text stays inside its block of the prompt.
PROMPT_CONTROL_CHARACTERS_PATTERN = r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+"
PROMPT_TEXT_SEPARATOR = " "
ERROR_PROMPT_VARIABLES = "Prompt {name!r}: missing variables {missing}, unused variables {unused}."
ERROR_PROMPT_INVALID_PLACEHOLDER = "Prompt {name!r} has an invalid placeholder; write a literal $ as $$."
DEFAULT_LLM_TIMEOUT_SECONDS = 240
# Prompt and reply texts hold transcript text (personal data): logged at DEBUG only when LLM_LOG_CONTENT=true.
DEFAULT_LLM_LOG_CONTENT = "false"
# Attempts in total for one call when the reply is not valid JSON for the schema.
LLM_MAX_ATTEMPTS = 3
# Extra requests, per attempt, while the server is unavailable.
LLM_UNAVAILABLE_RETRIES = 1
LLM_UNAVAILABLE_BACKOFF_SECONDS = 10.0
# Qwen3 can write its reasoning between these tags before the answer.
LLM_THINK_BLOCK_PATTERN = r"<think>.*?</think>"
LLM_RETRY_FEEDBACK = (
    "Your previous reply is not valid JSON for the required schema:\n{errors}\n"
    "Answer again with only the corrected JSON."
)
LLM_VALIDATION_ERROR_FORMAT = "- {location}: {message}"
LLM_VALIDATION_ERROR_SEPARATOR = "\n"
LLM_VALIDATION_LOCATION_SEPARATOR = "."
LLM_VALIDATION_ROOT_LOCATION = "(reply)"
ERROR_LLM_INVALID_RESPONSE = (
    "The language model did not return valid JSON for prompt {prompt!r} after {attempts} attempt(s)."
)
LOG_LLM_CALL = (
    "LLM call %s (version %s) on %s %s: succeeded=%s, attempts=%d, seconds=%.2f, "
    "input_tokens=%s, output_tokens=%s"
)
LOG_LLM_CONTENT = "LLM prompt %s, attempt %d, %s message:\n%s"
LOG_LLM_UNAVAILABLE_RETRY = "LLM server unavailable for prompt %s (%s); retrying in %.0f s"
DEFAULT_LLM_CONTEXT_TOKENS = 16384
DEFAULT_LLM_MAX_OUTPUT_TOKENS = 2048
DEFAULT_LLM_TEMPERATURE = 0.0
DEFAULT_LLM_SEED = 42
# Qwen3 reasoning off: the answer is JSON only, and reasoning would use most of the output tokens.
DEFAULT_LLM_THINK = False
# HTTP statuses after which the server may answer later: missing model (404), rate limit (429) and server errors.
LLM_UNAVAILABLE_STATUS_CODES = (404, 429)
HTTP_SERVER_ERROR_MIN_STATUS = 500
# Ollama reports an error inside a started stream (e.g. the model runner stopped) with this status.
OLLAMA_STREAM_ERROR_STATUS = -1
ERROR_LLM_SERVER_UNAVAILABLE = "The {provider} server at {base_url} is unavailable for model {model!r}: {details}"
ERROR_LLM_REQUEST_FAILED = "The {provider} server at {base_url} refused the request for model {model!r}: {details}"
# Self-hosted OpenAI-compatible servers (vLLM, llama.cpp, LM Studio): the reply is constrained by response_format.
OPENAI_RESPONSE_FORMAT_TYPE = "json_schema"
# Strict mode accepts only a subset of JSON Schema; LLMClient validates every reply anyway.
OPENAI_RESPONSE_FORMAT_STRICT = False
# Qwen3 reasoning switch read by the chat templates of vLLM and llama.cpp; servers that do not know it ignore it.
OPENAI_CHAT_TEMPLATE_KWARGS_KEY = "chat_template_kwargs"
OPENAI_ENABLE_THINKING_KEY = "enable_thinking"
# Retries belong to LLMClient, so the OpenAI library makes none of its own.
OPENAI_CLIENT_MAX_RETRIES = 0
# ChatOpenAI needs a key; servers started without one accept any value.
OPENAI_COMPATIBLE_NO_API_KEY = "not-needed"
# Provider profiles (docs/llm-contract.md §7.5); precedence: environment variable > profile > default in this file.
LLM_CONFIG_FILE_NAME = "llm.toml"
DEFAULT_LLM_CONFIG_FILE = str(Path(__file__).resolve().parent / LLM_CONFIG_FILE_NAME)
LLM_CONFIG_FILE_ENCODING = "utf-8"  # TOML files are always UTF-8
ERROR_LLM_PROFILE_UNKNOWN = "Unknown LLM profile {profile!r} in {path} (available: {available})."
ERROR_LLM_PROVIDER_UNKNOWN = "Unknown LLM provider {provider!r} in profile {profile!r} (allowed: {allowed})."
ERROR_LLM_API_KEY_MISSING = "LLM profile {profile!r} needs an API key in the environment variable {variable}."
# Clip validation (T4.14, docs/llm-contract.md section 9).
# A candidate whose shared seconds with an accepted clip reach this share of the shorter clip is a duplicate.
CLIP_DUPLICATE_OVERLAP_RATIO = 0.8
# Quoted fragments in a clip's title or rationale must appear in the clip's own words (FR15).
QUOTE_PATTERNS = (r'"([^"]*)"', r"“([^”]*)”", r"«([^»]*)»")
# Punctuation and spaces at both ends of a quoted fragment are ignored when it is compared with the clip text.
QUOTE_EDGE_PUNCTUATION_PATTERN = r"^[\W_]+|[\W_]+$"
TEXT_WHITESPACE_PATTERN = r"\s+"
TEXT_WHITESPACE_REPLACEMENT = " "
ERROR_CLIP_SENTENCE_UNKNOWN = "Sentence {index} does not exist: the transcript has {count} sentence(s)."
ERROR_CLIP_TOPIC_UNKNOWN = "Clip candidate refers to topic {position}, which is not among the topics."
# Clip ranking (T4.15, docs/llm-contract.md section 10).
# Weight of each LLM rating in a clip's score: relevance before engagement (FR10).
CLIP_SCORE_WEIGHTS = {
    ScoreCriterionEnum.COMPLETENESS: 0.30,
    ScoreCriterionEnum.RIGOUR: 0.30,
    ScoreCriterionEnum.STANDALONE: 0.25,
    ScoreCriterionEnum.TOPIC_MATCH: 0.15,
}
# The best ranked clips kept; the rest are discarded as below_rank.
CLIP_MAX_PROPOSALS = 10
CLIP_SCORE_DECIMALS = 3
ERROR_CLIP_RATING_UNKNOWN = "Clip rating refers to clip {position}, which is not among the clips."
ERROR_CLIP_RATING_DUPLICATE = "Clip {position} has more than one rating."
# Clip proposal pipeline (T4.16b, docs/llm-contract.md section 11.3).
# Shown to the user when the model server cannot be reached; the details go to the worker log only.
ERROR_LLM_UNAVAILABLE = "The language model is unavailable right now; please try again later."
ERROR_CLIP_TRANSCRIPT_KEY_MISSING = "The job has no transcript snapshot to read."
ERROR_CLIP_PROPOSAL_INTERNAL = "Unexpected error while proposing clips; see the worker logs."
LOG_CLIP_PROPOSAL_FAILED = "Clip proposal failed for project %s"
# Counts only: the log never holds transcript text.
LOG_CLIP_PROPOSAL_COMPLETED = (
    "Clip proposal job %s: topics=%d, candidates=%d, clips=%d, discarded=%s, llm_calls=%d, llm_seconds=%.2f"
)


@dataclass(frozen=True)
class LLMSettings:
    """The selected LLM profile after the environment overrides (docs/llm-contract.md §7.5)."""

    profile: str
    provider: LlmProviderEnum
    base_url: str
    model: str
    context_tokens: int
    max_output_tokens: int
    temperature: float
    seed: int
    timeout_seconds: float
    think: bool
    api_key: Optional[str] = field(default=None, repr=False)  # never logged


SENTENCE_END_CHARACTERS = (".", "?", "!", "…")
SENTENCE_ABBREVIATIONS = frozenset(
    {"sr.", "sra.", "dr.", "dra.", "prof.", "profª.", "p.ex.", "eng.", "mr.", "mrs.", "ms."}
)
SENTENCE_MAX_PAUSE_SECONDS = 2.0
SENTENCE_MAX_WORDS = 60
SENTENCE_MAX_SECONDS = 20.0
SENTENCE_WORD_SEPARATOR = " "
# Whisper gives the hyphenated part of a word as a word of its own ("motiva", "-nos"): no separator before it.
# A lone "-" (a dash between words) and a negative number ("-5") keep their space.
WORD_ATTACHED_GAP_PATTERN = r" (?=-[^\W\d_])"
WORD_ATTACHED_GAP_REPLACEMENT = ""
PROMPT_TIMECODE_FORMAT = "{minutes:02d}:{seconds:02d}"
PROMPT_TIMECODE_FORMAT_HOURS = "{hours}:{minutes:02d}:{seconds:02d}"
PROMPT_SENTENCE_LINE = "[{index}] ({start}, {duration}s) {speaker}: {text}"
PROMPT_SENTENCE_LINE_NO_SPEAKER = "[{index}] ({start}, {duration}s) {text}"
PROMPT_SENTENCE_MIN_DURATION_SECONDS = 1
PROMPT_SENTENCE_SEPARATOR = "\n"
TOPIC_WINDOW_SENTENCES = 150
TOPIC_WINDOW_OVERLAP_SENTENCES = 20
TOPIC_MIN_SECONDS = 60
ERROR_TOPICS_NO_SENTENCES = "The transcript has no sentences to split into topics."
CLIP_MAX_CANDIDATES_PER_TOPIC = 3
PROMPT_NOT_SET = "not specified"
# A candidate or clip rated below these on the requested subject is discarded as off_subject (FR09, FR10).
CLIP_MIN_SUBJECT_RELEVANCE = 4
CLIP_MIN_SUBJECT_RATING = 4
LOG_SUBJECT_CRITERION_FAILED = "Subject criterion unavailable after its retries; the prompts use the subject alone"
# How the chapters and the criterion are written in the prompts: one line each.
PROMPT_LIST_SEPARATOR = "\n"
PROMPT_CHAPTER_LINE = "- {title}: {summary}"
PROMPT_CRITERION_ITEM = "- {item}"
PROMPT_CRITERION_EMPTY = "- (none)"
# Small batches keep a small model from copying the same ratings to every clip.
CLIP_RATING_BATCH_SIZE = 4
PROMPT_CLIP_HEADER = "Clip {number} ({duration} s):"
PROMPT_CLIP_CUT = "\n(the clip skips part of the talk here)\n"
PROMPT_CLIP_SEPARATOR = "\n\n"
PROMPT_CRITERIA_SEPARATOR = ", "
LOG_CLIP_RATING_IGNORED = "Rating for clip %s ignored: the batch has %d clip(s) and each clip is rated once"
DEFAULT_CLIP_RANKING_ENABLED = "false"
TABLE_TOPICS = "topics"
FK_TOPIC_ID = f"{TABLE_TOPICS}.id"
CLIPS_STATUS_INDEX = "ix_clips_project_id_status"
LLM_PROVIDER_MAX_LENGTH = 64
PROMPT_VERSION_MAX_LENGTH = 64
ERROR_CLIPS_TRANSCRIPT_NOT_READY = "Project {project_id} has no finished transcript yet."
ERROR_CLIP_PROPOSAL_ALREADY_RUNNING = "Clip proposals are already being generated for project {project_id}."
ERROR_INGESTION_DURING_CLIP_PROPOSAL = (
    "The video of project {project_id} cannot be replaced while its clips are being proposed."
)
AUDIT_DETAIL_TRANSCRIPT_ID = "transcript_id"
AUDIT_DETAIL_OPTIONS = "options"
AUDIT_DETAIL_TOPIC_COUNT = "topic_count"
AUDIT_DETAIL_LLM_PROVIDER = "llm_provider"
AUDIT_DETAIL_LLM_MODEL = "llm_model"
AUDIT_DETAIL_PROMPT_VERSION = "prompt_version"
AUDIT_DETAIL_PROMPT_VERSIONS = "prompt_versions"
AUDIT_DETAIL_AI_GENERATED = "ai_generated"
AUDIT_DETAIL_SUBJECT_CRITERION = "subject_criterion"
AUDIT_CLIP_PROPOSED_FIELDS = {"title", "rationale", "intervals", "warnings", "score"}
AUDIT_CLIP_PROPOSAL_COMPLETED_FIELDS = {"clip_count", "discarded_count"}
REPLACEABLE_CLIP_STATUSES = (ClipStatusEnum.PROPOSED, ClipStatusEnum.REJECTED)
LOG_CLIP_PROPOSALS_DROPPED = "Clip proposals of job %s dropped: transcript %s no longer exists"
AUDIT_DETAIL_PREVIOUS_STATUS = "previous_status"
CLIP_REVIEW_AUDIT_ACTIONS = {
    ClipStatusEnum.APPROVED: AuditAction.CLIP_APPROVED,
    ClipStatusEnum.REJECTED: AuditAction.CLIP_REJECTED,
}


# --- Clip rendering (T4.21; FR15, FR17) ---
ERROR_RENDER_PART_ORDER = "Invalid render part: end ({end:.3f} s) must be after start ({start:.3f} s)."
ERROR_RENDER_PARTS_MISMATCH = "A render needs one part per clip interval, in the same order, each containing its interval."
# Output files: H.264 + AAC MP4 for social media; centre crop then scale (FR14 reframing is a centre crop in the MVP).
RENDER_CONTAINER = "mp4"
RENDER_MUXER_OPTIONS = {"movflags": "+faststart"}
RENDER_VIDEO_CODEC = "libx264"
RENDER_PIXEL_FORMAT = "yuv420p"
RENDER_VIDEO_OPTIONS = {"preset": "veryfast", "crf": "20", "maxrate": "8M", "bufsize": "16M"}
RENDER_KEYFRAME_INTERVAL_SECONDS = 2
# The output keeps the source frame rate up to this cap; a source without one gets the default.
RENDER_MAX_FRAME_RATE = 60
RENDER_DEFAULT_FRAME_RATE = 30
RENDER_FRAME_RATE_MAX_DENOMINATOR = 1001
RENDER_AUDIO_CODEC = "aac"
RENDER_AUDIO_BITRATE = 192_000
RENDER_AUDIO_SAMPLE_RATE = 48_000
RENDER_AUDIO_LAYOUT = "stereo"
# Audio is cut as planar float samples at the source rate, so the cut needs no resampling.
RENDER_WORK_AUDIO_FORMAT = "fltp"
RENDER_WORK_AUDIO_DTYPE = "float32"
# Fade at both ends of every part, inside its padding: joins without clicks.
RENDER_AUDIO_FADE_SECONDS = 0.01
# Seek this far before a part, and further back while a stream still starts after it.
RENDER_SEEK_MARGIN_SECONDS = 1
RENDER_SEEK_MARGIN_GROWTH = 2
# The crop leaves equal margins on both sides.
RENDER_CENTRE_DIVISOR = 2
RENDER_CROP_FILTER = "crop"
RENDER_CROP_ARGS = "{width}:{height}:{x}:{y}"
RENDER_SCALE_FILTER = "scale"
RENDER_SCALE_ARGS = "{width}:{height}"
RENDER_SAR_FILTER = "setsar"
RENDER_SQUARE_PIXELS = "1"
RENDER_FORMAT_FILTER = "format"
RENDER_SINK_FILTER = "buffersink"
ERROR_RENDER_FAILED = "Failed to render the clip: {details}"
ERROR_RENDER_PART_OUTSIDE_SOURCE = "Render part starts at {start:.3f} s, after the end of the source ({end:.3f} s)."
ERROR_RENDER_NO_VIDEO_FRAMES = "The source has no video frames for the render part that starts at {start:.3f} s."
RENDERS_DIR = "renders"
# The original is copied into the job's scratch directory under this name, with its own extension.
RENDER_SOURCE_FILE = "source"
RENDER_FILE_NAMES = {AspectRatioEnum.LANDSCAPE: "landscape.mp4", AspectRatioEnum.PORTRAIT: "portrait.mp4"}
# Fixed output sizes (width, height), in the order the formats are listed in the job output.
RENDER_SIZES = {AspectRatioEnum.LANDSCAPE: (1920, 1080), AspectRatioEnum.PORTRAIT: (1080, 1920)}
ERROR_RENDER_SOURCE_KEY_MISSING = "The job has no source video to cut."
ERROR_CLIP_RENDER_INTERNAL = "Unexpected error while rendering the clip; see the worker logs."
LOG_CLIP_RENDER_FAILED = "Render failed for project %s"
LOG_CLIP_RENDER_CANCELLED = "Render job %s cancelled; its files were removed"
LOG_CLIP_RENDER_COMPLETED = "Render job %s: parts=%d, seconds=%.3f, files=%d"
LOG_RENDER_DISCARD_FAILED = "Could not remove the stored files of render job %s"
TABLE_CLIP_RENDERS = "clip_renders"
FK_CLIP_ID = f"{TABLE_CLIPS}.id"
# Silence kept around each part: at most this much, and at most this share of the pause to the next word
# left out, so no sound of it is heard; the audio fades happen inside it.
RENDER_PADDING_SECONDS = 0.1
RENDER_PADDING_PAUSE_SHARE = 0.5
RENDER_MIN_PADDING_SECONDS = 0.0
ERROR_CLIP_NOT_APPROVED = "Clip {clip_id} is not approved; only approved clips are rendered."
ERROR_CLIP_RENDER_ALREADY_RUNNING = "Clip {clip_id} is already being rendered."
ERROR_INGESTION_DURING_RENDER = (
    "The video of project {project_id} cannot be replaced while its clips are being rendered."
)
AUDIT_DETAIL_INTERVALS = "intervals"
AUDIT_DETAIL_PARTS = "parts"
AUDIT_DETAIL_SUBTITLES_STYLE = "subtitles_style"
AUDIT_DETAIL_KEYS = "keys"
# Field of a stored RenderedFile that holds its object storage key.
RENDER_FILE_KEY_FIELD = "key"
AUDIT_CLIP_RENDER_COMPLETED_FIELDS = {"files", "parts"}
RENDERS_ROUTE_TAG = "renders"
CLIP_RENDER_ROUTE = "/{project_id}/clips/{clip_id}/render"
# Rendered files get signed, temporary links like the proxy: one to play, one that downloads the file.
RENDER_CONTENT_TYPE = "video/mp4"
RENDER_DOWNLOAD_NAME = "clip-{number}-{file}"
CONTENT_DISPOSITION_ATTACHMENT = 'attachment; filename="{name}"'

# --- Clip export (T4.24; FR15, FR16, FR19; MS3 §1.3.1, §1.3.4) ---
EXPORTS_ROUTE_TAG = "exports"
CLIP_EXPORT_ROUTE = "/{project_id}/clips/{clip_id}/export"
# The clip's WebVTT for the app's player (T4.22); never cached, so a corrected word shows at the next read.
CLIP_SUBTITLES_ROUTE = "/{project_id}/clips/{clip_id}/subtitles"
CLIP_SUBTITLES_HEADERS = {"Cache-Control": "no-store"}
ERROR_CLIP_EXPORT_NOT_APPROVED = "Clip {clip_id} is not approved; only approved clips are exported."
ERROR_CLIP_NOT_RENDERED = "Clip {clip_id} has no video files yet; it can be exported once its render finishes."
# The subtitles and the metadata are written next to the MP4 files, in the folder of their render job, so they go
# with them when the render is replaced or discarded. They are written again on every export, so a word corrected
# after the render is exported as corrected.
EXPORT_SUBTITLES_FILE = "subtitles.vtt"
EXPORT_METADATA_FILE = "metadata.json"
EXPORT_SUBTITLES_CONTENT_TYPE = "text/vtt; charset=utf-8"
EXPORT_METADATA_CONTENT_TYPE = "application/json"
EXPORT_TEXT_ENCODING = "utf-8"
EXPORT_METADATA_INDENT = 2
# Version of the metadata.json format: a change that breaks its readers gets a new one.
EXPORT_METADATA_VERSION = 1
# The clip's text the AI wrote (FR16); the subtitles are the transcript, word for word (FR15).
EXPORT_AI_GENERATED_FIELDS = ("title", "rationale")


class ExportFileKindEnum(str, Enum):
    VIDEO = "video"
    SUBTITLES = "subtitles"
    METADATA = "metadata"


# WebVTT subtitles (MS3 §1.3.4): cues of whole words, at most two lines each. A new cue starts after the end of a
# sentence, at a new part of the clip, at a change of speaker, after a pause, or when the cue would grow too long.
WEBVTT_HEADER = "WEBVTT"
WEBVTT_CUE_TIMING = "{start} --> {end}"
WEBVTT_TIMESTAMP = "{hours:02d}:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"
WEBVTT_LINE_SEPARATOR = "\n"
WEBVTT_BLOCK_SEPARATOR = "\n\n"
WEBVTT_LINE_MAX_CHARACTERS = 42
WEBVTT_CUE_MAX_LINES = 2
# Shorter than two full lines, so a cue can be read before the next one.
WEBVTT_CUE_MAX_CHARACTERS = 70
WEBVTT_CUE_MAX_SECONDS = 6.0
WEBVTT_CUE_MAX_PAUSE_SECONDS = 1.0
# A word without duration still shows for this long.
WEBVTT_CUE_MIN_SECONDS = 0.04
MILLISECONDS_PER_SECOND = 1000
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
ERROR_SUBTITLE_PARTS_MISMATCH = "Subtitles need the words of every rendered part: {parts} parts, {intervals} intervals."


# Burned-in subtitles: each cue is drawn once with Pillow in the project's caption style, then
# blended into the frames. Only greys: where the subtitles cover the picture its chroma becomes neutral, so the cue
# can be blended into the yuv420p frame without converting its colours.
SUBTITLE_FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")  # fonts-dejavu-core, installed by backend/Dockerfile
SUBTITLE_FONT_FILE = "DejaVuSans.ttf"
SUBTITLE_BOLD_FONT_FILE = "DejaVuSans-Bold.ttf"
SUBTITLE_FONT_CACHE_SIZE = 32
# Font size: a share of the frame's height, but never more than a share of its width, so a full line fits in 9:16.
SUBTITLE_FONT_HEIGHT_SHARE = 0.05
SUBTITLE_FONT_WIDTH_SHARE = 0.034
SUBTITLE_MIN_FONT_SIZE = 8
SUBTITLE_SIDE_MARGIN_SHARE = 0.05  # of the frame's width, on each side
SUBTITLE_BOTTOM_MARGIN_SHARE = 0.12  # of the frame's height, as in the caption previews of the frontend
SUBTITLE_LINE_GAP_SHARE = 0.15  # of the font size
SUBTITLE_BOX_PADDING_X_SHARE = 0.4  # of the font size
SUBTITLE_BOX_PADDING_Y_SHARE = 0.1
SUBTITLE_IMAGE_MODE = "RGBA"
SUBTITLE_PREMULTIPLIED_MODE = "RGBa"
SUBTITLE_TEXT_ANCHOR = "la"  # left, ascender
SUBTITLE_TRANSPARENT = (0, 0, 0, 0)
SUBTITLE_OPAQUE = 255
GREY_WHITE = 255
GREY_BLACK = 0
GREY_INK = 17


@dataclass(frozen=True)
class SubtitleLook:
    bold: bool
    size_scale: float  # of the font size
    text_grey: int
    stroke_grey: int
    stroke_share: float  # width of the outline, of the font size; 0 for none
    box_grey: Optional[int]  # a box behind each line, or None
    opacity: float


# The four caption styles of the New Project form. The text is never changed (no capitals in "bold"): FR15.
SUBTITLE_LOOKS = {
    CaptionStyle.CLASSIC: SubtitleLook(
        bold=False, size_scale=1.0, text_grey=GREY_WHITE, stroke_grey=GREY_BLACK, stroke_share=0.08, box_grey=None,
        opacity=1.0,
    ),
    CaptionStyle.BOLD: SubtitleLook(
        bold=True, size_scale=1.1, text_grey=GREY_WHITE, stroke_grey=GREY_BLACK, stroke_share=0.12, box_grey=None,
        opacity=1.0,
    ),
    CaptionStyle.BOXED: SubtitleLook(
        bold=False, size_scale=1.0, text_grey=GREY_INK, stroke_grey=GREY_INK, stroke_share=0.0, box_grey=GREY_WHITE,
        opacity=1.0,
    ),
    CaptionStyle.MINIMAL: SubtitleLook(
        bold=False, size_scale=0.85, text_grey=GREY_WHITE, stroke_grey=GREY_BLACK, stroke_share=0.04, box_grey=None,
        opacity=0.9,
    ),
}


# Blending into the encoder's yuv420p frames, limited range: luma goes from 16 (black) to 235 (white) and greys have
# neutral chroma; one chroma sample covers 2 x 2 pixels.
SUBTITLE_LUMA_BLACK = 16
SUBTITLE_LUMA_RANGE = 219
SUBTITLE_NEUTRAL_CHROMA = 128
SUBTITLE_CHROMA_SUBSAMPLING = 2

# --- Transcript corrections (T4.9; FR18) ---
TRANSCRIPT_WORD_ROUTE = "/{project_id}/transcript/words/{position}"
TRANSCRIPT_WORD_MAX_LENGTH = 100
TRANSCRIPT_WORD_PATTERN = r"^\S+$"
ERROR_TRANSCRIPT_WORD_NOT_FOUND = "The transcript of project {project_id} has no word at position {position}."
AUDIT_DETAIL_WORD_POSITION = "word_position"
AUDIT_DETAIL_OLD_TEXT = "old_text"
AUDIT_DETAIL_NEW_TEXT = "new_text"
TRANSCRIPT_SPEAKER_ROUTE = "/{project_id}/transcript/speakers/{label}"
ERROR_TRANSCRIPT_SPEAKER_NOT_FOUND = "The transcript of project {project_id} has no speaker {label}."
ERROR_TRANSCRIPT_SPEAKER_NAME_TAKEN = "Speaker {label} is already called {name!r}; give each speaker its own name."
AUDIT_DETAIL_SPEAKER_LABEL = "speaker_label"
AUDIT_DETAIL_OLD_NAME = "old_name"
AUDIT_DETAIL_NEW_NAME = "new_name"

# --- Notifications (T4.39) ---
TABLE_NOTIFICATIONS = "notifications"
# A user's notifications are always read newest first.
NOTIFICATIONS_USER_CREATED_INDEX = "ix_notifications_user_id_created_at"
NOTIFICATION_EMAIL_NO_ATTEMPTS = 0
# Only these endings notify; a job the user cancelled notifies nobody.
NOTIFIED_JOB_STATUSES = (JobStatusEnum.COMPLETED, JobStatusEnum.FAILED)
NOTIFICATIONS_ROUTE_PREFIX = "/notifications"
NOTIFICATIONS_ROUTE_TAG = "notifications"
NOTIFICATION_ROUTE = "/{notification_id}"
NOTIFICATION_READ_ROUTE = "/{notification_id}/read"
NOTIFICATIONS_READ_ALL_ROUTE = "/read-all"
# The read notifications, as a collection to delete.
NOTIFICATIONS_READ_ROUTE = "/read"
NOTIFICATION_SETTINGS_ROUTE = "/settings"
NOTIFICATION_LIST_MIN_LIMIT = 1
NOTIFICATION_LIST_DEFAULT_LIMIT = 20
NOTIFICATION_LIST_MAX_LIMIT = 100
NOTIFICATION_LIST_MIN_OFFSET = 0
ERROR_INVALID_NOTIFICATION_ID = "Invalid notification ID: {notification_id!r}"
ERROR_NOTIFICATION_NOT_FOUND = "Notification not found: {notification_id}"
NOTIFICATIONS_WS_ROUTE = "/ws"
# Messages a socket may still owe its client; one that falls this far behind reads the list again when it reconnects.
NOTIFICATION_QUEUE_SIZE = 100


class NotificationEmailStatus(str, Enum):
    """Where the optional email of a notification stands; a notification without an email has none."""
    PENDING = "pending"  # waiting in the queue of the email sender
    SENT = "sent"
    FAILED = "failed"  # every attempt failed; the job is never changed


class NotificationEventType(str, Enum):
    """Messages of the notifications socket."""
    READY = "ready"  # the server is watching: the client reads the list now, so nothing created meanwhile is missed
    CREATED = "created"


# The endings whose notification may also go by email: the transcript is ready, the clip proposals are generated.
EMAILED_NOTIFICATIONS = (
    (JobTypeEnum.TRANSCRIPTION, JobStatusEnum.COMPLETED),
    (JobTypeEnum.CLIP_PROPOSAL, JobStatusEnum.COMPLETED),
)
# The project's page in the frontend, after APP_PUBLIC_URL.
PROJECT_PAGE_PATH = "/app/projects/{project_id}"
EMAIL_SUBJECTS = {
    JobTypeEnum.TRANSCRIPTION: 'The transcript of "{title}" is ready',
    JobTypeEnum.CLIP_PROPOSAL: 'Clip proposals for "{title}" are ready',
}
EMAIL_EVENTS = {
    JobTypeEnum.TRANSCRIPTION: "The transcript is ready",
    JobTypeEnum.CLIP_PROPOSAL: "The clip proposals are ready",
}
# Only the project's title and link: never transcript text or media links (T4.39).
EMAIL_BODY = (
    "Hello {name},\n\n"
    '{event} for your project "{title}".\n\n'
    "Open the project: {link}\n\n"
    "You get this email because email notifications are on in Settings > Notifications. "
    "You can turn them off there at any time.\n\n"
    "SynopStudio\n"
)
ERROR_EMAIL_NOT_SENT = "The SMTP server did not accept the notification email."
# Backend to its email sender; durable, so an email waits while the sender or the SMTP server is down.
NOTIFICATIONS_EXCHANGE = "notifications"
NOTIFICATION_EMAILS_QUEUE = "notification.emails"
NOTIFICATION_EMAIL_ROUTING_KEY = "notification.email"
# A send that fails is tried again after a pause; after this many attempts the email is given up (FAILED).
EMAIL_MAX_ATTEMPTS = 5
EMAIL_RETRY_SECONDS = 30.0
LOG_EMAIL_SENDER_UNAVAILABLE = "Email sender cannot reach the broker or the database, retrying: %s"
LOG_EMAIL_REQUEST_INVALID = "Invalid email request discarded: %s"
LOG_EMAIL_SENDER_FAILED = "Email of notification %s could not be handled"
LOG_EMAIL_SENT = "Email of notification %s sent"
LOG_EMAIL_RETRY = "Email of notification %s not sent (attempt %d), trying again"
LOG_EMAIL_GIVEN_UP = "Email of notification %s not sent after %d attempts; given up"


# --- Evaluation dataset (T4.26, docs/evaluation-dataset.md) ---
class RecordingKindEnum(str, Enum):
    """Kind of recording in the evaluation dataset; the dataset holds one of each."""
    LECTURE = "lecture"
    DEBATE = "debate"
    CONFERENCE = "conference"


EVALUATION_FORMAT_VERSION = 1
EVALUATION_RECORDING_MIN_SECONDS = 20 * 60
EVALUATION_RECORDING_MAX_SECONDS = 60 * 60
# The hand-made transcript covers exactly this stretch of each recording.
EVALUATION_WINDOW_SECONDS = 5 * 60
# Half of the 0.1 s precision of the annotated times.
EVALUATION_TIME_TOLERANCE_SECONDS = 0.05
EVALUATION_CLIP_COUNT = 5
EVALUATION_TEXT_MIN_LENGTH = 1
EVALUATION_PERMISSIONS_DIR = "permissions"
# Recording ids are the kind and a number, e.g. lecture-01.
EVALUATION_RECORDING_ID_SEPARATOR = "-"
EVALUATION_RECORDING_ID_PATTERN = rf"^[a-z]+{EVALUATION_RECORDING_ID_SEPARATOR}[0-9]{{2}}$"
# A file directly inside the permissions folder of the shared folder.
EVALUATION_PERMISSION_DOCUMENT_PATTERN = rf"^{EVALUATION_PERMISSIONS_DIR}/[^/\\]+$"
EVALUATION_SPEAKER_LABEL_PATTERN = r"^S[1-9][0-9]*$"
ERROR_EVALUATION_TIME_ORDER = "Invalid interval: end ({end:.1f} s) must be after start ({start:.1f} s)."
ERROR_EVALUATION_RECORDING_ID_KIND = "Recording id {id!r} must start with its kind {kind!r}."
ERROR_EVALUATION_WINDOW_LENGTH = "The transcript window lasts {seconds:.1f} s; it must last {expected} s."
ERROR_EVALUATION_WINDOW_OUTSIDE = (
    "The transcript window ends at {end:.1f} s, after the end of the recording ({duration:.1f} s)."
)
ERROR_EVALUATION_SPEAKER_DUPLICATE = "Speaker {label!r} is declared more than once."
ERROR_EVALUATION_SPEAKER_UNKNOWN = "The turn at {start:.1f} s has speaker {label!r}, which is not declared in speakers."
ERROR_EVALUATION_SPEAKER_SILENT = "Speaker {label!r} has no turn in the transcript window."
ERROR_EVALUATION_TURN_ORDER = (
    "The turn at {start:.1f} s starts before the previous one ({previous:.1f} s); turns must be sorted by start."
)
ERROR_EVALUATION_TURN_OUTSIDE = (
    "The turn {start:.1f}-{end:.1f} s is outside the transcript window ({window_start:.1f}-{window_end:.1f} s)."
)
ERROR_EVALUATION_CLIP_DURATION = "The clip {start:.1f}-{end:.1f} s lasts {seconds:.1f} s; it must last {min} to {max} s."
ERROR_EVALUATION_CLIP_OUTSIDE = (
    "The clip {start:.1f}-{end:.1f} s ends after the end of the recording ({duration:.1f} s)."
)
ERROR_EVALUATION_CLIP_OVERLAP = "The clip at {start:.1f} s overlaps the one that ends at {end:.1f} s."
ERROR_EVALUATION_RECORDING_DUPLICATE = "Recording id {id!r} appears more than once in the dataset."
ERROR_EVALUATION_KINDS = "The dataset must hold one recording of each kind ({expected}); it holds: {found}."


def _csv(name: str, default: str) -> Tuple[str, ...]:
    raw = os.environ.get(name, default)
    return tuple(item.strip().lower() for item in raw.split(LIST_SEPARATOR) if item.strip())


def _optional_env(name: str) -> Optional[str]:
    """The value of an environment variable, or None when it is unset or empty (compose passes ${VAR:-} as empty)."""
    return os.environ.get(name) or None


@dataclass(frozen=True)
class Settings:
    media_root: Path
    rabbitmq_url: str
    s3_endpoint_url: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str
    s3_public_endpoint_url: str
    s3_signed_url_ttl_seconds: int
    allowed_source_domains: Tuple[str, ...]
    allowed_extensions: Tuple[str, ...]
    allowed_video_codecs: Tuple[str, ...]
    allowed_audio_codecs: Tuple[str, ...]
    max_duration_seconds: int
    max_upload_bytes: int
    upload_chunk_size_bytes: int
    upload_session_ttl_seconds: int
    sweep_interval_seconds: int
    job_stalled_after_seconds: int
    job_download_stalled_after_seconds: int
    log_level: str
    whisper_model: str
    whisper_device: str
    whisper_compute_type: str
    speech_cpu_threads: int
    speech_models_dir: Path
    low_confidence_threshold: float
    diarization_enabled: bool
    diarization_model: str
    default_language: str
    database_url: str
    database_echo: bool
    session_ttl_seconds: int
    session_cookie_secure: bool
    job_queued_stalled_after_seconds: int
    allowed_document_extensions: Tuple[str, ...]
    max_document_bytes: int
    max_documents_per_project: int
    keycloak_public_url: str
    keycloak_internal_url: str
    keycloak_realm: str
    keycloak_client_id: str
    keycloak_client_secret: str
    app_public_url: str
    api_public_path: str
    idp_timeout_seconds: int
    login_request_ttl_seconds: int
    reauth_max_age_seconds: int
    llm_log_content: bool
    clip_ranking_enabled: bool
    llm_config_file: Path
    llm_profile: Optional[str]  # None: default_profile of the file
    llm_base_url: Optional[str]  # None: the profile's value
    llm_model: Optional[str]
    llm_timeout_seconds: Optional[float]
    hf_token: Optional[str] = field(default=None, repr=False)
    smtp_host: Optional[str] = None  # None: no email is sent; the dashboard notifications still work
    smtp_port: int = DEFAULT_SMTP_PORT
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = field(default=None, repr=False)
    smtp_starttls: bool = True
    smtp_from: str = DEFAULT_SMTP_FROM
    smtp_timeout_seconds: int = DEFAULT_SMTP_TIMEOUT_SECONDS

    @property
    def email_enabled(self) -> bool:
        return self.smtp_host is not None


@lru_cache
def get_settings() -> Settings:
    """Load settings from environment variables (cached; call get_settings.cache_clear() after changing env)."""
    llm_timeout_seconds = _optional_env("LLM_TIMEOUT_SECONDS")
    return Settings(
        media_root=Path(os.environ.get("MEDIA_ROOT", DEFAULT_MEDIA_ROOT)),
        rabbitmq_url=os.environ.get("RABBITMQ_URL", DEFAULT_RABBITMQ_URL),
        s3_endpoint_url=os.environ.get("S3_ENDPOINT_URL", DEFAULT_S3_ENDPOINT_URL),
        s3_access_key=os.environ.get("S3_ACCESS_KEY", DEFAULT_S3_ACCESS_KEY),
        s3_secret_key=os.environ.get("S3_SECRET_KEY", DEFAULT_S3_SECRET_KEY),
        s3_bucket=os.environ.get("S3_BUCKET", DEFAULT_S3_BUCKET),
        s3_public_endpoint_url=os.environ.get("S3_PUBLIC_ENDPOINT_URL", DEFAULT_S3_PUBLIC_ENDPOINT_URL),
        s3_signed_url_ttl_seconds=int(os.environ.get("S3_SIGNED_URL_TTL_SECONDS", DEFAULT_S3_SIGNED_URL_TTL_SECONDS)),
        allowed_source_domains=_csv("ALLOWED_SOURCE_DOMAINS", DEFAULT_ALLOWED_SOURCE_DOMAINS),
        allowed_extensions=_csv("ALLOWED_EXTENSIONS", DEFAULT_ALLOWED_EXTENSIONS),
        allowed_video_codecs=_csv("ALLOWED_VIDEO_CODECS", DEFAULT_ALLOWED_VIDEO_CODECS),
        allowed_audio_codecs=_csv("ALLOWED_AUDIO_CODECS", DEFAULT_ALLOWED_AUDIO_CODECS),
        max_duration_seconds=int(os.environ.get("MAX_DURATION_SECONDS", DEFAULT_MAX_DURATION_SECONDS)),
        max_upload_bytes=int(os.environ.get("MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES)),
        upload_chunk_size_bytes=int(os.environ.get("UPLOAD_CHUNK_SIZE_BYTES", DEFAULT_UPLOAD_CHUNK_SIZE_BYTES)),
        upload_session_ttl_seconds=int(os.environ.get("UPLOAD_SESSION_TTL_SECONDS", DEFAULT_UPLOAD_SESSION_TTL_SECONDS)),
        sweep_interval_seconds=int(os.environ.get("SWEEP_INTERVAL_SECONDS", DEFAULT_SWEEP_INTERVAL_SECONDS)),
        job_stalled_after_seconds=int(os.environ.get("JOB_STALLED_AFTER_SECONDS", DEFAULT_JOB_STALLED_AFTER_SECONDS)),
        job_download_stalled_after_seconds=int(
            os.environ.get("JOB_DOWNLOAD_STALLED_AFTER_SECONDS", DEFAULT_JOB_DOWNLOAD_STALLED_AFTER_SECONDS)
        ),
        job_queued_stalled_after_seconds=int(
            os.environ.get("JOB_QUEUED_STALLED_AFTER_SECONDS", DEFAULT_JOB_QUEUED_STALLED_AFTER_SECONDS)
        ),
        log_level=os.environ.get("LOG_LEVEL", DEFAULT_LOG_LEVEL).upper(),
        whisper_model=os.environ.get("WHISPER_MODEL", DEFAULT_WHISPER_MODEL),
        whisper_device=os.environ.get("WHISPER_DEVICE", DEFAULT_WHISPER_DEVICE),
        whisper_compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", DEFAULT_WHISPER_COMPUTE_TYPE),
        speech_cpu_threads=int(os.environ.get("SPEECH_CPU_THREADS", DEFAULT_SPEECH_CPU_THREADS)),
        speech_models_dir=Path(os.environ.get("SPEECH_MODELS_DIR", DEFAULT_SPEECH_MODELS_DIR)),
        low_confidence_threshold=float(
            os.environ.get("LOW_CONFIDENCE_THRESHOLD", DEFAULT_LOW_CONFIDENCE_THRESHOLD)
        ),
        diarization_enabled=os.environ.get("DIARIZATION_ENABLED", DEFAULT_DIARIZATION_ENABLED).lower() == ENV_TRUE_VALUE,
        diarization_model=os.environ.get("DIARIZATION_MODEL", DEFAULT_DIARIZATION_MODEL),
        default_language=os.environ.get("DEFAULT_LANGUAGE", DEFAULT_LANGUAGE),
        database_url=os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL),
        database_echo=os.environ.get("DATABASE_ECHO", DEFAULT_DATABASE_ECHO).lower() == ENV_TRUE_VALUE,
        allowed_document_extensions=_csv("ALLOWED_DOCUMENT_EXTENSIONS", DEFAULT_ALLOWED_DOCUMENT_EXTENSIONS),
        max_document_bytes=int(os.environ.get("MAX_DOCUMENT_BYTES", DEFAULT_MAX_DOCUMENT_BYTES)),
        max_documents_per_project=int(
            os.environ.get("MAX_DOCUMENTS_PER_PROJECT", DEFAULT_MAX_DOCUMENTS_PER_PROJECT)
        ),
        session_ttl_seconds=int(os.environ.get("SESSION_TTL_SECONDS", DEFAULT_SESSION_TTL_SECONDS)),
        session_cookie_secure=(
            os.environ.get("SESSION_COOKIE_SECURE", DEFAULT_SESSION_COOKIE_SECURE).lower() == ENV_TRUE_VALUE
        ),
        keycloak_public_url=os.environ.get("KEYCLOAK_PUBLIC_URL", DEFAULT_KEYCLOAK_PUBLIC_URL),
        keycloak_internal_url=os.environ.get("KEYCLOAK_INTERNAL_URL", DEFAULT_KEYCLOAK_INTERNAL_URL),
        keycloak_realm=os.environ.get("KEYCLOAK_REALM", DEFAULT_KEYCLOAK_REALM),
        keycloak_client_id=os.environ.get("KEYCLOAK_CLIENT_ID", DEFAULT_KEYCLOAK_CLIENT_ID),
        keycloak_client_secret=os.environ.get("KEYCLOAK_CLIENT_SECRET", DEFAULT_KEYCLOAK_CLIENT_SECRET),
        app_public_url=os.environ.get("APP_PUBLIC_URL", DEFAULT_APP_PUBLIC_URL),
        api_public_path=os.environ.get("API_PUBLIC_PATH", DEFAULT_API_PUBLIC_PATH),
        idp_timeout_seconds=int(os.environ.get("IDP_TIMEOUT_SECONDS", DEFAULT_IDP_TIMEOUT_SECONDS)),
        login_request_ttl_seconds=int(
            os.environ.get("LOGIN_REQUEST_TTL_SECONDS", DEFAULT_LOGIN_REQUEST_TTL_SECONDS)
        ),
        reauth_max_age_seconds=int(os.environ.get("REAUTH_MAX_AGE_SECONDS", DEFAULT_REAUTH_MAX_AGE_SECONDS)),
        llm_log_content=os.environ.get("LLM_LOG_CONTENT", DEFAULT_LLM_LOG_CONTENT).lower() == ENV_TRUE_VALUE,
        clip_ranking_enabled=os.environ.get("CLIP_RANKING_ENABLED", DEFAULT_CLIP_RANKING_ENABLED).lower()
        == ENV_TRUE_VALUE,
        llm_config_file=Path(_optional_env("LLM_CONFIG_FILE") or DEFAULT_LLM_CONFIG_FILE),
        llm_profile=_optional_env("LLM_PROFILE"),
        llm_base_url=_optional_env("LLM_BASE_URL"),
        llm_model=_optional_env("LLM_MODEL"),
        llm_timeout_seconds=float(llm_timeout_seconds) if llm_timeout_seconds else None,
        hf_token=_optional_env("HF_TOKEN"),
        smtp_host=_optional_env("SMTP_HOST"),
        smtp_port=int(os.environ.get("SMTP_PORT", DEFAULT_SMTP_PORT)),
        smtp_username=_optional_env("SMTP_USERNAME"),
        smtp_password=_optional_env("SMTP_PASSWORD"),
        smtp_starttls=os.environ.get("SMTP_STARTTLS", DEFAULT_SMTP_STARTTLS).lower() == ENV_TRUE_VALUE,
        smtp_from=os.environ.get("SMTP_FROM", DEFAULT_SMTP_FROM),
        smtp_timeout_seconds=int(os.environ.get("SMTP_TIMEOUT_SECONDS", DEFAULT_SMTP_TIMEOUT_SECONDS)),
    )