import { useState } from "react";
import { cancelJob, type Job } from "../lib/ingestion";
import { cancelErrorMessage } from "../lib/ingestionErrors";
import { ConfirmDialog } from "./Dialog";
import { IconFilm } from "./Icons";

const MESSAGES = {
  title: "Importing the video",
  waiting: "Waiting for the server to pick it up…",
  keepsRunning: "The import runs on the server, so you can leave this page.",
  progressLabel: "Import progress",
  cancel: "Cancel",
  cancelling: "Cancelling…",
  confirmTitle: "Stop this import?",
  confirmText: "What was processed so far is discarded, and you can choose a video again.",
  confirmLabel: "Stop import",
} as const;

// Job progress goes from 0 to 100 (PROGRESS_MIN, PROGRESS_MAX in backend/app/core/config.py).
const PERCENT_MIN = 0;
const PERCENT_MAX = 100;

interface IngestionProgressProps {
  projectId: string;
  /** An active ingestion job: pending, queued or processing. */
  job: Job;
  /** Called with the job as the server left it, now cancelled. */
  onCancelled: (job: Job) => void;
}

/** An ingestion running on the server: a bar with its current step, and a button to stop it (T4.5). */
export function IngestionProgress({ projectId, job, onCancelled }: IngestionProgressProps) {
  const [confirming, setConfirming] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const percent = Math.floor(job.progress);
  const label = job.status === "processing" && job.message ? job.message : MESSAGES.waiting;

  function stop() {
    setConfirming(false);
    setCancelling(true);
    setError(null);
    cancelJob(projectId, job.job_id).then(onCancelled, (reason: unknown) => {
      setCancelling(false);
      setError(cancelErrorMessage(reason));
    });
  }

  return (
    <div className="upload-progress">
      <div className="upload-progress__head">
        <span className="file-row__icon">
          <IconFilm />
        </span>
        <div className="file-row__info">
          <p className="file-row__name">{MESSAGES.title}</p>
        </div>
        <button
          type="button"
          className="btn btn--ghost btn--sm"
          disabled={cancelling}
          onClick={() => setConfirming(true)}
        >
          {cancelling ? MESSAGES.cancelling : MESSAGES.cancel}
        </button>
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
        {/* Announced only when the step changes, not on every percent. */}
        <span role="status">{label}</span>
        <span className="upload-progress__percent" aria-hidden="true">
          {percent}%
        </span>
      </p>
      <p className="ingestion-status__text">{MESSAGES.keepsRunning}</p>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <ConfirmDialog
        open={confirming}
        onClose={() => setConfirming(false)}
        onConfirm={stop}
        title={MESSAGES.confirmTitle}
        description={MESSAGES.confirmText}
        confirmLabel={MESSAGES.confirmLabel}
      />
    </div>
  );
}
