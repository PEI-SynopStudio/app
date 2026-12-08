import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

/** One part to play, in seconds of the video element (the proxy), not of the original recording. */
export interface PlayRange {
  start: number;
  end: number;
}

/** Where playback stands, in tenths of a second, so the page re-renders ten times a second at most. */
export interface PlaybackPosition {
  /** The part playing, from 0; null when the video plays freely. */
  part: number | null;
  /** The video's current time. */
  time: number;
  /** Seconds of the clip played so far: the parts before this one plus what was played of this one. */
  elapsed: number;
}

// A seek this close to a part still lands in it: the browser may stop a little before the time asked for.
const SEEK_TOLERANCE_SECONDS = 0.05;
// Stop this much before the video's own end, so the browser never marks it ended and rewinds it on the next play.
const END_MARGIN_SECONDS = 0.05;
const TENTHS_PER_SECOND = 10;
const START: PlaybackPosition = { part: null, time: 0, elapsed: 0 };

/**
 * Plays only some parts of a video, one after the other, and nothing in between (FR11).
 * A frame loop checks the playhead, so a part stops within about 16 ms of its end (the NFR allows ±100 ms);
 * timeupdate alone fires only every 250 ms. Seeking outside every part leaves clip mode, so the user can look
 * around the original freely; seeking inside one goes on from there.
 */
export function useIntervalPlayback(videoRef: RefObject<HTMLVideoElement | null>) {
  const parts = useRef<PlayRange[]>([]);
  const part = useRef<number | null>(null);
  // The last part ended: the next play starts the clip over.
  const finished = useRef(false);
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState<PlaybackPosition>(START);

  const publish = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    const index = part.current;
    const next: PlaybackPosition = {
      part: index,
      time: toTenths(video.currentTime),
      elapsed: index === null ? 0 : toTenths(clipElapsed(parts.current, index, video.currentTime)),
    };
    setPosition((current) =>
      current.part === next.part && current.time === next.time && current.elapsed === next.elapsed ? current : next,
    );
  }, [videoRef]);

  // Stops at the end of the part playing and goes on to the next one, or pauses after the last.
  const check = useCallback(() => {
    const video = videoRef.current;
    const index = part.current;
    if (!video || index === null) return;
    const range = parts.current[index];
    const end = Number.isFinite(video.duration) ? Math.min(range.end, video.duration - END_MARGIN_SECONDS) : range.end;
    if (video.currentTime < end) return;
    const following = index + 1;
    if (following < parts.current.length) {
      part.current = following;
      video.currentTime = parts.current[following].start;
    } else {
      finished.current = true;
      video.pause();
    }
  }, [videoRef]);

  useEffect(() => {
    if (!playing) return;
    let frame = requestAnimationFrame(function tick() {
      check();
      publish();
      frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [playing, check, publish]);

  const playParts = useCallback(
    (ranges: PlayRange[]) => {
      const video = videoRef.current;
      if (!video || ranges.length === 0) return;
      parts.current = ranges;
      part.current = 0;
      finished.current = false;
      video.currentTime = ranges[0].start;
      publish();
      // Refused when the browser blocks playback it didn't see the user start: its play button still works.
      video.play().catch(() => undefined);
    },
    [videoRef, publish],
  );

  const playFrom = useCallback(
    (time: number) => {
      const video = videoRef.current;
      if (!video) return;
      parts.current = [];
      part.current = null;
      finished.current = false;
      video.currentTime = time;
      publish();
      video.play().catch(() => undefined);
    },
    [videoRef, publish],
  );

  const handlers = {
    onPlay() {
      const video = videoRef.current;
      // Play after the clip ended: start it over, not the original after it.
      if (video && finished.current && parts.current.length > 0) {
        finished.current = false;
        part.current = 0;
        video.currentTime = parts.current[0].start;
      }
      setPlaying(true);
    },
    onPause() {
      setPlaying(false);
      publish();
    },
    onSeeking() {
      const video = videoRef.current;
      if (!video || part.current === null) return;
      const time = video.currentTime;
      const index = parts.current.findIndex(
        (range) => time >= range.start - SEEK_TOLERANCE_SECONDS && time <= range.end + SEEK_TOLERANCE_SECONDS,
      );
      part.current = index === -1 ? null : index;
      finished.current = false;
      publish();
    },
    onTimeUpdate: publish,
  };

  return { ...position, playParts, playFrom, handlers };
}

function toTenths(seconds: number): number {
  return Math.round(seconds * TENTHS_PER_SECOND) / TENTHS_PER_SECOND;
}

function clipElapsed(ranges: PlayRange[], index: number, time: number): number {
  const before = ranges.slice(0, index).reduce((sum, range) => sum + (range.end - range.start), 0);
  const range = ranges[index];
  return before + Math.min(Math.max(time - range.start, 0), range.end - range.start);
}