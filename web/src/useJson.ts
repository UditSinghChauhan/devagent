import { useEffect, useState } from "react";
import type { DataSet, Index, SetName, Tables, WithoutExposed } from "./types";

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
      const file = <T,>(path: string) => get<T>(`data/${name}/${path}`, stop.signal);
      if (name !== "evaluation") return { name, index: await file<Index>("index.json"), result: null };
      const [index, tables, check] = await Promise.all([
        file<Index>("index.json"), file<Tables>("tables.json"), file<WithoutExposed>("without_exposed.json"),
      ]);
      return { name, index, result: { tables, check } };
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
