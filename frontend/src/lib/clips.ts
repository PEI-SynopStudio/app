// Clip generation (FR09–FR11): asking the AI for clip proposals, reading them, and approving or rejecting each one.
// Source: backend/app/api/clips.py; backend/app/schemas/clips.py (ClipOptions, SourceInterval);
// backend/app/schemas/clip_api.py (ClipResponse, IntervalResponse, ClipListResponse, ClipStatusUpdate);
// backend/app/core/config.py (CLIP_MIN_SECONDS, CLIP_MAX_SECONDS, CLIP_DEFAULT_MIN_SECONDS, CLIP_DEFAULT_MAX_SECONDS,
// CLIP_TOPIC_MAX_LENGTH, CLIP_AUDIENCE_MAX_LENGTH, AspectRatioEnum, ClipStatusEnum, ClipWarningEnum,
// ScoreCriterionEnum, SCORE_MAX, RATING_MAX).

import type { AspectRatio } from "../data/options";
import { apiFetch } from "./api";
import type { Job, JobStatus } from "./ingestion";

const clipsRoute = (projectId: string) => `/projects/${projectId}/clips`;
const clipRoute = (projectId: string, clipId: string) => `${clipsRoute(projectId)}/${clipId}`;

/** How long a clip may be, in whole seconds. */
export const CLIP_MIN_SECONDS = 5;
export const CLIP_MAX_SECONDS = 180;
export const CLIP_DEFAULT_MIN_SECONDS = 15;
export const CLIP_DEFAULT_MAX_SECONDS = 60;
export const CLIP_TOPIC_MAX_LENGTH = 200;
export const CLIP_AUDIENCE_MAX_LENGTH = 200;
/** A score goes from 0 to SCORE_MAX = 1; the pages show it out of this. */
export const CLIP_SCORE_SCALE = 100;
/** Each criterion of a score is rated from 1 to RATING_MAX. */
export const CLIP_RATING_MAX = 5;

/** The formats a clip can be proposed in (AspectRatioEnum), vertical first. */
export const CLIP_ASPECT_RATIOS = ["9:16", "16:9"] as const satisfies readonly AspectRatio[];
export type ClipAspectRatio = (typeof CLIP_ASPECT_RATIOS)[number];
export const DEFAULT_CLIP_ASPECT_RATIO: ClipAspectRatio = "9:16";

export function isClipAspectRatio(value: AspectRatio): value is ClipAspectRatio {
  return (CLIP_ASPECT_RATIOS as readonly AspectRatio[]).includes(value);
}

export const CLIP_JOB_TYPE: Job["job_type"] = "clip_proposal";

// A job the server is still on.
const ACTIVE_JOB_STATUSES: readonly JobStatus[] = ["pending", "queued", "processing"];

/** Whether the server is still on the job: it hasn't completed, failed or been cancelled. */
export function isJobActive(job: Job): boolean {
  return ACTIVE_JOB_STATUSES.includes(job.status);
}

// A discard reason of ClipProposalOutput.discarded_count (DiscardReasonEnum.OFF_SUBJECT).
const OFF_SUBJECT = "off_subject";

/** What a completed clip proposal job found (ClipProposalOutput): how many clips, and how many excerpts the AI left
 * out because they were not about the requested subject. */
export interface ClipJobResult {
  clipCount: number;
  offSubjectCount: number;
}

/** The result of a completed clip proposal job; null while it runs, after a failure or a cancellation, or when its
 * output can't be read. */
export function clipJobResult(job: Job | null): ClipJobResult | null {
  if (job?.status !== "completed" || job.output === null) return null;
  const { clip_count: clipCount, discarded_count: discarded } = job.output as {
    clip_count?: unknown;
    discarded_count?: Record<string, unknown>;
  };
  if (typeof clipCount !== "number") return null;
  const offSubject = discarded?.[OFF_SUBJECT];
  return { clipCount, offSubjectCount: typeof offSubject === "number" ? offSubject : 0 };
}

/** Only approved clips are rendered or exported (FR15). */
export type ClipStatus = "proposed" | "approved" | "rejected";
/** What the user decides about a proposal (ClipStatusUpdate). */
export type ClipReview = Exclude<ClipStatus, "proposed">;
/**
 * context_loss: the clip joins parts of the original that are not consecutive (FR11).
 * duration_adjusted: sentences were added or removed to fit the requested duration.
 */
export type ClipWarning = "context_loss" | "duration_adjusted";
/** Rated from 1 to 5 by the AI; rigour comes before engagement (FR10). */
export type ScoreCriterion = "completeness" | "rigour" | "standalone" | "topic_match";

/** ClipOptions: the body of POST /projects/{id}/clips, also kept with each clip. */
export interface ClipOptions {
  min_duration_seconds: number;
  max_duration_seconds: number;
  /** null = not set: the AI looks for the strongest moments. */
  topic: string | null;
  audience: string | null;
  aspect_ratio: ClipAspectRatio;
}

/** IntervalResponse: one continuous part of the original recording; text is what is said in it, from the transcript. */
export interface ClipInterval {
  first_sentence: number;
  last_sentence: number;
  first_word: number;
  last_word: number;
  /** Seconds of the original recording. */
  start: number;
  end: number;
  text: string;
}

/** ClipResponse: a proposal; it plays its intervals in list order. */
export interface Clip {
  id: string;
  project_id: string;
  job_id: string | null;
  topic_id: string | null;
  status: ClipStatus;
  position: number;
  title: string;
  rationale: string;
  intervals: ClipInterval[];
  duration_seconds: number;
  warnings: ClipWarning[];
  /** From 0 to 1; null when the clips were not ranked. */
  score: number | null;
  score_breakdown: Partial<Record<ScoreCriterion, number>> | null;
  options: ClipOptions;
  ai_generated: boolean;
  llm_provider: string;
  llm_model: string;
  prompt_versions: Record<string, string>;
  created_at: string;
  updated_at: string;
  reviewed_at: string | null;
}

/** ClipListResponse: the project's clips in proposal order, with its latest clip proposal job (null before the first). */
export interface ClipList {
  job: Job | null;
  clips: Clip[];
}

/** Asks for new proposals (202); the answer is the queued job. A new run replaces the clips not approved. */
export function requestClips(projectId: string, options: ClipOptions): Promise<Job> {
  return apiFetch<Job>(clipsRoute(projectId), { method: "POST", json: options });
}

export function readClips(projectId: string, signal?: AbortSignal): Promise<ClipList> {
  return apiFetch<ClipList>(clipsRoute(projectId), { signal });
}

/** Approves or rejects a clip; the change goes to the audit log (FR18). The answer is the clip as it is now. */
export function reviewClip(projectId: string, clipId: string, status: ClipReview): Promise<Clip> {
  return apiFetch<Clip>(clipRoute(projectId, clipId), { method: "PATCH", json: { status } });
}