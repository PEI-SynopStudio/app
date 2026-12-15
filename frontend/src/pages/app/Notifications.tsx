import { useRef, useState } from "react";
import { Link } from "react-router";
import { ConfirmDialog } from "../../components/Dialog";
import { IconTrash } from "../../components/Icons";
import { usePageEnter } from "../../hooks/useMotion";
import { useNotifications } from "../../hooks/useNotifications";
import {
  deleteNotification,
  deleteReadNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  notificationDetail,
  notificationMessage,
  NOTIFICATIONS_MAX_SHOWN,
  NOTIFICATIONS_PAGE_SIZE,
  refreshNotifications,
  type AppNotification,
} from "../../lib/notifications";
import { projectPath } from "../../lib/paths";
import { formatDateTime, plural } from "../../lib/utils";

const MESSAGES = {
  title: "Notifications",
  intro: "What finished in your projects, newest first: video imports, transcripts, clip proposals and clip videos.",
  loading: "Loading your notifications…",
  loadFailed: "Your notifications couldn't be loaded. Check your connection and try again.",
  empty: "No notifications yet. You'll see one here whenever a video, a transcript or your clips are ready.",
  markAll: "Mark all as read",
  markRead: "Mark as read",
  deleteRead: "Delete read",
  delete: "Delete",
  unread: "Unread",
  actionFailed: "That didn't work. Check your connection and try again.",
  limitReached: `Only the ${NOTIFICATIONS_MAX_SHOWN} most recent are shown. Delete the ones you've read to see older ones.`,
  confirmTitle: "Delete read notifications?",
} as const;

type Action = () => Promise<void>;

/** All of the user's notifications (T4.39): what finished, why a job failed, and reading and deleting them. */
export function Notifications() {
  const [limit, setLimit] = useState(NOTIFICATIONS_PAGE_SIZE);
  const state = useNotifications(limit);

  if (state.status === "loading") {
    return (
      <div className="page" aria-busy="true">
        <p className="field__hint">{MESSAGES.loading}</p>
      </div>
    );
  }
  if (state.status === "failed") {
    return (
      <div className="page">
        <div className="empty">
          <p>{MESSAGES.loadFailed}</p>
          <button type="button" className="btn btn--ghost btn--sm" onClick={refreshNotifications}>
            Try again
          </button>
        </div>
      </div>
    );
  }
  return (
    <NotificationsView
      items={state.items}
      unread={state.unread}
      total={state.total}
      limit={limit}
      onLoadMore={() => setLimit((current) => Math.min(current + NOTIFICATIONS_PAGE_SIZE, NOTIFICATIONS_MAX_SHOWN))}
    />
  );
}

interface NotificationsViewProps {
  items: AppNotification[];
  unread: number;
  total: number;
  limit: number;
  onLoadMore: () => void;
}

function NotificationsView({ items, unread, total, limit, onLoadMore }: NotificationsViewProps) {
  const pageRef = useRef<HTMLDivElement>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [actionFailed, setActionFailed] = useState(false);

  usePageEnter(pageRef);

  const read = total - unread;
  const loadingMore = items.length < Math.min(limit, total);
  const atLimit = items.length < total && limit >= NOTIFICATIONS_MAX_SHOWN;

  // Every change reads the list again (lib/notifications.ts), so only a failure is handled here.
  async function run(action: Action) {
    setActionFailed(false);
    try {
      await action();
    } catch {
      setActionFailed(true);
    }
  }

  function confirmDeleteRead() {
    setConfirmOpen(false);
    void run(deleteReadNotifications);
  }

  return (
    <div className="page page--narrow" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <h1 className="page-title">{MESSAGES.title}</h1>
          <p className="page-subtitle">{MESSAGES.intro}</p>
        </div>
        {(unread > 0 || read > 0) && (
          <div className="notification-actions">
            {unread > 0 && (
              <button type="button" className="btn btn--ghost btn--sm" onClick={() => void run(markAllNotificationsRead)}>
                {MESSAGES.markAll}
              </button>
            )}
            {read > 0 && (
              <button type="button" className="btn btn--danger-ghost btn--sm" onClick={() => setConfirmOpen(true)}>
                <IconTrash /> {MESSAGES.deleteRead}
              </button>
            )}
          </div>
        )}
      </header>

      {actionFailed && (
        <p className="form-error" role="alert">
          {MESSAGES.actionFailed}
        </p>
      )}

      {items.length === 0 ? (
        <div className="empty" data-enter>
          <p>{MESSAGES.empty}</p>
        </div>
      ) : (
        <ol className="notification-feed" data-enter>
          {items.map((notification) => (
            <NotificationRow key={notification.id} notification={notification} onAction={run} />
          ))}
        </ol>
      )}

      {items.length < total && (
        <div className="load-more">
          {atLimit ? (
            <p className="field__hint">{MESSAGES.limitReached}</p>
          ) : (
            <button type="button" className="btn btn--ghost" disabled={loadingMore} onClick={onLoadMore}>
              {loadingMore ? "Loading…" : "Load more"}
            </button>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        onConfirm={confirmDeleteRead}
        title={MESSAGES.confirmTitle}
        description={`The ${plural(read, "notification", "notifications")} you've read will be deleted for good. Unread ones stay.`}
        confirmLabel={MESSAGES.delete}
      />
    </div>
  );
}

interface NotificationRowProps {
  notification: AppNotification;
  onAction: (action: Action) => Promise<void>;
}

function NotificationRow({ notification, onAction }: NotificationRowProps) {
  const message = notificationMessage(notification);
  const detail = notificationDetail(notification);
  const markRead = () => markNotificationRead(notification.id);

  return (
    <li className={notification.read ? "notification-feed__item" : "notification-feed__item is-unread"}>
      <div className="notification-feed__body">
        <p className="notification-feed__message">
          {!notification.read && <span className="sr-only">{MESSAGES.unread}: </span>}
          {message}
        </p>
        {detail && <p className="notification-feed__detail">{detail}</p>}
        <p className="notification-feed__meta">
          <Link
            to={projectPath(notification.project_id)}
            onClick={() => {
              if (!notification.read) void onAction(markRead);
            }}
          >
            {notification.project_title}
          </Link>
          {" · "}
          <time dateTime={notification.created_at}>{formatDateTime(notification.created_at)}</time>
        </p>
      </div>
      <div className="notification-feed__actions">
        {!notification.read && (
          <button type="button" className="btn btn--ghost btn--sm" onClick={() => void onAction(markRead)}>
            {MESSAGES.markRead}
          </button>
        )}
        <button
          type="button"
          className="notification-feed__delete"
          aria-label={`${MESSAGES.delete}: ${message}`}
          title={MESSAGES.delete}
          onClick={() => void onAction(() => deleteNotification(notification.id))}
        >
          <IconTrash />
        </button>
      </div>
    </li>
  );
}
