// Plain-language messages for what the render routes and the render job report (FR17).
// Source: backend/app/core/config.py (ERROR_CLIP_NOT_APPROVED, ERROR_CLIP_RENDER_ALREADY_RUNNING, JobErrorCodeEnum);
// backend/app/services/workflow/render_pipeline.py (which failures end in which code).

import { ApiError, HTTP_STATUS } from "./api";
import type { Job, JobErrorCode } from "./ingestion";

const MESSAGES = {
  offline: "The connection to the server was lost. Check your internet connection and try again.",
  notApproved: "Only approved clips are turned into video files. Approve the clip first.",
  alreadyRunning: "This clip's video files are already being made.",
  clipMissing: "This clip no longer exists: a newer generation replaced it. Reload the page.",
  unavailable: "The service is unavailable right now. Try again in a moment.",
  requestFailed: "The video files couldn't be requested. Try again.",
  readFailed: "The video files couldn't be loaded. Try again.",
} as const;

// The stable part of each backend message.
const NOT_APPROVED_PATTERN = /is not approved;/;
const ALREADY_RUNNING_PATTERN = /is already being rendered\.$/;

const JOB_ERROR_FALLBACK = "Something went wrong on our side while making the video files. Try again.";

const JOB_ERROR_MESSAGES: Partial<Record<JobErrorCode, string>> = {
  internal_error: JOB_ERROR_FALLBACK,
  timeout: "Making the video files stopped responding and was cancelled. Try again.",
  corrupted_media: "The original video couldn't be read, so the files weren't made.",
  invalid_source: "The clip couldn't be cut from the original video. Generate the clips again and try once more.",
};

/** What to tell the user when asking for a render failed. */
export function renderRequestErrorMessage(error: unknown): string {
  // fetch rejects with TypeError when there is no answer.
  if (error instanceof TypeError) return MESSAGES.offline;
  if (!(error instanceof ApiError)) return MESSAGES.requestFailed;
  if (detailMatches(error, NOT_APPROVED_PATTERN)) return MESSAGES.notApproved;
  if (detailMatches(error, ALREADY_RUNNING_PATTERN)) return MESSAGES.alreadyRunning;
  switch (error.status) {
    case HTTP_STATUS.notFound:
      return MESSAGES.clipMissing;
    case HTTP_STATUS.serviceUnavailable:
      return MESSAGES.unavailable;
    default:
      return MESSAGES.requestFailed;
  }
}

/** What to tell the user when reading a clip's render failed. */
export function renderReadErrorMessage(error: unknown): string {
  if (error instanceof TypeError) return MESSAGES.offline;
  if (error instanceof ApiError && error.status === HTTP_STATUS.notFound) return MESSAGES.clipMissing;
  return MESSAGES.readFailed;
}

/** Why a render job failed; the backend's own message stays in job.error_message for support. */
export function renderJobErrorMessage(job: Pick<Job, "error_code">): string {
  return (job.error_code && JOB_ERROR_MESSAGES[job.error_code]) || JOB_ERROR_FALLBACK;
}

function detailMatches(error: ApiError, pattern: RegExp): boolean {
  return typeof error.detail === "string" && pattern.test(error.detail);
}
