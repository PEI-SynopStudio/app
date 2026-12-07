import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router";
import { FormSection } from "../../components/FormSection";
import { IconArrowLeft, IconUpload } from "../../components/Icons";
import { IngestionProgress } from "../../components/IngestionProgress";
import { UploadProgress } from "../../components/UploadProgress";
import { VideoPlayer } from "../../components/VideoPlayer";
import { VideoRangeField } from "../../components/VideoRangeField";
import { VideoSourceField, type VideoSource } from "../../components/VideoSourceField";
import { useIngestionJob } from "../../hooks/useIngestionJob";
import { usePageEnter } from "../../hooks/useMotion";
import { useProjectIngestion } from "../../hooks/useProjectIngestion";
import { ApiError, HTTP_STATUS } from "../../lib/api";
import { forgetPendingUpload, isSameFile, readPendingUpload, type PendingUpload } from "../../lib/chunkedUpload";
import { newestJob, readIngestion, type Job, type JobStatus, type TechnicalMetadata } from "../../lib/ingestion";
import { jobErrorMessage } from "../../lib/ingestionErrors";
import { PATHS } from "../../lib/paths";
import { fetchProject, type Project } from "../../lib/projects";
import {
  cancelIngestion,
  ingestionSourceOf,
  retryIngestion,
  startIngestion,
  type IngestionTask,
} from "../../lib/uploadManager";
import { formatBytes, formatTime } from "../../lib/utils";
import { ACCEPT_ATTRIBUTE, toTimecodes, type ImportRange } from "../../lib/videoSource";

// A job the server is still on: the import has started.
const ACTIVE_STATUSES: readonly JobStatus[] = ["pending", "queued", "processing"];

const MESSAGES = {
  loading: "Loading the project…",
  missing: "This project does not exist or has been removed.",
  loadFailed: "The project couldn't be loaded. Check your connection and try again.",
  sourceMissing: "Add a video file or a link to continue.",
  submitting: "Starting the import…",
  failedTitle: "Ingestion failed",
  cancelledTitle: "Import cancelled",
  cancelledText: "Choose a video to import it again.",
} as const;

const wrongFileMessage = (pending: PendingUpload) =>
  `This isn't the file that was being uploaded. Choose "${pending.fileName}" (${formatBytes(pending.size)}).`;

type Load =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "failed" }
  | { status: "ready"; project: Project; job: Job | null; metadata: TechnicalMetadata | null };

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

/** The project's video: importing it (upload or link) and where its ingestion stands (FR02). */
export function ProjectVideo() {
  const { projectId = "" } = useParams();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchProject(projectId), readIngestion(projectId)]).then(
      ([project, overview]) => {
        if (cancelled) return;
        setLoad({ status: "ready", project, job: overview?.job ?? null, metadata: overview?.metadata ?? null });
      },
      (error: unknown) => {
        if (cancelled) return;
        const missing = error instanceof ApiError && error.status === HTTP_STATUS.notFound;
        setLoad({ status: missing ? "missing" : "failed" });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [projectId, version]);

  const reload = useCallback(() => setVersion((current) => current + 1), []);

  if (load.status === "loading") {
    return (
      <div className="page page--narrow" aria-busy="true">
        <p className="field__hint">{MESSAGES.loading}</p>
      </div>
    );
  }
  if (load.status !== "ready") {
    return (
      <div className="page">
        <div className="empty">
          <p>{load.status === "missing" ? MESSAGES.missing : MESSAGES.loadFailed}</p>
          {load.status === "failed" ? (
            <button type="button" className="btn btn--ghost btn--sm" onClick={reload}>
              Try again
            </button>
          ) : (
            <Link to={PATHS.app} className="btn btn--ghost btn--sm">
              Back to Projects
            </Link>
          )}
        </div>
      </div>
    );
  }
  return <VideoView key={load.project.id} {...load} onReload={reload} />;
}

interface VideoViewProps {
  project: Project;
  job: Job | null;
  metadata: TechnicalMetadata | null;
  onReload: () => void;
}

function VideoView({ project, job: loadedJob, metadata, onReload }: VideoViewProps) {
  const pageRef = useRef<HTMLDivElement>(null);
  const task = useProjectIngestion(project.id);
  // Read once; updated by hand when this page discards or cancels it (the upload clears it when it completes).
  const [pending, setPending] = useState(() => readPendingUpload(project.id));

  usePageEnter(pageRef);

  // The job as the cancel request left it, so the page changes before the WebSocket says so.
  const [cancelledJob, setCancelledJob] = useState<Job | null>(null);
  const known = newestJob(task?.phase === "started" ? task.job : null, loadedJob, cancelledJob);
  const job = useIngestionJob(project.id, known);
  const view = viewOf(task, pending, job, metadata);

  // The video finished while this page was open: read its metadata again, only the server has it.
  const finishedHere =
    job?.status === "completed" && !(loadedJob?.job_id === job.job_id && loadedJob.status === "completed");
  useEffect(() => {
    if (finishedHere) onReload();
  }, [finishedHere, onReload]);

  function cancel() {
    cancelIngestion(project.id);
    setPending(null);
  }

  function discardPending() {
    forgetPendingUpload(project.id);
    setPending(null);
  }

  function start(source: VideoSource, range: ImportRange) {
    startIngestion(project.id, ingestionSourceOf(source), toTimecodes(range));
  }

  // Resuming leaves the range out: the one chosen when the upload started is used.
  // The running upload now owns the record; keeping it here would bring this view back once it ends.
  function resume(file: File) {
    startIngestion(project.id, { kind: "file", file });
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
          title="The import didn't start"
          actions={
            <>
              <button type="button" className="btn btn--primary btn--sm" onClick={() => retryIngestion(project.id)}>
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
      content = <IngestionProgress projectId={project.id} job={view.job} onCancelled={setCancelledJob} />;
      break;
    case "ready":
      content = (
        <>
          <VideoPlayer projectId={project.id} />
          {view.metadata && <p className="field__hint">{describeVideo(view.metadata)}</p>}
        </>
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

  return (
    <div className="page page--narrow" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <Link to={PATHS.app} className="back-link">
            <IconArrowLeft /> Projects
          </Link>
          <h1 className="page-title">{project.title}</h1>
          <p className="page-subtitle">The long video this project's clips are cut from.</p>
        </div>
      </header>
      <div className="form">
        <FormSection id="video" title="Video">
          {content}
        </FormSection>
      </div>
    </div>
  );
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
  // An import running in this tab owns the record: a copy read when the page opened no longer counts.
  if (pending && !task) return { kind: "resume", pending };
  if (job && ACTIVE_STATUSES.includes(job.status)) return { kind: "started", job };
  if (job?.status === "completed") return { kind: "ready", metadata };
  if (job?.status === "failed") return { kind: "failed", message: jobErrorMessage(job) };
  if (job?.status === "cancelled") return { kind: "cancelled" };
  return { kind: "pick" };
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

interface StatusPanelProps {
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
}

function StatusPanel({ title, children, actions }: StatusPanelProps) {
  return (
    <div className="ingestion-status">
      <div role="status">
        <p className="ingestion-status__title">{title}</p>
        {children && <p className="ingestion-status__text">{children}</p>}
      </div>
      {actions && <div className="ingestion-status__actions">{actions}</div>}
    </div>
  );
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
