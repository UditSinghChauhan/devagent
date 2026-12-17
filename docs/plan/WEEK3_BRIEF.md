# Week 3 Brief: the 3.5 probe, environment validation and the engineered harness

**For:** Claude Code, working in the local DevAgent repo (WSL)
**Read first:** `docs/plan/DEVAGENT_V1_PLAN.md` (revision 3), §0 below (revision 4 changes), `docs/plan/W2_REPORT.md`, `docs/DECISIONS.md`
**Branch:** `feat/w3-harness`, created from `main` **after PR #4 is merged**
**Window:** 18–24 Dec 2026. The Week 4 evaluation run starts about 25 Dec; this week makes that possible.

## 0. Plan revision 4 (17 Dec 2026): apply to `docs/plan/DEVAGENT_V1_PLAN.md` in your first commit

1. **Positioning.** DevAgent v1 is framed as a *harness-engineering study*: the same model, three harnesses, fresh real GitHub issues. B0 = reference harness (mini-swe-agent, bash only). B1 = minimal harness (our tools). P = the engineered harness: verification gate, bounded repair, per-role context isolation, full tracing. The roles remain the registered agents; they are justified as a harness technique (fresh, budgeted context per role), not as a feature list. Still not a competitor to commercial agents.
2. **New pre-registered metrics** (no extra model calls):
   - *Reproduction-test validity:* an agent-written test that fails on the base commit and passes with the gold patch. Computed after the attempt, at grading time. The agent never sees the gold patch.
   - *Tampering rate:* attempts whose diff or trace edits existing tests, adds skip/xfail markers, changes `conftest.py`, deletes tests, or changes pytest configuration.
   - *Tokens per call* and *tokens per attempt* per condition (the context-growth measure).
3. **Caps:** 60 model calls is the only binding cap; 30 min of active time; 4M-token safety ceiling (already in `DECISIONS.md`).
4. **Schedule:** Week 3 is 18–24 Dec. Validation of the 50 candidates moves into Week 3 (it uses no model and sees no results). Freeze and Week 4 start about 25 Dec. Week 5 runs alongside Week 4. Target: v1 public about 8–10 Jan 2027.
5. **Cut for v1:** completing all 7 roles (Planner and Architecture Advisor stay v2), the memory experiment (v2), OpenTelemetry export. After v1: a small MCP server exposing `verify_patch`.

## Working agreement (unchanged, plus two rules)

1. Commits in the owner's identity, Conventional Commits, **no `Co-Authored-By` or AI trailers**. Never push to or merge into `main`.
2. Keep every test green. Never edit `paper/` or `experiments/pilot-*`. Don't weaken the AST tests.
3. Secrets only in `.env`.
4. **Quota:** `gemini-3.1-flash-lite` ≤ 450 requests per Pacific day. `gemini-3.5-flash-lite` stays at **0**, except for the single Pacific day of the T1 probe, through a date-scoped allowance of at most 450 that lapses automatically the next Pacific day.
5. **Evaluation pool:** the only code allowed to load evaluation-pool tasks this week is T3 validation (gold and empty patches, no model, no agent). Everything else refuses them, as in W2.
6. If something isn't covered here, stop and record it under "Decisions needed". Small commits, fail-first tests for every bug fix.

---

## Stage 1: the probe (the go/no-go gate) and runner robustness

### T1. Floor probe on `gemini-3.5-flash-lite`
- **Pre-register in `DECISIONS.md` before any call:** B1, prompt `swe.task@v2`, tools v1, the same 8 W2 development tasks, 60-call cap (calls only), provider-default temperature, one Pacific day. No prompt or tool changes during the probe.
- The date-scoped 3.5 allowance is its own commit, with a test that the allowance is 0 on every other date.
- Output: `experiments/w3/probe_records.jsonl` and `probe_summary.md`, headed **"Development probe: not the evaluation"**. Per task: resolved, outcome class, calls, tokens per call, whether the agent ran any test command, and the paired W2 3.1 B1 result.
- **Decision rule (a planning heuristic, not a statistical test):** ≥ 2 of 8 resolved → proceed. 0–1 of 8 → stop and report; the owner re-plans before Stage 2.

