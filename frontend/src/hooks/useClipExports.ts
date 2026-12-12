import { useCallback, useEffect, useRef, useState } from "react";
import { readExport, type ClipExport } from "../lib/exports";
import { exportErrorMessage } from "../lib/exportErrors";

/** What a page knows about one clip's export. */
export interface ClipExportState {
  /** The files with their signed links; null until the first read of the clip's current files succeeds. */
  exported: ClipExport | null;
  /** The export is being read. */
  busy: boolean;
  /** The last read failed. */
  error: string | null;
}

const NO_EXPORT: ClipExportState = { exported: null, busy: false, error: null };

// New links are asked for this long before the old ones expire, so a download never starts on an expired link.
const LINK_REFRESH_MARGIN_SECONDS = 60;
const MILLISECONDS_PER_SECOND = 1000;

export interface ClipExports {
  /** By clip ID, for the clips given to the hook. */
  exports: Readonly<Record<string, ClipExportState>>;
  /** Reads the clip's export again: new links, or a read that failed. */
  refresh: (clipId: string) => void;
}

/**
 * The exports of a page's clips whose video files are made (FR19): each read once, then again shortly before its
 * links expire. A clip that leaves the list (its files are being made again) is read anew when it comes back.
 */
export function useClipExports(projectId: string, clipIds: readonly string[]): ClipExports {
  const [states, setStates] = useState<Readonly<Record<string, ClipExportState>>>({});
  const read = useRef(new Set<string>());
  // The latest read of each clip: an older answer that arrives late is left out.
  const latest = useRef(new Map<string, number>());
  const timers = useRef(new Map<string, number>());
  const reads = useRef(0);

  const update = useCallback((clipId: string, change: Partial<ClipExportState>) => {
    setStates((current) => ({ ...current, [clipId]: { ...(current[clipId] ?? NO_EXPORT), ...change } }));
  }, []);

  const refresh = useCallback(
    (clipId: string) => {
      function load() {
        // A clip read for the first time, or again after its files were made again, shows no old links.
        const first = !read.current.has(clipId);
        read.current.add(clipId);
        window.clearTimeout(timers.current.get(clipId));
        reads.current += 1;
        const id = reads.current;
        latest.current.set(clipId, id);
        update(clipId, first ? { exported: null, busy: true, error: null } : { busy: true, error: null });
        readExport(projectId, clipId).then(
          (exported) => {
            if (latest.current.get(clipId) !== id) return;
            update(clipId, { exported, busy: false });
            const seconds = Math.max(0, exported.expires_in_seconds - LINK_REFRESH_MARGIN_SECONDS);
            timers.current.set(clipId, window.setTimeout(load, seconds * MILLISECONDS_PER_SECOND));
          },
          (error: unknown) => {
            if (latest.current.get(clipId) === id) update(clipId, { busy: false, error: exportErrorMessage(error) });
          },
        );
      }
      load();
    },
    [projectId, update],
  );

  // New clips are read; clips that left stop being followed.
  useEffect(() => {
    const ids = new Set(clipIds);
    for (const clipId of clipIds) {
      if (!read.current.has(clipId)) refresh(clipId);
    }
    for (const clipId of [...read.current]) {
      if (ids.has(clipId)) continue;
      read.current.delete(clipId);
      latest.current.delete(clipId);
      window.clearTimeout(timers.current.get(clipId));
      timers.current.delete(clipId);
    }
  }, [clipIds, refresh]);

  useEffect(() => {
    const pending = timers.current;
    return () => {
      for (const timer of pending.values()) window.clearTimeout(timer);
    };
  }, []);

  const current: Record<string, ClipExportState> = {};
  for (const clipId of clipIds) current[clipId] = states[clipId] ?? NO_EXPORT;
  return { exports: current, refresh };
}