// The site with an evaluation in it. The data is invented (invented.ts), except where it says otherwise.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { AttemptPage } from "./AttemptPage";
import { index, read } from "./fixtures";
import { INVENTED_LABEL, inventedAttempts, inventedCheck, inventedIndex, inventedTables } from "./invented";
import { Overview } from "./Overview";
import { AUDIT, REPORT, Result } from "./Result";
import type { Attempt, Tables } from "./types";
import { headline, verb } from "./words";

vi.mock("./MonacoDiff", () => ({ default: () => <div /> }));

const DEVELOPMENT = "Development run, not a result";
const file = <T,>(path: string): T => JSON.parse(readFileSync(resolve(process.cwd(), path), "utf-8"));

function serve(path: string) {
  if (path === "data/sets.json") return ["evaluation", "development"];
  if (path === "data/evaluation/index.json") return inventedIndex();
  if (path === "data/evaluation/tables.json") return inventedTables();
  if (path === "data/evaluation/without_exposed.json") return inventedCheck(true);
  const id = /^data\/evaluation\/attempts\/(.+)\.json$/.exec(path)?.[1];
  return id ? inventedAttempts().find((a) => a.attempt_id === id) : read(path.replace("data/development/", ""));
}

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
  vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal("fetch", async (path: string) => ({ ok: true, json: async () => serve(path) }));
});
afterEach(() => {
  cleanup();
  location.hash = "";
});

async function open(hash: string) {
  location.hash = hash;
  const page = render(<App />);
  await screen.findByRole("heading", { level: 1 });
  return page;
}

const NONE = inventedCheck(false);
const cells = (row: HTMLElement) => [...row.querySelectorAll("th, td")].map((n) => n.textContent);

