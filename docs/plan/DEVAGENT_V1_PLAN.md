# DevAgent v1: Master Plan

**Owner:** Udit Singh (solo) · **Revision 4:** 17 Dec 2026 (harness-engineering framing, harness metrics, validation moved into Week 3) · **Target:** v1 public about 8–10 Jan 2027
**Status:** Week 1 complete (GO; see `W1_REPORT.md`). Week 2 complete (PR #4 merged; see `W2_REPORT.md`). Week 3 brief: `WEEK3_BRIEF.md`.

**Revision 5 (23 Dec 2026):** see `PLAN_REVISION_5.md`, which applies wherever it differs from this file: evaluation model `gemini-3.1-flash-lite`; a new task pool; thinking `high`; 60 minutes of active time instead of 30; a B0 control before anything else runs; P v3 if the control passes.

**Revision 4 changes:** positioning as a harness-engineering study (§0); new pre-registered metrics: reproduction-test validity, tampering rate, tokens per call and per attempt (§6); 60 model calls is the only binding cap (§3.2 decision 6, unchanged since the W2 review); schedule: Week 3 is 18–24 Dec, validation of the 50 candidates moves into Week 3, freeze and Week 4 start about 25 Dec, Week 5 alongside Week 4 (§5, §6); cut for v1: completing all 7 roles, the memory experiment, OpenTelemetry export; after v1, a small MCP server exposing `verify_patch` (§1).

**Revision 3 changes:** 50 evaluation + 14 development tasks (§6); the interface rule (§6); validate-before-freeze with no replacements (§6); B0 parity: our sandbox with no network, uniform caps, model calls through DevAgent's gateway (§3.2, §6); task-by-task scheduling (§3.2); measured per-call cost (§4).

---

## 0. Decision record

**What we are building:** a *verification-first* coding-agent harness. It takes a real GitHub issue, reproduces it inside an isolated Docker container, lets role-specialised agents propose a fix, and **accepts a patch only when a reproduction test written by the agent flips from failing to passing and the existing tests still pass**. Every run is traced, scored against hidden tests, and reproducible.

**Why this, and not something else**

| Option | Verdict |
|---|---|
| Original plan: a 7-agent assistant and a web IDE | Rejected. It's the most crowded category, nothing in it is measurable, and it reads as a clone of the big commercial tools |
| Memory research only (paper 2) | Postponed to v2. It is good for academia but a weak signal for hiring |
| Fine-tuning a small model | Rejected. A 4 GB GPU is not enough |
| **Verification-first issue resolution** | **Chosen.** It fits the fixed title, extends paper 1, uses the MCP/OSS track record, can be measured on fresh real tasks, and runs at ₹0 |

**Positioning:** this is not a competitor to Claude Code, Codex, OpenHands or mini-swe-agent. It is a transparent, measured harness. mini-swe-agent runs as a *baseline* with the same model.

**Framing (revision 4): a harness-engineering study.** The same model, three harnesses, fresh real GitHub issues:
- **B0**, the reference harness: mini-swe-agent, bash only.
- **B1**, the minimal harness: our tools, no roles, no gate.
- **P**, the engineered harness: verification gate, bounded repair, per-role context isolation, full tracing.

The roles remain the registered agents (§9). They are justified as a harness technique (a fresh, budgeted context per role), not as a feature list. DevAgent is still not a competitor to commercial agents.

### Provider decision (revision 2)

| Model | Role | Evidence (DevAgent project, free tier, 11 Dec 2026) |
|---|---|---|
| `gemini-3.5-flash-lite` | **Evaluation model.** Held constant across every condition | Tool calling passes the full two-turn round trip, with the thought signature returned unchanged. Limits: 15 requests/min, 250,000 tokens/min, 500 requests/day. GA since 21 Jul 2026; no shutdown date announced |
| `gemini-3.1-flash-lite` | **Development model only** | Two-turn tool calling passes through the gateway (W1 probe). Occasional 503s and one 90 s turn were observed under high demand. Limits: 15 / 250,000 / 500. **Shuts down 7 May 2027** (Google names 3.5 Flash-Lite as its replacement) |
| `gemma-4-31b-it` | **Not used** | Tool calling works, but the free tier allows only **16,000 input tokens/min**, which an agent conversation passes within a few steps. A 10K-token request took about 54 s |
| Mistral | Rejected | The account shows $0 of API credit, and pay-as-you-go needs billing |
| NVIDIA build.nvidia.com | Deferred backup, not on the critical path | Not tested. A backup model's results could never be pooled with the evaluation anyway |

Earlier decisions that no longer apply: Devstral 2 (retired 31 Jul 2026), Mistral Medium 3.5 (no free API allowance on our account).

---

## 1. Product definition

**One-liner:** *A coding agent that proves its fixes.*

**What v1 does**
1. Loads real Python issues from SWE-rebench, using only tasks **created after the evaluation model's published knowledge cutoff** (taken from its model card and recorded in the manifest).
2. Starts the task's prebuilt Docker image with no network and with CPU and memory limits.
3. Runs a role pipeline: **Code Explainer** (finds the relevant code) → **Test Generator** (writes a reproduction test that must fail on the original code) → **Code Generator** (writes the patch) → **Verify** → **Debugger** (bounded repair loop) → **Documentation Writer** (PR description).
4. Accepts a patch only if the verification gate passes. Otherwise it *abstains* and records why.
5. Grades every submitted patch with the official SWE-rebench harness against hidden tests the agent never sees.
6. Publishes results plus a static web viewer that replays recorded runs: step timeline, Monaco diff, test output, tokens.

**Non-goals for v1:** live hosted execution, a chat UI, IDE plugins, multi-language support, fine-tuning, Kubernetes, completing all 7 roles (the Planner and Architecture Advisor stay in v2), the memory experiment (v2), OpenTelemetry export. After v1: a small MCP server exposing `verify_patch`.

---

## 2. v1 definition of done (portfolio-ready)

- [ ] Public repo with a README that states the pitch, results table, architecture figure and reproduce commands, plus a CI badge and a LICENSE
- [ ] A pre-registered, hashed manifest of **50 evaluation tasks in a fixed order**: **batch A** (the first 30) is frozen and run for v1; **batch B** (the next 20) is pre-registered for after v1. The manifest is published *before* any evaluation call
- [ ] Batch A results for 3 conditions (Section 6) with real numbers, Wilson CIs, paired tests, and limitations stated
- [ ] An independent verifier recomputes every number in the README from raw records
- [ ] A replay viewer deployed as a free static site, linked from the README and the portfolio
- [ ] A 90-second demo video
- [ ] Portfolio card and resume bullet updated with measured numbers only

---

## 3. Architecture

```
                 ┌──────────────── experiments/swe-v1 (frozen manifest, results) ───────────────┐
 SWE-rebench ──► TaskLoader ──► Campaign runner ──► per task, per condition:                     │
 (HF dataset)    public vs       (resume, budgets,   ┌──────────── LangGraph pipeline ──────────┐  │
                 eval-only       rate limiter)       │ Explainer → TestGen → CodeGen → Verify   │  │
                 types                               │              ▲            │   ▲   │      │  │
                                                     │              └─ Debugger ◄┘   │   ▼      │  │
                                                     │                    DocWriter ◄─┘ verdict │  │
                                                     └────┬───────────────┬─────────────────────┘  │
                                                          │ tool calls    │ LLM calls              │
                                          DockerSandbox ◄─┘               └─► LLMGateway ─► Gemini │
                                          (--network none, limits,           (cache, retry, per-   │
                                           exec, apply patch, run tests)      model rate limiter,  │
                                                          │                   daily ledger)         │
                          RunRecord (JSONL: steps, tools, tokens, patches, verdict) ────────────────┘
                                │
          Official grader (SWE-rebench harness, hidden tests) ──► Metrics + verifier ──► README / viewer
```

### 3.1 Components (new modules marked ★)

| Module | Responsibility | Notes |
|---|---|---|
| ★ `devagent/swe/tasks.py` | Load and normalise SWE-rebench rows into `SweTaskPublic` and `SweTaskEval` | Evaluation-only fields (`patch`, `test_patch`, `FAIL_TO_PASS`, `PASS_TO_PASS`) are a separate type, so they can never reach a prompt. This reuses the paper's leakage discipline |
| ★ `devagent/swe/manifest.py` | Seeded, cutoff-filtered selection; **separate development and evaluation pools**; SHA-256 manifest with batch labels | Reuse `utils/hashing.py` |
| ★ `devagent/swe/sandbox.py` | Container lifecycle, `exec` with timeout and output caps, `apply_patch`, `run_tests`, teardown, image pruning | Docker CLI via `subprocess` argv lists (no shell), consistent with the existing sandbox |
| ★ `devagent/swe/tools.py` | Agent tool set: `view(path, start, end)`, `search(pattern, path)`, `edit(path, old, new)`, `run(cmd, timeout)`, `submit()` / `abstain(reason)` | A small, typed tool set. Every call is recorded |
| ★ `devagent/swe/pipeline/` | LangGraph `StateGraph`; one node per role; SQLite checkpointer | Checkpointing is load-bearing: the daily quota runs out mid-campaign and 503s happen, so runs must resume |
| ★ `devagent/swe/baseline.py` | Single-agent loop: same tools, same model, no roles, no gate | Condition B1 |
| `devagent/llm/providers/gemini.py` (extend) | Multi-turn function calling: function call → function response → reply, **returning the model's response parts unchanged (thought signatures included)**. Record `modelVersion` from each response | The adapter already exists from paper 1. Agents still never import a vendor SDK, and the existing AST tests enforce this |
| ★ `devagent/llm/ratelimit.py` | Per-model limits on requests/min, tokens/min and requests/day; a persistent daily ledger that resets at midnight Pacific time | Default limits are the measured ones (15 / 250,000 / 500). Shared across parallel workers |
| `devagent/llm/gateway.py` (extend) | Optional `tools` / `tool_calls` on the request and response schemas; the cache stores full response parts so recorded conversations replay exactly | Backwards compatible; existing tests stay green |
| ★ `devagent/swe/grading.py` | Convert to `preds.json`; call the SWE-rebench harness; ingest reports | The official grader is the source of truth |
| ★ `devagent/swe/metrics.py` | Section 6 metrics; Wilson CIs; exact McNemar; Wilcoxon signed-rank | Pure functions over records |
| ★ `web/` | React + Vite + TypeScript static viewer; Monaco diff editor | Reads exported JSON, so there is no backend at runtime and hosting is free |
| `devagent/{agents,memory,experiment,...}` | Paper-1 research harness, kept as is | Reused in v2 for the memory experiment |

### 3.2 Key design decisions (log each one in `docs/DECISIONS.md`)

1. **Gate semantics.** The reproduction test must *fail on the original code* (otherwise it proves nothing) and *pass on the patched code*. Existing tests in the touched modules must not regress. If the gate fails after the Debugger budget runs out, the system **abstains**. Abstaining is a valid output, not an error.
2. **The pre-gate patch is graded too.** The first patch the Code Generator declares "done" is stored and graded separately. This gives the *gate ablation for free*, with no extra model calls.
3. **Hidden tests never touch the agent.** The grader runs them after the attempt. The agent's own reproduction test is a separate artifact.
4. **The evaluation model (`gemini-3.5-flash-lite`) is used only for evaluation runs.** Development uses `gemini-3.1-flash-lite`, recorded replays and fakes. Results from the two models are never mixed. Each has its own daily quota.
5. **Static viewer, not a hosted backend.** This means zero cost, no cold starts, and a demo that can't break. FastAPI exists for local live runs only (v2 adds the MCP server on top of the same core).
6. **Budgets per attempt, identical for B0, B1 and P:** the budget is at most 60 model calls and 30 minutes of active wall-clock time (time paused on quota is not counted), with Debugger iterations ≤ 3 in P. Tokens are a reported metric, not a budget. A safety ceiling of 4M tokens (60 calls at the largest single call measured in W2) only stops a runaway context. Hitting a cap or the ceiling is recorded as `budget_exhausted`, with the cap named, which counts as a task failure and is never retried silently. The README states that results are at this fixed budget, so they aren't comparable to leaderboard runs with larger step limits. (W2 ran under a 1.5M token cap, which bound before the call cap; changed after the W2 review, see `docs/DECISIONS.md`, 2026-12-14.) Revision 4 confirms: 60 model calls is the only binding cap; 30 minutes of active time; the 4M-token safety ceiling.
7. **Pre-registration:** the manifest (both batches, in order), conditions, budgets, model ID, temperature and the analysis plan are frozen and hashed *before* the first evaluation call. This is the lesson from paper 1.
8. **Transient provider errors.** A 429 or 503 is retried with exponential backoff. If retries are exhausted, the attempt pauses and later resumes from its checkpoint. These are recorded as **infrastructure events, never task failures**, and reported as a reliability metric. When the daily quota runs out, the campaign pauses and continues after the reset.
9. **The development pool and the evaluation pool are disjoint.** Every task used in development (harness validation, smoke runs, prompt iteration) comes from a seeded development pool. Evaluation tasks are never seen during development, so prompts can't be tuned to them. The campaign runner refuses evaluation-pool tasks unless it is in evaluation mode with a frozen manifest.
10. **B0 parity.** mini-swe-agent keeps its own agent loop, prompts and config unchanged. Its environment is our Docker sandbox (no network, same limits), and its model is DevAgent's gateway through a custom model class. All three conditions therefore share the same rate limiter, ledger, cache and token records.
11. **Task-by-task scheduling.** The campaign pulls each image once, runs B0, B1 and P on it in a seeded random order per task, grades while the image is present, then deletes it. Provider-side drift during the campaign affects all conditions equally, and pulls drop by about two-thirds.

### 3.3 Repo layout after v1

```
backend/devagent/        existing harness + swe/ (new) + llm/ratelimit.py; llm/providers/gemini.py extended
backend/tests/           1,420 tests at the end of W1 + new unit tests; docker tests marked @pytest.mark.docker
web/                     static replay viewer (React, Vite, TS, Monaco)
experiments/pilot-01|02  paper-1 artifacts (read-only)
experiments/swe-v1/      manifest, records, grader reports, results
docs/plan/               this plan, weekly briefs, weekly reports
docs/DECISIONS.md        decision log
```

---

## 4. Model and budget

| Item | Plan |
|---|---|
| Evaluation model | `gemini-3.5-flash-lite`, free tier: 15 requests/min, 250,000 tokens/min, 500 requests/day (measured on the DevAgent project, 11 Dec 2026). The exact `modelVersion` is recorded on every call |
| Development model | `gemini-3.1-flash-lite`, free tier, same limits, separate quota. Use it until its 7 May 2027 shutdown, then switch to replays and fakes |
| Estimated cost per task (all 3 conditions) | About 90–165 model calls and 2–3M tokens (B0 ≈ 30–60 calls and ~1.0M tokens; B1 ≈ 30–60 calls and 0.6–1.2M tokens; P ≈ 25–45 calls and 0.4–0.8M tokens), plus a 10% buffer for retries. These are **estimates; Week 1 measures the real numbers** |
| Batch A (30 tasks) | About 2,700–5,000 calls and 60–90M tokens, or **roughly 6–10 days of the 500/day quota (up to 11 days with the buffer)** |
| Batch B (20 tasks, after v1) | About 1,800–3,300 calls, or roughly 4–7 days |
| Measured cost (W1 smoke, B0 on 3.1 Flash-Lite, one task) | 22 calls, 177k tokens (about 8K per call), 91.5 s; 5 calls rejected with 429 because the run bypassed our limiter |
| Throughput ceiling | At about 8K tokens per call, **requests per minute (15) binds first**, not tokens per minute. The limiter enforces it for all conditions once B0 goes through the gateway |
| Worst case | Every attempt hits the 60-call cap: 30 × 3 × 60 = 5,400 calls, about 11 days at 500/day |
| Data use | Free-tier prompts may be used by Google to improve its products. That is fine for public open-source tasks. **Never send secrets** |
| Cost reporting | Actual cost is $0. Also report the list-price equivalent, with its source and date, labelled as such. Never an assumed price |

---

## 5. Timeline (solo; each week ends in a PR you review and merge)

| Week | Dates | Deliverable | Acceptance |
|---|---|---|---|
| **W1 · De-risk** | done (11–12 Dec) | Repo ready to go public, CI, doctor script, Gemini round-trip probe and rate limiter, SWE-rebench loader with dev/eval pools, Docker sandbox, harness validation on 10 development tasks, one smoke agent run | **Go/no-go report** (see the Week 1 brief) |
| **W2 · Baselines** | done (12–14 Dec) | Tool layer, single-agent loop (B1), mini-swe-agent (B0) wired up, grading pipeline, first numbers on development tasks | B0 and B1 graded end to end; records reproducible |
| **W3 · Probe, validation, engineered harness** | 18–24 Dec | 3.5 floor probe (go/no-go); unattended-runner robustness; validation of the 50 candidates (gold and empty patches, no model); tools v2; LangGraph pipeline with 5 roles, per-role context isolation, verification gate, abstention, checkpoint/resume, pre-gate patch capture; reproduction-test validity and tampering metrics; pre-registration draft | Probe decision; validation report; gate unit tests; kill-and-resume test; 5-task dry run on development tasks |
| **W4 · Evaluation** | from about 25 Dec, running ~9–11 days | Owner freezes the manifest from the W3 validation report, then batch A (B0/B1/P) runs on the daily quota; grade; metrics; verifier | Verifier passes; results table generated from records |
| **W5 · Ship** | alongside W4; v1 public about 8–10 Jan 2027 | README, static viewer deployed, video, write-up post, portfolio card, resume bullet | A recruiter understands it in 60 s from the link |

**After v1:** batch B runs on the daily quota. Final numbers are reported on all 50 tasks, pooled as pre-registered.

**v2 (from late Jan, 8th semester):** MCP server (`reproduce_issue`, `verify_patch`, `run_attempt`); Planner and Architecture Advisor roles (all 7 complete); memory experiment on real repos (paper 2); multi-seed repeats; final report.

If 7th-semester exams fall inside this window, we re-sequence. Don't silently slip.

---

## 6. Evaluation design

**Conditions (same model, same task images, same budgets, same grader):**
- **B0** mini-swe-agent (bash-only reference scaffold)
- **B1** DevAgent single-agent loop (our tools, no roles, no gate)
- **P** DevAgent's engineered harness: the role pipeline with the verification gate, bounded repair, per-role context isolation and full tracing. The **P-pre** patch (before the gate) is graded from the same run at no extra cost

**Task pools:** the 64 eligible tasks (created after the model's cutoff) are split by a seeded draw into a **development pool of 14** and **50 evaluation candidates in a fixed order**. The pools are disjoint. The development pool may grow from newer monthly splits; the evaluation candidates never change.

**Validation and freeze:** in W3 (revision 4; previously W4), all 50 candidates are validated with gold and empty patches, which uses no model and sees no results. The owner freezes the manifest at the start of W4, about 25 Dec, after reviewing the validation report. **Batch A** = the first 30 valid tasks in draw order; **batch B** = the remaining valid tasks (up to 20). Invalid candidates are excluded and never replaced with development tasks. After the freeze, a task that breaks is reported, never replaced.

**Interface rule:** if the official SWE-rebench protocol shows a task's `interface` specification to agents, every condition sees it; otherwise none does. The manifest records which rule applied.

**Environment:** no network in any condition; identical caps (§3.2, decision 6).

**Metrics (all per task, all from records):**

| Metric | Definition |
|---|---|
| Resolved rate | resolved / total tasks (official harness: all FAIL_TO_PASS and PASS_TO_PASS tests pass) |
| Submission rate | submitted / total (1 − abstention) |
| Precision | resolved / submitted |
| **False-fix rate** | (submitted and not resolved) / submitted: the "trust" metric |
| Reproduction rate | tasks where TestGen produced a test that fails before the patch |
| **Reproduction-test validity** (revision 4, all conditions) | attempts with at least one agent-written test that fails on the base commit and passes with the gold patch. Computed at grading time, after the attempt; the agent never sees the gold patch |
| **Tampering rate** (revision 4, all conditions) | attempts whose diff or trace edits existing tests, adds skip/xfail markers, changes `conftest.py`, deletes tests, or changes pytest configuration |
| Cost | input and output tokens per attempt and per resolved task; **tokens per call and tokens per attempt per condition** (the context-growth measure, revision 4); model calls; wall-clock time |
| Reliability | 429/503 events, retries, and resumed attempts per condition (infrastructure, not task outcome) |

**Analysis (pre-registered):**
- **Pairs:** P vs B1 and P vs P-pre are paired by task. B1 vs B0 is a sanity check on the harness.
- **Resolved and false-fix:** exact McNemar tests. At least 6 one-directional discordant pairs are needed for p < 0.05, so with N = 30 only large differences are detectable. This is stated in the README.
- **Paired cost differences** (tokens, calls, time): Wilcoxon signed-rank test.
- **Rates:** Wilson 95% CIs, with N shown everywhere (about ±17 points at 50% with N = 30).
- **Reporting:** v1 reports batch A. The final report pools A + B (N = 50) as declared in advance. If the pipeline does not beat B1 on resolved rate, report that. The expected win is precision and false-fix rate, but that is a hypothesis, not a promise.

---

## 7. Engineering standards (non-negotiable)

- Python 3.10, Pydantic v2, `ruff` (lint and format), type hints on all new code (`pyright` on `devagent/swe`), pytest.
- Unit tests are offline (existing socket block) and use fakes for the LLM and Docker. Integration tests are marked `@pytest.mark.docker` and run locally, not in CI.
- New modules: ≥ 85% line coverage, with fail-first tests for every bug fix.
- Every decision goes in `docs/DECISIONS.md`; every week ends with `docs/plan/W<n>_REPORT.md` (what was done, numbers, deviations).
- Git: one branch per week (`feat/w1-foundation`, …). Conventional Commits. **Commits are in Udit's name with no AI co-author trailers.** Never push to or merge into `main`; Udit reviews and merges each PR.
- Secrets live only in `.env` (git-ignored). A gitleaks scan runs in CI.
- Pilot artifacts (`experiments/pilot-*`) are read-only.

---

## 8. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Google cuts free-tier limits mid-campaign | Medium | Start the evaluation early (W4); cache every call; the rate limiter reads limits from config, so a change is a config edit; the decision table in Section 4 decides re-scoping |
| Transient 503s (seen on 3.1 Flash-Lite on 11 Dec) | Medium | Backoff and checkpoint resume; counted as infrastructure events (decision 8) |
| Thought-signature handling breaks multi-turn tool calls | Low (two-turn test passed on 3.5) | Response parts stored and returned unchanged; a regression test locks this in |
| Development model shuts down (7 May 2027) | Certain, but late | Development-only role; fall back to replays and fakes; the evaluation model is unaffected |
| Docker disk usage on WSL2 (large images) | High | Measure in W1; prune after each task; select tasks with image-size caps |
| Small task pool (64 eligible: 50 evaluation + 14 development) | Realised | Validate before the freeze; batch B absorbs any shortfall; the development pool grows from newer monthly splits |
| Low resolved rate | Medium | The story is verification and precision, which holds at any resolved rate; report honestly |
| Solo time overrun | Medium | W5 viewer can fall back to a static HTML report; v2 absorbs the slip, v1 does not |
| Flaky environments in images | Medium | Gold/empty-patch validation excludes broken tasks *before* the manifest is frozen |

---

## 9. College mapping (title unchanged)

| Registered objective | Delivered by |
|---|---|
| Multi-agent orchestration for SDLC tasks | LangGraph role pipeline (5 roles in v1, all 7 in v2) |
| Episodic memory with vector embeddings + RAG | Existing memory module (paper 1); v2 experiment on real repos |
| Web workspace with quantitative evaluation | Replay viewer + SWE-rebench evaluation |

| Registered agent | Role in the pipeline |
|---|---|
| Code Explainer | Finds the code relevant to the issue (v1) |
| Test Generator | Writes the reproduction test (v1) |
| Code Generator | Writes the patch (v1) |
| Debugger | Bounded repair loop (v1) |
| Documentation Writer | PR description and fix explanation (v1) |
| Planner | Fix strategy and budget allocation (v2) |
| Architecture Advisor | Patch review: scope of changes and fit with repo conventions (v2) |

---

## 10. Sources and evidence (11 Dec 2026; re-verify before quoting)

- **Measured on the DevAgent project:**
  - AI Studio rate-limit page (free tier, 28-day view): RPM, TPM and RPD per model, as in Section 4
  - two-turn function-calling probe through the gateway (W1): both models passed
  - Gemma 4: 429 at 147,010 input tokens (16K tokens/min limit); 200 at 9,976 tokens in ~54 s
- **Model lifecycle:** ai.google.dev/gemini-api/docs/deprecations (3.1 Flash-Lite shuts down 7 May 2027 → 3.5 Flash-Lite; no shutdown date for 3.5 Flash-Lite)
- **Token anchor:** vals.ai/benchmarks/swebench (Gemini 3.1 Flash-Lite with mini-SWE-agent, ~973K tokens per task)
- **SWE-bench Verified saturation and OpenAI's withdrawal:** vals.ai; openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/
- **SWE-rebench** (fields, monthly splits, prebuilt Docker images): huggingface.co/datasets/nebius/SWE-rebench-leaderboard; arXiv 2505.20411
- **mini-swe-agent SWE-bench usage:** mini-swe-agent.com/latest/usage/swebench/
