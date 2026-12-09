// Resumable chunked upload of a video (FR02 step 1). The file goes in the backend's chunk size, a few chunks at
// a time; when the connection drops it waits, asks the backend which chunks are missing and sends only those.
// The upload ID is kept in localStorage, so after a reload choosing the same file again continues the upload.
// Source: backend/app/api/uploads.py (start, chunk, read, complete); backend/app/services/video/uploads.py.

import { ApiError, HTTP_STATUS } from "./api";
import {
  completeUpload,
  putChunk,
  readIngestion,
  readUpload,
  startUpload,
  type Job,
  type JobStatus,
  type Timecodes,
  type UploadProgress,
} from "./ingestion";

/** Chunks sent at the same time: enough to keep the connection busy, few enough to resume quickly. */
const PARALLEL_CHUNKS = 3;
/** Waits between attempts after a failure; the last one repeats. */
const RETRY_DELAYS_MS = [1_000, 2_000, 5_000, 10_000, 30_000];
/** Server errors (5xx) in a row before the upload stops; network failures are retried until cancelled. */
const MAX_SERVER_FAILURES = 5;
const SERVER_ERROR_MIN = 500;
const PENDING_KEY_PREFIX = "synopstudio.pendingUpload.";
// A job in one of these states, found after a completion whose answer was lost, means the completion went through.
const STARTED_JOB_STATUSES: readonly JobStatus[] = ["pending", "queued", "processing"];

export type UploadPhase = "starting" | "uploading" | "reconnecting" | "completing";

export interface UploadState {
  phase: UploadPhase;
  sentBytes: number;
  totalBytes: number;
}

/** What is kept to continue an upload after a reload; the file itself has to be chosen again. */
export interface PendingUpload {
  uploadId: string;
  fileName: string;
  size: number;
  lastModified: number;
  timecodes: Timecodes;
}

export interface UploadOptions {
  projectId: string;
  file: File;
  /** Left out when resuming: the ones chosen when the upload started are used. */
  timecodes?: Timecodes;
  signal: AbortSignal;
  onState: (state: UploadState) => void;
}

export function readPendingUpload(projectId: string): PendingUpload | null {
  try {
    const text = localStorage.getItem(PENDING_KEY_PREFIX + projectId);
    return text ? (JSON.parse(text) as PendingUpload) : null;
  } catch {
    return null;
  }
}

export function forgetPendingUpload(projectId: string): void {
  try {
    localStorage.removeItem(PENDING_KEY_PREFIX + projectId);
  } catch {
    // Storage blocked: there is nothing to forget.
  }
}

function savePendingUpload(projectId: string, pending: PendingUpload): void {
  try {
    localStorage.setItem(PENDING_KEY_PREFIX + projectId, JSON.stringify(pending));
  } catch {
    // Private mode or full storage: the upload still works, only resuming after a reload is lost.
  }
}

/** Whether a chosen file is the one an interrupted upload was sending. */
export function isSameFile(pending: PendingUpload, file: File): boolean {
  return pending.fileName === file.name && pending.size === file.size && pending.lastModified === file.lastModified;
}

/** Uploads the file and queues its ingestion; resolves with the job, rejects with AbortError when cancelled. */
export async function runUpload({ projectId, file, timecodes, signal, onState }: UploadOptions): Promise<Job> {
  const totalBytes = file.size;
  let sentBytes = 0;
  const report = (phase: UploadPhase, bytes = sentBytes) => {
    sentBytes = bytes;
    onState({ phase, sentBytes, totalBytes });
  };
  const retry = <T>(task: (isRetry: boolean) => Promise<T>) =>
    withRetries(task, signal, () => report("reconnecting"));

  report("starting");
  const pending = readPendingUpload(projectId);
  const resumable = pending && isSameFile(pending, file) ? pending : null;
  const chosen = timecodes ?? resumable?.timecodes ?? {};

  let upload = resumable ? await retry(() => findUpload(projectId, resumable.uploadId)) : null;
  if (!upload) {
    upload = await retry(() => startUpload(projectId, file));
    savePendingUpload(projectId, {
      uploadId: upload.upload_id,
      fileName: file.name,
      size: file.size,
      lastModified: file.lastModified,
      timecodes: chosen,
    });
  }

  const session = upload;
  let missing = session.missing_chunks;
  for (;;) {
    await retry(async (isRetry) => {
      // After a failure the backend says what really arrived; chunks in flight may or may not have.
      if (isRetry) missing = (await readUpload(projectId, session.upload_id)).missing_chunks;
      await sendChunks(projectId, file, session, missing, signal, (bytes) => report("uploading", bytes));
    });

    report("completing", totalBytes);
    try {
      const job = await retry(() => completeUpload(projectId, session.upload_id, chosen));
      forgetPendingUpload(projectId);
      return job;
    } catch (error) {
      signal.throwIfAborted();
      if (hasStatus(error, HTTP_STATUS.conflict)) {
        // "Upload incomplete" leaves chunks to send; any other conflict (an ingestion running) is final.
        missing = (await retry(() => readUpload(projectId, session.upload_id))).missing_chunks;
        if (missing.length > 0) continue;
      } else if (hasStatus(error, HTTP_STATUS.notFound)) {
        // The session is gone: either a completion went through and only its answer was lost, or it expired.
        forgetPendingUpload(projectId);
        const job = await retry(() => startedJob(projectId));
        if (job) return job;
      }
      throw error;
    }
  }
}

