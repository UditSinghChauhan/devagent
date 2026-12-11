# Week 1 report: foundation and de-risk

Branch `feat/w1-foundation`, 11–12 Dec 2026. Every number below traces to a
file in [`experiments/w1/`](../../experiments/w1/); the file and field are
named next to it.

**Summary:**

| Gate | Verdict | Basis |
|---|---|---|
| G1 provider | GO | Both models complete the two-turn tool round trip through the gateway |
| G2 harness | GO | Agrees with the official grader on 10 of 10 tasks |
| G3 feasibility | NO-GO as specified | 64 eligible tasks against 65 needed |

G3 becomes GO under either "use 64" option in section 5. The batch A
projection is 6–11 days at 500 requests/day, so the plan stands. Section 5
lists four decisions for the owner.

## 1. Go/no-go

### G1 provider: **GO**

Source: [`provider_probe.json`](../../experiments/w1/provider_probe.json),
which went through `LLMGateway` over `generateContent` REST (v1beta).

**Models**

| Model | `version` (models list) | `modelVersion` (responses) | Two-turn tool round trip |
|---|---|---|---|
| `gemini-3.5-flash-lite` (evaluation) | `3.5-flash-lite-07-2026` | `gemini-3.5-flash-lite` | passed |
| `gemini-3.1-flash-lite` (development) | `3.1-flash-lite-05-2026` | `gemini-3.1-flash-lite` | passed |

In both round trips:

- turn 1 returned a `functionCall` with a `thoughtSignature`;
- turn 2 sent every part back unchanged (`parts_returned_unchanged: true`);
- the arguments and the answer (6912) were correct.

**Rate limiter**

- 20 development-model requests ran through the limiter: 20 succeeded in
  68.2 s, with 45.6 s spent waiting in the limiter (`throughput_dev_model`).
- The provider returned no 429s.
- For contrast, the T8 agent bypasses the limiter. It hit the free tier's 15
  requests/minute limit 5 times after 18 calls in about 30 s. The 429 messages
  name `generate_content_free_tier_requests, limit: 15`
  ([`smoke_attempt.json`](../../experiments/w1/smoke_attempt.json),
  `attempts.http_429`).

**503 errors**

- There were none this week:
  - the probe got HTTP 200 on all 2 + 22 attempts (`attempt_status_counts`);
  - T8 had 0 among 27 attempts (`attempts.http_503`).
- There were no turns over 60 s in T8 (`reliability_events: []`). The median
  latency was 1.58 s and the maximum 2.44 s.

**One stall**

- In the probe, the development model's turn 2 took **90.2 s**
  (`round_trips.gemini-3.1-flash-lite.turn_2.latency_ms: 90175.3`), and then
  succeeded.
- It did not happen again in T8.

**Evaluation-model use this week:** 2 of the 10 allowed requests
(`eval_model_budgets[0].used`; the ledger agrees).

### G2 harness: **GO, 10 of 10 agree**

Source: [`harness_validation.json`](../../experiments/w1/harness_validation.json).

- The first 10 development-pool tasks were each checked three ways:
  - **gold:** apply `patch` and `test_patch`; every listed test must pass;
  - **empty:** apply `test_patch` only; every `FAIL_TO_PASS` test must fail;
  - the **official** SWE-rebench grader (`SWE-bench-fork` commit
    `e4907b7a90eafaa1f0a6428fd04fe31cdd8b4284`) with the gold patch.
- Result: **10 valid, 0 invalid, 10 of 10 agree** with the official grader
  (`summary.official_agree`).
- No task was excluded.
- The Hugging Face `main` of the dataset equals the pinned revision
  (`hub_main_sha`).

### G3 feasibility: **NO-GO as specified (64 < 65)**

**Cutoff of the evaluation model:** March 2026.

- Source: the Google DeepMind model card,
  https://deepmind.google/models/model-cards/gemini-3-5-flash-lite/ ("The
  knowledge cutoff date for Gemini 3.5 Flash-Lite is March 2026").
