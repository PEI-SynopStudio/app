// Exporting approved clips (FR19): signed, temporary links to the 16:9 and 9:16 MP4 files, the WebVTT subtitles and
// metadata.json, which holds the source intervals and the AI marking (FR11, FR16).
// Source: backend/app/api/exports.py; backend/app/schemas/export_api.py (ClipExportResponse, ExportFileResponse);
// backend/app/core/config.py (ExportFileKindEnum).

import { apiFetch } from "./api";
import type { ClipAspectRatio } from "./clips";

const exportRoute = (projectId: string, clipId: string) => `/projects/${projectId}/clips/${clipId}/export`;

export type ExportFileKind = "video" | "subtitles" | "metadata";

/** ExportFileResponse: one file of a clip's export, with a signed, temporary link that saves it. */
export interface ExportFile {
  kind: ExportFileKind;
  /** Only for videos. */
  aspect_ratio: ClipAspectRatio | null;
  /** The name the browser saves it under, like clip-3-subtitles.vtt. */
  name: string;
  content_type: string;
  size_bytes: number;
  download_url: string;
}

/** ClipExportResponse: the files of an approved clip whose video files are made. */
export interface ClipExport {
  clip_id: string;
  number: number;
  title: string;
  files: ExportFile[];
  rendered_at: string;
  /** The links stop working after this. */
  expires_in_seconds: number;
}

/** The clip's export, with new links on every read. A 409: not approved, or its video files aren't made yet. */
export function readExport(projectId: string, clipId: string): Promise<ClipExport> {
  return apiFetch<ClipExport>(exportRoute(projectId, clipId));
}