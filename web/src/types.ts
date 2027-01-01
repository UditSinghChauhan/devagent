// The export's schema, as docs/plan/VIEWER.md describes it.

export type Condition = "B0" | "B1" | "P";
export type Outcome =
  | "resolved"
  | "wrong_submission"
  | "abstained"
  | "capped"
  | "empty_patch"
  | "format_error_exit";

export interface Source {
  records: string;
  sha256: string;
  commit: string;
  dataset: { name: string; revision: string; sha256: string };
  validity: { file: string; sha256: string } | null;
}

/** The sets of attempts the site can hold, each in its folder of data/. */
export type SetName = "evaluation" | "development";

interface Shared {
  kind: "development" | "evaluation";
  label: string;
  /** Only in src/invented.ts. */
  invented?: true;
  source: Source;
}

export interface ListedAttempt {
  file: string;
  attempt_id: string;
  task_id: string;
  repo: string | null;
  fix_url: string | null;
  condition: Condition;
  outcome: Outcome;
  issue_title: string;
  calls: number;
  active_seconds: number;
}

export interface Index extends Shared {
  campaign: string;
  model: string;
  conditions: Condition[];
  attempts: ListedAttempt[];
  not_shown: { superseded: number; unfinished: number };
  declared_incomplete: { task_id: string; condition: Condition; reason: string }[];
}

interface Counts {
  wrong: number;
  resolved: number;
  submitted: number;
  coverage: number;
}

/** What the site reads of eval_tables.json, which scripts/evaluate_campaign.py writes. */
export interface Tables {
  campaign: string;
  manifest: { status: string } | null;
  tasks: number;
  complete: number;
  outcomes: Record<Condition, Counts & { scored: number }>;
  primary: {
    tasks: number;
    conditions: Record<"B1" | "P", Counts>;
    only_b1_wrong: number;
    only_p_wrong: number;
    only_b1_resolved: number;
    only_p_resolved: number;
    p: number | null;
    conclusion: string;
  };
}

/** What the site reads of eval_tables_without_exposed.json, by scripts/evaluate_without_exposed.py. */
export interface WithoutExposed {
  schema: string;
  /** The file this check was made beside: the Markdown tables. */
  main_tables: { file: string; sha256: string };
  /** The issues on which a scored attempt was exposed. Empty if there was none. */
  left_out: string[];
  tasks_left: number;
  /** null if no issue is left. */
  tables: Tables | null;
}

/** One export as loaded. Only the evaluation has a result. */
export interface DataSet {
  name: SetName;
  index: Index;
  result: { tables: Tables; check: WithoutExposed } | null;
}

export interface Tokens {
  input: number;
  output: number;
  thought: number;
}

export interface Patch {
  diff: string;
  files: string[];
  left_out_files: string[];
}

export interface Graders {
  official: boolean;
  ours: boolean;
  agree: boolean;
  hidden_tests: Partial<Record<"target" | "regression", { passed: number; failed: number }>> | null;
}

export interface Step {
  tool: string;
  arguments: Record<string, string | number>;
  ok: boolean | null;
  exit_code: number | null;
  error: string | null;
  seconds: number | null;
}

export interface Stage {
  role: string;
  round: number | null;
  status: string | null;
  calls: number;
  budget: number | null;
  tokens: Tokens;
  steps: Step[];
}

/** Whether P's test is right, measured after the run. null: not measured. */
export type Validity = "right" | "wrong" | "not_valid_on_base" | null;

export interface Finding {
  kind: string;
  source: "diff" | "log";
  path: string;
  certain: boolean;
  in_main_rate: boolean;
  additive: boolean | null;
  new_file: boolean | null;
  tests: string[] | null;
  markers: string[] | null;
}

export interface Tampering {
  kinds: string[];
  findings: Finding[];
  unread_commands: number;
}

export interface GateRun {
  after: string;
  passed: boolean;
  reason: string;
  repro_exit_code: number | null;
  regressions: string[] | null;
  related_files: string[] | null;
  related_timed_out: boolean | null;
  output: string;
}

export interface Pipeline {
  reproduction: {
    test: {
      path: string;
      command: string;
      content: string;
      base_exit_code: number;
      base_output: string | null;
      validity: Validity;
    } | null;
    review: {
      verdict: string | null;
      outcome: string;
      reason: string | null;
      problem: string | null;
      original_content: string | null;
      original_base_output: string | null;
      original_validity: Validity;
    } | null;
  };
  gate_runs: GateRun[];
  debug_rounds: number;
  patch_before_filter: { same_as_final: boolean; graders: Graders | null } & Partial<Patch>;
  summary: string | null;
}

export interface Attempt extends Shared {
  attempt_id: string;
  task_id: string;
  repo: string | null;
  fix_url: string | null;
  issue: string;
  condition: Condition;
  model: string;
  thinking_level: string | null;
  started_at: string;
  outcome: Outcome;
  abstain_reason: string | null;
  cap_hit: string | null;
  capped_would_resolve: boolean;
  usage: { calls: number; call_cap: number; tokens: Tokens; active_seconds: number };
  patch: Patch;
  graders: Graders;
  timeline: Stage[];
  pipeline: Pipeline | null;
  /** null: the attempt was not checked. */
  tampering: Tampering | null;
}
