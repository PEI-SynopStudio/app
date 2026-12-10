import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { useTranscript } from "../hooks/useTranscript";
import type { ProjectStatus } from "../lib/projects";
import { StatusPanel } from "./StatusPanel";
import { TranscriptPanel } from "./TranscriptPanel";
import { VideoPlayer, type VideoPlayerHandle } from "./VideoPlayer";

const MESSAGES = {
  loading: "Loading the transcript…",
  notReadyTitle: "No transcript yet",
  notReadyText: "The video is transcribed right after it is imported. The transcript appears here once it is ready.",
  transcriptionFailedTitle: "The video couldn't be transcribed",
  transcriptionFailedText: "Import the video again to transcribe it once more.",
  readFailedTitle: "The transcript couldn't be loaded",
  retry: "Try again",
} as const;

interface ProjectMediaProps {
  projectId: string;
  projectStatus: ProjectStatus;
  /** A line about the video under the player (duration, size, format), or null. */
  details: string | null;
}

/** The imported video with its transcript beside it (T4.5, T4.10): the transcript follows playback and seeks it. */
export function ProjectMedia({ projectId, projectStatus, details }: ProjectMediaProps) {
  const playerRef = useRef<VideoPlayerHandle>(null);
  const [time, setTime] = useState(0);
  const { state, transcription, retry, update } = useTranscript(projectId);

  const seek = useCallback((seconds: number) => playerRef.current?.seek(seconds), []);

  // The same element on every frame, so React leaves the player and its waveform alone while the time changes.
  const player = useMemo(
    () => <VideoPlayer projectId={projectId} ref={playerRef} onTimeChange={setTime} />,
    [projectId],
  );

  let transcript: ReactNode;
  switch (state.status) {
    case "loading":
      transcript = (
        <p className="field__hint" aria-busy="true">
          {MESSAGES.loading}
        </p>
      );
      break;
    case "notReady":
      transcript =
        projectStatus === "transcription_failed" || transcription?.status === "failed" ? (
          <StatusPanel title={MESSAGES.transcriptionFailedTitle}>{MESSAGES.transcriptionFailedText}</StatusPanel>
        ) : (
          <StatusPanel title={MESSAGES.notReadyTitle}>{MESSAGES.notReadyText}</StatusPanel>
        );
      break;
    case "failed":
      transcript = (
        <StatusPanel
          title={MESSAGES.readFailedTitle}
          actions={
            <button type="button" className="btn btn--ghost btn--sm" onClick={retry}>
              {MESSAGES.retry}
            </button>
          }
        >
          {state.message}
        </StatusPanel>
      );
      break;
    case "ready":
      transcript = (
        <TranscriptPanel
          projectId={projectId}
          transcript={state.transcript}
          time={time}
          onSeek={seek}
          onChange={update}
        />
      );
      break;
  }

  return (
    <div className="project-media">
      <div className="project-media__video">
        {player}
        {details && <p className="field__hint">{details}</p>}
      </div>
      {transcript}
    </div>
  );
}
