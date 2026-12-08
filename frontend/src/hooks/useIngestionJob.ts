import { useEffect, useState } from "react";
import { newestJob, type Job } from "../lib/ingestion";
import { watchJobProgress } from "../lib/jobProgress";

const INGESTION_JOB_TYPE: Job["job_type"] = "ingestion";

interface LiveJob {
  projectId: string;
  job: Job;
}

/**
 * The project's ingestion job, kept up to date by the progress WebSocket while the page is open (T4.5).
 * known is what the page already has (read from the server, or started in this tab); the newest one wins.
 * The other jobs of the project (transcription, clip proposal) arrive on the same socket and are left out.
 */
export function useIngestionJob(projectId: string, known: Job | null): Job | null {
  const [live, setLive] = useState<LiveJob | null>(null);

  useEffect(
    () =>
      watchJobProgress(projectId, (job) => {
        if (job.job_type === INGESTION_JOB_TYPE) setLive({ projectId, job });
      }),
    [projectId],
  );

  // An update of the project shown before is not this one's.
  return newestJob(known, live?.projectId === projectId ? live.job : null);
}
