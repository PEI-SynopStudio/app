// Video ingestion (FR02): chunked upload, link import, the latest ingestion job of a project, its cancellation
// and the signed links of the finished video and waveform (T4.5).
// Source: backend/app/api/uploads.py, backend/app/api/ingestion.py, backend/app/api/jobs.py,
// backend/app/schemas/job.py, backend/app/services/video/metadata.py, backend/app/services/video/playback.py;
// routes from backend/app/core/config.py (UPLOADS_ROUTE, MEDIA_ROUTE, JOB_CANCEL_ROUTE, ...).

import {
  ACCEPT_HEADER,
  ApiError,
  apiFetch,
  apiUrl,
  HTTP_STATUS,
  isOkStatus,
  JSON_CONTENT_TYPE,
  parseErrorDetail,
  redirectToLogin,
} from "./api";

const PROJECTS_ROUTE = "/projects";

const ROUTES = {
  uploads: (projectId: string) => `${PROJECTS_ROUTE}/${projectId}/uploads`,
  upload: (projectId: string, uploadId: string) => `${ROUTES.uploads(projectId)}/${uploadId}`,
  chunk: (projectId: string, uploadId: string, index: number) =>
    `${ROUTES.upload(projectId, uploadId)}/chunks/${index}`,
  complete: (projectId: string, uploadId: string) => `${ROUTES.upload(projectId, uploadId)}/complete`,
  urlIngestion: (projectId: string) => `${PROJECTS_ROUTE}/${projectId}/ingestions/url`,
  ingestion: (projectId: string) => `${PROJECTS_ROUTE}/${projectId}/ingestion`,
  media: (projectId: string) => `${PROJECTS_ROUTE}/${projectId}/media`,
  cancelJob: (projectId: string, jobId: string) => `${PROJECTS_ROUTE}/${projectId}/jobs/${jobId}/cancel`,
} as const;

/** The multipart field that carries a chunk (the "chunk" parameter of upload_chunk). */
const CHUNK_FIELD = "chunk";
const PUT_METHOD = "PUT";
/** Same error type fetch throws when there is no answer, so callers handle both the same way. */
const NETWORK_ERROR_MESSAGE = "The connection to the server was lost.";

export type JobStatus = "pending" | "queued" | "processing" | "completed" | "failed" | "cancelled";

export type JobStep =
  | "initializing"
  | "downloading_media"
  | "inspecting_media"
  | "extracting_audio"
  | "generating_proxy"
  | "transcribing"
  | "diarizing"
  | "segmenting_topics"
  | "understanding_request"
  | "proposing_clips"
  | "validating_clips"
  | "ranking_clips"
  | "rendering_clip"
  | "persisting_results"
  | "cleaning_up"
  | "finished";

/** Stable error codes of a failed job (JobErrorCodeEnum); ingestionErrors.ts turns them into messages. */
export type JobErrorCode =
  | "invalid_source"
  | "source_unavailable"
  | "duration_limit_exceeded"
  | "corrupted_media"
  | "no_audio_track"
  | "unsupported_format"
  | "silent_audio"
  | "internal_error"
  | "timeout"
  | "no_speech_detected"
  | "model_unavailable"
  | "llm_invalid_response";

