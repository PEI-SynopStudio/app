import { useCallback, useEffect, useRef, useState } from "react";
import { newestJob, type Job } from "../lib/ingestion";
import { watchJobProgress } from "../lib/jobProgress";
import { readRender, RENDER_JOB_TYPE, requestRender, type RenderedFile } from "../lib/renders";
import { renderReadErrorMessage, renderRequestErrorMessage } from "../lib/renderErrors";

/** What a page knows about one clip's render. */
export interface ClipRenderState {
  /** The clip's latest render job, kept up to date by the progress WebSocket; null before the first. */
  job: Job | null;
  /** The files of the last render that finished, with their signed links. */
  files: RenderedFile[];
  /** The render is being asked for or read. */
  busy: boolean;
  /** Asking for the render or reading it failed. */
  error: string | null;
}

const NO_RENDER: ClipRenderState = { job: null, files: [], busy: false, error: null };

export interface ClipRenders {
  /** By clip ID; a clip not here has not been read yet. */
  renders: Readonly<Record<string, ClipRenderState>>;
  /** Asks the server to render the clip (it must be approved). */
  start: (clipId: string) => void;
  /** Reads the clip's render again: its job, its files and new links. */
  refresh: (clipId: string) => void;
  /** Leaves the clip out: it stopped being approved, and the server removed its files. */
  forget: (clipId: string) => void;
}

/**
 * The renders of a page's approved clips (FR17): read once per clip, followed live through the project's progress
 * WebSocket, and read again when a render finishes, so the page gets its files and their links.
 * The project's other jobs arrive on the same socket and are left out.
 */
export function useClipRenders(projectId: string, clipIds: readonly string[]): ClipRenders {
  const [renders, setRenders] = useState<Readonly<Record<string, ClipRenderState>>>({});
  // Render jobs pushed by the socket, by job ID; a clip's state names the job it follows.
  const [live, setLive] = useState<Readonly<Record<string, Job>>>({});
  const read = useRef(new Set<string>());
  // Which clip each known render job belongs to, and the finished jobs whose files were already read.
  const clipOfJob = useRef(new Map<string, string>());
  const filesRead = useRef(new Set<string>());

  const update = useCallback((clipId: string, change: Partial<ClipRenderState>) => {
    setRenders((current) => ({ ...current, [clipId]: { ...(current[clipId] ?? NO_RENDER), ...change } }));
  }, []);

  const follow = useCallback((clipId: string, job: Job | null) => {
    if (!job) return;
    clipOfJob.current.set(job.job_id, clipId);
    if (job.status === "completed") filesRead.current.add(job.job_id);
  }, []);

  const refresh = useCallback(
    (clipId: string) => {
      read.current.add(clipId);
      update(clipId, { busy: true, error: null });
      readRender(projectId, clipId).then(
        (render) => {
          follow(clipId, render.job);
          update(clipId, { job: render.job, files: render.files, busy: false });
        },
        (error: unknown) => update(clipId, { busy: false, error: renderReadErrorMessage(error) }),
      );
    },
    [projectId, update, follow],
  );

  const start = useCallback(
    (clipId: string) => {
      read.current.add(clipId);
      update(clipId, { busy: true, error: null });
      requestRender(projectId, clipId).then(
        (job) => {
          follow(clipId, job);
          update(clipId, { job, busy: false });
        },
        (error: unknown) => update(clipId, { busy: false, error: renderRequestErrorMessage(error) }),
      );
    },
    [projectId, update, follow],
  );

  const forget = useCallback((clipId: string) => {
    read.current.delete(clipId);
    setRenders((current) => {
      const next = { ...current };
      delete next[clipId];
      return next;
    });
  }, []);

  // Each approved clip is read once; later changes come from the socket or from this page.
  useEffect(() => {
    for (const clipId of clipIds) {
      if (!read.current.has(clipId)) refresh(clipId);
    }
  }, [clipIds, refresh]);

  // A render that finishes while the page is open is read again, for its files and links.
  useEffect(
    () =>
      watchJobProgress(projectId, (job) => {
        if (job.job_type !== RENDER_JOB_TYPE) return;
        setLive((current) => ({ ...current, [job.job_id]: job }));
        const clipId = clipOfJob.current.get(job.job_id);
        if (job.status === "completed" && clipId !== undefined && !filesRead.current.has(job.job_id)) {
          filesRead.current.add(job.job_id);
          refresh(clipId);
        }
      }),
    [projectId, refresh],
  );

  const current: Record<string, ClipRenderState> = {};
  for (const [clipId, state] of Object.entries(renders)) {
    const pushed = state.job ? (live[state.job.job_id] ?? null) : null;
    current[clipId] = { ...state, job: newestJob(state.job, pushed) };
  }
  return { renders: current, start, refresh, forget };
}
