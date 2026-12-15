// Live job updates of a project, pushed by the backend over a WebSocket (T4.5).
// Source: backend/app/api/progress.py (the current state first, then every change); close code
// WS_CLOSE_PROJECT_NOT_FOUND from backend/app/core/config.py.

import type { Job } from "./ingestion";
import { openReconnectingSocket } from "./socket";

const progressRoute = (projectId: string) => `/projects/${projectId}/progress`;

/** The project is gone, or is someone else's: the watch stops. */
const CLOSE_PROJECT_NOT_FOUND = 4404;

/**
 * Calls onJob with the project's latest job, then with every change to any of its jobs, until the returned
 * function is called. A lost connection is opened again and the server sends the current state first, so no
 * change is missed. A session that ended goes to the login page; a project that is gone stops the watch.
 */
export function watchJobProgress(projectId: string, onJob: (job: Job) => void): () => void {
  return openReconnectingSocket(progressRoute(projectId), {
    onMessage: (data) => onJob(JSON.parse(data) as Job),
    finalCloseCodes: [CLOSE_PROJECT_NOT_FOUND],
  });
}
