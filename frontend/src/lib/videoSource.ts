// Checks a video before anything is sent (FR02 step 1): a file's name, extension, MIME type, size and length,
// or a link's scheme and domain. The backend checks the same again; these only spare a wasted upload.
// Source: backend/app/core/config.py (DEFAULT_ALLOWED_EXTENSIONS, ALLOWED_UPLOAD_MIME_TYPES, DEFAULT_MAX_UPLOAD_BYTES,
// DEFAULT_MAX_DURATION_SECONDS, FILE_NAME_MAX_LENGTH, DEFAULT_ALLOWED_SOURCE_DOMAINS, ALLOWED_URL_SCHEMES,
// URL_MAX_LENGTH); backend/app/services/video/uploads.py (_check_declared_file);
// backend/app/services/video/sources.py (validate_source_url); backend/app/services/workflow/ingestion_pipeline.py.

import type { Timecodes } from "./ingestion";
import { readDuration } from "./media";
import { formatClock } from "./utils";
import { parseYouTubeId } from "./youtube";

const ACCEPTED_VIDEO_EXTENSIONS: readonly string[] = ["mp4", "mov", "mkv", "webm", "avi"];
// The types browsers report for those containers; an empty type is accepted (the backend inspects the content).
const ACCEPTED_VIDEO_MIME_TYPES: readonly string[] = [
  "video/mp4",
  "video/quicktime",
  "video/x-matroska",
  "video/webm",
  "video/x-msvideo",
  "video/avi",
  "video/msvideo",
];

const BYTES_PER_GB = 1024 ** 3;
const SECONDS_PER_HOUR = 3600;
export const MAX_UPLOAD_BYTES = 20 * BYTES_PER_GB;
/** Applies to the whole video, even when only a part of it is imported. */
export const MAX_DURATION_SECONDS = 4 * SECONDS_PER_HOUR;
const FILE_NAME_MAX_LENGTH = 255;
const URL_MAX_LENGTH = 2048;

const EXTENSION_SEPARATOR = ".";
const DOMAIN_SEPARATOR = ".";
const ALLOWED_URL_PROTOCOLS: readonly string[] = ["http:", "https:"];
// A link pasted without a scheme ("youtube.com/watch?v=...") gets this one before it is checked and sent.
const DEFAULT_URL_SCHEME = "https://";
const URL_SCHEME_PATTERN = /^[a-z][a-z\d+.-]*:/i;

export type LinkPlatform = "youtube" | "vimeo";

/** The allowed domains, each with its platform; subdomains are allowed too (www., m., ...). */
const LINK_DOMAINS: { domain: string; platform: LinkPlatform }[] = [
  { domain: "youtube.com", platform: "youtube" },
  { domain: "youtu.be", platform: "youtube" },
  { domain: "vimeo.com", platform: "vimeo" },
];

export const PLATFORM_LABELS: Record<LinkPlatform, string> = { youtube: "YouTube", vimeo: "Vimeo" };

export const ACCEPTED_FORMATS_LABEL = "MP4, MOV, MKV, WebM or AVI";
export const UPLOAD_LIMITS_LABEL = `up to ${MAX_UPLOAD_BYTES / BYTES_PER_GB} GB and ${MAX_DURATION_SECONDS / SECONDS_PER_HOUR} hours`;

/** The file input's accept attribute: the extensions and the MIME types above. */
export const ACCEPT_ATTRIBUTE = [
  ...ACCEPTED_VIDEO_EXTENSIONS.map((extension) => EXTENSION_SEPARATOR + extension),
  ...ACCEPTED_VIDEO_MIME_TYPES,
].join(",");

