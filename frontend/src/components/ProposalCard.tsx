import { useId, type ReactNode } from "react";
import { Link } from "react-router";
import type { Language } from "../data/options";
import {
  CLIP_RATING_MAX,
  CLIP_SCORE_SCALE,
  type Clip,
  type ClipInterval,
  type ClipReview,
  type ClipStatus,
  type ClipWarning,
  type ScoreCriterion,
} from "../lib/clips";
import { clipEditorPath } from "../lib/paths";
import { formatTime, formatTimecode, plural } from "../lib/utils";
import { IconCheck, IconClose, IconEye, IconPlay } from "./Icons";

const STATUS_LABELS: Record<ClipStatus, string> = {
  proposed: "To review",
  approved: "Approved",
  rejected: "Rejected",
};

const WARNING_TEXTS: Record<ClipWarning, string> = {
  context_loss:
    "Joins parts of the original that aren't consecutive. Check that what was said in between doesn't change the meaning.",
  duration_adjusted: "Sentences were added or removed to fit the duration you asked for.",
};

// Rigour comes first (FR10).
const CRITERIA: { value: ScoreCriterion; label: string }[] = [
  { value: "rigour", label: "Rigour" },
  { value: "completeness", label: "Completeness" },
  { value: "standalone", label: "Stands alone" },
  { value: "topic_match", label: "Fits the subject" },
];

const MESSAGES = {
  aiGenerated: "AI-generated",
  notRanked: "Not ranked",
  why: "Why this clip",
  warnings: "Check before approving",
  sources: "Where it comes from in the original",
  inOriginal: "in the original",
  play: "Play clip",
  viewOriginal: "View in original",
  edit: "Edit",
  approve: "Approve",
  reject: "Reject",
  saving: "Saving…",
} as const;

interface ProposalCardProps {
  clip: Clip;
  /** Its place in the list, from 1. */
  number: number;
  projectId: string;
  /** The language spoken in the video: the transcript text is in it. */
  language: Language;
  /** The player is on this clip. */
  playing: boolean;
  /** A review of this clip is being saved. */
  saving: boolean;
  error: string | null;
  onPlay: (clip: Clip) => void;
  onViewOriginal: (clip: Clip, interval: ClipInterval) => void;
  onReview: (clip: Clip, status: ClipReview) => void;
  /** Shown at the end of the card: the video files of an approved clip. Gets the title's id for aria. */
  renderFooter?: (titleId: string) => ReactNode;
}

/**
 * One clip proposal: its AI-generated title, reason and score (FR10, labelled as AI-generated, FR16), and the
 * exact parts of the original it plays with what is said in each, from the transcript (FR11).
 */
export function ProposalCard({
  clip,
  number,
  projectId,
  language,
  playing,
  saving,
  error,
  onPlay,
  onViewOriginal,
  onReview,
  renderFooter,
}: ProposalCardProps) {
  const titleId = useId();
  const parts = clip.intervals.length;
  const breakdown = breakdownText(clip);

  // data-ai-generated marks the AI's text in the markup too (FR16).
  return (
    <article
      className={playing ? "proposal is-playing" : "proposal"}
      aria-labelledby={titleId}
      data-status={clip.status}
      data-ai-generated={clip.ai_generated}
    >
      <header className="proposal__header">
        <span className="proposal__index" aria-hidden="true">
          {String(number).padStart(2, "0")}
        </span>
        <div className="proposal__heading">
          <h2 className="proposal__title" id={titleId}>
            {clip.title}
          </h2>
          <div className="proposal__meta">
            <span className={`badge badge--clip-${clip.status}`}>{STATUS_LABELS[clip.status]}</span>
            {clip.ai_generated && (
              <span className="badge badge--ai" title={`Title, reason and score proposed by ${clip.llm_model}`}>
                {MESSAGES.aiGenerated}
              </span>
            )}
            <span>{formatTime(clip.duration_seconds)}</span>
            <span aria-hidden="true">·</span>
            <span>{scoreText(clip.score)}</span>
            {parts > 1 && (
              <>
                <span aria-hidden="true">·</span>
                <span>{plural(parts, "part", "parts")}</span>
              </>
            )}
          </div>
          {breakdown && <p className="proposal__scores">{breakdown}</p>}
        </div>
      </header>

      <div className="proposal__why">
        <p className="proposal__label">{MESSAGES.why}</p>
        <p>{clip.rationale}</p>
      </div>

      {clip.warnings.length > 0 && (
        <ul className="proposal__warnings" aria-label={MESSAGES.warnings}>
          {clip.warnings.map((warning) => (
            <li key={warning} data-warning={warning}>
              {WARNING_TEXTS[warning]}
            </li>
          ))}
        </ul>
      )}

      <ol className="proposal__sources" aria-label={MESSAGES.sources}>
        {clip.intervals.map((interval, index) => (
          <li key={`${interval.first_word}-${interval.last_word}`} className="proposal__source">
            <div className="proposal__source-head">
              <p className="proposal__source-time">
                {parts > 1 && `Part ${index + 1} of ${parts} · `}
                {formatTimecode(interval.start)}–{formatTimecode(interval.end)} {MESSAGES.inOriginal}
              </p>
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                aria-describedby={titleId}
                onClick={() => onViewOriginal(clip, interval)}
              >
                <IconEye /> {MESSAGES.viewOriginal}
              </button>
            </div>
            <blockquote className="proposal__text" lang={language}>
              {interval.text}
            </blockquote>
          </li>
        ))}
      </ol>

      <div className="proposal__actions">
        <button
          type="button"
          className="btn btn--primary btn--sm"
          aria-describedby={titleId}
          onClick={() => onPlay(clip)}
        >
          <IconPlay /> {MESSAGES.play}
        </button>
        <div className="proposal__actions-group">
          <Link to={clipEditorPath(projectId, clip.id)} className="btn btn--ghost btn--sm" aria-describedby={titleId}>
            {MESSAGES.edit}
          </Link>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            aria-describedby={titleId}
            disabled={saving || clip.status === "rejected"}
            onClick={() => onReview(clip, "rejected")}
          >
            <IconClose /> {MESSAGES.reject}
          </button>
          <button
            type="button"
            className="btn btn--accent btn--sm"
            aria-describedby={titleId}
            disabled={saving || clip.status === "approved"}
            onClick={() => onReview(clip, "approved")}
          >
            <IconCheck /> {MESSAGES.approve}
          </button>
        </div>
      </div>
      {saving && (
        <p className="field__hint" role="status">
          {MESSAGES.saving}
        </p>
      )}
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {renderFooter?.(titleId)}
    </article>
  );
}

function scoreText(score: number | null): string {
  return score === null ? MESSAGES.notRanked : `Score ${Math.round(score * CLIP_SCORE_SCALE)}/${CLIP_SCORE_SCALE}`;
}

/** The AI's rating of each criterion, rigour first; null without ratings (ranking off). */
function breakdownText(clip: Clip): string | null {
  const ratings = clip.score_breakdown;
  if (!ratings) return null;
  const parts = CRITERIA.flatMap(({ value, label }) => {
    const rating = ratings[value];
    return rating === undefined ? [] : [`${label} ${rating}/${CLIP_RATING_MAX}`];
  });
  return parts.length > 0 ? parts.join(" · ") : null;
}