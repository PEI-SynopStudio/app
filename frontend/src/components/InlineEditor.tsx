import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

const MESSAGES = {
  save: "Save",
  cancel: "Cancel",
} as const;

interface InlineEditorProps {
  /** What is being changed, read by screen readers, e.g. "Correct the word" or "Name Speaker 1". */
  label: string;
  initial: string;
  maxLength: number;
  /** Why the text can't be saved, or null when it can. */
  problem: (text: string) => string | null;
  /** Saves the trimmed text; a rejected promise keeps the editor open with errorMessage(error). */
  save: (text: string) => Promise<void>;
  errorMessage: (error: unknown) => string;
  /** Called after a save or a cancel; the caller puts focus back where it was. */
  onClose: () => void;
  className?: string;
}

/** A one-line text box for a single value: Enter saves, Escape cancels. Used by the transcript panel (T4.10). */
export function InlineEditor({ label, initial, maxLength, problem, save, errorMessage, onClose, className }: InlineEditorProps) {
  const errorId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    inputRef.current?.select();
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = text.trim();
    if (trimmed === initial) {
      onClose();
      return;
    }
    const found = problem(trimmed);
    if (found) {
      setError(found);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await save(trimmed);
      onClose();
    } catch (failure) {
      setError(errorMessage(failure));
      setSaving(false);
      inputRef.current?.focus();
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== "Escape") return;
    // Escape closes only this editor, not a dialog or page around it.
    event.stopPropagation();
    if (!saving) onClose();
  }

  return (
    <form className={["inline-editor", className].filter(Boolean).join(" ")} onSubmit={handleSubmit}>
      <input
        ref={inputRef}
        className="input inline-editor__input"
        value={text}
        maxLength={maxLength}
        aria-label={label}
        aria-invalid={error !== null}
        aria-describedby={error ? errorId : undefined}
        disabled={saving}
        size={Math.max(4, text.length + 1)}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={handleKeyDown}
      />
      <button type="submit" className="btn btn--sm" disabled={saving}>
        {MESSAGES.save}
      </button>
      <button type="button" className="btn btn--ghost btn--sm" disabled={saving} onClick={onClose}>
        {MESSAGES.cancel}
      </button>
      {error && (
        <p className="form-error inline-editor__error" id={errorId} role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
