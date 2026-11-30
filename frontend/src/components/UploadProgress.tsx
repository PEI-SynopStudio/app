import type { UploadPhase } from "../lib/chunkedUpload";
import type { IngestionTask } from "../lib/uploadManager";
import { formatBytes } from "../lib/utils";
import { IconFilm } from "./Icons";

type RunningUpload = Extract<IngestionTask, { fileName: string }>;

const PHASE_LABELS: Record<UploadPhase, string> = {
  starting: "Preparing the upload…",
  uploading: "Uploading",
  reconnecting: "Connection lost. Reconnecting…",
  completing: "Checking that every part arrived…",
};

interface UploadProgressProps {
  upload: RunningUpload;
  onCancel: () => void;
}

/** Progress of a running upload: a bar, the bytes sent and what is happening now. */
export function UploadProgress({ upload, onCancel }: UploadProgressProps) {
  const { phase, fileName, sentBytes, totalBytes } = upload;
  const percent = totalBytes > 0 ? Math.floor((sentBytes / totalBytes) * 100) : 0;
  const label = PHASE_LABELS[phase];

  return (
    <div className="upload-progress" data-phase={phase}>
      <div className="upload-progress__head">
        <span className="file-row__icon">
          <IconFilm />
        </span>
        <div className="file-row__info">
          <p className="file-row__name">{fileName}</p>
          <p className="file-row__meta">
            {formatBytes(sentBytes)} of {formatBytes(totalBytes)}
          </p>
        </div>
        <button type="button" className="btn btn--ghost btn--sm" onClick={onCancel}>
          Cancel
        </button>
      </div>
      <div
        className="upload-progress__bar"
        role="progressbar"
        aria-label="Upload progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-valuetext={`${percent}%, ${label}`}
      >
        <span style={{ width: `${percent}%` }} />
      </div>
      <p className="upload-progress__status">
        {/* Announced only when the phase changes, not on every byte. */}
        <span role="status">{label}</span>
        <span className="upload-progress__percent" aria-hidden="true">
          {percent}%
        </span>
      </p>
    </div>
  );
}
