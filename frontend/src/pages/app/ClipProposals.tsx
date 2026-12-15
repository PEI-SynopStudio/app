import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { ClipJobProgress } from "../../components/ClipJobProgress";
import { ClipRenderPanel } from "../../components/ClipRenderPanel";
import { IconArrowLeft, IconDownload } from "../../components/Icons";
import { ProposalCard } from "../../components/ProposalCard";
import { ProposalPlayer, type PlayRequest } from "../../components/ProposalPlayer";
import { StatusPanel } from "../../components/StatusPanel";
import { usePageEnter } from "../../hooks/useMotion";
import { useClipRenders } from "../../hooks/useClipRenders";
import { clipSubtitlesTrack } from "../../lib/renders";
import { useProjectJob } from "../../hooks/useProjectJob";
import { ApiError, HTTP_STATUS } from "../../lib/api";
import { clipJobErrorMessage, reviewErrorMessage } from "../../lib/clipErrors";
import {
  CLIP_JOB_TYPE,
  clipJobResult,
  isJobActive,
  readClips,
  reviewClip,
  type Clip,
  type ClipInterval,
  type ClipList,
  type ClipOptions,
  type ClipReview,
  type ClipStatus,
} from "../../lib/clips";
import { MOTION_OK } from "../../lib/gsap";
import type { Job } from "../../lib/ingestion";
import { clipSettingsPath, PATHS, projectExportPath, projectPath } from "../../lib/paths";
import { fetchProject, type Project } from "../../lib/projects";

const MESSAGES = {
  loading: "Loading the clips…",
  missing: "This project does not exist or has been removed.",
  loadFailed: "The clips couldn't be loaded. Check your connection and try again.",
  title: "Clip proposals",
  subtitle:
    "Play each clip, check where it comes from in the original, then approve or reject it. Approving a clip makes its 16:9 and 9:16 video files; nothing is rendered before.",
  generate: "Generate clips",
  generateAgain: "Generate again",
  export: "Export approved clips",
  tryAgain: "Try again",
  empty: "No clips yet. Choose the durations, subject and format, and the AI proposes clips for you to review.",
  emptyGenerating: "The proposals show up here as soon as the AI finishes.",
  noneOnSubject: "Nothing in the video is about your subject. Try a broader subject, or generate without one.",
  noneFound: "No excerpt matched the options. Try other durations or a broader subject.",
  failedTitle: "Generating the clips failed",
  cancelledTitle: "The clip generation was cancelled",
  aiNotice:
    "Titles, reasons and scores are AI-generated. The text under each part is what is said in the recording, taken from the transcript.",
  asked: "Asked for:",
  playerLabel: "Player",
  listLabel: "Proposals",
  filterLabel: "Show",
  noMatch: "No clips match this filter.",
} as const;

type Filter = "all" | ClipStatus;

const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "proposed", label: "To review" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
];

type Load =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "failed" }
  | { status: "ready"; project: Project; list: ClipList; version: number };