- The Vertex AI model guide gives the same date:
  https://docs.cloud.google.com/gemini/platform/models/guides/gemini-3-5-flash-lite.md.txt.
- Rule: a task is eligible if `created_at >= 2026-04-01T00:00:00Z` (UTC). A
  timestamp without a zone is read as UTC.
- Dataset: `nebius/SWE-rebench-leaderboard` at revision
  `34d5a58864acf91613740a09ec5d205228dcfa39`, 860 tasks.

**Eligible tasks per monthly split**
([`swe_stats.json`](../../experiments/w1/swe_stats.json), `by_split`):

| Split | Rows | Eligible |
|---|---:|---:|
| 2025_01 | 109 | 0 |
| 2025_02 | 76 | 0 |
| 2025_03 | 62 | 0 |
| 2025_04 | 40 | 0 |
| 2025_05 | 40 | 0 |
| 2025_06 | 40 | 0 |
| 2025_07 | 30 | 0 |
| 2025_08 | 52 | 0 |
| 2025_09 | 50 | 0 |
| 2025_10 | 51 | 0 |
| 2025_11 | 47 | 0 |
| 2025_12 | 48 | 0 |
| 2026_01 | 48 | 0 |
| 2026_02 | 57 | 0 |
| 2026_03 | 110 | 64 |
| **test** (union of all) | **860** | **64** |

All 64 come from the `2026_03` split. A split's name marks the batch it was
published in, not the month each task was created. By creation date, the 64
are 43 from April 2026 and 21 from May 2026. No newer split has been published.

**Shortfall**

- The plan needs 65 (50 evaluation + at least 15 development), so the
  **shortfall is 1**.
- Two eligible tasks fall within 14 hours of the boundary, so the time-zone
  reading can move the count by at most 2.
- Eligible counts under other cutoffs (`eligible_under_other_cutoffs`):

| Cutoff | Eligible from | Eligible |
|---|---|---:|
| 2025-12 | 2026-01-01 | 215 |
| 2026-01 | 2026-02-01 | 167 |
| 2026-02 | 2026-03-01 | 110 |
| **2026-03 (published)** | **2026-04-01** | **64** |
| 2026-04 | 2026-05-01 | 21 |

**Draft pools** ([`swe_pools_draft.json`](../../experiments/w1/swe_pools_draft.json)):

- seed 0;
- manifest hash
  `sha256:96beb5d326bfc2d48d01e2007126aeff5fcb1212b8995869e64f75826d670012`;
- `status: draft`;
- built with `--allow-shortfall`.

| Pool | Size |
|---|---:|
| Evaluation | 50 (batch A 30, batch B 20) |
| Development | 14 (plan minimum: 15) |
| Total | 64 |

The evaluation pool is drawn first, so the shortfall falls on development.

**Smoke attempt (T8)** ([`smoke_attempt.json`](../../experiments/w1/smoke_attempt.json)):

- Setup: mini-swe-agent 2.4.6 with its default `swebench.yaml` and
  `gemini-3.1-flash-lite`, on development task
  `huggingface__huggingface_hub-4056`.
- Calls: 22 successful, plus 5 rejected with 429, so 27 attempts in total.
- Tokens: 173,203 in and 4,148 out, 177,351 in total.
- Time: the agent took 91.5 s of wall time, plus 137.4 s to pull the image
  beforehand.
- Outcome: it submitted a 490-byte patch, which **did not resolve** the task.
  - Both the official grader and our grader say it is unresolved, and both
    applied the patch.
  - Both `FAIL_TO_PASS` tests fail, and 1 of 19 `PASS_TO_PASS` tests breaks.
- The aim was to measure cost, not to solve the task.

**Disk per task** (`harness_validation.json`, `disk` and `image`):

- Images are 4.47–6.28 GB each, 51.9 GB across the 10 tasks.
- Docker's disk usage peaks 4.15–5.85 GiB above the 8.94 GiB baseline while a
  task's image is present.
