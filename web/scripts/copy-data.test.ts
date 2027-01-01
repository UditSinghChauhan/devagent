// @vitest-environment node
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, expect, it } from "vitest";
import { index } from "../src/fixtures";
import { inventedCheck, inventedIndex, inventedTables } from "../src/invented";
import { copyData } from "./copy-data";

let root: string, to: string;
const put = (path: string, data: unknown) => {
  const file = join(root, path);
  mkdirSync(join(file, ".."), { recursive: true });
  writeFileSync(file, JSON.stringify(data));
};
const made = (path: string) => JSON.parse(readFileSync(join(to, path), "utf-8"));

beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "copy-data-"));
  to = join(root, "public/data");
  put("w3/viewer/index.json", index());
});
afterEach(() => rmSync(root, { recursive: true, force: true }));

const sha = (text: string) => createHash("sha256").update(text).digest("hex");
const evaluation = (changes = {}, tables = {}, check = {}) => {
  put("w4/viewer/index.json", { ...inventedIndex(), ...changes });
  put("w4/eval_tables.json", { ...inventedTables(), manifest: { status: "frozen" }, ...tables });
  writeFileSync(join(root, "w4/eval_tables.md"), "# Evaluation results\n");
  put("w4/eval_tables_without_exposed.json", {
    ...inventedCheck(false), schema: "devagent.swe.tables_without_exposed/v1",
    main_tables: { file: "eval_tables.md", sha256: sha("# Evaluation results\n") }, ...check,
  });
};

it("serves the development replays alone until there is an evaluation", () => {
  expect(copyData(root, to)).toEqual(["development"]);
  expect(made("sets.json")).toEqual(["development"]);
  expect(made("development/index.json")).toEqual(index());
});

it("puts the evaluation first once it exists, with its tables", () => {
  evaluation();
  expect(copyData(root, to)).toEqual(["evaluation", "development"]);
  expect(made("sets.json")).toEqual(["evaluation", "development"]);
  expect(made("evaluation/tables.json").manifest.status).toBe("frozen");
  expect(made("evaluation/without_exposed.json").left_out).toEqual([]);
});

it("leaves nothing of an earlier copy, so invented data can't stay behind", () => {
  copyData(root, to, true);
  expect(made("evaluation/index.json").label).toBe("Invented data, not a result");
  copyData(root, to);
  expect(existsSync(join(to, "evaluation"))).toBe(false);
});

it.each(["eval_tables.json", "eval_tables.md", "eval_tables_without_exposed.json"])("refuses an evaluation without %s", (name) => {
  evaluation();
  rmSync(join(root, "w4", name));
  expect(() => copyData(root, to)).toThrow(`no ${name}`);
  expect(existsSync(join(to, "sets.json"))).toBe(false);
});

it.each([
  ["was made beside other tables", { main_tables: { file: "eval_tables.md", sha256: sha("other") } }],
  ["is another kind of file", { schema: "x" }],
])("refuses a check that %s", (_, check) => {
  evaluation({}, {}, check);
  expect(() => copyData(root, to)).toThrow("not made beside these tables");
});

it.each([
  ["another campaign's tables", {}, { campaign: "other" }, "not the evaluation's"],
  ["a rehearsal's tables", {}, { manifest: { status: "rehearsal" } }, "not the evaluation's"],
  ["development data in the evaluation's place", { kind: "development" }, {}, "says it is development data"],
  ["an attempt that is in both sets", { attempts: index().attempts }, {}, "same address"],
])("refuses %s", (_, changes, tables, message) => {
  evaluation(changes, tables);
  expect(() => copyData(root, to)).toThrow(message);
  expect(existsSync(join(to, "sets.json"))).toBe(false);
});