/** A project's clip proposals: play them, see where they come from in the original, review them (FR10, FR11). */
export function ClipProposals() {
  const { projectId = "" } = useParams();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchProject(projectId), readClips(projectId)]).then(
      ([project, list]) => {
        if (!cancelled) setLoad({ status: "ready", project, list, version });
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

  const reload = useCallback(() => setVersion((current) => current + 1), []);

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
            <button type="button" className="btn btn--ghost btn--sm" onClick={reload}>
              {MESSAGES.tryAgain}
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
  // A reload starts the view over: its clips and its player belong to the list it read.
  return (
    <ProposalsView
      key={`${load.project.id}:${load.version}`}
      project={load.project}
      list={load.list}
      onReload={reload}
    />
  );
}

interface ProposalsViewProps {
  project: Project;
  list: ClipList;
  onReload: () => void;
}

function ProposalsView({ project, list, onReload }: ProposalsViewProps) {
  const pageRef = useRef<HTMLDivElement>(null);
  const playerRef = useRef<HTMLElement>(null);
  // Each play gets a new key, so the same clip can be played again.
  const plays = useRef(0);
  const [clips, setClips] = useState(list.clips);
  const [request, setRequest] = useState<PlayRequest | null>(null);
  const [reviewing, setReviewing] = useState<ReadonlySet<string>>(() => new Set());
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});
  const [filter, setFilter] = useState<Filter>("all");
  const visible = filter === "all" ? clips : clips.filter((clip) => clip.status === filter);
  const job = useProjectJob(project.id, CLIP_JOB_TYPE, list.job);
  const active = job !== null && isJobActive(job);
  const options = requestedOptions(clips, list.job);
  const emptyResult = emptyResultMessage(job);
  const approvedIds = useMemo(
    () => clips.filter((clip) => clip.status === "approved").map((clip) => clip.id),
    [clips],
  );
  const renders = useClipRenders(project.id, approvedIds);

  usePageEnter(pageRef);

  // New proposals were generated while this page was open: read them, only the server has them.
  const finishedHere =
    job?.status === "completed" && !(list.job?.job_id === job.job_id && list.job.status === "completed");
  useEffect(() => {
    if (finishedHere) onReload();
  }, [finishedHere, onReload]);

  function play(clip: Clip) {
    plays.current += 1;
    setRequest({ kind: "clip", clipId: clip.id, label: clip.title, intervals: clip.intervals, key: plays.current });
    revealPlayer();
  }

  function viewOriginal(clip: Clip, interval: ClipInterval) {
    plays.current += 1;
    setRequest({ kind: "original", clipId: clip.id, label: clip.title, at: interval.start, key: plays.current });
    revealPlayer();
  }

  // On narrow screens the player sits above the list, maybe out of view.
  function revealPlayer() {
    const behavior = window.matchMedia(MOTION_OK).matches ? "smooth" : "auto";
    playerRef.current?.scrollIntoView({ block: "nearest", behavior });
  }

  // Approve or reject a proposal; the backend records it in the audit log. An approved clip is rendered at once;
  // a clip that stops being approved loses its files on the server.
  // Source: MS2 FR15, FR17, FR18; docs/llm-contract.md section 12 (PATCH /projects/{id}/clips/{clip_id}).
  function review(clip: Clip, status: ClipReview) {
    setReviewing((current) => new Set(current).add(clip.id));
    setErrors((current) => withoutKey(current, clip.id));
    reviewClip(project.id, clip.id, status)
      .then(
        (saved) => {
          setClips((current) => current.map((item) => (item.id === saved.id ? saved : item)));
          if (saved.status === "approved") renders.start(saved.id);
          else if (clip.status === "approved") renders.forget(saved.id);
        },
        (error: unknown) => setErrors((current) => ({ ...current, [clip.id]: reviewErrorMessage(error) })),
      )
      .finally(() => setReviewing((current) => withoutItem(current, clip.id)));
  }

  return (
    <div className="page" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <Link to={projectPath(project.id)} className="back-link">
            <IconArrowLeft /> {project.title}
          </Link>
          <h1 className="page-title">{MESSAGES.title}</h1>
          <p className="page-subtitle">{MESSAGES.subtitle}</p>
        </div>
        {(!active || approvedIds.length > 0) && (
          <div className="header-actions">
            {approvedIds.length > 0 && (
              <Link to={projectExportPath(project.id)} className="btn btn--primary">
                <IconDownload /> {MESSAGES.export}
              </Link>
            )}
            {!active && (
              <Link to={clipSettingsPath(project.id)} className="btn btn--ghost">
                {clips.length > 0 ? MESSAGES.generateAgain : MESSAGES.generate}
              </Link>
            )}
          </div>
        )}
      </header>

      <JobBanner projectId={project.id} job={job} />

      {clips.length === 0 ? (
        <div className="empty" data-enter>
          <p>{active ? MESSAGES.emptyGenerating : (emptyResult ?? MESSAGES.empty)}</p>
          {!active && (
            <Link to={clipSettingsPath(project.id)} className="btn btn--primary btn--sm">
              {MESSAGES.generate}
            </Link>
          )}
        </div>
      ) : (
        <>
          <div className="proposals__intro" data-enter>
            {emptyResult && <p className="proposals__request">{emptyResult}</p>}
            {options && <p className="proposals__request">{describeOptions(options)}</p>}
            <p className="source__notice">{MESSAGES.aiNotice}</p>
            <div className="toolbar">
              <div className="segmented" role="group" aria-label={MESSAGES.filterLabel}>
                {FILTERS.map(({ value, label }) => (
                  <button
                    key={value}
                    type="button"
                    className="segmented__btn"
                    aria-pressed={filter === value}
                    onClick={() => setFilter(value)}
                  >
                    {label}
                    <span className="segmented__count">{countOf(clips, value)}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
          <div className="proposals" data-enter>
            <aside className="proposals__player" ref={playerRef} aria-label={MESSAGES.playerLabel}>
              <ProposalPlayer projectId={project.id} request={request} />
            </aside>
            {visible.length === 0 ? (
              <div className="empty">
                <p>{MESSAGES.noMatch}</p>
              </div>
            ) : (
              <ol className="proposals__list" aria-label={MESSAGES.listLabel}>
                {visible.map((clip) => (
                  <li key={clip.id}>
                    <ProposalCard
                      clip={clip}
                      number={clips.indexOf(clip) + 1}
                      projectId={project.id}
                      language={project.language}
                      playing={request?.clipId === clip.id}
                      saving={reviewing.has(clip.id)}
                      error={errors[clip.id] ?? null}
                      onPlay={play}
                      onViewOriginal={viewOriginal}
                      onReview={review}
                      renderFooter={
                        clip.status === "approved"
                          ? (titleId) => (
                              <ClipRenderPanel
                                state={renders.renders[clip.id]}
                                titleId={titleId}
                                subtitles={clipSubtitlesTrack(project.id, clip.id, project.language)}
                                onRender={() => renders.start(clip.id)}
                                onReload={() => renders.refresh(clip.id)}
                              />
                            )
                          : undefined
                      }
                    />
                  </li>
                ))}
              </ol>
            )}
          </div>
        </>
      )}
    </div>
  );
}

interface JobBannerProps {
  projectId: string;
  job: Job | null;
}

/** The latest generation, while it runs or when it didn't finish; a finished one shows as its clips. */
function JobBanner({ projectId, job }: JobBannerProps) {
  if (!job) return null;
  if (isJobActive(job)) return <ClipJobProgress job={job} />;
  const again = (
    <Link to={clipSettingsPath(projectId)} className="btn btn--primary btn--sm">
      {MESSAGES.tryAgain}
    </Link>
  );
  if (job.status === "failed") {
    return (
      <StatusPanel title={MESSAGES.failedTitle} actions={again}>
        {clipJobErrorMessage(job)}
      </StatusPanel>
    );
  }
  if (job.status === "cancelled") return <StatusPanel title={MESSAGES.cancelledTitle} actions={again} />;
  return null;
}

/** What the latest generation asked for: kept with each of its clips. */
function requestedOptions(clips: Clip[], job: Job | null): ClipOptions | null {
  const latest = clips.find((clip) => clip.job_id === job?.job_id) ?? clips[0];
  return latest?.options ?? null;
}

// The last generation completed without clips: say whether the subject is why.
// Source: docs/llm-contract.md section 11.3 (zero clips is a completed job).
function emptyResultMessage(job: Job | null): string | null {
  const result = clipJobResult(job);
  if (result === null || result.clipCount > 0) return null;
  return result.offSubjectCount > 0 ? MESSAGES.noneOnSubject : MESSAGES.noneFound;
}

function describeOptions(options: ClipOptions): string {
  const parts = [`clips of ${options.min_duration_seconds}–${options.max_duration_seconds} s`, options.aspect_ratio];
  if (options.topic) parts.push(`subject “${options.topic}”`);
  if (options.audience) parts.push(`audience “${options.audience}”`);
  return `${MESSAGES.asked} ${parts.join(" · ")}`;
}

function withoutKey(record: Readonly<Record<string, string>>, key: string): Record<string, string> {
  const next = { ...record };
  delete next[key];
  return next;
}

function withoutItem(items: ReadonlySet<string>, item: string): ReadonlySet<string> {
  const next = new Set(items);
  next.delete(item);
  return next;
}

function countOf(clips: Clip[], filter: Filter): number {
  return filter === "all" ? clips.length : clips.filter((clip) => clip.status === filter).length;
}