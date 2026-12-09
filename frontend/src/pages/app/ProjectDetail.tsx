import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ConfirmDialog } from "../../components/Dialog";
import { IconArrowLeft, IconTrash } from "../../components/Icons";
import { StatusBadge } from "../../components/StatusBadge";
import { captionStyleLabel, languageLabel } from "../../data/options";
import { useIngestionJob } from "../../hooks/useIngestionJob";
import { usePageEnter } from "../../hooks/useMotion";
import { useProjectIngestion } from "../../hooks/useProjectIngestion";
import { ApiError, HTTP_STATUS } from "../../lib/api";
import { forgetPendingUpload, readPendingUpload } from "../../lib/chunkedUpload";
import { clipJobErrorMessage } from "../../lib/clipErrors";
import { isJobActive, readClips, type ClipList } from "../../lib/clips";
import { newestJob, readIngestion, type IngestionOverview, type Job, type JobStatus } from "../../lib/ingestion";
import { jobErrorMessage } from "../../lib/ingestionErrors";
import { clipSettingsPath, PATHS, projectClipsPath, projectHistoryPath, projectVideoPath } from "../../lib/paths";
import {
  deleteProject,
  deleteProjectErrorMessage,
  fetchProject,
  licenseTypeLabel,
  type Project,
  type ProjectStatus,
} from "../../lib/projects";
import { cancelIngestion, type IngestionTask } from "../../lib/uploadManager";
import { formatDate, formatTime, plural } from "../../lib/utils";

// A job the server is still on: the import has started.
const ACTIVE_STATUSES: readonly JobStatus[] = ["pending", "queued", "processing"];
// The recording date has no time: read at local midnight, so it never shows as the day before.
const LOCAL_MIDNIGHT = "T00:00:00";
const SPEAKER_SEPARATOR = ", ";
const PERCENT = 100;

const MESSAGES = {
  loading: "Loading the project…",
  missing: "This project does not exist or has been removed.",
  loadFailed: "The project couldn't be loaded. Check your connection and try again.",
} as const;

const VIDEO = {
  uploading: "Uploading the video",
  submitting: "Starting the import…",
  notStarted: "The import didn't start",
  interrupted: "The upload was interrupted",
  interruptedText: "Choose the same file again on the video page to continue from where it stopped.",
  importing: "Importing the video",
  waiting: "Waiting for the server to pick it up…",
  ready: "Video ready",
  failed: "The import failed",
  cancelled: "The import was cancelled",
  none: "No video yet",
  noneText: "Add the long recording this project's clips are cut from.",
} as const;

const VIDEO_ACTIONS = {
  follow: "Follow the import",
  resume: "Resume the upload",
  open: "Open the video page",
  choose: "Choose a video",
} as const;

const CLIPS = {
  loading: "Loading the clips…",
  loadFailed: "The clips couldn't be loaded.",
  generating: "Generating clips",
  waitingJob: "Waiting for the server to pick it up…",
  failed: "Generating the clips failed",
  waitingTranscript: "Waiting for the transcript",
  waitingTranscriptText: "Clips can be generated once the video has been imported and transcribed.",
  noMatch: "No clips were proposed",
  noMatchText: "No moment fit those settings. Try other durations or a broader subject.",
  none: "No clips yet",
  noneText: "Choose the durations, subject and format, and the AI proposes clips for you to review.",
} as const;

const CLIPS_ACTIONS = {
  follow: "Follow the generation",
  review: "Review the clips",
  generate: "Generate clips",
  again: "Generate again",
  otherSettings: "Try other settings",
  settings: "Clip settings",
  retry: "Try again",
} as const;

type Load =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "failed" }
  | { status: "ready"; project: Project; overview: IngestionOverview | null };

type ClipsLoad = { status: "loading" } | { status: "failed" } | { status: "ready"; list: ClipList };

interface ClipsAction {
  label: string;
  to: string;
  primary: boolean;
}

interface ClipsState {
  title: string;
  text: string | null;
  actions: ClipsAction[];
}

interface VideoState {
  title: string;
  text: string | null;
  action: string;
}

