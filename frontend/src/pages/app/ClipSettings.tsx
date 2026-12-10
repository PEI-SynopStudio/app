import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ClipJobProgress } from "../../components/ClipJobProgress";
import { DurationRangeField, type DurationText } from "../../components/DurationRangeField";
import { Field, TextareaField } from "../../components/Field";
import { FormatPicker } from "../../components/FormatPicker";
import { FormSection } from "../../components/FormSection";
import { IconArrowLeft } from "../../components/Icons";
import { StatusPanel } from "../../components/StatusPanel";
import type { AspectRatio } from "../../data/options";
import { usePageEnter } from "../../hooks/useMotion";
import { useProjectJob } from "../../hooks/useProjectJob";
import { ApiError, HTTP_STATUS } from "../../lib/api";
import {
  clipJobErrorMessage,
  isClipProposalRunning,
  isTranscriptNotReady,
  requestClipsErrorMessage,
} from "../../lib/clipErrors";
import {
  CLIP_ASPECT_RATIOS,
  CLIP_AUDIENCE_MAX_LENGTH,
  CLIP_DEFAULT_MAX_SECONDS,
  CLIP_DEFAULT_MIN_SECONDS,
  CLIP_JOB_TYPE,
  CLIP_TOPIC_MAX_LENGTH,
  DEFAULT_CLIP_ASPECT_RATIO,
  isClipAspectRatio,
  isJobActive,
  readClips,
  requestClips,
  type ClipAspectRatio,
  type ClipList,
} from "../../lib/clips";
import { newestJob, type Job, type JobStatus } from "../../lib/ingestion";
import { watchJobProgress } from "../../lib/jobProgress";
import { PATHS, projectClipsPath, projectPath } from "../../lib/paths";
import { fetchProject, type Project, type ProjectStatus } from "../../lib/projects";
import { plural } from "../../lib/utils";
import { clearCustomValidity, validateForm } from "../../lib/validation";

const MESSAGES = {
  loading: "Loading the project…",
  missing: "This project does not exist or has been removed.",
  loadFailed: "The project couldn't be loaded. Check your connection and try again.",
  title: "Generate clips",
  subtitle: "Tell the AI what to look for. It proposes clips, and you review each one before anything is rendered.",
  progress: "Progress",
  duration: "Duration",
  durationText: "How long each clip may be.",
  durationOrder: "The longest duration can't be below the shortest.",
  focus: "Focus",
  focusText: "Leave both blank and the AI looks for the strongest moments for anyone.",
  topic: "Subject",
  topicPlaceholder: "E.g. what the speaker says about public transport",
  audience: "Audience",
  audiencePlaceholder: "E.g. secondary school students",
  format: "Format",
  formatText: "How the clips will be framed.",
  failedTitle: "The last generation failed",
  cancelledTitle: "The last generation was cancelled",
  cancelledText: "Generate the clips again when you're ready.",
  openVideo: "Go to the project's video",
  cancel: "Cancel",
  submit: "Generate clips",
  submitting: "Starting…",
} as const;

type Waiting = Exclude<ProjectStatus, "transcribed">;

// Why clips can't be generated yet, and whether the project's Video section is where to act.
const TRANSCRIPT_NOTICES: Record<Waiting, { title: string; text: string; toVideo: boolean }> = {
  draft: {
    title: "This project has no video yet",
    text: "Clips are cut from the video's transcript. Import the video first; it is transcribed right after.",
    toVideo: true,
  },
  ingesting: {
    title: "The video is still being imported",
    text: "It is transcribed right after. Clips can be generated once the transcript is ready; this page updates by itself.",
    toVideo: false,
  },
  ingested: {
    title: "The transcript isn't ready yet",
    text: "The video is about to be transcribed. Clips can be generated once the transcript is ready; this page updates by itself.",
    toVideo: false,
  },
  ingestion_failed: {
    title: "The video couldn't be imported",
    text: "Clips are cut from the video's transcript. Import the video again on the project's page.",
    toVideo: true,
  },
  transcribing: {
    title: "The video is being transcribed",
    text: "Clips can be generated once the transcript is ready. Wait here, this page updates by itself, or come back later.",
    toVideo: false,
  },
  transcription_failed: {
    title: "The video couldn't be transcribed",
    text: "Clips are cut from the transcript. Import the video again on the project's page to transcribe it once more.",
    toVideo: true,
  },
};