export const FILE_MESSAGES = {
  extension: `This file type isn't supported. Choose an ${ACCEPTED_FORMATS_LABEL} video.`,
  mimeType: `This file doesn't look like a video. Choose an ${ACCEPTED_FORMATS_LABEL} video.`,
  nameTooLong: `The file name is too long. Rename the file to ${FILE_NAME_MAX_LENGTH} characters or fewer.`,
  empty: "This file is empty. Choose another video.",
  tooLarge: `This file is larger than ${MAX_UPLOAD_BYTES / BYTES_PER_GB} GB, the upload limit.`,
  tooLong: `This video is longer than ${MAX_DURATION_SECONDS / SECONDS_PER_HOUR} hours, the limit for one project.`,
} as const;

export const LINK_MESSAGES = {
  invalid: "This doesn't look like a link. Copy the address of the video page and paste it here.",
  tooLong: "This link is too long. Copy the address of the video page again.",
  domain: `Only ${Object.values(PLATFORM_LABELS).join(" and ")} links can be imported.`,
} as const;

export const RANGE_MESSAGES = {
  timecode: "Write the times as hours:minutes:seconds, for example 1:05:30.",
  order: "The start must come before the end.",
  pastEnd: "The start must come before the end, and the end can't be after the end of the video.",
} as const;

/** Part of the video to import, in seconds; a bound left out is that edge of the video. */
export interface ImportRange {
  start?: number;
  end?: number;
}

/** The range as the backend takes it ("MM:SS" or "HH:MM:SS"); bounds left out stay out of the request. */
export function toTimecodes(range: ImportRange): Timecodes {
  return {
    start_time: range.start === undefined ? undefined : formatClock(range.start),
    end_time: range.end === undefined ? undefined : formatClock(range.end),
  };
}

export interface VideoLink {
  /** What is sent to the backend: the link as typed, with "https://" added when it had no scheme. */
  url: string;
  platform: LinkPlatform;
  /** For the thumbnail; null for Vimeo or a YouTube page that isn't a single video. */
  youTubeId: string | null;
}

/** A message in plain language when the file can't be imported, or null when it can. */
export async function checkVideoFile(file: File): Promise<string | null> {
  const separator = file.name.lastIndexOf(EXTENSION_SEPARATOR);
  const extension = separator > 0 ? file.name.slice(separator + 1).toLowerCase() : "";
  if (!ACCEPTED_VIDEO_EXTENSIONS.includes(extension)) return FILE_MESSAGES.extension;
  if (file.type && !ACCEPTED_VIDEO_MIME_TYPES.includes(file.type.toLowerCase())) return FILE_MESSAGES.mimeType;
  if (file.name.length > FILE_NAME_MAX_LENGTH) return FILE_MESSAGES.nameTooLong;
  if (file.size <= 0) return FILE_MESSAGES.empty;
  if (file.size > MAX_UPLOAD_BYTES) return FILE_MESSAGES.tooLarge;

  // 0 when the browser can't read it (often MKV or AVI): then the backend decides.
  const url = URL.createObjectURL(file);
  try {
    const seconds = await readDuration(url, "video");
    return seconds > MAX_DURATION_SECONDS ? FILE_MESSAGES.tooLong : null;
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** The link to import, or a message in plain language when the backend would refuse it. */
export function checkVideoLink(text: string): VideoLink | string {
  const trimmed = text.trim();
  const withScheme = URL_SCHEME_PATTERN.test(trimmed) ? trimmed : DEFAULT_URL_SCHEME + trimmed;
  if (withScheme.length > URL_MAX_LENGTH) return LINK_MESSAGES.tooLong;

  let url: URL;
  try {
    url = new URL(withScheme);
  } catch {
    return LINK_MESSAGES.invalid;
  }
  if (!ALLOWED_URL_PROTOCOLS.includes(url.protocol) || !url.hostname) return LINK_MESSAGES.invalid;

  const host = url.hostname.toLowerCase();
  const match = LINK_DOMAINS.find(({ domain }) => host === domain || host.endsWith(DOMAIN_SEPARATOR + domain));
  if (!match) return LINK_MESSAGES.domain;

  return {
    url: withScheme,
    platform: match.platform,
    youTubeId: match.platform === "youtube" ? parseYouTubeId(withScheme) : null,
  };
}
