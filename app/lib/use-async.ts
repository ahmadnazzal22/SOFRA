"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export interface AsyncState<T> {
  data: T | null;
  error: unknown;
  loading: boolean;
  reload: () => void;
}

interface Settled<T> {
  /** Identifies the request the settled value belongs to. */
  runKey: string;
  data: T | null;
  error: unknown;
}

/**
 * Run an async loader on mount and whenever `deps` change.
 *
 * Results from superseded runs are ignored so a fast navigation can't clobber
 * the view with stale data. `loading` is derived during render from the run key
 * instead of being written inside the effect, so a dependency change renders
 * the loading state immediately and no cascading render is queued.
 */
export function useAsync<T>(
  loader: () => Promise<T>,
  deps: readonly unknown[],
  options: { enabled?: boolean } = {},
): AsyncState<T> {
  const enabled = options.enabled ?? true;
  const [attempt, setAttempt] = useState(0);
  const [settled, setSettled] = useState<Settled<T> | null>(null);
  const loaderRef = useRef(loader);

  // Keep the callback current without writing the ref during render.
  useEffect(() => {
    loaderRef.current = loader;
  });

  const runKey = JSON.stringify([attempt, deps]);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    const run = async () => {
      try {
        const data = await loaderRef.current();
        if (active) setSettled({ runKey, data, error: null });
      } catch (error) {
        if (active) setSettled({ runKey, data: null, error });
      }
    };
    void run();
    return () => {
      active = false;
    };
  }, [enabled, runKey]);

  const reload = useCallback(() => setAttempt((value) => value + 1), []);

  // The previous value stays visible while a newer request is in flight.
  const data = settled?.data ?? null;
  const loading = enabled && (settled === null || settled.runKey !== runKey);
  const error = !loading && settled?.runKey === runKey ? settled.error : null;

  return { data, error, loading, reload };
}
