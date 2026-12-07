import { useEffect, useRef, useState, type MouseEvent } from "react";
import { readMediaLinks, readWaveform, type MediaLinks, type Waveform as WaveformData } from "../lib/ingestion";
import { Waveform } from "./Waveform";

const MESSAGES = {
  loading: "Loading the video…",
  failed: "The video couldn't be loaded. Check your connection and try again.",
  waveformFailed: "The audio waveform couldn't be loaded.",
  retry: "Try again",
  videoLabel: "Imported video",
} as const;

// Bars drawn for the whole video; each one is the loudest peak of its part of the audio.
const WAVEFORM_BARS = 160;
// A silent part still shows as a thin bar, so the waveform reads as one line.
const WAVEFORM_MIN_LEVEL = 0.04;
const PLAYED_RANGE_ID = "played";

type LinksState = { status: "loading" } | { status: "failed" } | { status: "ready"; links: MediaLinks };
type WaveState = { status: "loading" } | { status: "failed" } | { status: "ready"; levels: number[] };

interface VideoPlayerProps {
  projectId: string;
}

/**
 * The project's imported video: the proxy from its signed link, with the audio waveform below (T4.5).
 * A click on the waveform jumps there. When the link expires mid-playback the video stops with an error;
 * new links are asked for once and the video goes on from where it was.
 */
export function VideoPlayer({ projectId }: VideoPlayerProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  // Where to go on once the video loads again from new links; null when it is not reloading.
  const resumeAt = useRef<number | null>(null);
  const [links, setLinks] = useState<LinksState>({ status: "loading" });
  const [wave, setWave] = useState<WaveState>({ status: "loading" });
  const [version, setVersion] = useState(0);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    readMediaLinks(projectId).then(
      (fresh) => {
        if (signal.aborted) return;
        setLinks({ status: "ready", links: fresh });
        readWaveform(fresh.waveform_url, signal).then(
          (waveform) => {
            if (!signal.aborted) setWave({ status: "ready", levels: barLevels(waveform, WAVEFORM_BARS) });
          },
          () => {
            if (!signal.aborted) setWave({ status: "failed" });
          },
        );
      },
      () => {
        if (!signal.aborted) setLinks({ status: "failed" });
      },
    );
    return () => controller.abort();
  }, [projectId, version]);

  function retry() {
    resumeAt.current = null;
    setLinks({ status: "loading" });
    setVersion((current) => current + 1);
  }

  // A link that expired fails like any other media error: ask for new links once, then give up.
  // The same link back means it had not expired, so the video would fail again: say so now.
  function handleError(failedUrl: string) {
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
    setDuration(video.duration);
    if (resumeAt.current !== null) {
      video.currentTime = resumeAt.current;
      resumeAt.current = null;
    }
  }

  function seekTo(event: MouseEvent<HTMLDivElement>) {
    const video = videoRef.current;
    if (!video || duration <= 0) return;
    const box = event.currentTarget.getBoundingClientRect();
    video.currentTime = ((event.clientX - box.left) / box.width) * duration;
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

  const playedBars = duration > 0 ? Math.ceil((time / duration) * WAVEFORM_BARS) - 1 : -1;
  return (
    <div className="video-player">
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
        onTimeUpdate={(event) => setTime(event.currentTarget.currentTime)}
      />
      {wave.status === "ready" && (
        // The video's own controls seek by keyboard; this is a shortcut for the mouse.
        <div className="video-player__wave" onClick={seekTo}>
          <Waveform
            bars={WAVEFORM_BARS}
            levels={wave.levels}
            ranges={[{ id: PLAYED_RANGE_ID, from: 0, to: playedBars }]}
          />
        </div>
      )}
      {wave.status === "failed" && <p className="field__hint">{MESSAGES.waveformFailed}</p>}
    </div>
  );
}

/** The loudest peak of each of `bars` equal parts of the audio, scaled so the loudest part fills the height. */
function barLevels(waveform: WaveformData, bars: number): number[] {
  const { peaks } = waveform;
  const levels = Array.from({ length: bars }, (_, bar) => {
    const from = Math.floor((bar * peaks.length) / bars);
    const to = Math.max(from + 1, Math.floor(((bar + 1) * peaks.length) / bars));
    return Math.max(0, ...peaks.slice(from, to));
  });
  const loudest = Math.max(...levels);
  return levels.map((level) => Math.max(WAVEFORM_MIN_LEVEL, loudest > 0 ? level / loudest : 0));
}