- It returns to 8.94 GiB after the image is removed.
- Pulls took 125.5–175.6 s each, 1,513.9 s in total.
- Free space on Docker's disk is about 1 TB
  ([`doctor.json`](../../experiments/w1/doctor.json), `docker_disk.free_bytes`).
- Docker has 10.4 GB of memory (`daemon_memory_bytes`). With 4 GB per
  container, that allows at most two containers at once.

## 2. Projection

Batch A is 30 tasks × 3 conditions (B0, B1, P). All of it runs on the
evaluation model at 500 requests/day. Only B0 has been measured, on one task;
B1 and P use the plan's estimates (DEVAGENT_V1_PLAN.md, "Estimated cost per
task"). Rejected 429s are counted as requests, because whether they count
against the daily quota is not known.

| | Requests per task |
|---|---|
| B0 (measured, T8, 1 task) | 27 |
| B1 (plan estimate) | 30–60 |
| P (plan estimate) | 25–45 |
| **Per task, 3 conditions** | 27 + 30 + 25 = **82** to 27 + 60 + 45 = **132** |
| + 10% retry buffer | 90.2–145.2 |
| **Batch A (× 30)** | **2,706–4,356 requests** |
| **Days at 500/day** | 2,706 / 500 = 5.4 to 4,356 / 500 = 8.7, so **6–9 days** |

One measured task is a thin basis for B0, so here is the same sum with the
plan's B0 range of 30–60:

- per task: 85–165;
- with the 10% buffer: 93.5–181.5;
- batch A: 2,805–5,445 requests;
- **6–11 days** (5.6–10.9).

That matches the plan's 6–11 days.

**Upper bound:** if every run hits the 150-call cap, the total is
150 × 3 × 30 = 13,500 requests, or **27 days**. Section 5 asks for a call cap
per condition.

**Tokens:** B0 used 177,351 tokens per task, against the plan's estimate of
about 1.0M. At the 15 requests/minute ceiling and about 8,000 tokens per call,
the rate is about 120,000 tokens/minute, under the 250,000 limit.

**Rule:** the quota is 500 requests/day, which meets the "≥ 500 requests/day"
threshold, so **the plan stands**. B0 runs on all 30 tasks. The 500/day figure
is the plan's measured limit; W1 used 24 requests through the gateway and did
not reach it.

## 3. What was done

Links are to files; the hashes are commits on this branch, all in the owner's
identity with no AI trailers.

| Task | Result | Commits |
|---|---|---|
| Docs | Plan and brief added to [`docs/plan/`](./) | `d5e673a` |
| T1 public-ready | MIT license, README note, gitleaks clean on history | `cd23b38`, `abe8370` |
| T2 tooling and CI | ruff 0.17.7 (explicit rule set), pre-commit, pytest-cov, CI with lint, tests and gitleaks | `3a14f52`, `f73afd1`, `5505457`, `28a83df`, `5f3da55` |
| T3 doctor | [`scripts/doctor.py`](../../scripts/doctor.py), [`doctor.json`](../../experiments/w1/doctor.json), re-run after the WSL memory was raised to about 10 GB | `c0c5910`, `136b75d`, `83db0af`, `5679135` |
| T4 provider | `InfrastructureError` and `QuotaExhausted`; tool calling and exact multi-turn replay over `generateContent` REST; a per-model rate limiter with a Pacific-day ledger and budgets; [`scripts/probe_gemini.py`](../../scripts/probe_gemini.py) and [`provider_probe.json`](../../experiments/w1/provider_probe.json) | `d163db7`, `96d264e`, `fd5cd4c`, `55446bb`, `72515c9`, `ab3ec63` |
| Provenance | `verify_pilot02.py` restore procedure recorded | `fb4df2d` |
| T5 tasks | [`devagent/swe/tasks.py`](../../backend/devagent/swe/tasks.py), [`manifest.py`](../../backend/devagent/swe/manifest.py), [`stats.py`](../../backend/devagent/swe/stats.py), [`scripts/swe_tasks.py`](../../scripts/swe_tasks.py); [`swe_stats.json`](../../experiments/w1/swe_stats.json), [`swe_pools_draft.json`](../../experiments/w1/swe_pools_draft.json) | `9c510b0`, `1930d66`, `00c2f27`, `08402f2`, `7ff0da1`, `5de05ac` |
| T6 sandbox | [`devagent/swe/sandbox.py`](../../backend/devagent/swe/sandbox.py): no network, CPU, memory and PID limits, labelled cleanup, the official apply, test and parse rules; [`scripts/swe_sandbox.py`](../../scripts/swe_sandbox.py) | `e295b77`, `9c39487` |
| T7 validation | Environment activation fix (fail-first test), [`validation.py`](../../backend/devagent/swe/validation.py), [`scripts/validate_harness.py`](../../scripts/validate_harness.py), [`harness_validation.json`](../../experiments/w1/harness_validation.json) | `a24cb49`, `9434b8e`, `7d6bce5`, `9ae6e18`, `4bbf57c` |
| T8 smoke | [`devagent/swe/smoke.py`](../../backend/devagent/swe/smoke.py), [`scripts/smoke_attempt.py`](../../scripts/smoke_attempt.py), [`scripts/_mini_bootstrap.py`](../../scripts/_mini_bootstrap.py), [`smoke_attempt.json`](../../experiments/w1/smoke_attempt.json) | `9a2b213`, `08ba823`, `394b8d5` |

