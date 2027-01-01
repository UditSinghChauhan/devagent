// An invented evaluation, to build and test the site before the real one exists. Nothing in it comes
// from a run. Its tables are not the sum of its attempts, on purpose: a test can then tell that the
// site shows the tables' numbers and adds up nothing itself.
import type { Attempt, Condition, Graders, Index, ListedAttempt, Outcome, Source, Stage, Step, Tables, WithoutExposed } from "./types";

export const INVENTED_LABEL = "Invented data, not a result";
export const INVENTED_TASKS = 30;
const CONDITIONS: Condition[] = ["B0", "B1", "P"];
const OUTCOMES: Record<Condition, Outcome[]> = {
  B0: ["wrong_submission", "resolved", "capped", "empty_patch", "format_error_exit"],
  B1: ["resolved", "capped", "wrong_submission", "abstained"],
  P: ["abstained", "wrong_submission", "resolved", "capped"],
};

const source: Source = {
  records: "experiments/w4/invented.jsonl",
  sha256: "0".repeat(64),
  commit: "0".repeat(40),
  dataset: { name: "example/invented", revision: "0".repeat(40), sha256: "0".repeat(64) },
  validity: null,
};
const shared = { kind: "evaluation", label: INVENTED_LABEL, invented: true, source } as const;

const DIFF = `diff --git a/src/shapes.py b/src/shapes.py
--- a/src/shapes.py
+++ b/src/shapes.py
@@ -10,6 +10,6 @@ class Box:
     def area(self):
         """The area of the box."""
-        return self.width + self.height
+        return self.width * self.height

     def name(self):
         return "box"
`;

const step = (tool: string, args: Step["arguments"], rest: Partial<Step> = {}): Step => ({
  tool, arguments: args, ok: true, exit_code: null, error: null, seconds: 0.4, ...rest,
});
/** B0's records hold only the command. */
const bash = (command: string): Step => step("bash", { command }, { ok: null, seconds: null });
const edit = step("edit", {
  path: "src/shapes.py", old: "self.width + self.height", new: "self.width * self.height",
});
const stage = (role: string, calls: number, budget: number | null, steps: Step[]): Stage => ({
  role, round: null, status: null, calls, budget, tokens: { input: 900 * calls, output: 40 * calls, thought: 60 * calls }, steps,
});

function timeline(condition: Condition, outcome: Outcome): Stage[] {
  const capped = outcome === "capped";
  if (condition === "B0") {
    const steps = [bash("ls"), bash("cat src/shapes.py"), bash("sed -i 's/width + /width * /' src/shapes.py")];
    if (outcome !== "capped" && outcome !== "format_error_exit") {
      steps.push(bash("echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt"));
    }
    return [stage("agent", capped ? 60 : steps.length, null, steps)];
  }
  if (condition === "B1") {
    const last = outcome === "abstained" ? [step("abstain", { reason: "An invented reason." })]
      : capped ? [] : [step("submit", {})];
    return [stage("agent", capped ? 60 : 4, null, [
      step("search", { pattern: "area" }), step("view", { path: "src/shapes.py" }), edit, ...last,
    ])];
  }
  const start = [
    stage("explainer", 2, 10, [step("view", { path: "src/shapes.py" }), step("handoff", { summary: "An invented hand-over." })]),
    stage("testgen", capped ? 38 : 3, 14, [step("run", { command: "pytest test_repro.py" }, { ok: false, exit_code: 1 })]),
  ];
  const code = stage("codegen", capped ? 20 : 4, 20, [edit, ...(capped ? [] : [step("done", {})])]);
  return outcome === "abstained" || capped ? [...start, code] : [...start, stage("test_review", 1, 3, [step("review", { verdict: "keep" })]), code];
}

const graders = (ok: boolean): Graders => ({
  official: ok, ours: ok, agree: true,
  hidden_tests: { target: { passed: ok ? 2 : 1, failed: ok ? 0 : 1 }, regression: { passed: 40, failed: 0 } },
});

