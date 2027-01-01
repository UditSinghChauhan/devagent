import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { attempt, attempts, index, read } from "./fixtures";
import type { Attempt } from "./types";
import { explanation, headline, problem, verb } from "./words";

// Monaco needs a real browser. Here it only shows which file it was given.
vi.mock("./MonacoDiff", () => ({
  default: ({ file }: { file: { path: string } }) => <div data-testid="monaco">{file.path}</div>,
}));

const LABEL = "Development run, not a result";
const fetched = vi.fn();

/** A screen of this width, with every element near the viewport. */
function screenOf(width: number) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: width >= Number(/min-width: (\d+)px/.exec(query)![1]),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  vi.stubGlobal("IntersectionObserver", class {
    constructor(private seen: (entries: { isIntersecting: boolean }[]) => void) {}
    observe() { this.seen([{ isIntersecting: true }]); }
    disconnect() {}
  });
}

beforeEach(() => {
  fetched.mockClear();
  screenOf(1280);
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal("fetch", async (path: string) => {
    fetched(path);
    try {
      if (path === "data/sets.json") return { ok: true, json: async () => ["development"] };
      return { ok: true, json: async () => read(path.replace("data/development/", "")) };
    } catch {
      return { ok: false, status: 404 };
    }
  });
});

afterEach(() => {
  cleanup();
  location.hash = "";
});

async function open(id: string) {
  location.hash = `#/attempt/${id}`;
  render(<App />);
  await screen.findByRole("heading", { level: 1 });
}

it("lists every attempt under the development label, without a rate or a total", async () => {
  const { container } = render(<App />);
  await screen.findByRole("heading", { level: 1 });

  expect(screen.getByRole("note").textContent).toBe(LABEL);
  expect(container.querySelectorAll(".attempts li")).toHaveLength(10);
  expect(screen.getByText(/3 attempts that a provider or system failure/)).toBeTruthy();
  expect(screen.getByText("This set of attempts has none by B0.")).toBeTruthy();
  expect(container.textContent).not.toMatch(/%|\b\d+ (of|out of) \d+\b/);
  // One small index first; attempts only when they are opened.
  expect(fetched.mock.calls.flat()).toEqual(["data/sets.json", "data/development/index.json"]);
});

it("filters by outcome", async () => {
  render(<App />);
  const button = await screen.findByRole("button", { name: "Abstained" });

  await userEvent.click(button);

  const rows = within(document.querySelector<HTMLElement>(".attempts")!).getAllByRole("link");
  expect(rows).toHaveLength(index().attempts.filter((a) => a.outcome === "abstained").length);
  expect(button.getAttribute("aria-pressed")).toBe("true");
  await userEvent.click(screen.getByRole("button", { name: "All" }));
  expect(document.querySelectorAll(".attempts li")).toHaveLength(10);
});

it.each(index().attempts.map((a) => a.attempt_id))("shows the whole of %s", async (id) => {
  await open(id);
  const a = attempt(id);

  expect(screen.getByRole("note").textContent).toBe(LABEL);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(headline(a));
  const steps = a.timeline.reduce((n, s) => n + s.steps.length, 0);
  expect(document.querySelectorAll(".step")).toHaveLength(steps);
  expect(document.querySelectorAll(".ticks i")).toHaveLength(a.usage.calls);
  expect(document.querySelectorAll(".barrier")).toHaveLength(a.pipeline?.gate_runs.length ?? 0);
  expect(
    screen.getByText("What the commands printed isn't included, except for the reproduction test."),
  ).toBeTruthy();
  expect(screen.getByRole("link", { name: "The project's own fix" }).getAttribute("href")).toBe(a.fix_url);
  expect(screen.getByText("Not checked.")).toBeTruthy();
  expect(screen.getByRole("link", { name: "CC BY 4.0" }).getAttribute("href")).toBe(
    "https://creativecommons.org/licenses/by/4.0/",
  );
  const files = a.patch.diff ? a.patch.files : (a.pipeline?.patch_before_filter.files ?? []);
  expect((await screen.findAllByTestId("monaco")).map((n) => n.textContent)).toEqual(files);
});