**Checks**

- Last full run: 1,593 tests passed and 9 Docker tests deselected; ruff check
  and format are clean.
- The 9 Docker integration tests passed against a real task image.
- The new SWE modules (`tasks`, `manifest`, `stats`, `sandbox`, `validation`,
  `smoke`) have 100% line coverage.
- Nothing under `paper/`, `experiments/pilot-01/` or `experiments/pilot-02/`
  was changed. `verify_pilot02.py` passed (152 checks), and all 52 artifact
  hashes match after the restore.

## 4. Deviations from this brief

1. **`install_config.test_cmd` and `old_test_cmd` are evaluation-only.**
   - The brief lists `install_config` as public.
   - But `test_cmd` names test-patch files in 330 of 860 rows
     (`swe_stats.json`, `install_config_audit`), so showing it would tell the
     agent where the hidden tests are.
   - See DECISIONS, 2026-12-11.
2. **Draft pools were written with a shortfall.**
   - Development has 14 tasks, against the minimum of 15, using
     `--allow-shortfall`.
   - Without the flag, `pools` refuses.
   - Nothing was extended (DECISIONS, 2026-12-11, cutoff entry).
3. **The Gemini adapter uses REST, not the SDK.**
   - It calls `generateContent` over REST, and `google-genai` was dropped.
   - The SDK's Interactions API cannot return `thoughtSignature` parts
     unchanged.
   - Accepted at Stage 2; see DECISIONS, 2026-12-11.
4. **The sandbox does not re-run the image's `install` step before tests.**
   - The official evaluation script does re-run it.
   - G2 shows this changed no verdict (10 of 10 agree).
   - `--run-install` turns it on.
5. **The sandbox activates the environment from `/opt/conda`.**
   - The official harness's activation line names `/opt/miniconda3`, which
     these images do not have, so it fails silently and the tests run in the
     image's own environment.
   - Our tests run the same way, so verdicts match.
   - Agent commands use the working activation (DECISIONS, 2026-12-11,
     sandbox entry, "Correction").
6. **The T8 calls are not in the ledger.**
   - mini-swe-agent calls the model through litellm, outside the gateway.
   - Its attempts are logged in `attempts.jsonl` and summarised in
     `smoke_attempt.json`.
   - It used the development model only (DECISIONS, 2026-12-12).

## 5. Decisions needed from the owner

1. **Eligible shortfall (64 < 65).**
   - The options and their counts are in DECISIONS (2026-12-11, cutoff entry):
     - evaluation 50 + development 14;
     - evaluation 49 + development 15, so batch B becomes 19;
     - an earlier cutoff, which would contradict the published one.
   - Harbor lists no SWE-rebench splits, and `SWE-rebench-V2` has nothing after
     the cutoff.
   - *Recommendation:* evaluation 50 + development 14. Batch A and batch B stay
     unchanged, and 10 of the 14 development tasks are already validated.
