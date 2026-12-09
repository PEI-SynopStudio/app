// Rendering approved clips into their 16:9 and 9:16 MP4 files (FR15, FR17), and the signed links to them.
// Source: backend/app/api/renders.py; backend/app/schemas/render_api.py (ClipRenderResponse, RenderedFileResponse);
// backend/app/schemas/render.py (RenderedPart); backend/app/core/config.py (JobTypeEnum.CLIP_RENDER, AspectRatioEnum).

import { apiFetch } from "./api";
import type { ClipAspectRatio } from "./clips";
import type { Job } from "./ingestion";

const renderRoute = (projectId: string, clipId: string) => `/projects/${projectId}/clips/${clipId}/render`;

export const RENDER_JOB_TYPE: Job["job_type"] = "clip_render";

/** RenderedFileResponse: one MP4 of a clip with signed, temporary links instead of its storage key. */
export interface RenderedFile {
  aspect_ratio: ClipAspectRatio;
  width: number;
  height: number;
  frame_rate: number;
  duration_seconds: number;
  size_bytes: number;
  /** Plays the file. */
  url: string;
  /** Saves the file under a name like clip-3-portrait.mp4. */
  download_url: string;
}

/** Where a part of the original (in its seconds) starts in the rendered clip. */
export interface RenderedPart {
  start: number;
  end: number;
  output_start: number;
}

/** ClipRenderResponse: the clip's latest render job and the files of the last render that finished. */
export interface ClipRender {
  clip_id: string;
  job: Job | null;
  /** Empty until a render finishes, and after the clip stops being approved. */
  files: RenderedFile[];
  parts: RenderedPart[];
  rendered_at: string | null;
  /** The links stop working after this; null without files. */
  expires_in_seconds: number | null;
}

/** Asks for the render of an approved clip (202); the answer is the queued job. A 409: not approved, or already rendering. */
export function requestRender(projectId: string, clipId: string): Promise<Job> {
  return apiFetch<Job>(renderRoute(projectId, clipId), { method: "POST" });
}

/** The clip's render, with new signed links on every read. */
export function readRender(projectId: string, clipId: string): Promise<ClipRender> {
  return apiFetch<ClipRender>(renderRoute(projectId, clipId));
}