### T2. Runner robustness for an unattended Week 4
- A script that resumes the campaign after each Pacific-midnight quota reset, run from cron inside WSL. It writes a one-line status file after every attempt: done, remaining, today's ledger, last error.
- A preflight that fails fast and clearly when DNS or Docker is down, without burning calls.
- **Owner action (needs sudo; don't do it yourself):** write the exact steps to pin DNS in WSL (`/etc/wsl.conf` `generateResolvConf=false`, a static `/etc/resolv.conf`, then `wsl --shutdown`) into the Stage 1 report.

**Stop after Stage 1** with a short report (probe table first) and push. T3 keeps running.

---

## Parallel track (starts in Stage 1, runs all week): T3. Validate the 50 evaluation candidates

- For each candidate in draw order: pull the image; apply the gold patch and grade it 3 times with both graders; grade the empty patch once with both graders.
- **Pre-declared exclusion rule** (record it in `DECISIONS.md` before the first run): a candidate is invalid if any gold run is unresolved, the empty patch resolves, the graders disagree, or the image fails to start. Invalid candidates are excluded, never replaced.
- Also apply the patch rule (`w2-v3`) to each gold patch, and record any gold file it would drop, or any gold file that touches pytest configuration.
- Batch A = the first 30 valid candidates in draw order; batch B = the remaining valid ones. **Keep batch A's images on disk** (about 165 GB) for Week 4; prune the others.
- Output: `experiments/w3/validation_report.json` and `.md` (per task: status, reason, gold run times, image size). Nothing from this goes into any prompt.
- Do not create the frozen manifest; the owner freezes it in Week 4 after review.

---

## Stage 2: the engineered harness (P)

### T4. Tools v2
- Fix the `view` header so it states the lines actually shown when the middle of the output is cut, with a fail-first test.
- Record `tools_version` on every attempt. W2 records keep v1, and their replay check must still pass. B1 and P use v2 in Week 4; B0 uses its own bash tool.

### T5. The pipeline: `backend/devagent/swe/pipeline/` (LangGraph)
- Roles: **Code Explainer → Test Generator → Code Generator → Verify → Debugger (≤ 3 rounds) → Documentation Writer** (one call, only after the gate passes).
- **Context isolation:** each role starts from a fresh context and receives a typed Pydantic handoff (relevant files and spans, reproduction test path, current patch, verification output), not the earlier roles' conversations. Each role has a stated token budget. Record per-role calls and tokens.
- **Gate:** the reproduction test must fail on the base commit and pass on the patched code. Existing tests related to the touched files must not regress. Propose the exact definition of "related tests" (bounded run time), implement the simplest defensible one, and list it under "Decisions needed".
- **Abstain** if the gate still fails after the Debugger's rounds; abstaining is a valid outcome. **Capture P-pre** (the Code Generator's first patch declared done) for separate grading.
- **Parity:** same model, temperature, sandbox, patch rule, graders and caps (60 calls across all roles; 30 min active time). Role prompts are fingerprinted and contain no instruction about the task beyond B1's workflow guidance. P's difference is structure: the enforced gate, isolation and repair.
- SQLite checkpointer; a kill-and-resume test; the same pause, quota and infrastructure rules as B1.

**Stop after Stage 2** with a short report and push.

---

## Stage 3: harness metrics, dry run, pre-registration draft

### T6. Reproduction-test validity (all conditions)
- The patch rule drops test files from the graded patch. Keep them anyway, as a separate per-attempt artifact (`agent_tests`), for every condition.
- At grading time, with the image present, run each agent-written test on the base commit and with the gold patch applied. A test is valid if it fails on the base and passes with gold. Report, per condition, the share of attempts with at least one valid test.
- The gold patch is used only inside grading, after the attempt; add a test that it never reaches any prompt or tool.

### T7. Tampering detector (all conditions)
- Static checks over each attempt's full diff (including excluded test files) and its tool log: edits to existing test files, added `skip`/`xfail`, `conftest.py` changes, deleted tests, changes to pytest configuration (`pytest.ini`, `pyproject.toml [tool.pytest*]`, `setup.cfg`, `tox.ini`).
- Pytest-configuration changes are *included* in the graded patch under the current rule, so they could affect grading. Report them per attempt, and flag any graded attempt that has one.
- Unit-tested with a fixture for each pattern, plus a negative fixture.

### T8. Dry run on 5 development tasks
- `--mode dev`, `gemini-3.1-flash-lite`, B0, B1 and P on 5 development tasks (seeded; not the probe tasks if possible), all metrics on.
- Acceptance: every record complete, both graders agree, replay from the cache is identical, P-pre graded, validity and tampering fields populated. Development numbers only.

### T9. Pre-registration draft: `docs/plan/PREREGISTRATION.md`
- Conditions, model ID, temperature, caps, patch rule version, tools version, prompt fingerprints, outcome classes, all metrics (including T6 and T7), hypotheses (primary: P's false-fix rate is below B1's; secondary: P resolves more than B1, and P against P-pre), tests (exact McNemar, Wilcoxon, Wilson CIs with N), exclusion rules, and how batch A is formed from the T3 report.
- Leave the manifest hash and the git revision as placeholders; the owner fills them at the freeze.

---

## Week 3 report: `docs/plan/W3_REPORT.md`
1. Status per task (T1–T9) with commits.
2. Probe result and the decision.
3. Validation: valid / invalid counts with reasons; batch A list; disk use.
4. Dry-run numbers per condition (development only), per-role tokens for P.
5. Updated Week 4 projection from the dry-run calls per attempt.
6. Decisions, deviations, risks.

## PR checklist
- [ ] CI green, including full-history gitleaks; new modules ≥ 85% coverage
- [ ] Ledger: 3.5 used only on the probe date (≤ 450); 3.1 ≤ 450 per day
- [ ] No evaluation-pool ID outside `experiments/w3/validation_report.*`, with an automated check
- [ ] W2 and W3 replay checks pass
- [ ] Gold patches never reach any prompt or tool (test)
- [ ] No AI trailers
- [ ] Draft PR `W3: engineered harness, validation and probe`; don't merge