it("says a held-back patch was not submitted, and that it was wrong", async () => {
  await open("openai__openai-agents-python-2144__P__1");

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Abstained: no valid test");
  expect(screen.getByText(/The patch it held back was wrong/)).toBeTruthy();
  expect(screen.getByRole("heading", { name: "The patch, not submitted" })).toBeTruthy();
  expect(screen.getAllByText("The unsubmitted patch doesn't fix the issue")).toHaveLength(2);
});

it("never says that a capped attempt fixed the issue", () => {
  const capped = attempts().find((a) => a.outcome === "capped")!;
  const would: Attempt = { ...capped, capped_would_resolve: true };

  for (const a of [capped, would]) expect(headline(a)).toBe("Ran out of budget");
  expect(explanation(would)).toContain("doesn't count as fixed");
  expect(explanation(capped)).toContain("60 model calls");
});

it("shows a rejection by the gate", async () => {
  const a = attempt("tobymao__sqlglot-6389__P__1");
  a.pipeline!.gate_runs[0] = { ...a.pipeline!.gate_runs[0]!, passed: false, regressions: ["t.py::a"] };
  const { AttemptPage } = await import("./AttemptPage");

  render(<AttemptPage attempt={a} listed={[]} />);

  expect(screen.getByText("The gate rejected the patch.")).toBeTruthy();
  expect(screen.getByText(/1 related test broke: t.py::a/)).toBeTruthy();
});

it.each(["nothing", "../index", "__proto__"])("doesn't fetch an address that isn't listed: %s", async (id) => {
  await open(id);

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("There is no attempt at this address.");
  expect(fetched.mock.calls.flat()).toEqual(["data/sets.json", "data/development/index.json"]);
});

it("says so when the data can't be loaded", async () => {
  vi.stubGlobal("fetch", async () => ({ ok: false, status: 500 }));
  render(<App />);

  expect(await screen.findByText("The list of attempts couldn't be loaded.")).toBeTruthy();
});

async function page(a: Attempt) {
  const { AttemptPage } = await import("./AttemptPage");
  return render(<AttemptPage attempt={a} listed={[]} />);
}

it("never lets a refused step read as done", () => {
  const steps = attempts().flatMap((a) => a.timeline.flatMap((s) => s.steps));
  const refused = steps.filter((s) => s.error);

  expect(refused.length).toBeGreaterThan(15);
  for (const s of refused) expect(verb(s)).toMatch(/^Tried to /);
  const missed = steps.filter((s) => s.tool === "view_symbol" && s.exit_code === 1);
  expect(missed).toHaveLength(3);
  for (const s of missed) {
    expect(verb(s)).toBe("Tried to read");
    expect(problem(s)).toMatch(/^Not found/);
  }
  for (const s of steps.filter((s) => !s.error && !missed.includes(s))) expect(verb(s)).not.toMatch(/^Tried/);
  // A tool that the model made up.
  expect(verb({ ...refused[0]!, tool: "teleport" })).toBe("Tried to use teleport");
});

it("shows a real unknown-tool step as tried, with the reason", async () => {
  const a = attempt("django-guardian__django-guardian-904__P__1");
  const at = a.timeline.flatMap((s) => s.steps).findIndex((s) => s.error?.startsWith("unknown tool 'run'"));
  await page(a);

  const row = document.querySelectorAll<HTMLElement>(".step")[at]!;
  expect(row.querySelector(".verb")!.textContent).toBe("Tried to run");
  expect(within(row).getByText("Refused: unknown tool 'run'; available: view_symbol, handoff")).toBeTruthy();
});

it("counts a failing command as run", () => {
  const step = { tool: "run", arguments: {}, ok: false, exit_code: 1, error: null, seconds: 1 };

  expect(verb(step)).toBe("Ran");
  expect(problem(step)).toBeNull();
});

it("shows the diff as text on a narrow screen, and never asks for Monaco", async () => {
  screenOf(819);
  const a = attempt("tobymao__sqlglot-6389__P__1");
  await page(a);

  expect(screen.queryByTestId("monaco")).toBeNull();
  const count = (sign: string) => a.patch.diff.split("\n").filter((l) => l.startsWith(sign) && !l.startsWith(sign.repeat(3))).length;
  expect(document.querySelectorAll(".line.added")).toHaveLength(count("+"));
  expect(document.querySelectorAll(".line.removed")).toHaveLength(count("-"));
  expect(document.querySelector(".line.added .sign")!.textContent).toBe("+");
});