type Load =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "failed" }
  | { status: "ready"; project: Project; list: ClipList };

/** The settings of a clip generation: durations, subject, audience and format, then its progress (FR09). */
export function ClipSettings() {
  const { projectId = "" } = useParams();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchProject(projectId), readClips(projectId)]).then(
      ([project, list]) => {
        if (!cancelled) setLoad({ status: "ready", project, list });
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
  return <SettingsView key={load.project.id} project={load.project} list={load.list} />;
}

interface SettingsViewProps {
  project: Project;
  list: ClipList;
}

function SettingsView({ project, list }: SettingsViewProps) {
  const navigate = useNavigate();
  const pageRef = useRef<HTMLDivElement>(null);
  const suggested = suggestedTopic(project.description);
  const [status, setStatus] = useState<ProjectStatus>(project.status);
  const [duration, setDuration] = useState<DurationText>({
    min: String(CLIP_DEFAULT_MIN_SECONDS),
    max: String(CLIP_DEFAULT_MAX_SECONDS),
  });
  const [durationError, setDurationError] = useState<string | null>(null);
  const [topic, setTopic] = useState(suggested ?? "");
  const [audience, setAudience] = useState("");
  const [format, setFormat] = useState<ClipAspectRatio>(
    isClipAspectRatio(project.aspect_ratio) ? project.aspect_ratio : DEFAULT_CLIP_ASPECT_RATIO,
  );
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  // The job this page started, or found running, so its progress shows before the WebSocket says so.
  const [started, setStarted] = useState<Job | null>(null);
  const job = useProjectJob(project.id, CLIP_JOB_TYPE, newestJob(list.job, started));
  const active = job !== null && isJobActive(job) ? job : null;
  // A new generation replaces these (REPLACEABLE_CLIP_STATUSES).
  const replaceable = list.clips.filter((clip) => clip.status !== "approved").length;

  usePageEnter(pageRef);

  // The clips were generated while this page was open: go and review them.
  const finishedHere =
    job?.status === "completed" && !(list.job?.job_id === job.job_id && list.job.status === "completed");
  useEffect(() => {
    if (finishedHere) navigate(projectClipsPath(project.id));
  }, [finishedHere, navigate, project.id]);

  function changeDuration(next: DurationText) {
    setDuration(next);
    setDurationError(null);
  }

  function changeFormat(next: AspectRatio) {
    if (isClipAspectRatio(next)) setFormat(next);
  }

  // Ask the AI for clip proposals with the user's options; the job runs on the server.
  // Source: MS2 FR09; docs/llm-contract.md section 12 (POST /projects/{id}/clips).
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || !validateForm(event.currentTarget)) return;
    const min = Number(duration.min);
    const max = Number(duration.max);
    if (max < min) {
      setDurationError(MESSAGES.durationOrder);
      return;
    }
    setSubmitting(true);
    setSubmitError(null);
    requestClips(project.id, {
      min_duration_seconds: min,
      max_duration_seconds: max,
      // Blank = not set: the backend sends PROMPT_NOT_SET to the AI.
      topic: topic.trim() || null,
      audience: audience.trim() || null,
      aspect_ratio: format,
    }).then(
      (queued) => {
        setStarted(queued);
        setSubmitting(false);
      },
      (error: unknown) => {
        setSubmitting(false);
        setSubmitError(requestClipsErrorMessage(error));
        // Started in another tab: follow that one.
        if (isClipProposalRunning(error)) {
          readClips(project.id).then(
            (latest) => setStarted(latest.job),
            () => undefined,
          );
        }
        // The video was replaced meanwhile: show where its transcript stands now.
        if (isTranscriptNotReady(error)) {
          fetchProject(project.id).then(
            (fresh) => setStatus(fresh.status),
            () => undefined,
          );
        }
      },
    );
  }

  return (
    <div className="page page--narrow" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <Link to={projectPath(project.id)} className="back-link">
            <IconArrowLeft /> {project.title}
          </Link>
          <h1 className="page-title">{MESSAGES.title}</h1>
          <p className="page-subtitle">{MESSAGES.subtitle}</p>
        </div>
      </header>

      {active ? (
        <div className="form">
          <FormSection id="progress" title={MESSAGES.progress}>
            <ClipJobProgress job={active} />
          </FormSection>
        </div>
      ) : (
        <form className="form" noValidate onSubmit={submit} onInput={clearCustomValidity}>
          {status !== "transcribed" && (
            <TranscriptNotice projectId={project.id} status={status} onStatus={setStatus} />
          )}
          {job?.status === "failed" && <StatusPanel title={MESSAGES.failedTitle}>{clipJobErrorMessage(job)}</StatusPanel>}
          {job?.status === "cancelled" && <StatusPanel title={MESSAGES.cancelledTitle}>{MESSAGES.cancelledText}</StatusPanel>}

          <FormSection id="duration" title={MESSAGES.duration} description={MESSAGES.durationText}>
            <DurationRangeField value={duration} onChange={changeDuration} error={durationError} />
          </FormSection>

          <FormSection id="focus" title={MESSAGES.focus} description={MESSAGES.focusText} optional>
            <TextareaField
              label={MESSAGES.topic}
              name="topic"
              rows={3}
              maxLength={CLIP_TOPIC_MAX_LENGTH}
              value={topic}
              onChange={(event) => setTopic(event.target.value)}
              placeholder={MESSAGES.topicPlaceholder}
              hint={topicHint(topic, suggested, project.description)}
            />
            <Field
              label={MESSAGES.audience}
              name="audience"
              maxLength={CLIP_AUDIENCE_MAX_LENGTH}
              value={audience}
              onChange={(event) => setAudience(event.target.value)}
              placeholder={MESSAGES.audiencePlaceholder}
              hint={`${audience.length}/${CLIP_AUDIENCE_MAX_LENGTH}`}
            />
          </FormSection>

          <FormSection id="format" title={MESSAGES.format} description={MESSAGES.formatText}>
            <FormatPicker value={format} onChange={changeFormat} only={CLIP_ASPECT_RATIOS} />
          </FormSection>

          {replaceable > 0 && <p className="source__notice">{replacesNotice(replaceable)}</p>}
          {submitError && (
            <p className="form-error" role="alert">
              {submitError}
            </p>
          )}
          <div className="form-actions">
            <Link to={projectPath(project.id)} className="btn btn--ghost">
              {MESSAGES.cancel}
            </Link>
            <button type="submit" className="btn btn--primary" disabled={status !== "transcribed" || submitting}>
              {submitting ? MESSAGES.submitting : MESSAGES.submit}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

interface TranscriptNoticeProps {
  projectId: string;
  status: Waiting;
  onStatus: (status: ProjectStatus) => void;
}

/**
 * Why clips can't be generated yet. The import and the transcription change the project's status, and their
 * jobs arrive on the progress socket: the project is read again whenever one changes, so the form opens by itself.
 */
function TranscriptNotice({ projectId, status, onStatus }: TranscriptNoticeProps) {
  const notice = TRANSCRIPT_NOTICES[status];

  useEffect(() => {
    const seen = new Map<string, JobStatus>();
    return watchJobProgress(projectId, (job) => {
      if (seen.get(job.job_id) === job.status) return;
      seen.set(job.job_id, job.status);
      fetchProject(projectId).then(
        (project) => onStatus(project.status),
        () => undefined,
      );
    });
  }, [projectId, onStatus]);

  return (
    <StatusPanel
      title={notice.title}
      actions={
        notice.toVideo ? (
          <Link to={projectPath(projectId)} className="btn btn--ghost btn--sm">
            {MESSAGES.openVideo}
          </Link>
        ) : undefined
      }
    >
      {notice.text}
    </StatusPanel>
  );
}

/** The project's description, when it fits as the subject: it says what the clips should focus on. */
function suggestedTopic(description: string | null): string | null {
  const text = description?.trim() ?? "";
  return text && text.length <= CLIP_TOPIC_MAX_LENGTH ? text : null;
}

function topicHint(topic: string, suggested: string | null, description: string | null): string {
  const count = `${topic.length}/${CLIP_TOPIC_MAX_LENGTH}`;
  if (suggested !== null && topic === suggested) return `From the project's description · ${count}`;
  if (suggested === null && description?.trim()) {
    return `The project's description is longer than ${CLIP_TOPIC_MAX_LENGTH} characters, so it isn't suggested here · ${count}`;
  }
  return count;
}

function replacesNotice(count: number): string {
  return `A new generation replaces the ${plural(count, "clip", "clips")} you haven't approved. Approved clips are kept.`;
}