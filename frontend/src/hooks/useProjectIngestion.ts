import { useSyncExternalStore } from "react";
import { getIngestionTask, subscribeIngestions, type IngestionTask } from "../lib/uploadManager";

/** The project's import started in this tab, updated as it runs; null when there is none. */
export function useProjectIngestion(projectId: string): IngestionTask | null {
  return useSyncExternalStore(subscribeIngestions, () => getIngestionTask(projectId));
}
