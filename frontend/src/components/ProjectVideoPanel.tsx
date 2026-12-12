import { useEffect, useState, type ReactNode } from "react";
import { useIngestionJob } from "../hooks/useIngestionJob";
import { useProjectIngestion } from "../hooks/useProjectIngestion";
import { forgetPendingUpload, isSameFile, readPendingUpload, type PendingUpload } from "../lib/chunkedUpload";
import { newestJob, type Job, type JobStatus, type TechnicalMetadata } from "../lib/ingestion";
import { jobErrorMessage } from "../lib/ingestionErrors";
import type { ProjectStatus } from "../lib/projects";
import {
  cancelIngestion,
  ingestionSourceOf,
  retryIngestion,
  startIngestion,
  type IngestionTask,
} from "../lib/uploadManager";
import { formatBytes, formatTime } from "../lib/utils";
import { ACCEPT_ATTRIBUTE, toTimecodes, type ImportRange } from "../lib/videoSource";
import { IconUpload } from "./Icons";
import { IngestionProgress } from "./IngestionProgress";
import { StatusPanel } from "./StatusPanel";
import { UploadProgress } from "./UploadProgress";
import { ProjectMedia } from "./ProjectMedia";
import { VideoRangeField } from "./VideoRangeField";
import { VideoSourceField, type VideoSource } from "./VideoSourceField";

// A job the server is still on: the import has started.
const ACTIVE_STATUSES: readonly JobStatus[] = ["pending", "queued", "processing"];
// Job statuses that change the project's status (backend/app/services/workflow/ingestion_results.py).
const PROJECT_STATUS_STEPS: readonly JobStatus[] = ["processing", "completed", "failed", "cancelled"];

const MESSAGES = {
  sourceMissing: "Add a video file or a link to continue.",
  submitting: "Starting the import…",
  notStarted: "The import didn't start",
  failedTitle: "Ingestion failed",
  cancelledTitle: "Import cancelled",
  cancelledText: "Choose a video to import it again.",
} as const;

const wrongFileMessage = (pending: PendingUpload) =>
  `This isn't the file that was being uploaded. Choose "${pending.fileName}" (${formatBytes(pending.size)}).`;

type RunningUpload = Extract<IngestionTask, { fileName: string }>;

type View =
  | { kind: "upload"; upload: RunningUpload }
  | { kind: "submitting" }
  | { kind: "taskFailed"; message: string }
  | { kind: "resume"; pending: PendingUpload }
  | { kind: "started"; job: Job }
  | { kind: "ready"; metadata: TechnicalMetadata | null }
  | { kind: "failed"; message: string }
  | { kind: "cancelled" }
  | { kind: "pick" };

interface ProjectVideoPanelProps {
  projectId: string;
  /** Says whether the transcription failed, when the page opens after it did. */
  projectStatus: ProjectStatus;
  /** The project's ingestion job as read from the server, or null when it has none. */
  job: Job | null;
  metadata: TechnicalMetadata | null;
  /** Reads the project again: called when the import finishes while the panel is open. */
  onReload: () => void;
}

/** The project's video: importing it (upload or link), its progress, and the player once it is ready (FR02, T4.5). */
export function ProjectVideoPanel({ projectId, projectStatus, job: loadedJob, metadata, onReload }: ProjectVideoPanelProps) {
  const task = useProjectIngestion(projectId);
  // Read once; updated by hand when this panel discards or cancels it (the upload clears it when it completes).
  const [pending, setPending] = useState(() => readPendingUpload(projectId));

  // The job as the cancel request left it, so the panel changes before the WebSocket says so.
  const [cancelledJob, setCancelledJob] = useState<Job | null>(null);
  const known = newestJob(task?.phase === "started" ? task.job : null, loadedJob, cancelledJob);
  const job = useIngestionJob(projectId, known);
  const view = viewOf(task, pending, job, metadata);

  // The project's status and the video's metadata follow its ingestion job, and only the server has them: read the
  // project again when the job moves on while the panel is open (a new import starts, finishes, fails or is cancelled).
  const step = stepOf(job);
  const changedHere = job !== null && PROJECT_STATUS_STEPS.includes(job.status) && step !== stepOf(loadedJob);
  useEffect(() => {
    if (changedHere) onReload();
  }, [changedHere, step, onReload]);

  function cancel() {
    cancelIngestion(projectId);
    setPending(null);
  }

  function discardPending() {
    forgetPendingUpload(projectId);
    setPending(null);
  }

  function start(source: VideoSource, range: ImportRange) {
    startIngestion(projectId, ingestionSourceOf(source), toTimecodes(range));
  }

  // Resuming leaves the range out: the one chosen when the upload started is used.
  // The running upload now owns the record; keeping it here would bring this view back once it ends.
  function resume(file: File) {
    startIngestion(projectId, { kind: "file", file });
    setPending(null);
  }

  let content: ReactNode;
  switch (view.kind) {
    case "upload":
      content = <UploadProgress upload={view.upload} onCancel={cancel} />;
      break;
    case "submitting":
      content = <StatusPanel title={MESSAGES.submitting} />;
      break;
    case "taskFailed":
      content = (
        <StatusPanel
          title={MESSAGES.notStarted}
          actions={
            <>
              <button type="button" className="btn btn--primary btn--sm" onClick={() => retryIngestion(projectId)}>
                Try again
              </button>
              <button type="button" className="btn btn--ghost btn--sm" onClick={cancel}>
                Choose another video
              </button>
            </>
          }
        >
          {view.message}
        </StatusPanel>
      );
      break;
    case "resume":
      content = <ResumeUpload pending={view.pending} onResume={resume} onDiscard={discardPending} />;
      break;
    case "started":
      content = <IngestionProgress projectId={projectId} job={view.job} onCancelled={setCancelledJob} />;
      break;
    case "ready":
      content = (
        <ProjectMedia
          projectId={projectId}
          projectStatus={projectStatus}
          details={view.metadata && describeVideo(view.metadata)}
        />
      );
      break;
    case "failed":
      content = (
        <>
          <StatusPanel title={MESSAGES.failedTitle}>{view.message}</StatusPanel>
          <VideoPicker onStart={start} />
        </>
      );
      break;
    case "cancelled":
      content = (
        <>
          <StatusPanel title={MESSAGES.cancelledTitle}>{MESSAGES.cancelledText}</StatusPanel>
          <VideoPicker onStart={start} />
        </>
      );
      break;
    case "pick":
      content = <VideoPicker onStart={start} />;
      break;
  }

  // With the transcript beside the player the section takes the page's width.
  return <div className={view.kind === "ready" ? "project-video project-video--wide" : "project-video"}>{content}</div>;
}

