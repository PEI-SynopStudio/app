import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useMotion } from "../hooks/useMotion";
import { DURATION, gsap } from "../lib/gsap";
import { readDuration, readVideoFrames } from "../lib/media";
import { formatClock, parseClock } from "../lib/utils";
import { RANGE_MESSAGES, type ImportRange } from "../lib/videoSource";
import type { VideoSource } from "./VideoSourceField";

const FRAME_COUNT = 10;
// The backend only asks that the start comes before the end (validate_time_range): one slider step apart.
const MIN_GAP_SECONDS = 1;
const LABEL = "Range to import";
const TRIM_HINT = "Only this part is imported. A shorter range is processed faster.";
const LINK_HINT = "Optional. Leave both empty to import the whole video.";
const UNREADABLE_HINT = "This browser can't read the video's length. Type the times, or leave both empty to import all of it.";

interface VideoRangeFieldProps {
  source: VideoSource;
  value: ImportRange; // empty = the whole video
  /** null while the typed times aren't a valid range: nothing can be imported until they are fixed. */
  onChange: (range: ImportRange | null) => void;
}

/** Which part of the video to import: a trim over the file's frames, or typed times when the length is unknown. */
export function VideoRangeField({ source, value, onChange }: VideoRangeFieldProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const key =
    source.kind === "file" ? `${source.file.name}:${source.file.size}:${source.file.lastModified}` : source.link.url;

  // A new video slides in and is read from scratch.
  useMotion(
    rootRef,
    () => {
      gsap.from(rootRef.current, { y: 8, autoAlpha: 0, duration: DURATION.base });
    },
    [key],
  );

  return (
    <div ref={rootRef}>
      {source.kind === "file" ? (
        <FileRangePicker key={key} file={source.file} value={value} onChange={onChange} />
      ) : (
        // The browser can't read a linked video's length: the worker checks the times against it.
        <FreeRangeFields key={key} value={value} onChange={onChange} hint={LINK_HINT} />
      )}
    </div>
  );
}

interface FileRangePickerProps {
  file: File;
  value: ImportRange;
  onChange: (range: ImportRange | null) => void;
}

/** Like a trim: drag the handles or type the times. */
function FileRangePicker({ file, value, onChange }: FileRangePickerProps) {
  const id = useId();
  const labelId = `${id}-label`;
  const [duration, setDuration] = useState<number | null>(null); // null = still reading it
  const [frames, setFrames] = useState<string[]>([]);

  useEffect(() => {
    let cancelled = false;
    const url = URL.createObjectURL(file);
    let stopFrames = () => {};
    void readDuration(url, "video").then((seconds) => {
      if (cancelled) return;
      setDuration(Math.floor(seconds));
      if (seconds > 0) stopFrames = readVideoFrames(url, seconds, FRAME_COUNT, setFrames);
    });
    return () => {
      cancelled = true;
      stopFrames();
      URL.revokeObjectURL(url);
    };
  }, [file]);

  const label = (
    <p className="field__label" id={labelId}>
      {LABEL}
    </p>
  );

  if (duration === null) {
    return (
      <div className="field range-field" aria-busy="true">
        {label}
        <div className="range-field__strip">
          <div className="range-field__frames" />
        </div>
        <p className="field__hint">Reading the video…</p>
      </div>
    );
  }

  if (duration === 0) return <FreeRangeFields value={value} onChange={onChange} hint={UNREADABLE_HINT} />;

  const total = duration;
  const start = value.start ?? 0;
  const end = value.end ?? total;
  const percent = (seconds: number) => `${(seconds / total) * 100}%`;

  // The edges of the video are left out, as the backend expects for "from the beginning" and "to the end".
  const emit = (nextStart: number, nextEnd: number) => {
    onChange({ start: nextStart > 0 ? nextStart : undefined, end: nextEnd < total ? nextEnd : undefined });
  };

  const setStart = (seconds: number) => {
    emit(Math.round(Math.min(Math.max(seconds, 0), end - MIN_GAP_SECONDS)), end);
  };

  const setEnd = (seconds: number) => {
    emit(start, Math.round(Math.max(Math.min(seconds, total), start + MIN_GAP_SECONDS)));
  };

  return (
    <div className="field range-field">
      {label}
      <div className="range-field__strip" role="group" aria-labelledby={labelId}>
        <div className="range-field__frames">
          {frames.map((frame, index) => (
            <img key={index} src={frame} alt="" draggable={false} />
          ))}
        </div>
        <div className="range-field__overlay" aria-hidden="true">
          <span className="range-field__shade range-field__shade--start" style={{ width: percent(start) }} />
          <span className="range-field__shade range-field__shade--end" style={{ left: percent(end) }} />
          <span className="range-field__window" style={{ left: percent(start), width: percent(end - start) }} />
        </div>
        <input
          className="range-field__input"
          type="range"
          min={0}
          max={total}
          step={1}
          value={start}
          aria-label="Start"
          aria-valuetext={formatClock(start)}
          onChange={(event) => setStart(Number(event.target.value))}
        />
        <input
          className="range-field__input"
          type="range"
          min={0}
          max={total}
          step={1}
          value={end}
          aria-label="End"
          aria-valuetext={formatClock(end)}
          onChange={(event) => setEnd(Number(event.target.value))}
        />
      </div>

      <div className="range-field__times">
        <TimeInput label="Start" value={start} onCommit={setStart} />
        <output className="range-field__length">
          {formatClock(end - start)} <span>selected</span>
        </output>
        <TimeInput label="End" value={end} onCommit={setEnd} />
      </div>
      <p className="field__hint">{TRIM_HINT}</p>
    </div>
  );
}

