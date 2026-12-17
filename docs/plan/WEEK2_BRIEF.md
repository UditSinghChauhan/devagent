# Week 2 Brief: Baselines, grading and the campaign runner

**For:** Claude Code, working in the local DevAgent repo (WSL)
**Read first:** `docs/plan/DEVAGENT_V1_PLAN.md` (revision 3, especially §3.2 decisions 6–11 and §6), `docs/plan/W1_REPORT.md`, `docs/DECISIONS.md`
**Branch:** `feat/w2-baselines`, created from `main` **after PR #1 is merged**
**Window:** starts 12 Dec 2026 (Week 1 finished early); finish by 25 Dec at the latest.

## Working agreement (unchanged from Week 1, plus one quota rule)

1. Commit in the repo owner's git identity, using Conventional Commits. **No `Co-Authored-By` or any AI attribution trailers.**
2. Never push to or merge into `main`. Push the branch after each stage; the owner reviews and merges the PR.
3. Keep every existing test green. Never edit `paper/` or `experiments/pilot-*`.
4. Agents never import a vendor SDK; `memory/` and `agents/` never import each other. Don't weaken the AST tests.
5. Secrets only in `.env`. Never print, log or commit a key.
6. **Quota:** real-model calls this week use **`gemini-3.1-flash-lite` only**. **Zero requests to `gemini-3.5-flash-lite`.** The ledger enforces this with a hard cap of 0 for 3.5 until W4. On 3.1, keep at most 450 requests per Pacific day (a margin under 500).
7. **Development tasks only.** Nothing this week may load an evaluation-pool task. T5 enforces this in code.
8. If something isn't covered here, stop and record it under "Decisions needed". Don't guess on scope, cost or methodology.
9. Small commits, one concern each; every bug fix gets a test that fails first.

## Goal

By the end of the week, B0 and B1 run end to end on development tasks: attempted in our sandbox, graded by both graders, recorded, reproducible from cache, and summarised by tested metric code. These numbers also replace the W4 projection's estimates with measurements.

Out of scope: the P pipeline and LangGraph (W3); the evaluation run and manifest freeze (W4); README, viewer, deployment (W5).

---

## Stage 1: the agent's tools and task prompt

### T1. Tool layer: `backend/devagent/swe/tools.py`
- Tools, each a Pydantic-typed function with a generated JSON schema for Gemini function declarations:
  - `view(path, start_line, end_line)` returns numbered lines, capped
  - `search(pattern, path)` uses ripgrep, or grep if rg isn't in the image, with capped matches
  - `edit(path, old, new)` replaces exactly one occurrence. Zero or multiple matches return an error to the model, never a silent edit
  - `create(path, content)` refuses to overwrite an existing file
  - `run(command, timeout_s)`: shell inside the container, with timeout and output caps
  - `submit()` ends the attempt and returns the patch
  - `abstain(reason)` ends the attempt with no patch
- Everything runs inside the task container through `swe/sandbox.py`. Paths must stay inside the repo root (`/testbed` or whatever W1 recorded); escaping is an error.
- Tool output is truncated at fixed limits (pick them, record them in `DECISIONS.md`), with a visible truncation marker so the model knows.
- Every call is recorded: tool, arguments, result size, truncated flag, duration, exit code.

### T2. Patch extraction rule (applies to all conditions)
- The submitted patch is `git diff` of the repo against `base_commit`, including new files, **excluding test files**, so the agent's own tests can't collide with the grader's `test_patch`.
- Before choosing the exact exclusion patterns, check what the official SWE-rebench / mini-swe-agent protocol does. If an official rule exists, follow it. Otherwise use `tests/`, `test_*.py`, `*_test.py` and `conftest.py`.
- Record the rule in `DECISIONS.md`, apply it to B0, B1 and (in W3) P identically, and count patches that fail to apply at grading time.

### T3. Task prompt builder: `backend/devagent/swe/prompting.py`
- Builds the task input from `SweTaskPublic` only: problem statement, repo, and the instructions. It must be impossible to pass `SweTaskEval` in; add a type-level test.
- **Interface rule:** include the `interface` specification iff the official protocol does (facts already in `DECISIONS.md`). Implement it as one flag recorded in each run record, identical for all conditions.
- B1's system prompt is versioned and SHA-256-fingerprinted, reusing the existing prompt-fingerprint mechanism. Keep it short and neutral: no instruction that B0's prompt lacks beyond what our tool set requires.

**Stop after Stage 1** with a short report and push.

---

## Stage 2: the two baseline conditions

### T4. B1, the single-agent loop: `backend/devagent/swe/baseline.py`
- A tool-calling loop through the gateway: the model calls tools until it calls `submit` or `abstain`, or a cap is hit.
- **Caps (plan §3.2 decision 6):** 60 model calls, 1.5M tokens, 30 minutes per attempt. Hitting a cap means status `budget_exhausted` and the current diff is still extracted and graded. Record which cap was hit.
- Temperature: the provider's default for Gemini 3-family models, recorded on every call.
- Handling errors:
  - `QuotaExhausted` → status `quota_paused`; the attempt resumes from its last completed turn after the reset.
  - `InfrastructureError` (429/503 after retries) → status `infrastructure`, never a task failure.

