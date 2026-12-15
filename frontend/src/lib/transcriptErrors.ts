// Plain-language messages for what the transcript routes report (FR12, FR13, T4.9).
// An API error carries the backend's message in "detail" (backend/app/api/errors.py).
// Source: backend/app/core/config.py (ERROR_TRANSCRIPT_NOT_FOUND, ERROR_TRANSCRIPT_WORD_NOT_FOUND,
// ERROR_TRANSCRIPT_SPEAKER_NOT_FOUND, ERROR_TRANSCRIPT_SPEAKER_NAME_TAKEN).

import { ApiError, HTTP_STATUS } from "./api";

const MESSAGES = {
  offline: "The connection to the server was lost. Check your internet connection and try again.",
  notReady: "The video hasn't been transcribed yet. The transcript appears here once it is.",
  projectMissing: "This project doesn't exist or has been removed.",
  readFailed: "The transcript couldn't be loaded. Try again in a moment.",
  wordMissing: "This word is no longer in the transcript. Reload the page.",
  speakerMissing: "This speaker is no longer in the transcript. Reload the page.",
  nameTaken: "Another speaker already has this name. Give each speaker its own name.",
  invalidWord: "A word can't be empty or contain spaces.",
  invalidName: "This name can't be used. Check its length and try again.",
  unavailable: "The service is unavailable right now. Try again in a moment.",
  saveFailed: "The change couldn't be saved. Try again.",
} as const;

// The stable part of the backend message when the project exists but has no transcript yet (404).
const NOT_READY_PATTERN = /has no transcript yet\.$/;

/** Whether reading the transcript failed only because the video hasn't been transcribed yet. */
export function isTranscriptNotReady(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status === HTTP_STATUS.notFound &&
    typeof error.detail === "string" &&
    NOT_READY_PATTERN.test(error.detail)
  );
}

/** What to tell the user when the transcript couldn't be read. */
export function readTranscriptErrorMessage(error: unknown): string {
  // fetch rejects with TypeError when there is no answer.
  if (error instanceof TypeError) return MESSAGES.offline;
  if (isTranscriptNotReady(error)) return MESSAGES.notReady;
  if (error instanceof ApiError && error.status === HTTP_STATUS.notFound) return MESSAGES.projectMissing;
  return MESSAGES.readFailed;
}

/** What to tell the user when a word's correction couldn't be saved. */
export function correctWordErrorMessage(error: unknown): string {
  if (error instanceof TypeError) return MESSAGES.offline;
  if (!(error instanceof ApiError)) return MESSAGES.saveFailed;
  switch (error.status) {
    case HTTP_STATUS.notFound:
      return MESSAGES.wordMissing;
    case HTTP_STATUS.unprocessable:
      return MESSAGES.invalidWord;
    case HTTP_STATUS.serviceUnavailable:
      return MESSAGES.unavailable;
    default:
      return MESSAGES.saveFailed;
  }
}

/** What to tell the user when a speaker's new name couldn't be saved. */
export function renameSpeakerErrorMessage(error: unknown): string {
  if (error instanceof TypeError) return MESSAGES.offline;
  if (!(error instanceof ApiError)) return MESSAGES.saveFailed;
  switch (error.status) {
    case HTTP_STATUS.notFound:
      return MESSAGES.speakerMissing;
    case HTTP_STATUS.conflict:
      return MESSAGES.nameTaken;
    case HTTP_STATUS.unprocessable:
      return MESSAGES.invalidName;
    case HTTP_STATUS.serviceUnavailable:
      return MESSAGES.unavailable;
    default:
      return MESSAGES.saveFailed;
  }
}
