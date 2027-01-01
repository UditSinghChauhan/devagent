// @vitest-environment node
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, expect, it } from "vitest";
import { index } from "../src/fixtures";
import { inventedIndex, inventedTables } from "../src/invented";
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

const evaluation = (changes = {}, tables = {}) => {
  put("w4/viewer/index.json", { ...inventedIndex(), ...changes });
  put("w4/eval_tables.json", { ...inventedTables(), manifest: { status: "frozen" }, ...tables });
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
});

it("leaves nothing of an earlier copy, so invented data can't stay behind", () => {
  copyData(root, to, true);
  expect(made("evaluation/index.json").label).toBe("Invented data, not a result");
  copyData(root, to);
  expect(existsSync(join(to, "evaluation"))).toBe(false);
});

it("refuses an evaluation without its tables", () => {
  put("w4/viewer/index.json", inventedIndex());
  expect(() => copyData(root, to)).toThrow("no eval_tables.json");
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
