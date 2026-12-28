// Every sentence that is chosen from the data.
import type { Attempt, Condition, Outcome, Step } from "./types";

export const HARNESS: Record<Condition, { name: string; what: string }> = {
  B0: {
    name: "B0, the reference",
    what: "mini-swe-agent, an open-source agent that works only through a shell.",
  },
  B1: {
    name: "B1, one agent",
    what: "One model with DevAgent's tools. It decides by itself when its patch is ready.",
  },
  P: {
    name: "P, the pipeline",
    what: "The same model in several roles. One writes a test that shows the bug, and a gate lets a patch through only if that test now passes and related tests still do. Without a valid test, P submits nothing.",
  },
};

export const OUTCOME: Record<Outcome, string> = {
  resolved: "Fixed the issue",
  wrong_submission: "Submitted a wrong patch",
  abstained: "Abstained",
  capped: "Ran out of budget",
  empty_patch: "Submitted an empty patch",
  format_error_exit: "Stopped after format errors",
};

const CAP: Record<string, (a: Attempt) => string> = {
  calls: (a) => `its cap of ${a.usage.call_cap} model calls`,
  wall_time: () => "its time cap",
  tokens: () => "its token cap",
};

export function headline(a: Attempt): string {
  if (a.outcome === "abstained" && a.abstain_reason === "no_valid_reproduction_test") {
    return "Abstained: no valid test";
  }
  return OUTCOME[a.outcome];
}

export function plural(n: number, one: string): string {
  return `${n.toLocaleString("en")} ${one}${n === 1 ? "" : "s"}`;
}

/** What happened, in one or two sentences. */
export function explanation(a: Attempt): string {
  const tests = a.graders.hidden_tests;
  switch (a.outcome) {
    case "resolved":
      return "It submitted a patch, and the project's hidden tests for this issue pass with it.";
    case "wrong_submission": {
      const parts = [];
      if (tests?.target?.failed) {
        parts.push(`${tests.target.failed} of ${plural(tests.target.failed + tests.target.passed, "hidden test")} for this issue still fail${tests.target.failed === 1 ? "s" : ""}`);
      }
      if (tests?.regression?.failed) {
        parts.push(`${plural(tests.regression.failed, "other test")} broke`);
      }
      return `It submitted a patch, but ${parts.join(" and ") || "the official grader rejects it"}.`;
    }
    case "abstained": {
      const why =
        a.abstain_reason === "no_valid_reproduction_test"
          ? "P couldn't write a valid test that shows the bug, so it submitted nothing."
          : "It chose to submit nothing.";
      const held = a.pipeline?.patch_before_filter.graders;
      if (!held || !a.pipeline?.patch_before_filter.diff) return why;
      return `${why} The patch it held back ${held.official ? "would have fixed the issue" : "was wrong"}.`;
    }
    case "capped": {
      const cap = (a.cap_hit && CAP[a.cap_hit]?.(a)) ?? "a cap";
      return `It reached ${cap} before it submitted. ${
        a.capped_would_resolve
          ? "The changes it left would have fixed the issue, but it never submitted them, so this doesn't count as fixed."
          : "The changes it left don't fix the issue."
      }`;
    }
    case "empty_patch":
      return "It said it was done, but had changed nothing that counts.";
    case "format_error_exit":
      return "The model's replies couldn't be read several times in a row, so the attempt ended.";
  }
}

export const ROLE: Record<string, { name: string; job: string }> = {
  agent: { name: "Agent", job: "Does everything: finds the code, edits it and decides when to stop." },
  explainer: { name: "Code Explainer", job: "Finds the code that the issue is about." },
  testgen: { name: "Test Generator", job: "Writes a test that fails because of the bug." },
  test_review: { name: "Test Reviewer", job: "Checks the test against the issue, before any patch exists." },
  codegen: { name: "Code Generator", job: "Writes the patch." },
  debugger: { name: "Debugger", job: "Repairs a patch that the gate rejected." },
  docwriter: { name: "Documentation Writer", job: "Summarises the accepted patch." },
};

export function roleName(role: string, round?: number | null): string {
  const name = ROLE[role]?.name ?? role;
  return role === "debugger" && round ? `${name}, round ${round}` : name;
}

const VERB: Record<string, string> = {
  abstain: "Abstained",
  bash: "Ran",
  create: "Created",
  done: "Declared the patch done",
  edit: "Edited",
  handoff: "Handed over",
  localise: "Listed likely files",
  review: "Reviewed the test",
  run: "Ran",
  search: "Searched for",
  submit: "Submitted",
  view: "Read",
  view_symbol: "Read",
};

export const verb = (tool: string) => VERB[tool] ?? `Tried an unknown tool, ${tool}`;

/** The short text after the verb. */
export function target(step: Step): string {
  const a = step.arguments;
  switch (step.tool) {
    case "run":
    case "bash":
      return String(a.command ?? "");
    case "search":
      return `${a.pattern ?? ""}${a.path ? ` in ${a.path}` : ""}`;
    case "view":
      return `${a.path ?? ""}${a.start_line ? `, lines ${a.start_line} to ${a.end_line ?? "the end"}` : ""}`;
    case "view_symbol":
      return `${a.symbol ?? ""} in ${a.path ?? ""}`;
    case "review":
      return String(a.verdict ?? "");
    default:
      return String(a.path ?? "");
  }
}

/** Why a step didn't work, or null. A command with another exit code than 0 has still run. */
export function problem(step: Step): string | null {
  if (step.error) return step.error;
  return step.ok === false && !step.exit_code ? "It failed." : null;
}

export function duration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  return `${(seconds / 60).toFixed(1)} min`;
}
