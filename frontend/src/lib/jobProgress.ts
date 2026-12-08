// Live job updates of a project, pushed by the backend over a WebSocket (T4.5).
// Source: backend/app/api/progress.py (the current state first, then every change); close codes
// WS_CLOSE_NOT_AUTHENTICATED and WS_CLOSE_PROJECT_NOT_FOUND from backend/app/core/config.py.

import { apiUrl, redirectToLogin } from "./api";
import type { Job } from "./ingestion";

const progressRoute = (projectId: string) => `/projects/${projectId}/progress`;

/** Close codes of the progress socket; any other close is a lost connection. */
const CLOSE_CODES = { notAuthenticated: 4401, projectNotFound: 4404 } as const;

const SECURE_PAGE_PROTOCOL = "https:";
const SECURE_SOCKET_PROTOCOL = "wss:";
const SOCKET_PROTOCOL = "ws:";

// After a lost connection: wait 1 s, then twice as long each time, up to 30 s; an open socket starts over.
const RECONNECT_FIRST_DELAY_MS = 1_000;
const RECONNECT_MAX_DELAY_MS = 30_000;
const RECONNECT_FACTOR = 2;

/** The socket's URL on this origin: wss behind HTTPS, under /api like every backend route. */
function progressSocketUrl(projectId: string): string {
  const protocol = window.location.protocol === SECURE_PAGE_PROTOCOL ? SECURE_SOCKET_PROTOCOL : SOCKET_PROTOCOL;
  return `${protocol}//${window.location.host}${apiUrl(progressRoute(projectId))}`;
}

/**
 * Calls onJob with the project's latest job, then with every change to any of its jobs, until the returned
 * function is called. A lost connection is opened again and the server sends the current state first, so no
 * change is missed. A session that ended goes to the login page; a project that is gone stops the watch.
 */
export function watchJobProgress(projectId: string, onJob: (job: Job) => void): () => void {
  let socket: WebSocket | null = null;
  let retryTimer: number | undefined;
  let delay = RECONNECT_FIRST_DELAY_MS;
  let stopped = false;

  function connect() {
    socket = new WebSocket(progressSocketUrl(projectId));
    socket.onopen = () => {
      delay = RECONNECT_FIRST_DELAY_MS;
    };
    socket.onmessage = (event: MessageEvent<string>) => {
      onJob(JSON.parse(event.data) as Job);
    };
    socket.onclose = (event) => {
      socket = null;
      if (stopped || event.code === CLOSE_CODES.projectNotFound) return;
      if (event.code === CLOSE_CODES.notAuthenticated) {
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
