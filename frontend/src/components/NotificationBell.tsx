import { useEffect, useId, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { useNotifications, type NotificationsState } from "../hooks/useNotifications";
import {
  markAllNotificationsRead,
  markNotificationRead,
  notificationMessage,
  type AppNotification,
} from "../lib/notifications";
import { PATHS, projectPath } from "../lib/paths";
import { formatDateTime } from "../lib/utils";
import { IconBell } from "./Icons";

const TEXT = {
  title: "Notifications",
  markAll: "Mark all as read",
  markAllFailed: "They couldn't be marked as read. Try again.",
  loading: "Loading your notifications…",
  failed: "Your notifications couldn't be loaded. Check your connection.",
  empty: "No notifications yet. You'll see one here whenever a video, a transcript or your clips are ready.",
  unread: "Unread",
  viewAll: "View all notifications",
} as const;

// Above this the badge shows "9+"; the exact number is in the button's label.
const BADGE_MAX = 9;

function bellLabel(unread: number): string {
  return unread === 0 ? TEXT.title : `${TEXT.title}, ${unread} unread`;
}

/** The bell beside the logo (T4.39): how many notifications are unread, and the newest ones in a panel. */
export function NotificationBell() {
  const state = useNotifications();
  // The page the panel was opened on: going to another page closes it, with no effect needed.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const [markAllFailed, setMarkAllFailed] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const { pathname } = useLocation();
  const open = openOn === pathname;
  const unread = state.status === "ready" ? state.unread : 0;

  // While open: a click outside or Escape closes it; Escape gives the focus back to the bell.
  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpenOn(null);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpenOn(null);
      buttonRef.current?.focus();
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  async function handleMarkAll() {
    setMarkAllFailed(false);
    try {
      await markAllNotificationsRead();
    } catch {
      setMarkAllFailed(true);
    }
  }

  // Opening one reads it; if that fails, it stays unread and the next read of the list shows it so.
  function handleOpen(notification: AppNotification) {
    setOpenOn(null);
    if (!notification.read) markNotificationRead(notification.id).catch(() => undefined);
  }

  return (
    <div className="notification-bell" ref={rootRef}>
      <button
        type="button"
        ref={buttonRef}
        className="notification-bell__button"
        aria-label={bellLabel(unread)}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpenOn(open ? null : pathname)}
      >
        <IconBell />
        {unread > 0 && (
          <span className="notification-bell__badge" aria-hidden="true">
            {unread > BADGE_MAX ? `${BADGE_MAX}+` : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="notification-panel" id={panelId} role="region" aria-label={TEXT.title}>
          <div className="notification-panel__header">
            <h2 className="notification-panel__title">{TEXT.title}</h2>
            {unread > 0 && (
              <button type="button" className="notification-panel__action" onClick={handleMarkAll}>
                {TEXT.markAll}
              </button>
            )}
          </div>
          {markAllFailed && (
            <p className="form-error" role="alert">
              {TEXT.markAllFailed}
            </p>
          )}
          <PanelBody state={state} onOpen={handleOpen} />
          <Link to={PATHS.notifications} className="notification-panel__footer" onClick={() => setOpenOn(null)}>
            {TEXT.viewAll}
          </Link>
        </div>
      )}
    </div>
  );
}

function PanelBody({ state, onOpen }: { state: NotificationsState; onOpen: (notification: AppNotification) => void }) {
  if (state.status === "loading") return <p className="notification-panel__status">{TEXT.loading}</p>;
  if (state.status === "failed") return <p className="notification-panel__status">{TEXT.failed}</p>;
  if (state.items.length === 0) return <p className="notification-panel__status">{TEXT.empty}</p>;
  return (
    <ul className="notification-list">
      {state.items.map((notification) => (
        <li key={notification.id}>
          <Link
            to={projectPath(notification.project_id)}
            className={notification.read ? "notification-item" : "notification-item is-unread"}
            onClick={() => onOpen(notification)}
          >
            {!notification.read && <span className="sr-only">{TEXT.unread}: </span>}
            <span className="notification-item__message">{notificationMessage(notification)}</span>
            <span className="notification-item__meta">
              {notification.project_title} ·{" "}
              <time dateTime={notification.created_at}>{formatDateTime(notification.created_at)}</time>
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
