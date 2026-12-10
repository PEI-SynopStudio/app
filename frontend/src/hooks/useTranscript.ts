import { useCallback, useEffect, useState } from "react";
import { isTranscriptNotReady, readTranscriptErrorMessage } from "../lib/transcriptErrors";
import { readTranscript, type Transcript } from "../lib/transcripts";
import { useProjectJob } from "./useProjectJob";
import type { Job } from "../lib/ingestion";

export type TranscriptState =
  | { status: "loading" }
  | { status: "notReady" }
  | { status: "failed"; message: string }
  | { status: "ready"; transcript: Transcript };

export interface UseTranscript {
  state: TranscriptState;
  /** The project's latest transcription job seen on the progress socket while the page is open, or null. */
  transcription: Job | null;
  retry: () => void;
  /** Applies a saved correction to the transcript shown, without reading it again. */
  update: (change: (current: Transcript) => Transcript) => void;
}

/**
 * The project's transcript (T4.10), read once and again when a transcription finishes while the page is open,
 * so a video that is still being transcribed shows its transcript as soon as it is ready.
 */
export function useTranscript(projectId: string): UseTranscript {
  const [state, setState] = useState<TranscriptState>({ status: "loading" });
  const [version, setVersion] = useState(0);
  const transcription = useProjectJob(projectId, "transcription", null);
  const finishedJob = transcription?.status === "completed" ? transcription.job_id : null;

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    readTranscript(projectId, signal).then(
      (transcript) => {
        if (!signal.aborted) setState({ status: "ready", transcript });
      },
      (error: unknown) => {
        if (signal.aborted) return;
        setState(
          isTranscriptNotReady(error)
            ? { status: "notReady" }
            : { status: "failed", message: readTranscriptErrorMessage(error) },
        );
      },
    );
    return () => controller.abort();
  }, [projectId, version, finishedJob]);

  const retry = useCallback(() => {
    setState({ status: "loading" });
    setVersion((current) => current + 1);
  }, []);

  const update = useCallback((change: (current: Transcript) => Transcript) => {
    setState((current) => (current.status === "ready" ? { status: "ready", transcript: change(current.transcript) } : current));
  }, []);

  return { state, transcription, retry, update };
}
