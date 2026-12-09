// Video imports that keep running while the user moves around the app: one task per project, kept outside React,
// so leaving a page doesn't stop an upload. Pages read a task with useProjectIngestion.
// Source: MS2 FR02 – Outputs (asynchronous ingestion, no UI blocking).

import { ingestionErrorMessage } from "./ingestionErrors";
import { forgetPendingUpload, runUpload, type UploadPhase } from "./chunkedUpload";
import { ingestUrl, type Job, type Timecodes } from "./ingestion";
import type { VideoLink } from "./videoSource";

export type IngestionSource = { kind: "file"; file: File } | { kind: "link"; url: string };

/** What a page shows for a project's import; null when nothing was started in this tab. */
export type IngestionTask =
  | { phase: UploadPhase; fileName: string; sentBytes: number; totalBytes: number }
  | { phase: "submitting" }
  | { phase: "started"; job: Job }
  | { phase: "failed"; message: string };

interface Entry {
  source: IngestionSource;
  /** Left out when resuming an upload after a reload: the ones chosen at its start are used. */
  timecodes?: Timecodes;
  controller: AbortController | null;
  task: IngestionTask;
}

const entries = new Map<string, Entry>();
const listeners = new Set<() => void>();

export function subscribeIngestions(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getIngestionTask(projectId: string): IngestionTask | null {
  return entries.get(projectId)?.task ?? null;
}

/** The picker's choice (VideoSourceField) as an import source: the file, or the checked link's URL. */
export function ingestionSourceOf(
  source: { kind: "file"; file: File } | { kind: "link"; link: VideoLink },
): IngestionSource {
  return source.kind === "file" ? source : { kind: "link", url: source.link.url };
}

/** Starts importing a project's video; does nothing while an import of that project is still running. */
export function startIngestion(projectId: string, source: IngestionSource, timecodes?: Timecodes): void {
  if (entries.get(projectId)?.controller) return;
  const task: IngestionTask =
    source.kind === "file"
      ? { phase: "starting", fileName: source.file.name, sentBytes: 0, totalBytes: source.file.size }
      : { phase: "submitting" };
  const entry: Entry = { source, timecodes, controller: null, task };
  entries.set(projectId, entry);
  notify();
  void run(projectId, entry);
}

/** Runs a failed import again: an upload resumes from the chunks the backend already has. */
export function retryIngestion(projectId: string): void {
  const entry = entries.get(projectId);
  if (!entry || entry.controller) return;
  void run(projectId, entry);
}

/** Stops the import and forgets it; the backend removes the abandoned upload when it expires. */
export function cancelIngestion(projectId: string): void {
  const entry = entries.get(projectId);
  if (!entry) return;
  entry.controller?.abort();
  entries.delete(projectId);
  forgetPendingUpload(projectId);
  notify();
  updateUnloadGuard();
}

/** Forgets a finished or failed task, e.g. before choosing another video. */
export function clearIngestion(projectId: string): void {
  const entry = entries.get(projectId);
  if (!entry || entry.controller) return;
  entries.delete(projectId);
  notify();
}

async function run(projectId: string, entry: Entry): Promise<void> {
  const controller = new AbortController();
  entry.controller = controller;
  updateUnloadGuard();
  const { source } = entry;
  try {
    let job: Job;
    if (source.kind === "file") {
      job = await runUpload({
        projectId,
        file: source.file,
        timecodes: entry.timecodes,
        signal: controller.signal,
        onState: (state) => publish(projectId, entry, { ...state, fileName: source.file.name }),
      });
    } else {
      publish(projectId, entry, { phase: "submitting" });
      job = await ingestUrl(projectId, source.url, entry.timecodes ?? {});
    }
    publish(projectId, entry, { phase: "started", job });
  } catch (error) {
    if (controller.signal.aborted) return;
    const action = source.kind === "file" ? "upload" : "link";
    publish(projectId, entry, { phase: "failed", message: ingestionErrorMessage(error, action) });
  } finally {
    entry.controller = null;
    updateUnloadGuard();
  }
}

/** Ignored once the task was cancelled or replaced, so a late answer never brings it back. */
function publish(projectId: string, entry: Entry, task: IngestionTask): void {
  if (entries.get(projectId) !== entry) return;
  entry.task = task;
  notify();
}

function notify(): void {
  for (const listener of listeners) listener();
}

// The browser asks before closing or reloading the page while an import runs; its own wording, by design.
function warnBeforeUnload(event: BeforeUnloadEvent): void {
  event.preventDefault();
}

function updateUnloadGuard(): void {
  const running = [...entries.values()].some((entry) => entry.controller !== null);
  if (running) window.addEventListener("beforeunload", warnBeforeUnload);
  else window.removeEventListener("beforeunload", warnBeforeUnload);
}
