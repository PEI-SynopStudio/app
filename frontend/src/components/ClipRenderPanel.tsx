import { useRef } from "react";
import { isJobActive } from "../lib/clips";
import type { RenderedFile, SubtitlesTrack } from "../lib/renders";
import { renderJobErrorMessage } from "../lib/renderErrors";
import type { ClipRenderState } from "../hooks/useClipRenders";
import { formatBytes } from "../lib/utils";
import { IconDownload, IconFilm } from "./Icons";
import { StatusPanel } from "./StatusPanel";

const MESSAGES = {
  title: "Video files",
  preparing: "Getting the video files ready…",
  making: "Making the video files",
  waiting: "Waiting for the server to pick it up…",
  keepsRunning: "The files are made on the server, so you can leave this page and come back later.",
  progressLabel: "Video files progress",
  failedTitle: "The video files couldn't be made",
  cancelledTitle: "Making the video files was cancelled",
  missingTitle: "No video files yet",
  missingText: "Make the 16:9 and 9:16 files of this approved clip.",
  make: "Make the video files",
  tryAgain: "Try again",
  download: "Download",
  playLabel: "Play the {format} file",
  subtitles: "Subtitles",
} as const;

// Job progress goes from 0 to 100 (PROGRESS_MIN, PROGRESS_MAX in backend/app/core/config.py).
const PERCENT_MIN = 0;
const PERCENT_MAX = 100;

interface ClipRenderPanelProps {
  /** Undefined until the page has read the clip's render. */
  state: ClipRenderState | undefined;
  /** The clip's title element, which names the files for screen readers. */
  titleId: string;
  /** Shown over the files without burned-in subtitles. */
  subtitles: SubtitlesTrack;
  /** Asks the server to make the files again. */
  onRender: () => void;
  /** Reads the render again: new links, or a read that failed. */
  onReload: () => void;
}

/**
 * The video files of an approved clip (FR17): their progress while the server makes them, then a player and a
 * download for each format (16:9 and 9:16), or what went wrong. The links are signed and expire; a video that
 * stops loading asks for new ones once. A file without burned-in subtitles plays with the clip's WebVTT.
 */
export function ClipRenderPanel({ state, titleId, subtitles, onRender, onReload }: ClipRenderPanelProps) {
  const job = state?.job ?? null;

  let body;
  if (!state || (state.busy && state.files.length === 0)) {
    body = <p className="field__hint" role="status">{MESSAGES.preparing}</p>;
  } else if (state.error) {
    // A read that failed is read again; a request that failed is asked for again.
    const retry = job === null || !isJobActive(job) ? onRender : onReload;
    body = (
      <StatusPanel title={state.error} actions={<RetryButton label={MESSAGES.tryAgain} onClick={retry} />} />
    );
  } else if (job && isJobActive(job)) {
    body = <RenderProgress percent={Math.floor(job.progress)} step={job.status === "processing" ? job.message : null} />;
  } else if (job?.status === "failed" || job?.status === "cancelled") {
    const title = job.status === "failed" ? MESSAGES.failedTitle : MESSAGES.cancelledTitle;
    body = (
      <StatusPanel title={title} actions={<RetryButton label={MESSAGES.tryAgain} onClick={onRender} />}>
        {job.status === "failed" ? renderJobErrorMessage(job) : null}
      </StatusPanel>
    );
  } else if (state.files.length > 0) {
    body = <RenderedFiles files={state.files} titleId={titleId} subtitles={subtitles} onExpired={onReload} />;
  } else {
    body = (
      <StatusPanel title={MESSAGES.missingTitle} actions={<RetryButton label={MESSAGES.make} onClick={onRender} />}>
        {MESSAGES.missingText}
      </StatusPanel>
    );
  }

  return (
    <section className="proposal__render" aria-labelledby={`${titleId}-files`}>
      <p className="proposal__label" id={`${titleId}-files`}>
        {MESSAGES.title}
      </p>
      {body}
    </section>
  );
}

function RetryButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" className="btn btn--primary btn--sm" onClick={onClick}>
      {label}
    </button>
  );
}

function RenderProgress({ percent, step }: { percent: number; step: string | null }) {
  const label = step ?? MESSAGES.waiting;
  return (
    <div className="upload-progress">
      <div className="upload-progress__head">
        <span className="file-row__icon">
          <IconFilm />
        </span>
        <div className="file-row__info">
          <p className="file-row__name">{MESSAGES.making}</p>
        </div>
      </div>
      <div
        className="upload-progress__bar"
        role="progressbar"
        aria-label={MESSAGES.progressLabel}
        aria-valuemin={PERCENT_MIN}
        aria-valuemax={PERCENT_MAX}
        aria-valuenow={percent}
        aria-valuetext={`${percent}%, ${label}`}
      >
        <span style={{ width: `${percent}%` }} />
      </div>
      <p className="upload-progress__status">
        <span role="status">{label}</span>
        <span className="upload-progress__percent" aria-hidden="true">
          {percent}%
        </span>
      </p>
      <p className="ingestion-status__text">{MESSAGES.keepsRunning}</p>
    </div>
  );
}

interface RenderedFilesProps {
  files: RenderedFile[];
  titleId: string;
  subtitles: SubtitlesTrack;
  onExpired: () => void;
}

function RenderedFiles({ files, titleId, subtitles, onExpired }: RenderedFilesProps) {
  // Links already found broken: new links are asked for once per link, so a broken file doesn't loop.
  const failed = useRef(new Set<string>());

  function expired(url: string) {
    if (failed.current.has(url)) return;
    failed.current.add(url);
    onExpired();
  }

  return (
    <ul className="proposal__files">
      {files.map((file) => (
        <li key={file.aspect_ratio}>
          <figure className="proposal__file" data-format={file.aspect_ratio}>
            <video
              src={file.url}
              controls
              preload="metadata"
              aria-label={MESSAGES.playLabel.replace("{format}", file.aspect_ratio)}
              aria-describedby={titleId}
              onError={() => expired(file.url)}
            >
              {file.subtitles_style === null && (
                <track
                  kind="subtitles"
                  src={subtitles.url}
                  srcLang={subtitles.language}
                  label={MESSAGES.subtitles}
                  default
                />
              )}
            </video>
            <figcaption>
              {file.aspect_ratio} · {file.width}×{file.height} · {formatBytes(file.size_bytes)}
            </figcaption>
            <a className="btn btn--ghost btn--sm" href={file.download_url} aria-describedby={titleId}>
              <IconDownload /> {MESSAGES.download} {file.aspect_ratio}
            </a>
          </figure>
        </li>
      ))}
    </ul>
  );
}
