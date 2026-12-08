import { useEffect, useRef, useState } from "react";
import { useIntervalPlayback, type PlayRange } from "../hooks/useIntervalPlayback";
import type { ClipInterval } from "../lib/clips";
import { readMediaLinks, type MediaLinks } from "../lib/ingestion";
import { formatTimecode } from "../lib/utils";

/** What the page asks the player to play; key changes on every click, so the same clip can be played again. */
export type PlayRequest =
  | { kind: "clip"; clipId: string; label: string; intervals: ClipInterval[]; key: number }
  | { kind: "original"; clipId: string; label: string; at: number; key: number };

const MESSAGES = {
  loading: "Loading the video…",
  failed: "The video couldn't be loaded. Check your connection and try again.",
  retry: "Try again",
  videoLabel: "Original video",
  idle: "Choose “Play clip” to watch exactly what a proposal keeps, or “View in original” to see where it comes from.",
  free: "Playing the original",
  inOriginal: "in the original",
} as const;

type LinksState = { status: "loading" } | { status: "failed" } | { status: "ready"; links: MediaLinks };

interface ProposalPlayerProps {
  projectId: string;
  request: PlayRequest | null;
}

/**
 * The project's proxy video, playing one clip (exactly its intervals and nothing else, FR11) or the original
 * freely from a time. Clip times are in the original recording; the proxy starts time_offset_seconds into it.
 * When the signed link expires mid-playback, new links are asked for once and the video goes on from where it was.
 */
export function ProposalPlayer({ projectId, request }: ProposalPlayerProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  // Where to go on once the video loads again from new links; null when it is not reloading.
  const resumeAt = useRef<number | null>(null);
  // The key of the last request played, so a re-render doesn't play it again.
  const applied = useRef<number | null>(null);
  const [links, setLinks] = useState<LinksState>({ status: "loading" });
  const [version, setVersion] = useState(0);
  const [canSeek, setCanSeek] = useState(false);
  const { part, time, elapsed, playParts, playFrom, handlers } = useIntervalPlayback(videoRef);
  const offset = links.status === "ready" ? links.links.time_offset_seconds : 0;

  useEffect(() => {
    let cancelled = false;
    readMediaLinks(projectId).then(
      (fresh) => {
        if (!cancelled) setLinks({ status: "ready", links: fresh });
      },
      () => {
        if (!cancelled) setLinks({ status: "failed" });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [projectId, version]);

  // A new request plays as soon as the video can seek.
  useEffect(() => {
    if (!request || !canSeek || applied.current === request.key) return;
    applied.current = request.key;
    if (request.kind === "clip") {
      playParts(request.intervals.map((interval) => toProxyRange(interval, offset)));
    } else {
      playFrom(toProxyTime(request.at, offset));
    }
  }, [request, canSeek, offset, playParts, playFrom]);

  function retry() {
    resumeAt.current = null;
    setCanSeek(false);
    setLinks({ status: "loading" });
    setVersion((current) => current + 1);
  }

  // A link that expired fails like any other media error: ask for new links once, then give up.
  // The same link back means it had not expired, so the video would fail again: say so now.
  function handleError(failedUrl: string) {
    setCanSeek(false);
    if (resumeAt.current !== null) {
      setLinks({ status: "failed" });
      return;
    }
    resumeAt.current = videoRef.current?.currentTime ?? 0;
    readMediaLinks(projectId).then(
      (fresh) => setLinks(fresh.proxy_url === failedUrl ? { status: "failed" } : { status: "ready", links: fresh }),
      () => setLinks({ status: "failed" }),
    );
  }

  function handleLoadedMetadata() {
    const video = videoRef.current;
    if (!video) return;
    if (resumeAt.current !== null) {
      video.currentTime = resumeAt.current;
      resumeAt.current = null;
    }
    setCanSeek(true);
  }

  if (links.status === "loading") {
    return (
      <p className="field__hint" aria-busy="true">
        {MESSAGES.loading}
      </p>
    );
  }
  if (links.status === "failed") {
    return (
      <div className="ingestion-status">
        <p className="ingestion-status__text" role="alert">
          {MESSAGES.failed}
        </p>
        <div className="ingestion-status__actions">
          <button type="button" className="btn btn--ghost btn--sm" onClick={retry}>
            {MESSAGES.retry}
          </button>
        </div>
      </div>
    );
  }

  const clock =
    request?.kind === "clip" && part !== null
      ? `${formatTimecode(elapsed)} / ${formatTimecode(clipLength(request.intervals))}`
      : `${formatTimecode(time + offset)} ${MESSAGES.inOriginal}`;

  return (
    <div className="proposal-player">
      <video
        ref={videoRef}
        className="video-player__video"
        src={links.links.proxy_url}
        aria-label={MESSAGES.videoLabel}
        controls
        playsInline
        preload="metadata"
        onError={() => handleError(links.links.proxy_url)}
        onLoadedMetadata={handleLoadedMetadata}
        {...handlers}
      />
      <p className="proposal-player__now">
        {/* Announced when what plays changes, not on every tenth of a second. */}
        <span role="status">{nowPlaying(request, part)}</span>
        <span className="proposal-player__time" aria-hidden="true">
          {clock}
        </span>
      </p>
    </div>
  );
}

function nowPlaying(request: PlayRequest | null, part: number | null): string {
  if (!request) return MESSAGES.idle;
  if (request.kind === "original") return `${request.label} · ${MESSAGES.inOriginal}`;
  if (part === null) return MESSAGES.free;
  const parts = request.intervals.length;
  return parts > 1 ? `${request.label} · part ${part + 1} of ${parts}` : request.label;
}

/** A time of the original recording as a time of the proxy, which starts offset seconds into it. */
function toProxyTime(original: number, offset: number): number {
  return Math.max(0, original - offset);
}

function toProxyRange(interval: ClipInterval, offset: number): PlayRange {
  return { start: toProxyTime(interval.start, offset), end: toProxyTime(interval.end, offset) };
}

/** Seconds the clip plays: the gaps between its intervals are not part of it. */
function clipLength(intervals: ClipInterval[]): number {
  return intervals.reduce((sum, interval) => sum + (interval.end - interval.start), 0);
}