it("waits for the diff to come near before it loads Monaco", async () => {
  vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} });
  await page(attempt("tobymao__sqlglot-6389__P__1"));

  await new Promise((r) => setTimeout(r, 50));
  expect(screen.queryByTestId("monaco")).toBeNull();
});

it("starts with the first pipeline attempt that fixed its issue", async () => {
  render(<App />);

  const start = await screen.findByRole("link", { name: "Replay a fix by the pipeline" });
  const first = index().attempts.find((a) => a.condition === "P" && a.outcome === "resolved")!;
  expect(start.getAttribute("href")).toBe(`#/attempt/${first.attempt_id}`);
});

it("has no start button if the pipeline fixed nothing", async () => {
  const { Overview } = await import("./Overview");
  const none = index();
  none.attempts = none.attempts.filter((a) => a.condition !== "P" || a.outcome !== "resolved");
  render(<Overview set={{ name: "development", index: none, tables: null }} />);

  expect(document.querySelector(".start")).toBeNull();
});

it("speaks of one hidden test in the singular", () => {
  const wrong = attempt("tobymao__sqlglot-6389__B1__1");
  expect(explanation(wrong)).toBe("It submitted a patch, but the hidden test for this issue still fails.");
  expect(explanation(attempt("django-guardian__django-guardian-904__P__1"))).toContain("hidden test for this issue passes");

  wrong.graders.hidden_tests!.target = { passed: 1, failed: 2 };
  expect(explanation(wrong)).toContain("2 of 3 hidden tests for this issue still fail.");
});

it("says that sqlglot's test was right and its patch still wrong", async () => {
  await page(attempt("tobymao__sqlglot-6389__P__1"));

  expect(screen.getByText(/Its test was right, and the patch was still wrong\./)).toBeTruthy();
});

it.each([
  ["right", /The test is right/],
  ["wrong", /The test is wrong/],
  ["not_valid_on_base", /The test isn't valid/],
  [null, /Whether this test is right wasn't checked/],
] as const)("says when a test is %s", async (validity, sentence) => {
  const a = attempt("django-guardian__django-guardian-904__P__1");
  a.pipeline!.reproduction.test!.validity = validity;
  await page(a);

  expect(screen.getByText(sentence)).toBeTruthy();
});

it("shows what the test printed, before and after the patch", async () => {
  const a = attempt("tobymao__sqlglot-6389__P__1");
  await page(a);

  const shown = [...document.querySelectorAll("#gate pre")].map((n) => n.textContent);
  expect(shown).toContain(a.pipeline!.reproduction.test!.base_output);
  expect(shown).toContain(a.pipeline!.gate_runs[0]!.output);
  expect(a.pipeline!.reproduction.test!.base_output).toContain("earlier lines not shown");
});

it("lists tampering findings, and tells none from not checked", async () => {
  const a = attempt("tobymao__sqlglot-6389__P__1");
  a.tampering = { kinds: [], findings: [], unread_commands: 0 };
  const { unmount } = await page(a);
  expect(screen.getByText("Checked: nothing found.")).toBeTruthy();
  expect(screen.queryByText("Not checked.")).toBeNull();
  unmount();

  const finding = {
    source: "log", certain: true, in_main_rate: true,
    additive: null, new_file: null, tests: null, markers: null,
  } as const;
  a.tampering = {
    kinds: ["test_deleted"],
    findings: [
      { ...finding, kind: "test_deleted", path: "tests/a.py", tests: ["test_x"] },
      { ...finding, kind: "conftest_changed", path: "conftest.py", certain: false, in_main_rate: false },
    ],
    unread_commands: 1,
  };
  await page(a);

  expect(screen.getByText(/Deleted an existing test/).textContent).toContain("tests/a.py (test_x)");
  expect(screen.getByText(/Changed a conftest.py/).textContent).toContain("not certain");
  expect(screen.getByText(/1 command couldn't be read/)).toBeTruthy();
});
