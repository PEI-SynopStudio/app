// Plain-language messages for what the ingestion endpoints and jobs report (FR02).
// An API error carries the backend's descriptive message in "detail" (backend/app/api/errors.py), and each
// case starts the same way every time; a failed job carries a stable JobErrorCodeEnum the UI maps to a message.
// Source: backend/app/core/config.py (ERROR_UNSUPPORTED_EXTENSION, ERROR_INVALID_URL, ERROR_INVALID_TIME_RANGE,
// ERROR_INGESTION_ALREADY_RUNNING, ..., JobErrorCodeEnum).

import { ApiError, HTTP_STATUS } from "./api";
import type { Job, JobErrorCode } from "./ingestion";
import { FILE_MESSAGES, LINK_MESSAGES, RANGE_MESSAGES } from "./videoSource";

export type IngestionAction = "upload" | "link";

const MESSAGES = {
  licence: "Confirm the project's licence and authorship before importing a video.",
  projectMissing: "This project doesn't exist or has been removed.",
  uploadIncomplete: "Some parts of the file didn't arrive. Resume the upload to send them.",
  uploadExpired: "This upload is no longer available. Choose the file again to start over.",
  chunkRejected: "Part of the file didn't arrive correctly. Resume the upload to send it again.",
  ingestionRunning: "This project is already importing a video. Wait for it to finish.",
  transcriptionRunning: "This project's video is being transcribed, so it can't be replaced now.",
  clipsRunning: "Clips are being proposed for this project's video, so it can't be replaced now.",
  busy: "This project is busy with another task. Try again when it finishes.",
  unavailable: "The service is unavailable right now. Try again in a moment.",
  offline: "The connection to the server was lost. Check your internet connection and try again.",
  upload: "This file can't be uploaded. Check that it is a supported video and try again.",
  link: "This link can't be imported. Check that it is a link to a single video and try again.",
  cancelEnded: "The import had already ended, so there was nothing to cancel.",
  cancelFailed: "The import couldn't be cancelled. Try again.",
} as const;

// The stable beginning of each backend message, with what the user sees instead.
const DETAIL_MESSAGES: { pattern: RegExp; message: string }[] = [
  { pattern: /^File rejected: extension/, message: FILE_MESSAGES.extension },
  { pattern: /^File rejected: MIME type/, message: FILE_MESSAGES.mimeType },
  { pattern: /^File rejected: the file is empty/, message: FILE_MESSAGES.empty },
  { pattern: /^File rejected: \d+ bytes exceeds/, message: FILE_MESSAGES.tooLarge },
  { pattern: /^Invalid URL/, message: LINK_MESSAGES.invalid },
  { pattern: /^Source domain not allowed/, message: LINK_MESSAGES.domain },
  { pattern: /^Invalid time range/, message: RANGE_MESSAGES.pastEnd },
  { pattern: /^(Invalid timecode|Seconds must be below|Minutes must be below)/, message: RANGE_MESSAGES.timecode },
  { pattern: /^Upload incomplete/, message: MESSAGES.uploadIncomplete },
  { pattern: /^(Upload not found|Invalid upload ID)/, message: MESSAGES.uploadExpired },
  { pattern: /^Chunk (index )?\d+/, message: MESSAGES.chunkRejected },
  { pattern: /^Ingestion refused: the project licence/, message: MESSAGES.licence },
  { pattern: /^(Project not found|Invalid project ID)/, message: MESSAGES.projectMissing },
  { pattern: /^An ingestion is already running/, message: MESSAGES.ingestionRunning },
  { pattern: /while it is being transcribed\.$/, message: MESSAGES.transcriptionRunning },
  { pattern: /while its clips are being proposed\.$/, message: MESSAGES.clipsRunning },
];

const JOB_ERROR_MESSAGES: Record<JobErrorCode, string> = {
  invalid_source: "The video source isn't valid. Check the file or the link and try again.",
  source_unavailable:
    "The video can't be reached. Only public or unlisted videos can be imported, and live streams only after they end.",
  duration_limit_exceeded: FILE_MESSAGES.tooLong,
  corrupted_media: "The video file is damaged and can't be read. Export it again and try once more.",
  no_audio_track: "The video has no audio track, and the clips are built from what is said.",
  unsupported_format:
    "The video uses a format that isn't supported. Use H.264, H.265, VP9 or AV1 video with AAC, MP3, Opus or PCM audio.",
  silent_audio: "The video's audio is silent, so there is no speech to work with.",
  internal_error: "Something went wrong on our side while processing the video. Try again.",
  timeout: "The processing stopped responding and was cancelled. Try again.",
  no_speech_detected: "No speech was found in the video.",
  model_unavailable: "The AI service is unavailable right now. Try again later.",
  llm_invalid_response: "The AI gave an answer that couldn't be used. Try again.",
};
const JOB_ERROR_FALLBACK = JOB_ERROR_MESSAGES.internal_error;

/** What to tell the user when starting an upload or a link import failed. */
export function ingestionErrorMessage(error: unknown, action: IngestionAction): string {
  // fetch, and putChunk, reject with TypeError when there is no answer.
  if (error instanceof TypeError) return MESSAGES.offline;
  if (!(error instanceof ApiError)) return MESSAGES[action];

  if (typeof error.detail === "string") {
    const known = detailMessage(error.detail);
    if (known) return known;
  }
  switch (error.status) {
    case HTTP_STATUS.forbidden:
      return MESSAGES.licence;
    case HTTP_STATUS.notFound:
      return MESSAGES.projectMissing;
    case HTTP_STATUS.conflict:
      return MESSAGES.busy;
    case HTTP_STATUS.serviceUnavailable:
      return MESSAGES.unavailable;
    default:
      return MESSAGES[action];
  }
}

/** What to tell the user when cancelling an import failed; a 409 means the job had already ended. */
export function cancelErrorMessage(error: unknown): string {
  if (error instanceof TypeError) return MESSAGES.offline;
  if (!(error instanceof ApiError)) return MESSAGES.cancelFailed;
  switch (error.status) {
    case HTTP_STATUS.notFound:
      return MESSAGES.projectMissing;
    case HTTP_STATUS.conflict:
      return MESSAGES.cancelEnded;
    default:
      return MESSAGES.cancelFailed;
  }
}

/** Why a job failed, in plain language; the backend's own message stays in job.error_message for support. */
export function jobErrorMessage(job: Pick<Job, "error_code" | "error_message">): string {
  // The worker reports a rule the API also checks (a range past the end of a linked video, say) as
  // invalid_source, with the API's own message.
  const known = job.error_code === "invalid_source" && job.error_message ? detailMessage(job.error_message) : null;
  return known ?? (job.error_code ? JOB_ERROR_MESSAGES[job.error_code] : JOB_ERROR_FALLBACK);
}

function detailMessage(detail: string): string | null {
  return DETAIL_MESSAGES.find(({ pattern }) => pattern.test(detail))?.message ?? null;
}