/** JobStatusResponseSchema; progress and step_progress go from 0 to 100 (PROGRESS_MIN, PROGRESS_MAX). */
export interface Job {
  job_id: string;
  project_id: string;
  job_type: "ingestion" | "transcription" | "clip_proposal" | "clip_render";
  status: JobStatus;
  step: JobStep | null;
  step_progress: number;
  progress: number;
  attempt: number;
  error_code: JobErrorCode | null;
  error_message: string | null;
  output: Record<string, unknown> | null;
  /** The text of the current step, e.g. "Downloading from URL". */
  message: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** TechnicalMetadata of a finished ingestion. */
export interface TechnicalMetadata {
  source_type: "upload" | "url";
  source: string;
  container: string;
  duration_seconds: number | null;
  size_bytes: number;
  width: number | null;
  height: number | null;
  aspect_ratio: string | null;
  frame_rate: number | null;
  is_vfr: boolean | null;
  video_codec: string;
  audio_codec: string;
  sample_rate: number | null;
  channels: number | null;
  created_at: string;
}

export interface IngestionOverview {
  job: Job;
  metadata: TechnicalMetadata | null;
}

/** MediaLinks: signed, temporary links to the finished video; ask again before expires_in_seconds runs out. */
export interface MediaLinks {
  proxy_url: string;
  waveform_url: string;
  expires_in_seconds: number;
  /** Second of the original recording where the proxy starts: a time of the original minus this is a time of the proxy. */
  time_offset_seconds: number;
}

/** Waveform (waveform.json): the peak and RMS level of each window of window_seconds, in order. */
export interface Waveform {
  window_seconds: number;
  peaks: number[];
  rms: number[];
}

/** An upload session; missing_chunks lists what is still to send, so an interrupted upload can resume. */
export interface UploadProgress {
  upload_id: string;
  file_name: string;
  size_bytes: number;
  chunk_size: number;
  total_chunks: number;
  missing_chunks: number[];
}

/** Optional part of the video to import, as "SS", "MM:SS" or "HH:MM:SS"; left out = the edge of the video. */
export interface Timecodes {
  start_time?: string;
  end_time?: string;
}

export function startUpload(projectId: string, file: File): Promise<UploadProgress> {
  return apiFetch<UploadProgress>(ROUTES.uploads(projectId), {
    method: "POST",
    // An empty type is left out: the backend accepts it and inspects the content.
    json: { file_name: file.name, size_bytes: file.size, content_type: file.type || undefined },
  });
}

export function readUpload(projectId: string, uploadId: string): Promise<UploadProgress> {
  return apiFetch<UploadProgress>(ROUTES.upload(projectId, uploadId));
}

/** Checks that every chunk arrived and queues the ingestion job (202). */
export function completeUpload(projectId: string, uploadId: string, timecodes: Timecodes): Promise<Job> {
  return apiFetch<Job>(ROUTES.complete(projectId, uploadId), { method: "POST", json: timecodes });
}

/** Queues the import of a link; the slow checks (availability, duration) run in the job. */
export function ingestUrl(projectId: string, url: string, timecodes: Timecodes): Promise<Job> {
  return apiFetch<Job>(ROUTES.urlIngestion(projectId), { method: "POST", json: { url, ...timecodes } });
}

/** The latest ingestion of the project, or null when none was started. */
export async function readIngestion(projectId: string): Promise<IngestionOverview | null> {
  try {
    return await apiFetch<IngestionOverview>(ROUTES.ingestion(projectId));
  } catch (error) {
    if (error instanceof ApiError && error.status === HTTP_STATUS.notFound) return null;
    throw error;
  }
}

/** The job updated last among those given, skipping nulls; ties keep the first. Null when there is none. */
export function newestJob(...jobs: (Job | null)[]): Job | null {
  let newest: Job | null = null;
  for (const job of jobs) {
    if (job && (!newest || Date.parse(job.updated_at) > Date.parse(newest.updated_at))) newest = job;
  }
  return newest;
}

/** Cancels an active job; a 409 means it had already ended. The answer is the job, now cancelled. */
export function cancelJob(projectId: string, jobId: string): Promise<Job> {
  return apiFetch<Job>(ROUTES.cancelJob(projectId, jobId), { method: "POST" });
}

/** Signed links to the proxy video and the waveform; a 409 means the video is not ready yet. */
export function readMediaLinks(projectId: string): Promise<MediaLinks> {
  return apiFetch<MediaLinks>(ROUTES.media(projectId));
}

/**
 * Reads the waveform from its signed link, on the media host rather than /api.
 * A plain GET with no headers of its own, so the browser sends no CORS preflight (the media router only
 * accepts GET and HEAD) and no cookie: the signature in the link is the only credential.
 */
export async function readWaveform(waveformUrl: string, signal?: AbortSignal): Promise<Waveform> {
  const response = await fetch(waveformUrl, { credentials: "omit", signal });
  if (!response.ok) throw new ApiError(response.status, null);
  return (await response.json()) as Waveform;
}

export interface ChunkRequest {
  projectId: string;
  uploadId: string;
  index: number;
  data: Blob;
  signal?: AbortSignal;
  /** Bytes of this chunk sent so far. */
  onProgress?: (sentBytes: number) => void;
}

/**
 * Sends one chunk. XMLHttpRequest instead of fetch: only it reports upload progress.
 * Rejects with ApiError outside 2xx, TypeError when there is no answer (like fetch) and AbortError when aborted.
 */
export function putChunk({ projectId, uploadId, index, data, signal, onProgress }: ChunkRequest): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const abort = () => xhr.abort();
    const done = () => signal?.removeEventListener("abort", abort);

    xhr.open(PUT_METHOD, apiUrl(ROUTES.chunk(projectId, uploadId, index)));
    xhr.setRequestHeader(ACCEPT_HEADER, JSON_CONTENT_TYPE);
    // The multipart body is a little larger than the chunk: never report more than the chunk itself.
    xhr.upload.onprogress = (event) => onProgress?.(Math.min(event.loaded, data.size));
    xhr.onload = () => {
      done();
      if (xhr.status === HTTP_STATUS.unauthorized) redirectToLogin();
      if (isOkStatus(xhr.status)) resolve();
      else reject(new ApiError(xhr.status, parseErrorDetail(xhr.responseText)));
    };
    xhr.onerror = () => {
      done();
      reject(new TypeError(NETWORK_ERROR_MESSAGE));
    };
    xhr.onabort = () => {
      done();
      reject(new DOMException(xhr.statusText, "AbortError"));
    };

    if (signal?.aborted) {
      reject(new DOMException(xhr.statusText, "AbortError"));
      return;
    }
    signal?.addEventListener("abort", abort, { once: true });

    const form = new FormData();
    form.append(CHUNK_FIELD, data);
    xhr.send(form);
  });
}
