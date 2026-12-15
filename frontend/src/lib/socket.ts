// A WebSocket to the backend that opens again after a lost connection (T4.5, T4.39).
// Source: backend/app/api/progress.py and backend/app/api/notifications.py (accepted first, then closed with
// WS_CLOSE_NOT_AUTHENTICATED when there is no session); close codes in backend/app/core/config.py.

import { apiUrl, redirectToLogin } from "./api";

/** The session ended: the browser goes to the login page. */
const CLOSE_NOT_AUTHENTICATED = 4401;

const SECURE_PAGE_PROTOCOL = "https:";
const SECURE_SOCKET_PROTOCOL = "wss:";
const SOCKET_PROTOCOL = "ws:";

// After a lost connection: wait 1 s, then twice as long each time, up to 30 s; an open socket starts over.
const RECONNECT_FIRST_DELAY_MS = 1_000;
const RECONNECT_MAX_DELAY_MS = 30_000;
const RECONNECT_FACTOR = 2;

export interface SocketHandlers {
  onMessage: (data: string) => void;
  /** Close codes that end the watch for good, besides a session that ended. */
  finalCloseCodes?: readonly number[];
}

/** The socket's URL on this origin: wss behind HTTPS, under /api like every backend route. */
function socketUrl(route: string): string {
  const protocol = window.location.protocol === SECURE_PAGE_PROTOCOL ? SECURE_SOCKET_PROTOCOL : SOCKET_PROTOCOL;
  return `${protocol}//${window.location.host}${apiUrl(route)}`;
}

/**
 * Opens the socket and keeps it open, connecting again after a lost connection, until the returned function is
 * called. A session that ended goes to the login page; a close code in finalCloseCodes stops the watch.
 */
export function openReconnectingSocket(route: string, handlers: SocketHandlers): () => void {
  let socket: WebSocket | null = null;
  let retryTimer: number | undefined;
  let delay = RECONNECT_FIRST_DELAY_MS;
  let stopped = false;

  function connect() {
    socket = new WebSocket(socketUrl(route));
    socket.onopen = () => {
      delay = RECONNECT_FIRST_DELAY_MS;
    };
    socket.onmessage = (event: MessageEvent<string>) => {
      handlers.onMessage(event.data);
    };
    socket.onclose = (event) => {
      socket = null;
      if (stopped || handlers.finalCloseCodes?.includes(event.code)) return;
      if (event.code === CLOSE_NOT_AUTHENTICATED) {
        redirectToLogin();
        return;
      }
      retryTimer = window.setTimeout(connect, delay);
      delay = Math.min(delay * RECONNECT_FACTOR, RECONNECT_MAX_DELAY_MS);
    };
  }

  connect();
  return () => {
    stopped = true;
    window.clearTimeout(retryTimer);
    socket?.close();
  };
}