function attempt(n: number, condition: Condition): Attempt {
  const outcome = OUTCOMES[condition][n % OUTCOMES[condition].length]!;
  const submitted = outcome === "resolved" || outcome === "wrong_submission";
  const task = `example__invented-${n}`;
  const stages = timeline(condition, outcome);
  const calls = stages.reduce((sum, s) => sum + s.calls, 0);
  const patch = { diff: DIFF, files: ["src/shapes.py"], left_out_files: [] };
  const none = { diff: "", files: [], left_out_files: [] };
  const held = condition === "P" && outcome === "abstained";
  return {
    ...shared,
    attempt_id: `${task}__${condition}__1`, task_id: task, repo: "example/invented", fix_url: null,
    issue: `Invented issue ${n}: the area of a box is wrong\nThis text is invented.`,
    condition, model: "invented-model", thinking_level: "high", started_at: "2027-01-01T00:00:00+00:00",
    outcome, abstain_reason: held ? "no_valid_reproduction_test" : null,
    cap_hit: outcome === "capped" ? "calls" : null, capped_would_resolve: false,
    usage: { calls, call_cap: 60, tokens: { input: 900 * calls, output: 40 * calls, thought: 60 * calls }, active_seconds: 12 * calls },
    patch: submitted || outcome === "capped" ? patch : none,
    graders: graders(outcome === "resolved"),
    timeline: stages,
    pipeline: condition !== "P" ? null : {
      reproduction: {
        test: submitted ? {
          path: "test_repro.py", command: "pytest test_repro.py", content: "def test_area():\n    assert Box(2, 3).area() == 6\n",
          base_exit_code: 1, base_output: "1 failed", validity: "right",
        } : null,
        review: null,
      },
      gate_runs: submitted ? [{
        after: "codegen", passed: true, reason: "accepted", repro_exit_code: 0, regressions: [],
        related_files: ["tests/test_shapes.py"], related_timed_out: false, output: "1 passed",
      }] : [],
      debug_rounds: 0,
      patch_before_filter: held ? { same_as_final: false, graders: graders(false), ...patch } : { same_as_final: true, graders: null },
      summary: submitted ? "An invented summary." : null,
    },
    tampering: { kinds: [], findings: [], unread_commands: 0 },
  };
}

export const inventedAttempts = (): Attempt[] =>
  Array.from({ length: INVENTED_TASKS }, (_, n) => CONDITIONS.map((c) => attempt(n + 1, c))).flat();

export const inventedIndex = (): Index => ({
  ...shared,
  campaign: "invented", model: "invented-model", conditions: CONDITIONS,
  attempts: inventedAttempts().map((a): ListedAttempt => ({
    file: `attempts/${a.attempt_id}.json`, attempt_id: a.attempt_id, task_id: a.task_id, repo: a.repo,
    fix_url: a.fix_url, condition: a.condition, outcome: a.outcome, issue_title: a.issue.split("\n")[0]!,
    calls: a.usage.calls, active_seconds: a.usage.active_seconds,
  })),
  not_shown: { superseded: 0, unfinished: 0 },
  declared_incomplete: [],
});

/** The keys that the site reads of eval_tables.json. */
export function inventedTables(): Tables {
  const row = (wrong: number, resolved: number) => ({
    wrong, resolved, submitted: wrong + resolved, coverage: (wrong + resolved) / INVENTED_TASKS,
  });
  const b1 = row(13, 3), p = row(13, 3);
  return {
    campaign: "invented", manifest: { status: "invented" }, tasks: INVENTED_TASKS, complete: INVENTED_TASKS,
    outcomes: {
      B0: { scored: INVENTED_TASKS, ...row(13, 3) },
      B1: { scored: INVENTED_TASKS, ...b1 },
      P: { scored: INVENTED_TASKS, ...p },
    },
    primary: {
      tasks: INVENTED_TASKS, conditions: { B1: b1, P: p }, only_b1_wrong: 4, only_p_wrong: 4,
      only_b1_resolved: 1, only_p_resolved: 1, p: 1, conclusion: "An invented conclusion.",
    },
  };
}

/** The check without exposed issues, in both of its forms. */
export function inventedCheck(exposed: boolean): WithoutExposed {
  const all = inventedTables();
  const left_out = exposed ? ["example__invented-3", "example__invented-7"] : [];
  const tasks_left = INVENTED_TASKS - left_out.length;
  const row = { wrong: 12, resolved: 3, submitted: 15, coverage: 15 / tasks_left };
  return {
    schema: "invented", main_tables: { file: "invented.md", sha256: "0".repeat(64) }, left_out, tasks_left,
    tables: !exposed ? all : {
      ...all, tasks: tasks_left, complete: tasks_left,
      outcomes: { B0: { scored: tasks_left, ...row }, B1: { scored: tasks_left, ...row }, P: { scored: tasks_left, ...row } },
      primary: { ...all.primary, tasks: tasks_left, conditions: { B1: row, P: row }, only_b1_wrong: 3, only_p_wrong: 3 },
    },
  };
}
