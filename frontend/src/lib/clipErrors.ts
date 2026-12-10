// Plain-language messages for what the clip routes and the clip proposal job report (FR09, FR10).
// An API error carries the backend's message in "detail" (backend/app/api/errors.py); a failed job carries a
// stable JobErrorCodeEnum.
// Source: backend/app/core/config.py (ERROR_CLIPS_TRANSCRIPT_NOT_READY, ERROR_CLIP_PROPOSAL_ALREADY_RUNNING,
// ERROR_LICENCE_NOT_CONFIRMED, ERROR_CLIP_NOT_FOUND, JobErrorCodeEnum).

import { ApiError, HTTP_STATUS } from "./api";
import type { Job, JobErrorCode } from "./ingestion";

const MESSAGES = {
  offline: "The connection to the server was lost. Check your internet connection and try again.",
  transcriptNotReady: "The video's transcript isn't ready yet. Clips can be generated once it is.",
  alreadyRunning: "Clips are already being generated for this project.",
  licence: "Confirm the project's licence and authorship before generating clips.",
  projectMissing: "This project doesn't exist or has been removed.",
  invalid: "Some settings aren't valid. Check the durations and try again.",
  busy: "This project is busy with another task. Try again when it finishes.",
  unavailable: "The service is unavailable right now. Try again in a moment.",
  requestFailed: "The clips couldn't be requested. Try again in a moment.",
  clipMissing: "This clip no longer exists: a newer generation replaced it. Reload the page.",
  reviewFailed: "The review couldn't be saved. Try again.",
} as const;

// The stable part of each backend message.
const TRANSCRIPT_NOT_READY_PATTERN = /has no finished transcript yet\.$/;
const ALREADY_RUNNING_PATTERN = /^Clip proposals are already being generated/;

const JOB_ERROR_FALLBACK = "Something went wrong on our side while generating the clips. Try again.";

const JOB_ERROR_MESSAGES: Partial<Record<JobErrorCode, string>> = {
  internal_error: JOB_ERROR_FALLBACK,
  timeout: "Generating the clips stopped responding and was cancelled. Try again.",
  model_unavailable: "The AI service is unavailable right now, so no clips were proposed. Try again later.",
  llm_invalid_response: "The AI gave answers that couldn't be used, so no clips were proposed. Try again.",
};

/** Whether asking for clips was refused because the project has no finished transcript (409). */
export function isTranscriptNotReady(error: unknown): boolean {
  return detailMatches(error, TRANSCRIPT_NOT_READY_PATTERN);
}

/** Whether asking for clips was refused because a clip proposal job is already running (409). */
export function isClipProposalRunning(error: unknown): boolean {
  return detailMatches(error, ALREADY_RUNNING_PATTERN);
}

/** What to tell the user when asking for clips failed. */
export function requestClipsErrorMessage(error: unknown): string {
  // fetch rejects with TypeError when there is no answer.
  if (error instanceof TypeError) return MESSAGES.offline;
  if (!(error instanceof ApiError)) return MESSAGES.requestFailed;
  if (isTranscriptNotReady(error)) return MESSAGES.transcriptNotReady;
  if (isClipProposalRunning(error)) return MESSAGES.alreadyRunning;
  switch (error.status) {
    case HTTP_STATUS.forbidden:
      return MESSAGES.licence;
    case HTTP_STATUS.notFound:
      return MESSAGES.projectMissing;
    case HTTP_STATUS.unprocessable:
      return MESSAGES.invalid;
    case HTTP_STATUS.conflict:
      return MESSAGES.busy;
    case HTTP_STATUS.serviceUnavailable:
      return MESSAGES.unavailable;
    default:
      return MESSAGES.requestFailed;
  }
}

/** What to tell the user when approving or rejecting a clip failed; the clip keeps its status. */
export function reviewErrorMessage(error: unknown): string {
  if (error instanceof TypeError) return MESSAGES.offline;
  if (error instanceof ApiError && error.status === HTTP_STATUS.notFound) return MESSAGES.clipMissing;
  return MESSAGES.reviewFailed;
}

/** Why a clip proposal job failed; the backend's own message stays in job.error_message for support. */
export function clipJobErrorMessage(job: Pick<Job, "error_code">): string {
  return (job.error_code && JOB_ERROR_MESSAGES[job.error_code]) || JOB_ERROR_FALLBACK;
}

function detailMatches(error: unknown, pattern: RegExp): boolean {
  return error instanceof ApiError && typeof error.detail === "string" && pattern.test(error.detail);
}