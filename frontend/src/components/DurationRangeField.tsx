import { useId } from "react";
import { CLIP_MAX_SECONDS, CLIP_MIN_SECONDS } from "../lib/clips";
import { Field } from "./Field";

/** The durations as typed, in seconds; the form checks them before sending. */
export interface DurationText {
  min: string;
  max: string;
}

// Ranges that suit the usual social media formats, in seconds.
const PRESETS: readonly { min: number; max: number }[] = [
  { min: 15, max: 30 },
  { min: 15, max: 60 },
  { min: 30, max: 90 },
  { min: 60, max: 180 },
];
// Whole seconds only: ClipOptions takes integers.
const SECONDS_STEP = 1;

const MESSAGES = {
  presets: "Common durations",
  min: "Shortest (seconds)",
  max: "Longest (seconds)",
  hint: `From ${CLIP_MIN_SECONDS} to ${CLIP_MAX_SECONDS} seconds. Clips start and end on whole sentences; when one had to be shortened or lengthened to fit, its proposal says so.`,
} as const;

interface DurationRangeFieldProps {
  value: DurationText;
  onChange: (value: DurationText) => void;
  /** Shown under the fields, e.g. when the longest is below the shortest. */
  error?: string | null;
}

/** How long each clip may be: a common range, or any two numbers from CLIP_MIN_SECONDS to CLIP_MAX_SECONDS (FR09). */
export function DurationRangeField({ value, onChange, error = null }: DurationRangeFieldProps) {
  const name = useId();

  return (
    <div className="duration-field">
      <div className="chips" role="radiogroup" aria-label={MESSAGES.presets}>
        {PRESETS.map((preset) => (
          <label key={`${preset.min}-${preset.max}`} className="chip">
            <input
              className="sr-only"
              type="radio"
              name={name}
              checked={value.min === String(preset.min) && value.max === String(preset.max)}
              onChange={() => onChange({ min: String(preset.min), max: String(preset.max) })}
            />
            {preset.min}–{preset.max} s
          </label>
        ))}
      </div>
      <div className="duration-field__inputs">
        <Field
          label={MESSAGES.min}
          name="minDuration"
          type="number"
          inputMode="numeric"
          min={CLIP_MIN_SECONDS}
          max={CLIP_MAX_SECONDS}
          step={SECONDS_STEP}
          required
          value={value.min}
          onChange={(event) => onChange({ ...value, min: event.target.value })}
        />
        <Field
          label={MESSAGES.max}
          name="maxDuration"
          type="number"
          inputMode="numeric"
          min={CLIP_MIN_SECONDS}
          max={CLIP_MAX_SECONDS}
          step={SECONDS_STEP}
          required
          aria-invalid={error ? true : undefined}
          value={value.max}
          onChange={(event) => onChange({ ...value, max: event.target.value })}
        />
      </div>
      <p className="field__hint">{MESSAGES.hint}</p>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}