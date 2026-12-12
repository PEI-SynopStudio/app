import { useId } from "react";
import type { ClipExportState } from "../hooks/useClipExports";
import type { ClipRenderState } from "../hooks/useClipRenders";
import type { Clip } from "../lib/clips";
import type { ExportFile } from "../lib/exports";
import { clipSubtitlesTrack } from "../lib/renders";
import { formatBytes, formatTime, formatTimecode, plural } from "../lib/utils";
import { ClipRenderPanel } from "./ClipRenderPanel";
import { IconDownload } from "./Icons";
import { StatusPanel } from "./StatusPanel";

const MESSAGES = {
  aiGenerated: "AI-generated",
  aiTitle: "Title and reason proposed by {model}",
  fromOriginal: "of the original",
  downloads: "Downloads",
  preparing: "Preparing the downloads…",
  failedTitle: "The downloads couldn't be prepared",
  tryAgain: "Try again",
} as const;

const FILE_LABELS: Record<ExportFile["kind"], string> = {
  video: "Video",
  subtitles: "Subtitles (WebVTT)",
  metadata: "Metadata (JSON)",
};

interface ClipExportCardProps {
  clip: Clip;
  number: number;
  /** The transcript's language, for the subtitles shown over the video files. */
  language: string;
  /** The clip's video files are made, so its downloads can be read. */
  ready: boolean;
  render: ClipRenderState | undefined;
  download: ClipExportState | undefined;
  /** Asks the server to make the video files (again). */
  onRender: () => void;
  onReloadRender: () => void;
  onReloadDownload: () => void;
}

/**
 * One approved clip on the export page (FR19): its downloads once its video files are made, or where making them
 * stands. The title is labelled as AI-generated (FR16).
 */
export function ClipExportCard({
  clip,
  number,
  language,
  ready,
  render,
  download,
  onRender,
  onReloadRender,
  onReloadDownload,
}: ClipExportCardProps) {
  const titleId = useId();
  const parts = clip.intervals.map((interval) => `${formatTimecode(interval.start)}–${formatTimecode(interval.end)}`);

  return (
    <article className="proposal export-card" aria-labelledby={titleId} data-ai-generated={clip.ai_generated}>
      <header className="proposal__header">
        <span className="proposal__index" aria-hidden="true">
          {String(number).padStart(2, "0")}
        </span>
        <div className="proposal__heading">
          <h2 className="proposal__title" id={titleId}>
            {clip.title}
          </h2>
          <div className="proposal__meta">
            {clip.ai_generated && (
              <span className="badge badge--ai" title={MESSAGES.aiTitle.replace("{model}", clip.llm_model)}>
                {MESSAGES.aiGenerated}
              </span>
            )}
            <span>{formatTime(clip.duration_seconds)}</span>
            <span>
              {plural(clip.intervals.length, "part", "parts")} {MESSAGES.fromOriginal}: {parts.join(" · ")}
            </span>
          </div>
        </div>
      </header>
      {ready ? (
        <Downloads state={download} titleId={titleId} onReload={onReloadDownload} />
      ) : (
        <ClipRenderPanel
          state={render}
          titleId={titleId}
          subtitles={clipSubtitlesTrack(clip.project_id, clip.id, language)}
          onRender={onRender}
          onReload={onReloadRender}
        />
      )}
    </article>
  );
}

interface DownloadsProps {
  state: ClipExportState | undefined;
  titleId: string;
  onReload: () => void;
}

function Downloads({ state, titleId, onReload }: DownloadsProps) {
  let body;
  if (state?.error) {
    body = (
      <StatusPanel
        title={MESSAGES.failedTitle}
        actions={
          <button type="button" className="btn btn--primary btn--sm" onClick={onReload}>
            {MESSAGES.tryAgain}
          </button>
        }
      >
        {state.error}
      </StatusPanel>
    );
  } else if (!state?.exported) {
    body = (
      <p className="field__hint" role="status">
        {MESSAGES.preparing}
      </p>
    );
  } else {
    body = (
      <ul className="export-card__files">
        {state.exported.files.map((file) => (
          <li key={file.name}>
            <a className="btn btn--ghost btn--sm" href={file.download_url} aria-describedby={titleId}>
              <IconDownload /> {fileLabel(file)}
            </a>
            <span className="export-card__file-meta">
              {file.name} · {formatBytes(file.size_bytes)}
            </span>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <section className="proposal__render" aria-labelledby={`${titleId}-downloads`}>
      <p className="proposal__label" id={`${titleId}-downloads`}>
        {MESSAGES.downloads}
      </p>
      {body}
    </section>
  );
}

function fileLabel(file: ExportFile): string {
  if (file.kind === "video" && file.aspect_ratio) return `${FILE_LABELS.video} ${file.aspect_ratio} (MP4)`;
  return FILE_LABELS[file.kind];
}