/** A project: its settings, its FR01 metadata, where its video stands and its clips. */
export function ProjectDetail() {
  const { projectId = "" } = useParams();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchProject(projectId), readIngestion(projectId)]).then(
      ([project, overview]) => {
        if (!cancelled) setLoad({ status: "ready", project, overview });
      },
      (error: unknown) => {
        if (cancelled) return;
        // 422: the address holds something that isn't a project ID.
        const missing =
          error instanceof ApiError &&
          (error.status === HTTP_STATUS.notFound || error.status === HTTP_STATUS.unprocessable);
        setLoad({ status: missing ? "missing" : "failed" });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [projectId, version]);

  if (load.status === "loading") {
    return (
      <div className="page" aria-busy="true">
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
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              onClick={() => setVersion((current) => current + 1)}
            >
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
  return <ProjectView key={load.project.id} project={load.project} overview={load.overview} />;
}

interface ProjectViewProps {
  project: Project;
  overview: IngestionOverview | null;
}

function ProjectView({ project, overview }: ProjectViewProps) {
  const navigate = useNavigate();
  const pageRef = useRef<HTMLDivElement>(null);
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const duration = overview?.metadata?.duration_seconds ?? null;

  usePageEnter(pageRef);

  // Delete the project with its video, documents, transcripts and clips; the backend refuses (409) while a job runs.
  // Source: US34; MS3 §1.4.3.
  async function remove() {
    if (deleting) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteProject(project.id);
    } catch (error) {
      // Already gone (deleted in another tab, say): what the user asked for is done.
      const gone = error instanceof ApiError && error.status === HTTP_STATUS.notFound;
      if (!gone) {
        setDeleteError(deleteProjectErrorMessage(error));
        setDeleting(false);
        setConfirming(false);
        return;
      }
    }
    // An upload of this project, running in this tab or kept to resume after a reload, has nowhere to go now.
    cancelIngestion(project.id);
    forgetPendingUpload(project.id);
    navigate(PATHS.app, { replace: true });
  }

  return (
    <div className="page" ref={pageRef}>
      <header className="detail-header" data-enter>
        <Link to={PATHS.app} className="back-link">
          <IconArrowLeft /> Projects
        </Link>
        <div className="detail-header__row">
          <div>
            <h1 className="page-title">{project.title}</h1>
            <div className="detail-header__meta">
              <StatusBadge status={project.status} />
              {duration !== null && (
                <>
                  <span>{formatTime(duration)}</span>
                  <span aria-hidden="true">·</span>
                </>
              )}
              <span>{project.aspect_ratio}</span>
              <span aria-hidden="true">·</span>
              <span>Language: {languageLabel(project.language)}</span>
              <span aria-hidden="true">·</span>
              <span>
                {project.caption_style ? `Subtitles: ${captionStyleLabel(project.caption_style)}` : "No subtitles"}
              </span>
              <span aria-hidden="true">·</span>
              <span>Created on {formatDate(project.created_at)}</span>
            </div>
          </div>
          <div className="header-actions">
            <Link to={projectHistoryPath(project.id)} className="btn btn--ghost">
              History
            </Link>
            <button
              type="button"
              className="btn btn--danger-ghost"
              disabled={deleting}
              onClick={() => setConfirming(true)}
            >
              <IconTrash /> Delete
            </button>
          </div>
        </div>
        {project.description && <p className="page-subtitle">{project.description}</p>}
        {deleteError && (
          <p className="form-error" role="alert">
            {deleteError}
          </p>
        )}
      </header>

      <section className="detail-section" aria-labelledby="video-title" data-enter>
        <h2 className="detail-section__title" id="video-title">
          Video
        </h2>
        <VideoPanel projectId={project.id} overview={overview} />
      </section>

      <section className="detail-section" aria-labelledby="rights-title" data-enter>
        <h2 className="detail-section__title" id="rights-title">
          Authorship and licence
        </h2>
        <dl className="project-facts">
          <div>
            <dt>Author</dt>
            <dd>{project.author}</dd>
          </div>
          <div>
            <dt>Speakers</dt>
            <dd>{project.speakers.join(SPEAKER_SEPARATOR)}</dd>
          </div>
          <div>
            <dt>Recording date</dt>
            <dd>{formatDate(project.recording_date + LOCAL_MIDNIGHT)}</dd>
          </div>
          <div>
            <dt>Licence</dt>
            <dd>{licenseTypeLabel(project.license_type)}</dd>
          </div>
          <div>
            <dt>Copyright notice</dt>
            <dd>{project.copyright_notice}</dd>
          </div>
        </dl>
      </section>

      <section className="detail-section" aria-labelledby="clips-title" data-enter>
        <h2 className="detail-section__title" id="clips-title">
          Clips
        </h2>
        <ClipsPanel projectId={project.id} projectStatus={project.status} />
      </section>

      <ConfirmDialog
        open={confirming}
        onClose={() => setConfirming(false)}
        onConfirm={() => void remove()}
        title="Delete this project?"
        description={
          <>
            <p>
              <strong>{project.title}</strong> will be permanently deleted, along with its video, supporting files,
              transcripts and clips.
            </p>
            <p>This can't be undone.</p>
          </>
        }
        confirmLabel={deleting ? "Deleting…" : "Delete project"}
      />
    </div>
  );
}

interface VideoPanelProps {
  projectId: string;
  overview: IngestionOverview | null;
}

/** Where the project's video stands; the video page is where it is imported, resumed or replaced (FR02). */
function VideoPanel({ projectId, overview }: VideoPanelProps) {
  const task = useProjectIngestion(projectId);
  // Read once, like the video page: that page is where an interrupted upload is resumed or discarded.
  const [hasPending] = useState(() => readPendingUpload(projectId) !== null);
  const known = newestJob(task?.phase === "started" ? task.job : null, overview?.job ?? null);
  const job = useIngestionJob(projectId, known);
  const video = videoStateOf(task, hasPending, job, overview);

  return (
    <div className="ingestion-status">
      <div>
        <p className="ingestion-status__title">{video.title}</p>
        {video.text && <p className="ingestion-status__text">{video.text}</p>}
      </div>
      <div className="ingestion-status__actions">
        <Link to={projectVideoPath(projectId)} className="btn btn--ghost btn--sm">
          {video.action}
        </Link>
      </div>
    </div>
  );
}

function videoStateOf(
  task: IngestionTask | null,
  hasPending: boolean,
  job: Job | null,
  overview: IngestionOverview | null,
): VideoState {
  if (task) {
    if ("fileName" in task) {
      const percent = task.totalBytes > 0 ? Math.floor((task.sentBytes / task.totalBytes) * PERCENT) : 0;
      return { title: VIDEO.uploading, text: `${task.fileName} · ${percent}%`, action: VIDEO_ACTIONS.follow };
    }
    if (task.phase === "submitting") return { title: VIDEO.submitting, text: null, action: VIDEO_ACTIONS.follow };
    if (task.phase === "failed") return { title: VIDEO.notStarted, text: task.message, action: VIDEO_ACTIONS.open };
  }
  // An import running in this tab owns the record: a copy read when the page opened no longer counts.
  if (hasPending && !task) {
    return { title: VIDEO.interrupted, text: VIDEO.interruptedText, action: VIDEO_ACTIONS.resume };
  }

  if (!job) return { title: VIDEO.none, text: VIDEO.noneText, action: VIDEO_ACTIONS.choose };
  if (ACTIVE_STATUSES.includes(job.status)) {
    const text =
      job.status === "processing" && job.message ? `${job.message} · ${Math.floor(job.progress)}%` : VIDEO.waiting;
    return { title: VIDEO.importing, text, action: VIDEO_ACTIONS.follow };
  }
  if (job.status === "completed") {
    const duration = overview?.metadata?.duration_seconds ?? null;
    return { title: VIDEO.ready, text: duration === null ? null : formatTime(duration), action: VIDEO_ACTIONS.open };
  }
  if (job.status === "failed") {
    return { title: VIDEO.failed, text: jobErrorMessage(job), action: VIDEO_ACTIONS.choose };
  }
  return { title: VIDEO.cancelled, text: null, action: VIDEO_ACTIONS.choose };
  /*
  ** The job updated last: the one this tab started, or the one read from the server. 
  function newest(a: Job | null, b: Job | null): Job | null {
    if (!a || !b) return a ?? b;
    return Date.parse(a.updated_at) >= Date.parse(b.updated_at) ? a : b;
  }
  */
}

interface ClipsPanelProps {
  projectId: string;
  projectStatus: ProjectStatus;
}

/**
 * Where the project's clips stand (FR09, FR10). Read once: the proposals page is where a running generation is
 * followed live and the clips reviewed, the settings page where they are generated.
 */
function ClipsPanel({ projectId, projectStatus }: ClipsPanelProps) {
  const [load, setLoad] = useState<ClipsLoad>({ status: "loading" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    readClips(projectId, controller.signal).then(
      (list) => setLoad({ status: "ready", list }),
      () => {
        if (!controller.signal.aborted) setLoad({ status: "failed" });
      },
    );
    return () => controller.abort();
  }, [projectId, version]);

  if (load.status === "loading") {
    return (
      <p className="field__hint" aria-busy="true">
        {CLIPS.loading}
      </p>
    );
  }
  if (load.status === "failed") {
    return (
      <div className="ingestion-status">
        <p className="ingestion-status__text" role="alert">
          {CLIPS.loadFailed}
        </p>
        <div className="ingestion-status__actions">
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            onClick={() => {
              setLoad({ status: "loading" });
              setVersion((current) => current + 1);
            }}
          >
            {CLIPS_ACTIONS.retry}
          </button>
        </div>
      </div>
    );
  }

  const clips = clipsStateOf(projectId, load.list, projectStatus);
  return (
    <div className="ingestion-status">
      <div>
        <p className="ingestion-status__title">{clips.title}</p>
        {clips.text && <p className="ingestion-status__text">{clips.text}</p>}
      </div>
      <div className="ingestion-status__actions">
        {clips.actions.map((action) => (
          <Link
            key={action.to}
            to={action.to}
            className={action.primary ? "btn btn--primary btn--sm" : "btn btn--ghost btn--sm"}
          >
            {action.label}
          </Link>
        ))}
      </div>
    </div>
  );
}

function clipsStateOf(projectId: string, list: ClipList, projectStatus: ProjectStatus): ClipsState {
  const { job, clips } = list;
  const proposals = (label: string, primary: boolean): ClipsAction => ({ label, to: projectClipsPath(projectId), primary });
  const settings = (label: string, primary: boolean): ClipsAction => ({ label, to: clipSettingsPath(projectId), primary });

  if (job && isJobActive(job)) {
    const text =
      job.status === "processing" && job.message ? `${job.message} · ${Math.floor(job.progress)}%` : CLIPS.waitingJob;
    return { title: CLIPS.generating, text, actions: [proposals(CLIPS_ACTIONS.follow, false)] };
  }
  if (clips.length > 0) {
    const toReview = clips.filter((clip) => clip.status === "proposed").length;
    const approved = clips.filter((clip) => clip.status === "approved").length;
    return {
      title: plural(clips.length, "clip", "clips"),
      text: `${toReview} to review · ${approved} approved`,
      actions: [proposals(CLIPS_ACTIONS.review, true), settings(CLIPS_ACTIONS.again, false)],
    };
  }
  if (job?.status === "failed") {
    return { title: CLIPS.failed, text: clipJobErrorMessage(job), actions: [settings(CLIPS_ACTIONS.retry, true)] };
  }
  if (projectStatus !== "transcribed") {
    return {
      title: CLIPS.waitingTranscript,
      text: CLIPS.waitingTranscriptText,
      actions: [settings(CLIPS_ACTIONS.settings, false)],
    };
  }
  if (job?.status === "completed") {
    return { title: CLIPS.noMatch, text: CLIPS.noMatchText, actions: [settings(CLIPS_ACTIONS.otherSettings, true)] };
  }
  return { title: CLIPS.none, text: CLIPS.noneText, actions: [settings(CLIPS_ACTIONS.generate, true)] };
}