it("opens the evaluation by default, and links to the development replays", async () => {
  await open("");

  expect(screen.getByRole("note").textContent).toBe(INVENTED_LABEL);
  expect(screen.getByRole("heading", { name: "The result" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Evaluation" }).getAttribute("aria-current")).toBe("true");
  expect(screen.getByRole("link", { name: "Development replays" }).getAttribute("href")).toBe("#/development");
});

it("keeps the development replays apart: their label, and no result or comparison", async () => {
  const { container } = await open("#/development");

  expect(screen.getByRole("note").textContent).toBe(DEVELOPMENT);
  expect(container.querySelectorAll(".attempts li")).toHaveLength(10);
  expect(container.querySelector("table")).toBeNull();
  expect(container.textContent).not.toMatch(/%|\b\d+ (of|out of) \d+\b/);
});

it.each(index().attempts.map((a) => a.attempt_id))("still opens the old link to %s", async (id) => {
  await open(`#/attempt/${id}`);

  expect(screen.getByRole("note").textContent).toBe(DEVELOPMENT);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(headline(read(`attempts/${id}.json`)));
  expect(screen.getByRole("link", { name: "Development replays" }).getAttribute("aria-current")).toBe("true");
});

it("says so if the evaluation isn't there yet", async () => {
  vi.stubGlobal("fetch", async (path: string) => ({
    ok: true, json: async () => (path === "data/sets.json" ? ["development"] : serve(path)),
  }));
  await open("#/evaluation");

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("The evaluation isn't published yet.");
});

it("shows the evaluation's own label quietly, and the warning on everything else", async () => {
  const real = { ...inventedIndex(), label: "Evaluation run", invented: undefined };
  vi.stubGlobal("fetch", async (path: string) => ({
    ok: true, json: async () => (path === "data/evaluation/index.json" ? real : serve(path)),
  }));
  const { container, unmount } = await open("");
  expect(container.querySelector(".plain-label")!.textContent).toBe("Evaluation run");
  unmount();

  const development = await open("#/development");
  expect(development.container.querySelector(".plain-label")).toBeNull();
});

it("puts the three attempts at an issue side by side", async () => {
  await open("");
  const table = document.querySelector<HTMLElement>(".tasks")!;
  const rows = within(table).getAllByRole("row").slice(1);

  expect(rows).toHaveLength(30);
  expect(within(table).getAllByRole("link")).toHaveLength(90);
  const second = within(rows[1]!).getAllByRole("link");
  expect(second.map((a) => a.getAttribute("href"))).toEqual(
    ["B0", "B1", "P"].map((c) => `#/attempt/example__invented-2__${c}__1`),
  );
  expect(second.map((a) => a.textContent)).toEqual(["Ran out of budget", "Submitted a wrong patch", "Fixed the issue"]);
});

it("filters whole issues, so the other attempts stay beside the one that matches", async () => {
  await open("");
  await userEvent.click(screen.getByRole("button", { name: "Abstained" }));

  const rows = within(document.querySelector<HTMLElement>(".tasks")!).getAllByRole("row").slice(1);
  expect(rows.length).toBeGreaterThan(0);
  expect(rows.length).toBeLessThan(30);
  for (const row of rows) {
    expect(within(row).getAllByRole("link")).toHaveLength(3);
    expect(row.textContent).toContain("Abstained");
  }
});

it("marks an attempt that was declared incomplete", () => {
  const all = inventedIndex();
  const missing = { ...all, attempts: all.attempts.filter((a) => a.attempt_id !== "example__invented-1__P__1"),
    declared_incomplete: [{ task_id: "example__invented-1", condition: "P" as const, reason: "An invented reason." }] };
  render(<Overview set={{ name: "evaluation", index: missing, result: { tables: { ...inventedTables(), complete: 29 }, check: NONE } }} />);

  expect(screen.getAllByText("Not completed")).toHaveLength(1);
  expect(screen.getByText(/30 were planned/)).toBeTruthy();
});

it("shows the tables' numbers as they are, with resolved, coverage and the sample size", () => {
  const tables = inventedTables();
  // Numbers that fit nothing else on the page.
  Object.assign(tables.primary, { tasks: 29, only_b1_wrong: 23, only_p_wrong: 17, p: 0.0431 });
  Object.assign(tables.primary.conditions.B1, { wrong: 27, resolved: 21, submitted: 19 });
  Object.assign(tables.primary.conditions.P, { wrong: 26, resolved: 22, submitted: 18 });
  Object.assign(tables.outcomes.B0, { scored: 28, wrong: 25, resolved: 24, submitted: 16 });
  render(<Overview set={{ name: "evaluation", index: inventedIndex(), result: { tables, check: NONE } }} />);

  const section = document.querySelector<HTMLElement>("#result")!;
  expect(within(section).getAllByRole("row").map(cells)).toEqual([
    ["Harness", "Wrong patches", "Fixed issues", "Patches submitted"],
    ["B1, one agent", "27 of 29", "21 of 29", "19 of 29"],
    ["P, the pipeline", "26 of 29", "22 of 29", "18 of 29"],
    ["B0, the reference", "25 of 28", "24 of 28", "16 of 28"],
  ]);
  expect(section.textContent).toContain("From 29 GitHub issues, with one attempt by each harness.");
  expect(section.textContent).toContain("on 23 issues, and only P on 17");
  expect(section.textContent).toContain("p = 0.043");
  expect(section.textContent).toContain("An invented conclusion.");
  expect(within(section).getByRole("link", { name: /report/ }).getAttribute("href")).toBe(REPORT);
});

it.each([[null, "p = not defined"], [0.0001, "p = below 0.001"], [1, "p = 1.000"]])("writes p = %s", (p, said) => {
  const tables = inventedTables();
  tables.primary.p = p;
  render(<Result tables={tables} check={NONE} />);

  expect(document.querySelector("#result")!.textContent).toContain(said);
});

it("reads a file that evaluate_campaign.py really wrote (the T8b rehearsal)", () => {
  render(<Result tables={file<Tables>("../experiments/w3/t8b_rehearsal_tables.json")} check={NONE} />);

  const section = document.querySelector<HTMLElement>("#result")!;
  expect(section.textContent).not.toMatch(/undefined|NaN/);
  expect(section.textContent).toContain("From 1 GitHub issue,");
  expect(within(section).getAllByRole("row")).toHaveLength(4);
});

it("reads right for B0: a real attempt, from the T8b rehearsal", () => {
  const a = file<Attempt>("fixtures/t8b-b0.json");
  render(<AttemptPage attempt={a} listed={[]} />);

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Submitted a wrong patch");
  expect(screen.getByText(/attempted by B0, the reference/)).toBeTruthy();
  expect(screen.getByText(/B0's records don't say which of them failed/)).toBeTruthy();
  expect(document.querySelectorAll(".step")).toHaveLength(18);
  expect(document.querySelectorAll(".ticks i")).toHaveLength(18);
  const verbs = [...document.querySelectorAll(".verb")].map((n) => n.textContent);
  expect(verbs).toEqual([...Array(17).fill("Ran"), "Submitted with"]);
  expect(screen.getByText("Checked: nothing found.")).toBeTruthy();
  // No gate, no reproduction test, and nothing that isn't in B0's records.
  expect(document.querySelector("#gate, .barrier")).toBeNull();
  expect(document.body.textContent).not.toMatch(/undefined|NaN|null/);
});

it("calls only B0's own last command a submission", () => {
  const step = { tool: "bash", arguments: { command: "" }, ok: null, exit_code: null, error: null, seconds: null };
  const said = (command: string) => verb({ ...step, arguments: { command } });

  expect(said("echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt")).toBe("Submitted with");
  expect(said("  echo 'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'")).toBe("Submitted with");
  expect(said("grep -r COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT .")).toBe("Ran");
  expect(verb({ ...step, tool: "run", arguments: { command: "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT" } })).toBe("Ran");
});

it("has every outcome of B0 in words", () => {
  for (const a of inventedAttempts().slice(0, 15).filter((a) => a.condition === "B0")) {
    const { container, unmount } = render(<AttemptPage attempt={a} listed={inventedIndex().attempts} />);
    expect(container.textContent).not.toMatch(/undefined|NaN/);
    expect(screen.getByRole("link", { name: "Replay the attempt by P, the pipeline" })).toBeTruthy();
    unmount();
  }
});

it("says in one sentence that nothing was exposed, with a link to the audit", () => {
  render(<Result tables={inventedTables()} check={NONE} />);

  const check = document.querySelector<HTMLElement>("#check")!;
  expect(check.textContent).toBe(
    "No scored attempt was found to have seen the project's real fix in the git history (see the audit).",
  );
  expect(within(check).getByRole("link").getAttribute("href")).toBe(AUDIT);
  expect(screen.getAllByRole("table")).toHaveLength(1);
});

it("shows the three columns again without the exposed issues, from the second file", () => {
  const check = inventedCheck(true);
  // Numbers that fit nothing else: the page can only have read them.
  Object.assign(check, { tasks_left: 27 });
  Object.assign(check.tables!.primary, { tasks: 26, p: 0.0721 });
  Object.assign(check.tables!.primary.conditions.B1, { wrong: 11, resolved: 9, submitted: 8 });
  check.tables!.primary.conditions.P = { wrong: 10, resolved: 7, submitted: 6, coverage: 0 };
  check.tables!.outcomes.B0 = { scored: 25, wrong: 5, resolved: 4, submitted: 2, coverage: 0 };
  render(<Result tables={inventedTables()} check={check} />);

  const section = document.querySelector<HTMLElement>("#check")!;
  expect(within(section).getAllByRole("row").map(cells)).toEqual([
    ["Harness", "Wrong patches", "Fixed issues", "Patches submitted"],
    ["B1, one agent", "11 of 26", "9 of 26", "8 of 26"],
    ["P, the pipeline", "10 of 26", "7 of 26", "6 of 26"],
    ["B0, the reference", "5 of 25", "4 of 25", "2 of 25"],
  ]);
  expect(section.textContent).toContain("2 issues are left out");
  expect(section.textContent).toContain("27 are left");
  expect(section.textContent).toContain("The result above stays the main one.");
  expect(section.textContent).toContain("p = 0.072");
  expect(within(section).getByRole("link").getAttribute("href")).toBe(AUDIT);
  // The main result comes first, unchanged.
  const [first] = screen.getAllByRole("table");
  expect(within(first!).getAllByRole("row").map(cells)[1]).toEqual(["B1, one agent", "13 of 30", "3 of 30", "16 of 30"]);
});

it("speaks of one exposed issue in the singular, and of none left", () => {
  const check = { ...inventedCheck(true), left_out: ["example__invented-3"], tasks_left: 0, tables: null };
  render(<Result tables={inventedTables()} check={check} />);

  const section = document.querySelector<HTMLElement>("#check")!;
  expect(section.textContent).toContain("1 issue is left out");
  expect(section.textContent).toContain("No issue is left");
  expect(screen.getAllByRole("table")).toHaveLength(1);
});
