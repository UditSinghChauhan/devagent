// The committed export itself, for the tests.
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { Attempt, Index } from "./types";

const FOLDER = resolve(process.cwd(), "../experiments/w3/viewer");
export const read = (name: string) => JSON.parse(readFileSync(resolve(FOLDER, name), "utf-8"));

export const index = (): Index => read("index.json");
export const attempt = (id: string): Attempt => read(`attempts/${id}.json`);
export const attempts = (): Attempt[] =>
  readdirSync(resolve(FOLDER, "attempts")).map((f) => read(`attempts/${f}`));