function viewOf(
  task: IngestionTask | null,
  pending: PendingUpload | null,
  job: Job | null,
  metadata: TechnicalMetadata | null,
): View {
  if (task) {
    if ("fileName" in task) return { kind: "upload", upload: task };
    if (task.phase === "submitting") return { kind: "submitting" };
    if (task.phase === "failed") return { kind: "taskFailed", message: task.message };
  }
  // An import running in this tab owns the record: a copy read when the panel opened no longer counts.
  if (pending && !task) return { kind: "resume", pending };
  if (job && ACTIVE_STATUSES.includes(job.status)) return { kind: "started", job };
  if (job?.status === "completed") return { kind: "ready", metadata };
  if (job?.status === "failed") return { kind: "failed", message: jobErrorMessage(job) };
  if (job?.status === "cancelled") return { kind: "cancelled" };
  return { kind: "pick" };
}

/** "job id:status": changes when a new job starts or the job changes status, not on every progress report. */
function stepOf(job: Job | null): string | null {
  return job && `${job.job_id}:${job.status}`;
}

/** "1:12:48 · 1920×1080 · mov,mp4,m4a,3gp,3g2,mj2" */
function describeVideo(metadata: TechnicalMetadata): string {
  const parts = [
    metadata.duration_seconds === null ? null : formatTime(metadata.duration_seconds),
    metadata.width && metadata.height ? `${metadata.width}×${metadata.height}` : null,
    metadata.container,
  ];
  return parts.filter(Boolean).join(" · ");
}

interface VideoPickerProps {
  onStart: (source: VideoSource, range: ImportRange) => void;
}

/** Choose a video for a project that has none yet, or whose last import failed or was cancelled. */
function VideoPicker({ onStart }: VideoPickerProps) {
  const [source, setSource] = useState<VideoSource | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Empty = the whole video; null = the typed times aren't a valid range yet (the field says why).
  const [range, setRange] = useState<ImportRange | null>({});

  function changeSource(next: VideoSource | null) {
    setSource(next);
    setRange({});
  }

  return (
    <>
      <VideoSourceField onChange={changeSource} error={error} onError={setError} />
      {source && <VideoRangeField source={source} value={range ?? {}} onChange={setRange} />}
      <div className="form-actions">
        <button
          type="button"
          className="btn btn--primary"
          onClick={() => {
            if (!source) setError(MESSAGES.sourceMissing);
            else if (range) onStart(source, range);
          }}
        >
          Start import
        </button>
      </div>
    </>
  );
}

interface ResumeUploadProps {
  pending: PendingUpload;
  onResume: (file: File) => void;
  onDiscard: () => void;
}

/** After a reload the file is gone from memory: choosing the same one again continues the upload. */
function ResumeUpload({ pending, onResume, onDiscard }: ResumeUploadProps) {
  const [error, setError] = useState<string | null>(null);

  function pick(file: File | undefined) {
    if (!file) return;
    if (!isSameFile(pending, file)) {
      setError(wrongFileMessage(pending));
      return;
    }
    setError(null);
    onResume(file);
  }

  return (
    <div className="source__body">
      <p className="ingestion-status__text">
        The upload of <strong>{pending.fileName}</strong> ({formatBytes(pending.size)}) was interrupted. Choose the
        same file again to continue from where it stopped.
      </p>
      <label className="dropzone">
        <input
          className="sr-only"
          type="file"
          accept={ACCEPT_ATTRIBUTE}
          onChange={(event) => pick(event.target.files?.[0])}
        />
        <span className="dropzone__icon">
          <IconUpload />
        </span>
        <span className="dropzone__title">Choose {pending.fileName}</span>
      </label>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div>
        <button type="button" className="btn btn--ghost btn--sm" onClick={onDiscard}>
          Discard it and choose another video
        </button>
      </div>
    </div>
  );
}
