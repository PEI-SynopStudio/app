// The user's notifications (T4.39): the finished jobs of their projects, for the bell and the notifications page.
// Source: backend/app/api/notifications.py and backend/app/schemas/notification.py.

import { apiFetch } from "./api";
import { clipJobErrorMessage } from "./clipErrors";
import type { Job, JobErrorCode } from "./ingestion";
import { jobErrorMessage } from "./ingestionErrors";
import { renderJobErrorMessage } from "./renderErrors";
import { openReconnectingSocket } from "./socket";

const ROUTES = {
  list: "/notifications",
  readAll: "/notifications/read-all",
  // The read notifications, deleted together.
  read: "/notifications/read",
  settings: "/notifications/settings",
  socket: "/notifications/ws",
  one: (id: string) => `/notifications/${id}`,
  markRead: (id: string) => `/notifications/${id}/read`,
} as const;

/** The bell shows the newest few; the page asks for more at a time (the backend allows up to 100). */
export const BELL_PAGE_SIZE = 8;
export const NOTIFICATIONS_PAGE_SIZE = 20;
/** The most one read returns (NOTIFICATION_LIST_MAX_LIMIT in backend/app/core/config.py). */
export const NOTIFICATIONS_MAX_SHOWN = 100;

// A clip's position counts from 0; people count clips from 1, as in the download names.
const CLIP_NUMBER_OFFSET = 1;

// Fired in this tab after a notification is read or deleted, so the bell and the page read the list again.
const CHANGED_EVENT = "synopstudio:notifications-changed";

export type NotificationOutcome = "completed" | "failed";

/** One finished job of the user's projects. Not "Notification": that name is the browser's own type. */
export interface AppNotification {
  id: string;
  project_id: string;
  project_title: string;
  job_type: Job["job_type"];
  outcome: NotificationOutcome;
  /** Why the job failed; null for a completed one. */
  error_code: JobErrorCode | null;
  /** A render's clip, from 0; null for the other jobs. */
  clip_position: number | null;
  read: boolean;
  created_at: string;
}

export interface NotificationPage {
  items: AppNotification[];
  total: number;
  unread: number;
  limit: number;
  offset: number;
}

export interface NotificationSettings {
  email_enabled: boolean;
}

type SocketEvent = { type: "ready"; notification: null } | { type: "created"; notification: AppNotification };

/** A page of the user's notifications, newest first, with how many are unread. */
export function fetchNotifications(
  offset = 0,
  limit = NOTIFICATIONS_PAGE_SIZE,
  signal?: AbortSignal,
): Promise<NotificationPage> {
  return apiFetch<NotificationPage>(ROUTES.list, { query: { limit, offset }, signal });
}

export async function markNotificationRead(id: string): Promise<void> {
  await apiFetch<void>(ROUTES.markRead(id), { method: "POST" });
  refreshNotifications();
}

export async function markAllNotificationsRead(): Promise<void> {
  await apiFetch<void>(ROUTES.readAll, { method: "POST" });
  refreshNotifications();
}

export async function deleteNotification(id: string): Promise<void> {
  await apiFetch<void>(ROUTES.one(id), { method: "DELETE" });
  refreshNotifications();
}

/** The unread ones stay. */
export async function deleteReadNotifications(): Promise<void> {
  await apiFetch<void>(ROUTES.read, { method: "DELETE" });
  refreshNotifications();
}

export function fetchNotificationSettings(): Promise<NotificationSettings> {
  return apiFetch<NotificationSettings>(ROUTES.settings);
}

export function updateNotificationSettings(settings: NotificationSettings): Promise<NotificationSettings> {
  return apiFetch<NotificationSettings>(ROUTES.settings, { method: "PATCH", json: settings });
}

/**
 * Calls onReady each time the socket (re)opens and the server is watching, which is when to read the list,
 * and onCreated with each new notification, until the returned function is called.
 */
export function watchNotifications(onReady: () => void, onCreated: (notification: AppNotification) => void) {
  return openReconnectingSocket(ROUTES.socket, {
    onMessage: (data) => {
      const event = JSON.parse(data) as SocketEvent;
      if (event.type === "ready") onReady();
      else onCreated(event.notification);
    },
  });
}

/** Calls the listener after a notification is read or deleted in this tab, until the returned function is called. */
export function onNotificationsChanged(listener: () => void): () => void {
  window.addEventListener(CHANGED_EVENT, listener);
  return () => window.removeEventListener(CHANGED_EVENT, listener);
}

const MESSAGES: Record<Job["job_type"], Record<NotificationOutcome, string>> = {
  ingestion: { completed: "Your video was imported.", failed: "The video import failed." },
  transcription: { completed: "The transcript is ready.", failed: "The transcription failed." },
  clip_proposal: { completed: "Your clip proposals are ready.", failed: "The clip generation failed." },
  clip_render: { completed: "A clip's video files are ready.", failed: "A clip's video files couldn't be made." },
};

const CLIP_RENDER_MESSAGES: Record<NotificationOutcome, (clip: number) => string> = {
  completed: (clip) => `Clip ${clip}'s video files are ready.`,
  failed: (clip) => `Clip ${clip}'s video files couldn't be made.`,
};

/** What finished, in plain language. */
export function notificationMessage(notification: AppNotification): string {
  const { job_type, outcome, clip_position } = notification;
  if (job_type === "clip_render" && clip_position !== null) {
    return CLIP_RENDER_MESSAGES[outcome](clip_position + CLIP_NUMBER_OFFSET);
  }
  return MESSAGES[job_type][outcome];
}

/** Why the job failed, in the words its own page uses; null for a completed job. */
export function notificationDetail(notification: AppNotification): string | null {
  if (notification.outcome !== "failed") return null;
  const job = { error_code: notification.error_code, error_message: null };
  switch (notification.job_type) {
    case "clip_proposal":
      return clipJobErrorMessage(job);
    case "clip_render":
      return renderJobErrorMessage(job);
    default:
      return jobErrorMessage(job);
  }
}

/** Makes every list of notifications in this tab read them again: after a change, or to try a failed read again. */
export function refreshNotifications(): void {
  window.dispatchEvent(new Event(CHANGED_EVENT));
}
