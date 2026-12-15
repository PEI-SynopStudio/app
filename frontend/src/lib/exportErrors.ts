// Plain-language messages for what the export route reports (FR19).
// Source: backend/app/core/config.py (ERROR_CLIP_EXPORT_NOT_APPROVED, ERROR_CLIP_NOT_RENDERED).

import { ApiError, HTTP_STATUS } from "./api";

const MESSAGES = {
  offline: "The connection to the server was lost. Check your internet connection and try again.",
  notApproved: "Only approved clips can be exported. Approve the clip on the proposals page first.",
  notRendered: "This clip's video files aren't ready yet. The downloads show up as soon as they are made.",
  clipMissing: "This clip no longer exists: a newer generation replaced it. Reload the page.",
  unavailable: "The service is unavailable right now. Try again in a moment.",
  failed: "The downloads couldn't be prepared. Try again.",
} as const;

// The stable part of each backend message.
const NOT_APPROVED_PATTERN = /only approved clips are exported\.$/;
const NOT_RENDERED_PATTERN = /has no video files yet;/;

/** What to tell the user when reading a clip's export failed. */
export function exportErrorMessage(error: unknown): string {
  // fetch rejects with TypeError when there is no answer.
  if (error instanceof TypeError) return MESSAGES.offline;
  if (!(error instanceof ApiError)) return MESSAGES.failed;
  if (detailMatches(error, NOT_APPROVED_PATTERN)) return MESSAGES.notApproved;
  if (detailMatches(error, NOT_RENDERED_PATTERN)) return MESSAGES.notRendered;
  switch (error.status) {
    case HTTP_STATUS.notFound:
      return MESSAGES.clipMissing;
    case HTTP_STATUS.serviceUnavailable:
      return MESSAGES.unavailable;
    default:
      return MESSAGES.failed;
  }
}

function detailMatches(error: ApiError, pattern: RegExp): boolean {
  return typeof error.detail === "string" && pattern.test(error.detail);
}