export interface WaveRange {
  id: string;
  from: number; // índice da primeira barra (inclusive)
  to: number; // índice da última barra (inclusive)
}

export interface TimeRange {
  start: number; // seconds
  end: number; // seconds
}

/** 75 → "1:15" · 4368 → "1:12:48" */
export function formatTime(totalSeconds: number): string {
  const s = Math.max(0, Math.round(totalSeconds));
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const seconds = String(s % 60).padStart(2, "0");
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}`
    : `${minutes}:${seconds}`;
}


/** 75.4 → "1:15.4" — for editing, where tenths of a second matter. */
export function formatTimecode(totalSeconds: number): string {
  const tenths = Math.round(Math.max(0, totalSeconds) * 10);
  return `${formatTime(Math.floor(tenths / 10))}.${tenths % 10}`;
}

/** 41 → "00:41" · 3723 → "01:02:03" — transcript stamps and the range picker. */
export function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.round(totalSeconds));
  const pad = (value: number) => String(value).padStart(2, "0");
  const hours = Math.floor(s / 3600);
  const clock = `${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
  return hours > 0 ? `${pad(hours)}:${clock}` : clock;
}

/** "1:02:03" · "02:03" · "75" → seconds. Null when the text isn't a time. */
export function parseClock(text: string): number | null {
  const parts = text.trim().split(":");
  if (parts.length > 3 || parts.some((part) => !/^\d+$/.test(part))) return null;
  return parts.reduce((total, part) => total * 60 + Number(part), 0);
}

const dateFormat = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
});

export function formatDate(iso: string): string {
  return dateFormat.format(new Date(iso));
}

const dateTimeFormat = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/** "9 Dec 2026, 14:05", in the browser's time zone. */
export function formatDateTime(iso: string): string {
  return dateTimeFormat.format(new Date(iso));
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024 ** 2) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

export function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** Número estável (0–10) derivado de um texto — varia visuais sem aleatoriedade. */
export function seedFrom(text: string): number {
  let hash = 0;
  for (const char of text) hash = (hash * 31 + char.charCodeAt(0)) % 1000;
  return hash / 100;
}

/** Converte clipes (em segundos) em intervalos de barras de uma waveform. */
export function toRanges(
  clips: ReadonlyArray<{ id: string; start: number; end: number }>,
  duration: number,
  bars: number,
): WaveRange[] {
  return clips.map((clip) => {
    const from = Math.min(bars - 1, Math.floor((clip.start / duration) * bars));
    const to = Math.min(bars - 1, Math.max(from, Math.ceil((clip.end / duration) * bars) - 1));
    return { id: clip.id, from, to };
  });
}