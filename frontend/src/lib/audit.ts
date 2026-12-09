// A project's history (T4.25): what was done, by the user, the AI or the system, and when.
// Source: backend GET /projects/{id}/audit (app/api/audit.py, app/schemas/audit.py); MS2 FR18.

import { apiFetch } from "./api";

const auditRoute = (projectId: string) => `/projects/${projectId}/audit`;

/** Entries asked for at a time; the backend allows up to 100 (AUDIT_LIST_MAX_LIMIT). */
export const AUDIT_PAGE_SIZE = 50;

export type AuditActor = "user" | "ai" | "system";

/** One entry; action and details are as the backend recorded them (AuditAction in config.py). */
export interface AuditEntry {
  id: string;
  action: string;
  actor: AuditActor;
  details: Record<string, unknown>;
  created_at: string;
}

export interface AuditPage {
  items: AuditEntry[];
  total: number;
  limit: number;
  offset: number;
}

/** A page of a project's history, oldest entry first; throws ApiError (404 for a project that isn't the user's). */
export function fetchAuditPage(projectId: string, offset = 0, signal?: AbortSignal): Promise<AuditPage> {
  return apiFetch<AuditPage>(auditRoute(projectId), { query: { limit: AUDIT_PAGE_SIZE, offset }, signal });
}

const ACTOR_LABELS: Record<AuditActor, string> = { user: "You", ai: "AI", system: "System" };

/** Who made an entry; only the owner sees the history, so a user's entry is theirs. */
export function auditActorLabel(actor: AuditActor): string {
  return ACTOR_LABELS[actor];
}

// Keys of the details the descriptions read (AUDIT_DETAIL_* in backend/app/core/config.py).
const DETAIL = {
  title: "title",
  fileName: "file_name",
  jobType: "job_type",
  changes: "changes",
  oldText: "old_text",
  newText: "new_text",
  speakerLabel: "speaker_label",
  oldName: "old_name",
  newName: "new_name",
  llmModel: "llm_model",
} as const;

const JOB_LABELS: Record<string, string> = {
  ingestion: "the video import",
  transcription: "the transcription",
  clip_proposal: "the clip generation",
  clip_render: "a clip's video",
};

/** Each action in plain words; an action added later in the backend shows its code until it gets one. */
const ACTION_LABELS: Record<string, string> = {
  "project.created": "Created the project",
  "licence.confirmed": "Confirmed the licence and the authorship",
  "project.updated": "Changed the project settings",
  "project.deleted": "Deleted the project",
  "document.added": "Added a supporting file",
  "document.removed": "Removed a supporting file",
  "upload.started": "Started uploading the video",
  "ingestion.requested": "Asked to import the video",
  "ingestion.completed": "Imported the video",
  "ingestion.cancelled": "Cancelled the video import",
  "ingestion.failed": "The video import failed",
  "transcription.requested": "Asked for the transcript",
  "transcription.completed": "Transcribed the video",
  "transcription.failed": "The transcription failed",
  "transcript.word_corrected": "Corrected a word of the transcript",
  "transcript.speaker_renamed": "Named a speaker",
  "clip_proposal.requested": "Asked for clip proposals",
  "clip_proposal.completed": "Finished proposing clips",
  "clip_proposal.failed": "Proposing clips failed",
  "topics.generated": "Split the video into topics",
  "clip.proposed": "Proposed a clip",
  "clip.approved": "Approved a clip",
  "clip.rejected": "Rejected a clip",
  "clip.created": "Created a clip",
  "clip.updated": "Edited a clip",
  "clip.deleted": "Deleted a clip",
  "clip_render.requested": "Asked for a clip's video",
  "clip_render.completed": "Made a clip's video",
  "clip_render.failed": "Making a clip's video failed",
  "clip_render.discarded": "Removed a clip's video",
  "job.cancelled": "Cancelled a job",
};

/** What an entry says, e.g. "Corrected a word of the transcript: “ola” → “olá”". */
export function describeAuditEntry({ action, details }: AuditEntry): string {
  const label = ACTION_LABELS[action] ?? action;
  switch (action) {
    case "job.cancelled": {
      const job = JOB_LABELS[String(details[DETAIL.jobType])];
      return job ? `Cancelled ${job}` : label;
    }
    case "project.created":
    case "project.deleted":
      return withDetail(label, quoted(details[DETAIL.title]));
    case "document.added":
    case "document.removed":
    case "upload.started":
      return withDetail(label, text(details[DETAIL.fileName]));
    case "project.updated": {
      const changes = details[DETAIL.changes];
      const fields = changes && typeof changes === "object" ? Object.keys(changes) : [];
      return withDetail(label, fields.map((field) => field.replaceAll("_", " ")).join(", ") || null);
    }
    case "transcript.word_corrected":
      return withDetail(label, quotedChange(details[DETAIL.oldText], details[DETAIL.newText]));
    case "transcript.speaker_renamed": {
      const speaker = text(details[DETAIL.speakerLabel]);
      const change = quotedChange(details[DETAIL.oldName], details[DETAIL.newName]);
      return withDetail(speaker ? `Named ${speaker}` : label, change);
    }
    default:
      return label;
  }
}

/** The model behind an AI entry, when the entry records it. */
export function auditModel(entry: AuditEntry): string | null {
  return entry.actor === "ai" ? text(entry.details[DETAIL.llmModel]) : null;
}

function withDetail(label: string, detail: string | null): string {
  return detail ? `${label}: ${detail}` : label;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

function quoted(value: unknown): string | null {
  const content = text(value);
  return content ? `“${content}”` : null;
}

/** “old” → “new”, or only “new” when there was nothing before (a speaker named for the first time). */
function quotedChange(before: unknown, after: unknown): string | null {
  const next = quoted(after);
  if (!next) return null;
  const previous = quoted(before);
  return previous ? `${previous} → ${next}` : next;
}
