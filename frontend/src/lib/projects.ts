// Projects (FR01): creating one with the metadata required before any processing, and reading one.
// Source: backend/app/api/projects.py, backend/app/schemas/project.py, backend/app/core/config.py
// (LicenseType, ProjectStatus, PROJECT_TITLE_MAX_LENGTH, PROJECT_AUTHOR_MAX_LENGTH, PROJECT_DESCRIPTION_MAX_LENGTH,
// DEFAULT_PROJECT_LANGUAGE).

import type { AspectRatio, CaptionStyle, Language } from "../data/options";
import { ApiError, apiFetch, HTTP_STATUS } from "./api";

const PROJECTS_ROUTE = "/projects";
const projectRoute = (projectId: string) => `${PROJECTS_ROUTE}/${projectId}`;

export const PROJECT_TITLE_MAX_LENGTH = 300;
/** Also the limit of each speaker's name. */
export const PROJECT_AUTHOR_MAX_LENGTH = 300;
export const PROJECT_DESCRIPTION_MAX_LENGTH = 2000;
export const DEFAULT_LANGUAGE: Language = "pt-PT";

export type LicenseType = "creative_commons" | "institutional_permission" | "public_debate_rights";

// The licences FR01 names, in its words.
export const LICENSE_TYPES: { value: LicenseType; label: string }[] = [
  { value: "creative_commons", label: "Creative Commons" },
  { value: "institutional_permission", label: "Institutional permission" },
  { value: "public_debate_rights", label: "Public debate broadcast rights" },
];

export type ProjectStatus =
  | "draft"
  | "ingesting"
  | "ingested"
  | "ingestion_failed"
  | "transcribing"
  | "transcribed"
  | "transcription_failed";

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

const CREATE_MESSAGES = {
  invalid: "Some details aren't valid. Check the form and try again.",
  offline: "The connection to the server was lost. Check your internet connection and try again.",
  failed: "The project couldn't be created. Try again in a moment.",
} as const;

export function createProject(data: ProjectCreate): Promise<Project> {
  return apiFetch<Project>(PROJECTS_ROUTE, { method: "POST", json: data });
}

export function fetchProject(projectId: string): Promise<Project> {
  return apiFetch<Project>(projectRoute(projectId));
}

/** What to tell the user when creating the project failed; T4.3 shows 422 errors next to each field. */
export function createProjectErrorMessage(error: unknown): string {
  if (error instanceof TypeError) return CREATE_MESSAGES.offline;
  if (error instanceof ApiError && error.status === HTTP_STATUS.unprocessable) return CREATE_MESSAGES.invalid;
  return CREATE_MESSAGES.failed;
}
