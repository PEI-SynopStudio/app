import { useId, type CSSProperties } from "react";
import { FORMATS, FORMAT_RATIO, type AspectRatio } from "../data/options";

interface FormatPickerProps {
  value: AspectRatio;
  onChange: (format: AspectRatio) => void;
  /** The formats to offer, in FORMATS order; all of them when left out. */
  only?: readonly AspectRatio[];
}

export function FormatPicker({ value, onChange, only }: FormatPickerProps) {
  const name = useId();
  const formats = only ? FORMATS.filter((format) => only.includes(format.value)) : FORMATS;

  return (
    <div
      className="formats"
      role="radiogroup"
      aria-label="Format"
      style={{ "--format-columns": formats.length } as CSSProperties}
    >
      {formats.map((format) => (
        <label key={format.value} className="choice format-choice">
          <input
            className="sr-only"
            type="radio"
            name={name}
            value={format.value}
            checked={value === format.value}
            onChange={() => onChange(format.value)}
          />
          <span
            className="format-choice__shape"
            style={{ "--ratio": FORMAT_RATIO[format.value] } as CSSProperties}
            aria-hidden="true"
          />
          <span className="choice__label">
            {format.label} <span className="format-choice__ratio">{format.value}</span>
          </span>
          <span className="choice__hint">{format.hint}</span>
        </label>
      ))}
    </div>
  );
}