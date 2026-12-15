// Delete a project and forget its upload in this browser; shared by the project page and Settings.
// Source: backend DELETE /projects/{id}; US34; MS3 §1.4.3; T4.25 (projects are deleted from Settings too).

import { useState } from "react";
import { ApiError, HTTP_STATUS } from "../lib/api";
import { forgetPendingUpload } from "../lib/chunkedUpload";
import { deleteProject, deleteProjectErrorMessage } from "../lib/projects";
import { cancelIngestion } from "../lib/uploadManager";

export interface ProjectDeletion {
  /** The project being deleted, or null. */
  deletingId: string | null;
  /** Why the last deletion failed; the project and everything in it are still there. */
  error: string | null;
  /** Resolves true once the project is gone, false when it wasn't deleted. */
  remove: (projectId: string) => Promise<boolean>;
}

export function useDeleteProject(): ProjectDeletion {
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function remove(projectId: string): Promise<boolean> {
    if (deletingId !== null) return false;
    setDeletingId(projectId);
    setError(null);
    try {
      await deleteProject(projectId);
    } catch (failure) {
      // Already gone (deleted in another tab, say): what the user asked for is done.
      const gone = failure instanceof ApiError && failure.status === HTTP_STATUS.notFound;
      if (!gone) {
        setError(deleteProjectErrorMessage(failure));
        setDeletingId(null);
        return false;
      }
    }
    // An upload of this project, running in this tab or kept to resume after a reload, has nowhere to go now.
    cancelIngestion(projectId);
    forgetPendingUpload(projectId);
    setDeletingId(null);
    return true;
  }

  return { deletingId, error, remove };
}