### T5. B0, mini-swe-agent through our gateway: `backend/devagent/swe/baseline_b0.py`
- Pin a mini-swe-agent version and add it as an optional extra `[baseline]`. Import it only inside this module.
- Keep its agent loop, prompts and SWE-bench config **unchanged**, except the step limit, which becomes the same 60-call cap, and its cost limit, which is disabled because we cap calls and tokens instead.
- **Model:** a custom mini-swe-agent model class that sends every call through DevAgent's gateway, so it uses the same rate limiter, ledger, cache and token records.
- **Environment:** a custom environment class that runs commands through `swe/sandbox.py`, so B0 also runs with no network and the same limits.
- The patch is extracted with the T2 rule.
- If mini-swe-agent's dependencies conflict with ours, stop and report the conflict with the versions involved. Don't vendor or fork it without approval.

**Stop after Stage 2** with a short report and push.

---

## Stage 3: grading, the runner, metrics and development numbers

### T6. Grading: `backend/devagent/swe/grading.py`
- Convert attempts to `preds.json` and run the official SWE-rebench harness (installed in its isolated environment in W1) via subprocess. Ingest its report.
- Also grade with our own grader from W1 and record both verdicts. Disagreement is a hard error that stops the run and gets reported.
- Grade while the task's image is still present, so no extra pulls are needed.

### T7. Campaign runner: `backend/devagent/swe/campaign.py` + `scripts/run_campaign.py`
- **Task by task:** pull the image → run the conditions in a seeded random order for that task → grade → prune the image.
- **Checkpoint and resume:**
  - one JSONL record per attempt, appended atomically
  - re-running skips completed attempts and resumes paused ones
  - a kill mid-attempt loses at most that attempt's current turn
- **Modes:**
  - `--mode dev` accepts development-pool tasks only and refuses any evaluation-pool ID
  - `--mode eval` requires a frozen manifest with a matching hash and a clean git tree, and records `git_revision`. This closes paper 1's limitation L5. `--mode eval` is built and unit-tested this week but **not run**.
- **Run record fields:**
  - task ID, condition, mode, seed and condition order
  - model ID, `modelVersion` and temperature
  - prompt fingerprints and the interface flag
  - calls, input/output tokens, per-call latency
  - the tool-call log, the patch and its hash, which cap was hit, and status
  - both graders' verdicts
  - reliability events (429s, 503s, turns over 60 s)
  - git revision and timestamps
- **Replay check:** re-running a finished development campaign from cache must produce identical records, apart from timestamps and run IDs. Add an automated test for this.

### T8. Metrics: `backend/devagent/swe/metrics.py`
- Pure functions over records:
  - resolved rate, submission rate, precision, false-fix rate
  - tokens and calls per attempt and per resolved task
  - reliability counts
- Statistics: Wilson 95% CI, exact McNemar (two-sided) and Wilcoxon signed-rank, each tested against hand-computed values.
- Rates with no denominator are `null`, never 0, the same rule as paper 1.
- `scripts/summarise_campaign.py` writes a Markdown summary headed **"Development results: not the evaluation"**.

### T9. Development run: B0 and B1 on development tasks
- Run `--mode dev` on **8 development tasks** (the 10 validated in W1 minus the T8 smoke task and one more held back, chosen by seed) × {B0, B1}, using `gemini-3.1-flash-lite`.
- Stay within the 450/day limit on 3.1. If it runs over two days, resume.
- Write `experiments/w2/dev_records.jsonl`, both graders' reports and `experiments/w2/dev_summary.md`.
- These are development numbers: they inform prompts and the projection, and they never appear as results.

---

## Week 2 report: `docs/plan/W2_REPORT.md`

1. **Status per task (T1–T9)**, with commits.
2. **Development numbers:** per condition, resolved, submitted, abstained, budget-exhausted, calls and tokens per attempt (median and max), wall time, reliability events, and grader agreement.
3. **Updated W4 projection:** batch A at the measured calls per attempt, adding a planning estimate for P of B1's calls × 0.8–1.2. Show the arithmetic and the days at 500/day.
4. **Decisions in `DECISIONS.md` this week:** truncation limits, patch rule, interface flag, B0 integration.
5. **Deviations, decisions needed, risks.**

## PR checklist
- [ ] CI green; all existing tests pass; new modules ≥ 85% coverage
- [ ] Ledger shows 0 requests to 3.5 and ≤ 450/day on 3.1
- [ ] No evaluation-pool task ID appears anywhere in `experiments/w2/`, with an automated check
- [ ] The replay test passes
- [ ] Both graders agree on every graded attempt
- [ ] No AI attribution trailers; gitleaks clean
- [ ] `W2_REPORT.md` complete, every number traceable to a file in `experiments/w2/`