interface TimeInputProps {
  label: string;
  value: number; // seconds
  onCommit: (seconds: number) => void;
}

/** A typed time ("1:02:03", "02:03" or seconds), applied on Enter or when leaving the field. Esc undoes it. */
function TimeInput({ label, value, onCommit }: TimeInputProps) {
  const [draft, setDraft] = useState<string | null>(null); // null = not editing: shows `value`

  function commit() {
    const seconds = draft === null ? null : parseClock(draft);
    if (seconds !== null) onCommit(seconds);
    setDraft(null);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") {
      event.preventDefault(); // don't submit the form
      commit();
    } else if (event.key === "Escape") {
      setDraft(null);
    }
  }

  return (
    <label className="range-field__time">
      <span className="sr-only">{label}</span>
      <input
        className="input"
        autoComplete="off"
        spellCheck={false}
        value={draft ?? formatClock(value)}
        onFocus={(event) => event.currentTarget.select()}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={handleKeyDown}
      />
    </label>
  );
}

interface FreeRangeFieldsProps {
  value: ImportRange;
  onChange: (range: ImportRange | null) => void;
  hint: string;
}

interface RangeTexts {
  start: string;
  end: string;
}

/** Start and end typed freely, both optional, for a video whose length the browser doesn't know.
 *  What is typed stays as typed; only a valid range reaches onChange, null otherwise. */
function FreeRangeFields({ value, onChange, hint }: FreeRangeFieldsProps) {
  const id = useId();
  const labelId = `${id}-label`;
  const [texts, setTexts] = useState<RangeTexts>(() => ({ start: clockOrEmpty(value.start), end: clockOrEmpty(value.end) }));
  // The message shows once the user leaves a field or presses Enter, not while "1:0" is still being typed.
  const [touched, setTouched] = useState(false);
  const result = readRange(texts);
  const error = touched && typeof result === "string" ? result : null;

  function change(bound: keyof RangeTexts, text: string) {
    const next = { ...texts, [bound]: text };
    setTexts(next);
    const range = readRange(next);
    onChange(typeof range === "string" ? null : range);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== "Enter") return;
    event.preventDefault(); // don't submit the form
    setTouched(true);
  }

  const boundInput = (bound: keyof RangeTexts, label: string, placeholder: string) => (
    <label className="range-field__time">
      <span className="sr-only">{label}</span>
      <input
        className="input"
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder}
        value={texts[bound]}
        aria-invalid={error ? true : undefined}
        onChange={(event) => change(bound, event.target.value)}
        onBlur={() => setTouched(true)}
        onKeyDown={handleKeyDown}
      />
    </label>
  );

  return (
    <div className="field range-field">
      <p className="field__label" id={labelId}>
        {LABEL}
      </p>
      <div className="range-field__times" role="group" aria-labelledby={labelId}>
        {boundInput("start", "Start", "Beginning")}
        <span className="range-field__length">to</span>
        {boundInput("end", "End", "End of video")}
      </div>
      {error ? (
        <p className="form-error" role="alert">
          {error}
        </p>
      ) : (
        <p className="field__hint">{hint}</p>
      )}
    </div>
  );
}

function clockOrEmpty(seconds: number | undefined): string {
  return seconds === undefined ? "" : formatClock(seconds);
}

/** Seconds; undefined for an empty field (that edge of the video); null when the text isn't a time. */
function parseBound(text: string): number | undefined | null {
  const trimmed = text.trim();
  return trimmed ? parseClock(trimmed) : undefined;
}

/** The typed range, or the message saying what is wrong with it (the backend's rule: start before end). */
function readRange(texts: RangeTexts): ImportRange | string {
  const start = parseBound(texts.start);
  const end = parseBound(texts.end);
  if (start === null || end === null) return RANGE_MESSAGES.timecode;
  if (start !== undefined && end !== undefined && start >= end) return RANGE_MESSAGES.order;
  return { start, end };
}
