import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { attempt, attempts, index, read } from "./fixtures";
import type { Attempt } from "./types";
import { explanation, headline } from "./words";

// Monaco needs a real browser. Here it only shows which file it was given.
vi.mock("./MonacoDiff", () => ({
  default: ({ file }: { file: { path: string } }) => <div data-testid="monaco">{file.path}</div>,
}));

const LABEL = "Development run, not a result";
const fetched = vi.fn();

beforeEach(() => {
  fetched.mockClear();
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal("fetch", async (path: string) => {
    fetched(path);
    try {
      return { ok: true, json: async () => read(path.replace("data/", "")) };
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
  expect(fetched.mock.calls.flat()).toEqual(["data/index.json"]);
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
  expect(screen.getByText(/What the commands printed isn't/)).toBeTruthy();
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
  expect(fetched.mock.calls.flat()).toEqual(["data/index.json"]);
});

it("says so when the data can't be loaded", async () => {
  vi.stubGlobal("fetch", async () => ({ ok: false, status: 500 }));
  render(<App />);

  expect(await screen.findByText("The list of attempts couldn't be loaded.")).toBeTruthy();
});
