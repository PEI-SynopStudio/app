import type { Job } from "../lib/ingestion";
import { IconScissors } from "./Icons";

const MESSAGES = {
  title: "Generating clips",
  waiting: "Waiting for the server to pick it up…",
  keepsRunning: "The AI works on the server, so you can leave this page and come back later.",
  progressLabel: "Clip generation progress",
} as const;

// Job progress goes from 0 to 100 (PROGRESS_MIN, PROGRESS_MAX in backend/app/core/config.py).
const PERCENT_MIN = 0;
const PERCENT_MAX = 100;

interface ClipJobProgressProps {
  /** An active clip proposal job: pending, queued or processing. */
  job: Job;
}

/** Clip proposals being generated on the server: a bar with the current step (FR09). */
export function ClipJobProgress({ job }: ClipJobProgressProps) {
  const percent = Math.floor(job.progress);
  const label = job.status === "processing" && job.message ? job.message : MESSAGES.waiting;

  return (
    <div className="upload-progress">
      <div className="upload-progress__head">
        <span className="file-row__icon">
          <IconScissors />
        </span>
        <div className="file-row__info">
          <p className="file-row__name">{MESSAGES.title}</p>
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
        {/* Announced only when the step changes, not on every percent. */}
        <span role="status">{label}</span>
        <span className="upload-progress__percent" aria-hidden="true">
          {percent}%
        </span>
      </p>
      <p className="ingestion-status__text">{MESSAGES.keepsRunning}</p>
    </div>
  );
}