// Copies every export into public/data, so the site serves them as static files:
// data/sets.json lists them, the evaluation first if it exists.
//
//   node scripts/copy-data.ts              the committed exports
//   node scripts/copy-data.ts --invented   an invented evaluation beside the development replays
import { createHash } from "node:crypto";
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { inventedAttempts, inventedCheck, inventedIndex, inventedTables } from "../src/invented.ts";
import type { Index, SetName, Tables, WithoutExposed } from "../src/types.ts";

const json = <T>(path: string): T => JSON.parse(readFileSync(path, "utf-8"));
const CHECK_SCHEMA = "devagent.swe.tables_without_exposed/v1";
const write = (path: string, data: unknown) => writeFileSync(path, JSON.stringify(data));

/** Throws rather than publish a set that is mislabelled, or an evaluation without its tables and the check beside them. */
export function copyData(experiments: string, to: string, invented = false): SetName[] {
  const sets: SetName[] = [];
  const seen = new Set<string>();
  rmSync(to, { recursive: true, force: true });
  mkdirSync(to, { recursive: true });

  const add = (name: SetName) => {
    const index = json<Index>(join(to, name, "index.json"));
    if (index.kind !== name) throw new Error(`the ${name} export says it is ${index.kind} data`);
    for (const { attempt_id: id } of index.attempts) {
      if (seen.has(id)) throw new Error("two exports have an attempt with the same address");
      seen.add(id);
    }
    sets.push(name);
    return index;
  };

  const evaluation = join(experiments, "w4/viewer");
  if (invented) {
    mkdirSync(join(to, "evaluation/attempts"), { recursive: true });
    write(join(to, "evaluation/index.json"), inventedIndex());
    write(join(to, "evaluation/tables.json"), inventedTables());
    write(join(to, "evaluation/without_exposed.json"), inventedCheck(true));
    for (const a of inventedAttempts()) write(join(to, `evaluation/attempts/${a.attempt_id}.json`), a);
    add("evaluation");
  } else if (existsSync(join(evaluation, "index.json"))) {
    const [tables, markdown, without] = ["eval_tables.json", "eval_tables.md", "eval_tables_without_exposed.json"].map((name) => {
      const path = join(experiments, "w4", name);
      if (!existsSync(path)) throw new Error(`the evaluation has no ${name}: make the tables first`);
      return path;
    }) as [string, string, string];
    cpSync(evaluation, join(to, "evaluation"), { recursive: true });
    cpSync(tables, join(to, "evaluation/tables.json"));
    cpSync(without, join(to, "evaluation/without_exposed.json"));
    const { campaign, manifest } = json<Tables>(tables);
    if (campaign !== add("evaluation").campaign || manifest?.status !== "frozen") {
      throw new Error("eval_tables.json is not the evaluation's");
    }
    const check = json<WithoutExposed>(without);
    const made = createHash("sha256").update(readFileSync(markdown)).digest("hex");
    if (check.schema !== CHECK_SCHEMA || check.main_tables.sha256 !== made) {
      throw new Error("eval_tables_without_exposed.json was not made beside these tables: make it again");
    }
  }

  cpSync(join(experiments, "w3/viewer"), join(to, "development"), { recursive: true });
  add("development");
  write(join(to, "sets.json"), sets);
  return sets;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const at = (path: string) => fileURLToPath(new URL(path, import.meta.url));
  const sets = copyData(at("../../experiments"), at("../public/data"), process.argv.includes("--invented"));
  console.log(`copied: ${sets.join(", ")}`);
}
