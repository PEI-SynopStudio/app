import { useEffect, useState } from "react";
import { newestJob, type Job } from "../lib/ingestion";
import { watchJobProgress } from "../lib/jobProgress";

export type JobType = Job["job_type"];

interface LiveJob {
  projectId: string;
  job: Job;
}

/**
 * The project's latest job of one type, kept up to date by the progress WebSocket while the page is open (T4.5).
 * known is what the page already has (read from the server, or started in this tab); the newest one wins.
 * The project's jobs of other types arrive on the same socket and are left out.
 */
export function useProjectJob(projectId: string, jobType: JobType, known: Job | null): Job | null {
  const [live, setLive] = useState<LiveJob | null>(null);

  useEffect(
    () =>
      watchJobProgress(projectId, (job) => {
        if (job.job_type === jobType) setLive({ projectId, job });
      }),
    [projectId, jobType],
  );

  // An update of the project shown before is not this one's.
  const current = live?.projectId === projectId && live.job.job_type === jobType ? live.job : null;
  return newestJob(known, current);
}