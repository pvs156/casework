"use client";

import { useCallback, useEffect, useState } from "react";

export const SPEEDS = [1, 2, 4] as const;

/**
 * Plays recorded events back one at a time at a fixed pace. The pace is a presentation choice: real durations
 * (often milliseconds) are shown in the station panel and are never scaled or invented.
 */
export function useReplay(total: number, baseDelayMs = 650) {
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(1);

  useEffect(() => {
    if (!playing) return;
    if (cursor >= total) { setPlaying(false); return; }
    const t = setTimeout(() => setCursor((c) => Math.min(total, c + 1)), baseDelayMs / speed);
    return () => clearTimeout(t);
  }, [playing, cursor, total, speed, baseDelayMs]);

  const play = useCallback(() => { setCursor((c) => (c >= total ? 0 : c)); setPlaying(true); }, [total]);
  const pause = useCallback(() => setPlaying(false), []);
  const step = useCallback((d: number) => { setPlaying(false); setCursor((c) => Math.max(0, Math.min(total, c + d))); }, [total]);
  const seek = useCallback((n: number) => { setPlaying(false); setCursor(Math.max(0, Math.min(total, n))); }, [total]);
  const restart = useCallback(() => { setCursor(0); setPlaying(true); }, []);
  return { cursor, playing, speed, setSpeed, play, pause, step, seek, restart, atEnd: cursor >= total };
}
