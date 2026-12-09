import type { Job } from "../lib/ingestion";
import { useProjectJob } from "./useProjectJob";

const INGESTION_JOB_TYPE: Job["job_type"] = "ingestion";

/**
 * The project's ingestion job, kept up to date by the progress WebSocket while the page is open.
 * known is what the page already has (read from the server, or started in this tab); the newest one wins.
 */
export function useIngestionJob(projectId: string, known: Job | null): Job | null {
  return useProjectJob(projectId, INGESTION_JOB_TYPE, known);
}