/** The upload session, or null when it no longer exists (expired after 7 days, or already completed). */
async function findUpload(projectId: string, uploadId: string): Promise<UploadProgress | null> {
  try {
    return await readUpload(projectId, uploadId);
  } catch (error) {
    if (!hasStatus(error, HTTP_STATUS.notFound)) throw error;
    forgetPendingUpload(projectId);
    return null;
  }
}

async function startedJob(projectId: string): Promise<Job | null> {
  const overview = await readIngestion(projectId);
  return overview && STARTED_JOB_STATUSES.includes(overview.job.status) ? overview.job : null;
}

/** Sends the missing chunks, PARALLEL_CHUNKS at a time; on the first failure the others stop and it rejects. */
async function sendChunks(
  projectId: string,
  file: File,
  upload: UploadProgress,
  missing: number[],
  signal: AbortSignal,
  onBytes: (sentBytes: number) => void,
): Promise<void> {
  const chunkBytes = (index: number) => Math.min(upload.chunk_size, file.size - index * upload.chunk_size);
  let confirmed = file.size - missing.reduce((sum, index) => sum + chunkBytes(index), 0);
  const inFlight = new Map<number, number>();
  const report = () => {
    let sending = 0;
    for (const bytes of inFlight.values()) sending += bytes;
    onBytes(confirmed + sending);
  };

  const queue = [...missing];
  const batch = new AbortController();
  const stop = () => batch.abort(signal.reason);
  signal.addEventListener("abort", stop, { once: true });

  const sendNext = async () => {
    while (!batch.signal.aborted) {
      const index = queue.shift();
      if (index === undefined) return;
      const start = index * upload.chunk_size;
      const data = file.slice(start, start + chunkBytes(index));
      await putChunk({
        projectId,
        uploadId: upload.upload_id,
        index,
        data,
        signal: batch.signal,
        onProgress: (bytes) => {
          inFlight.set(index, bytes);
          report();
        },
      });
      inFlight.delete(index);
      confirmed += data.size;
      report();
    }
  };

  report();
  try {
    await Promise.all(Array.from({ length: PARALLEL_CHUNKS }, sendNext));
  } catch (error) {
    batch.abort();
    throw error;
  } finally {
    signal.removeEventListener("abort", stop);
  }
}

/** Runs the task again after network failures (until cancelled) and a few server errors; anything else rejects. */
async function withRetries<T>(
  task: (isRetry: boolean) => Promise<T>,
  signal: AbortSignal,
  onRetry: () => void,
): Promise<T> {
  let attempts = 0;
  let serverFailures = 0;
  for (;;) {
    signal.throwIfAborted();
    try {
      return await task(attempts > 0);
    } catch (error) {
      signal.throwIfAborted();
      const isNetwork = error instanceof TypeError;
      const isServer = error instanceof ApiError && error.status >= SERVER_ERROR_MIN;
      if (isServer) serverFailures += 1;
      if (!(isNetwork || isServer) || serverFailures >= MAX_SERVER_FAILURES) throw error;
      onRetry();
      await waitToRetry(attempts, signal);
      attempts += 1;
    }
  }
}

/** Offline: waits until the browser is back online, then a short pause; otherwise the next backoff delay. */
async function waitToRetry(attempts: number, signal: AbortSignal): Promise<void> {
  if (!navigator.onLine) {
    await waitForEvent(window, "online", signal);
    await sleep(RETRY_DELAYS_MS[0], signal);
    return;
  }
  await sleep(RETRY_DELAYS_MS[Math.min(attempts, RETRY_DELAYS_MS.length - 1)], signal);
}

function sleep(milliseconds: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    }, milliseconds);
    const stop = () => {
      window.clearTimeout(timer);
      reject(signal.reason);
    };
    signal.addEventListener("abort", stop, { once: true });
  });
}

function waitForEvent(target: EventTarget, type: string, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const done = () => {
      signal.removeEventListener("abort", stop);
      resolve();
    };
    const stop = () => {
      target.removeEventListener(type, done);
      reject(signal.reason);
    };
    target.addEventListener(type, done, { once: true });
    signal.addEventListener("abort", stop, { once: true });
  });
}

function hasStatus(error: unknown, status: number): boolean {
  return error instanceof ApiError && error.status === status;
}
