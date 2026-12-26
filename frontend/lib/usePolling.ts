"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";

/**
 * Loads data now and again every `intervalMs` while the tab is visible ("live" without websockets).
 * `key` changes (e.g. new filters) trigger an immediate reload. Returns the latest data and error.
 */
export function usePolling<T>(load: () => Promise<T>, key: string, intervalMs: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadedKey, setLoadedKey] = useState<string | null>(null);
  const loadRef = useRef(load);
  useEffect(() => {
    loadRef.current = load;
  });

  const refresh = useCallback(async () => {
    try {
      const result = await loadRef.current();
      setData(result);
      setError(null);
      setLoadedKey(key);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong while loading.");
    }
  }, [key]);

  useEffect(() => {
    let cancelled = false;
    const tick = () => {
      if (!cancelled && document.visibilityState === "visible") void refresh();
    };
    tick();
    const timer = window.setInterval(tick, intervalMs);
    document.addEventListener("visibilitychange", tick);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [refresh, intervalMs]);

  return { data, error, refresh, stale: loadedKey !== key };
}