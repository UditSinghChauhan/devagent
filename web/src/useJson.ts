import { useEffect, useState } from "react";
import type { DataSet, SetName } from "./types";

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

async function get<T>(path: string, signal: AbortSignal): Promise<T> {
  const r = await fetch(path, { signal });
  if (!r.ok) throw new Error(String(r.status));
  return r.json();
}

/** Every set's list of attempts, the default set first. The attempts themselves load when opened. */
export function useSets(): Loaded<DataSet[]> {
  const [loaded, setLoaded] = useState<Loaded<DataSet[]>>({ state: "loading" });
  useEffect(() => {
    const stop = new AbortController();
    const load = async (name: SetName): Promise<DataSet> => {
      const [index, tables] = await Promise.all([
        get<DataSet["index"]>(`data/${name}/index.json`, stop.signal),
        name === "evaluation" ? get<DataSet["tables"]>(`data/${name}/tables.json`, stop.signal) : null,
      ]);
      return { name, index, tables };
    };
    get<SetName[]>("data/sets.json", stop.signal)
      .then((names) => Promise.all(names.map(load)))
      .then((data) => setLoaded({ state: "ready", data }))
      .catch(() => {
        if (!stop.signal.aborted) setLoaded({ state: "failed" });
      });
    return () => stop.abort();
  }, []);
  return loaded;
}
