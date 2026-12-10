import { useCallback, useEffect, useRef, useState } from "react";
import {
  BELL_PAGE_SIZE,
  fetchNotifications,
  onNotificationsChanged,
  watchNotifications,
  type AppNotification,
} from "../lib/notifications";

export type NotificationsState =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "ready"; items: AppNotification[]; unread: number; total: number };

/**
 * The user's newest notifications and how many are unread, for the bell (T4.39). Read when the page opens, each
 * time the socket (re)opens, so a lost connection misses nothing, and after a notification is read or deleted in
 * this tab; one pushed by the socket goes to the top as it arrives.
 */
export function useNotifications(limit: number = BELL_PAGE_SIZE): NotificationsState {
  const [state, setState] = useState<NotificationsState>({ status: "loading" });
  // Only the answer to the latest read counts: an older one arriving late would show a stale list.
  const latest = useRef(0);
  // How many to show; a ref, so asking for more reads the list again without opening the socket again.
  const limitRef = useRef(limit);

  const load = useCallback(() => {
    const request = ++latest.current;
    fetchNotifications(0, limitRef.current).then(
      (page) => {
        if (request !== latest.current) return;
        setState({ status: "ready", items: page.items, unread: page.unread, total: page.total });
      },
      () => {
        if (request !== latest.current) return;
        // A list already shown stays; the next read replaces it.
        setState((current) => (current.status === "ready" ? current : { status: "failed" }));
      },
    );
  }, []);

  const add = useCallback(
    (notification: AppNotification) => {
      setState((current) => {
        // Before the first read the list will include it; a repeated push changes nothing.
        if (current.status !== "ready" || current.items.some((item) => item.id === notification.id)) return current;
        return {
          status: "ready",
          items: [notification, ...current.items].slice(0, limitRef.current),
          unread: current.unread + (notification.read ? 0 : 1),
          total: current.total + 1,
        };
      });
    },
    [],
  );

  // The first read, and another whenever the page asks for more.
  useEffect(() => {
    limitRef.current = limit;
    load();
  }, [limit, load]);

  useEffect(() => {
    const stopWatching = watchNotifications(load, add);
    const stopListening = onNotificationsChanged(load);
    return () => {
      stopWatching();
      stopListening();
    };
  }, [load, add]);

  return state;
}
