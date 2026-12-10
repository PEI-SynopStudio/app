// The video's transcript (FR12, FR13): reading it, correcting a word's text and naming a speaker (T4.9).
// Source: backend/app/api/transcripts.py; backend/app/schemas/transcript.py (TranscriptWord, TranscriptSegment);
// backend/app/schemas/transcript_api.py (TranscriptResponse, TranscriptWordResponse, TranscriptSpeakerResponse,
// TranscriptWordCorrection, TranscriptSpeakerRename); backend/app/schemas/clips.py (Sentence);
// backend/app/core/config.py (TRANSCRIPT_WORD_MAX_LENGTH, TRANSCRIPT_WORD_PATTERN, PROJECT_AUTHOR_MAX_LENGTH,
// DiarizationStatusEnum, LOW_CONFIDENCE_THRESHOLD).

import { apiFetch } from "./api";

const transcriptRoute = (projectId: string) => `/projects/${projectId}/transcript`;
const wordRoute = (projectId: string, position: number) => `${transcriptRoute(projectId)}/words/${position}`;
const speakerRoute = (projectId: string, label: string) =>
  `${transcriptRoute(projectId)}/speakers/${encodeURIComponent(label)}`;

/** A corrected word: one piece of text with no spaces, up to this many characters. */
export const TRANSCRIPT_WORD_MAX_LENGTH = 100;
const WORD_PATTERN = /^\S+$/;
/** A speaker's name, as a project's speakers (SpeakerName). */
export const SPEAKER_NAME_MAX_LENGTH = 300;

/** Whether diarization found the speakers, was turned off, or failed (the words then have no speaker). */
export type DiarizationStatus = "done" | "disabled" | "failed";

/** One word with its exact times in the video; clips point to its position, so only its text can change (FR11). */
export interface TranscriptWord {
  position: number;
  text: string;
  start: number;
  end: number;
  confidence: number;
  aligned: boolean;
  /** The label of its speaker (e.g. SPEAKER_01), or null without diarization. */
  speaker: string | null;
}

export interface TranscriptSegment {
  text: string;
  start: number;
  end: number;
  confidence: number;
  words: TranscriptWord[];
}

/** A speaker found by diarization; the name is the user's, null until they set it. */
export interface TranscriptSpeaker {
  label: string;
  name: string | null;
  position: number;
  word_count: number;
}

export interface Transcript {
  id: string;
  ai_generated: boolean;
  language: string;
  diarization_status: DiarizationStatus;
  speakers: TranscriptSpeaker[];
  segments: TranscriptSegment[];
  /** Words below it are underlined so the user checks them (FR13); set in the backend configuration. */
  low_confidence_threshold: number;
}

/** A stretch of words said by one speaker without interruption: one paragraph of the panel. */
export interface SpeakerTurn {
  /** The speaker's label, or null when the transcript has no speakers. */
  speaker: string | null;
  /** Index of its first word in transcriptWords(). */
  firstIndex: number;
  words: TranscriptWord[];
}

export function readTranscript(projectId: string, signal?: AbortSignal): Promise<Transcript> {
  return apiFetch<Transcript>(transcriptRoute(projectId), { signal });
}

/** Saves the new text of one word; its times and speaker stay as they were. */
export function correctWord(projectId: string, position: number, text: string): Promise<TranscriptWord> {
  return apiFetch<TranscriptWord>(wordRoute(projectId, position), { method: "PATCH", json: { text } });
}

/** Gives a speaker its name; the label stays, because words and sentences point to it. */
export function renameSpeaker(projectId: string, label: string, name: string): Promise<TranscriptSpeaker> {
  return apiFetch<TranscriptSpeaker>(speakerRoute(projectId, label), { method: "PATCH", json: { name } });
}

/** Every word of the transcript, in the order they are said. */
export function transcriptWords(transcript: Transcript): TranscriptWord[] {
  return transcript.segments.flatMap((segment) => segment.words);
}

/** The words grouped into turns: a new turn starts whenever the speaker changes. */
export function speakerTurns(words: TranscriptWord[]): SpeakerTurn[] {
  const turns: SpeakerTurn[] = [];
  words.forEach((word, index) => {
    const last = turns.at(-1);
    if (last && last.speaker === word.speaker) last.words.push(word);
    else turns.push({ speaker: word.speaker, firstIndex: index, words: [word] });
  });
  return turns;
}

/** What the panel calls a speaker: the name the user gave, or "Speaker 1", "Speaker 2"… in order of appearance. */
export function speakerName(speaker: TranscriptSpeaker): string {
  return speaker.name ?? `Speaker ${speaker.position + 1}`;
}

/** Index of the word being said at this time, or -1 between words. Binary search: transcripts can be 4 h long. */
export function wordIndexAt(words: TranscriptWord[], time: number): number {
  let low = 0;
  let high = words.length - 1;
  while (low <= high) {
    const middle = (low + high) >> 1;
    if (words[middle].start <= time) low = middle + 1;
    else high = middle - 1;
  }
  return high >= 0 && time < words[high].end ? high : -1;
}

export function isLowConfidence(word: TranscriptWord, threshold: number): boolean {
  return word.confidence < threshold;
}

/** Why the new text of a word can't be saved, or null when it can; the backend checks the same. */
export function wordProblem(text: string): string | null {
  const trimmed = text.trim();
  if (!WORD_PATTERN.test(trimmed)) return "A word can't be empty or contain spaces.";
  if (trimmed.length > TRANSCRIPT_WORD_MAX_LENGTH) return `A word can have at most ${TRANSCRIPT_WORD_MAX_LENGTH} characters.`;
  return null;
}

/** Why a speaker's name can't be saved, or null when it can; the backend checks the same. */
export function speakerNameProblem(name: string): string | null {
  const trimmed = name.trim();
  if (!trimmed) return "Give the speaker a name.";
  if (trimmed.length > SPEAKER_NAME_MAX_LENGTH) return `A name can have at most ${SPEAKER_NAME_MAX_LENGTH} characters.`;
  return null;
}

/** The transcript with one word's text replaced by the saved one; every other word stays the same object. */
export function withCorrectedWord(transcript: Transcript, saved: TranscriptWord): Transcript {
  return {
    ...transcript,
    segments: transcript.segments.map((segment) =>
      segment.words.some((word) => word.position === saved.position)
        ? {
            ...segment,
            words: segment.words.map((word) => (word.position === saved.position ? { ...word, text: saved.text } : word)),
          }
        : segment,
    ),
  };
}

/** The transcript with one speaker's saved name. */
export function withRenamedSpeaker(transcript: Transcript, saved: TranscriptSpeaker): Transcript {
  return {
    ...transcript,
    speakers: transcript.speakers.map((speaker) => (speaker.label === saved.label ? { ...speaker, name: saved.name } : speaker)),
  };
}
