// Projects (FR01): creating one with the metadata required before any processing, the signed-in user's library,
// reading one and deleting one.
// Source: backend/app/api/projects.py, backend/app/schemas/project.py, backend/app/core/config.py
// (LicenseType, ProjectStatus, PROJECT_TITLE_MAX_LENGTH, PROJECT_AUTHOR_MAX_LENGTH, PROJECT_DESCRIPTION_MAX_LENGTH,
// DEFAULT_PROJECT_LANGUAGE, PROJECT_LIST_DEFAULT_LIMIT).

import type { AspectRatio, CaptionStyle, Language } from "../data/options";
import { ApiError, apiFetch, HTTP_STATUS } from "./api";

const PROJECTS_ROUTE = "/projects";
const projectRoute = (projectId: string) => `${PROJECTS_ROUTE}/${projectId}`;

export const PROJECT_TITLE_MAX_LENGTH = 300;
/** Also the limit of each speaker's name. */
export const PROJECT_AUTHOR_MAX_LENGTH = 300;
export const PROJECT_DESCRIPTION_MAX_LENGTH = 2000;
export const DEFAULT_LANGUAGE: Language = "pt-PT";
/** Projects per library request (PROJECT_LIST_DEFAULT_LIMIT; the backend accepts up to 100). */
export const PROJECT_PAGE_SIZE = 50;

export type LicenseType = "creative_commons" | "institutional_permission" | "public_debate_rights";

// The licences FR01 names, in its words.
export const LICENSE_TYPES: { value: LicenseType; label: string }[] = [
  { value: "creative_commons", label: "Creative Commons" },
  { value: "institutional_permission", label: "Institutional permission" },
  { value: "public_debate_rights", label: "Public debate broadcast rights" },
];

export function licenseTypeLabel(value: LicenseType): string {
  return LICENSE_TYPES.find((option) => option.value === value)?.label ?? value;
}

export type ProjectStatus =
  | "draft"
  | "ingesting"
  | "ingested"
  | "ingestion_failed"
  | "transcribing"
  | "transcribed"
  | "transcription_failed";

// Where the project stands in the pipeline, in the words the library shows.
export const PROJECT_STATUSES: { value: ProjectStatus; label: string }[] = [
  { value: "draft", label: "Draft" },
  { value: "ingesting", label: "Importing video" },
  { value: "ingested", label: "Video imported" },
  { value: "ingestion_failed", label: "Import failed" },
  { value: "transcribing", label: "Transcribing" },
  { value: "transcribed", label: "Transcribed" },
  { value: "transcription_failed", label: "Transcription failed" },
];

export function projectStatusLabel(status: ProjectStatus): string {
  return PROJECT_STATUSES.find((option) => option.value === status)?.label ?? status;
}

export interface ProjectCreate {
  title: string;
  author: string;
  speakers: string[];
  /** YYYY-MM-DD */
  recording_date: string;
  license_type: LicenseType;
  copyright_notice: string;
  licence_confirmed: boolean;
  authorship_confirmed: boolean;
  /** The prompt given to the AI; blank = none. */
  description?: string;
  aspect_ratio?: AspectRatio;
  language?: Language;
  /** null = no subtitles. */
  caption_style?: CaptionStyle | null;
}

/** DocumentResponse: a supporting document of the project (FR03). */
export interface ProjectDocument {
  id: string;
  file_name: string;
  file_type: string;
  content_type: string | null;
  size_bytes: number;
  created_at: string;
}

/** ProjectResponse */
export interface Project {
  id: string;
  title: string;
  author: string;
  speakers: string[];
  recording_date: string;
  license_type: LicenseType;
  copyright_notice: string;
  licence_confirmed: boolean;
  authorship_confirmed: boolean;
  status: ProjectStatus;
  description: string | null;
  aspect_ratio: AspectRatio;
  language: Language;
  caption_style: CaptionStyle | null;
  created_at: string;
  updated_at: string;
  documents: ProjectDocument[];
}

/** ProjectSummary: one card of the project library. */
export interface ProjectSummary {
  id: string;
  title: string;
  description: string | null;
  status: ProjectStatus;
  aspect_ratio: AspectRatio;
  language: Language;
  caption_style: CaptionStyle | null;
  clip_count: number;
  created_at: string;
  updated_at: string;
}

/** ProjectPage: total counts every project that matches the filters, for the pagination. */
export interface ProjectPage {
  items: ProjectSummary[];
  total: number;
  limit: number;
  offset: number;
}

/** Filters of the library; a value left out is no filter. */
export interface ProjectListQuery {
  /** Part of the title, in any case. */
  q?: string;
  status?: ProjectStatus;
  limit?: number;
  offset?: number;
}

const OFFLINE_MESSAGE = "The connection to the server was lost. Check your internet connection and try again.";

const CREATE_MESSAGES = {
  invalid: "Some details aren't valid. Check the form and try again.",
  failed: "The project couldn't be created. Try again in a moment.",
} as const;

const DELETE_MESSAGES = {
  busy: "This project is still processing its video. Wait for it to finish, then delete it.",
  unavailable: "The project couldn't be deleted because a service is unavailable. Nothing was removed; try again in a moment.",
  failed: "The project couldn't be deleted. Try again in a moment.",
} as const;

export function createProject(data: ProjectCreate): Promise<Project> {
  return apiFetch<Project>(PROJECTS_ROUTE, { method: "POST", json: data });
}

export function fetchProject(projectId: string): Promise<Project> {
  return apiFetch<Project>(projectRoute(projectId));
}

/** The signed-in user's projects, most recently changed first. */
export function fetchProjects(query: ProjectListQuery = {}, signal?: AbortSignal): Promise<ProjectPage> {
  const { q, status, limit = PROJECT_PAGE_SIZE, offset } = query;
  return apiFetch<ProjectPage>(PROJECTS_ROUTE, {
    // A blank search is no search.
    query: { q: q?.trim() || undefined, status, limit, offset },
    signal,
  });
}

/** Deletes the project with its video, documents, transcripts and clips; the audit records are kept (US34). */
export function deleteProject(projectId: string): Promise<void> {
  return apiFetch<void>(projectRoute(projectId), { method: "DELETE" });
}

/** What to tell the user when creating the project failed; T4.3 shows 422 errors next to each field. */
export function createProjectErrorMessage(error: unknown): string {
  if (error instanceof TypeError) return OFFLINE_MESSAGE;
  if (error instanceof ApiError && error.status === HTTP_STATUS.unprocessable) return CREATE_MESSAGES.invalid;
  return CREATE_MESSAGES.failed;
}

/** What to tell the user when deleting failed; the project and everything in it are still there. */
export function deleteProjectErrorMessage(error: unknown): string {
  if (error instanceof TypeError) return OFFLINE_MESSAGE;
  if (error instanceof ApiError && error.status === HTTP_STATUS.conflict) return DELETE_MESSAGES.busy;
  if (error instanceof ApiError && error.status === HTTP_STATUS.serviceUnavailable) return DELETE_MESSAGES.unavailable;
  return DELETE_MESSAGES.failed;
}