2. **The `interface` field.**
   - The facts only, with no recommendation, are in DECISIONS (2026-12-12,
     "Open question").
   - 20 of the 64 eligible tasks carry it.
   - In 16 of those 20, `problem_statement` already contains the whole spec;
     in the other 4 it does not.
   - The official leaderboard's published prompts show the agent only the
     issue.
3. **Replacing excluded evaluation tasks.**
   - The rule recorded in T7 takes replacements from "the next positions of
     the seeded draw order".
   - With 64 tasks, those positions are development tasks that were already
     used in W1 (T7 validated 10; T8 ran an agent on one).
   - *Recommendation:* do not replace. An excluded task shrinks its batch
     (batch B first), and the report states the final N.
4. **How B0 runs in W4: network, rate limiting and call cap.**
   - **Network:** mini-swe-agent's container uses Docker's default network,
     while B1 and P have none. *Recommendation:* run B0 with no network too, so
     the comparison is fair.
   - **Rate limiting:** B0's calls bypass DevAgent's rate limiter and ledger.
     B0 shares the evaluation model's 500/day quota with B1 and P, so this has
     to be fixed before W4. Either route B0 through the gateway, or have the
     ledger count B0's logged attempts.
   - **Call cap:** set one cap per run, the same for every condition. The
     current limit of 150 allows a 27-day worst case (section 2).

## 6. Risks discovered

**Provider**

- **Development-model stalls.** One turn of `gemini-3.1-flash-lite` took
  90.2 s (G1).
  - W2's runner needs a turn timeout, and should record such turns as
    reliability events, not task outcomes.
  - The model shuts down on 7 May 2027.
- **Bursts trigger 429s.** An agent without the limiter reaches 15
  requests/minute in about 30 s.
  - Whether the rejected requests count against the 500/day quota is unknown.
  - The projection counts them.
- **The ledger counts only DevAgent's calls.** It does not see external tools
  (mini-swe-agent), other scripts or keys used elsewhere.
  - Deleting `.cache/` also deletes the day's record.

**Data**

- **The upstream data can move.**
  - Both the official grader and mini-swe-agent load the dataset's Hugging
    Face `main`, with no revision.
  - `main` equals our pin today (`hub_main_sha`). If Nebius updates it, the
    official grader would read different rows from ours.
  - Check `hub_main_sha` before each grading batch, as `validate_harness.py`
    already records.
- **There is no slack in the task pool.**
  - Only 64 tasks are eligible, and the 50 evaluation candidates are not yet
    validated (T7 covered development tasks only).
  - Every exclusion in W4 lowers N (see decision 3).

**Infrastructure**

- **Environment activation.**
  - In these images, `python` without activation is base conda and cannot
    import the repository, while `pytest` is the testbed one.
  - Agents must get the activated environment. T7 found this and fixed it
    (`a24cb49`).
- **Image size and pull time.**
  - Images are about 5 GB, and pulls take about 2.5 minutes each.
  - For batch A, pulling each task's image once for all three conditions means
    30 pulls, about 76 minutes at the measured average of 151.4 s.
  - Disk use returns to baseline after each prune, and about 1 TB is free.
- **Memory limits parallelism.** About 10 GB for Docker means at most two
  4 GB task containers at once.

**Repository**

- **gitleaks false positives.** A directory scan of the working tree flags
  `cache_key` hashes in git-ignored `runs/*/log.jsonl`. CI scans history only,
  which is clean.
- **`verify_pilot02.py` rewrites a hashed file.**
  - It regenerates `reconciliation_report.md`.
  - Restore the file after every run (DECISIONS, 2026-12-11).
- **Stray `.wslconfig`.** The one seen during Stage 1 is gone, and it was
  never committed (`git log --all -- .wslconfig` is empty).
