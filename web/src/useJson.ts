import { useEffect, useState } from "react";

export type Loaded<T> = { state: "loading" } | { state: "failed" } | { state: "ready"; data: T };

export function useJson<T>(path: string): Loaded<T> {
  const [result, setResult] = useState<{ path: string; loaded: Loaded<T> }>();
  useEffect(() => {
    const stop = new AbortController();
    fetch(path, { signal: stop.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((data: T) => setResult({ path, loaded: { state: "ready", data } }))
      .catch(() => {
        if (!stop.signal.aborted) setResult({ path, loaded: { state: "failed" } });
      });
    return () => stop.abort();
  }, [path]);
  // A result for the previous path is never shown for this one.
  return result?.path === path ? result.loaded : { state: "loading" };
}
