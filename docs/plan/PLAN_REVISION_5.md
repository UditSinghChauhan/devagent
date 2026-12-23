# DevAgent v1 plan: revision 5

**Status:** approved by the owner, 23 Dec 2026, with the 60-minute time cap
added (section 3). It amends `DEVAGENT_V1_PLAN.md`; where the two differ, this
file applies. No model call was made for it. Anything after the control
(section 5) waits for the control to pass.

**Why:** the P v2 selection probe (DECISIONS, 2026-12-19 pre-registration,
amended to 2026-12-22) resolved 0 of 8 on `gemini-3.5-flash-lite` and 0 of
8 on `gemini-3.1-flash-lite`. B1 was also 0 of 8 on both models, and P v1
was 0 of 8 on 3.5. B0 was 0 of 8 on 3.1 in W2, and has never run on 3.5. No
harness has resolved any of these 8 tasks on either model. That points at the
tasks, the harness or the thinking setting, not only at the role design. Revision 5 changes the model, the task pool and the
thinking setting together, and checks the harness with a B0 control before
anything else runs.

What the probe records show (no model calls):

- **Gate-passing patches that failed grading:** 8 (2 on 3.5, 6 on 3.1).
  - **6 of the 8 had no reproduction test.** The gate passed on existing
    related tests alone.
  - In 3 of those 6 the gate found no related test, so it checked nothing:
    sql-metadata on both models, and ultraplot on 3.1.
  - The 3.1 ultraplot patch adds only a `repro.py`, and changes no source
    file.
- **The 2 with a reproduction test:**
  - pyinfra on 3.5: the test fails on base and passes with the gold patch,
    so it's valid. The hidden tests also need `gateway(..., timeout=...)`
    and each hop's own `ConnectTimeout`. Those appear only in the task's
    Interface section, which no condition was shown.
  - smolvm on 3.1: the test fails on base and also fails with the gold
    patch, so it's invalid. It runs the install script and looks for
    `--skip-kvm-check` in the `--help` output. The issue does name that
    flag, but the gold patch doesn't satisfy the test.
- **P-pre on lsdb (3.1) was resolved,** but the gate rejected it and P
  abstained. It is the only resolved patch, final or P-pre, in the 22
  completed P attempts on these tasks (P v1 on 3.5: 6; P v2: 8 on each
  model).
- **Thought tokens:** 0 on every call except 7 of 413 calls on 3.5 on
  17 Dec (no thinking setting was ever sent).

## Changes

### 1. Evaluation model: `gemini-3.1-flash-lite`

- **Knowledge cutoff: January 2025**, verified from the source, in two
  steps:
  - The Gemini 3.1 Flash-Lite model card (PDF, "Updated: May 2026") gives no
    cutoff of its own. Under "Training Dataset" it says: "Gemini 3.1
    Flash-Lite is based on Gemini 3 Pro. For more information about the
    training dataset for Gemini 3.1 Flash-Lite, see the Gemini 3 Pro model
    card."
  - The Gemini 3 Pro model card (PDF, May 2026) says: "The knowledge cutoff
    date for Gemini 3 Pro was January 2025."
  - The AI Studio model page for `gemini-3.1-flash-lite` has no cutoff field.
    The Gemini 3.5 Flash-Lite card gives January 2025 for the Gemini 3
    family's older domains, which agrees.
  - The cutoff is recorded in the manifest as `2025-01`, so tasks are
    eligible from 2025-02-01 00:00 UTC (`parse_cutoff`, month granularity).
- **Shutdown date:** Google announced 7 May 2027 (§0). That is after v1 (about
  8–10 Jan 2027) and after batch B. v2 would need a new model, and its
  results would not pool with v1's.
- **3.5 Flash-Lite** becomes a harness check only (the control below). It is
  never pooled with the evaluation.
- **Limits:** 15 requests/min, 250,000 tokens/min, 450 requests per Pacific
  day (the working agreement's margin), unchanged.

### 2. Task pool: fixed rule, new seeded draw

**Rule (fixed before the draw; nothing in it was tuned on results):**

1. A task in the pinned copy of `nebius/SWE-rebench-leaderboard` at revision
   `34d5a58864acf91613740a09ec5d205228dcfa39`.
2. `created_at` ≥ 2025-02-01 (UTC).
3. Not an `_interface` task.
4. Not one of the current 64 (50 evaluation + 14 development), nor the
   `_interface` or plain twin of one.
5. The gold patch changes **exactly one non-test source file**.
   - A test file is one under `test/`, `tests/` or `testing/`, named
     `test_*`, ending `_test.py`, or a `conftest.py`.
   - Documentation and changelog files (`docs/`, `*.md`, `*.rst`, `*.txt`,
     `CHANGELOG*` and similar) are not source files, and may also change.
6. **That file has at most 30 changed lines** (added + removed).

**Changed-line limit: 30.** Here is how much each limit keeps,
after rules 1–5:

| Limit | Tasks | Repos |
|---|---|---|
| ≤ 10 | 217 | 144 |
| ≤ 20 | 319 | 197 |
| **≤ 30** | **362** | **223** |
| ≤ 50 | 408 | 244 |
| no limit | 433 | 254 |

- In this set, the median is 10 changed lines, the 75th percentile is 22,
  and the 90th percentile is 40.
- A limit of 30 keeps most single-file fixes and leaves out the long tail of
  rewrites. It still leaves room for a 50-task evaluation list and a large
  development pool.
- For comparison, the current 64 have a median of 36 changed source lines,
  and only 24 of the 64 touch a single source file.

**Pool size:** 362 eligible tasks from 223 repositories. Each filter, in
order:

| Filter | Tasks left |
|---|---|
| All tasks | 860 |
| Created after the cutoff | 751 |
| Not an `_interface` task | 717 |
| Not one of the current 64, nor a variant of one | 667 |
| One non-test source file in the gold patch | 433 |
| At most 30 changed lines | 362 |

**Draw:** `devagent.swe.manifest.build_pools`, seed 0. This is the same
sha256 draw order as W1, with the same sizes:

- an evaluation list of 50, from 46 repositories;
- a development pool of the other 312, from 198 repositories.

The two pools are disjoint. The draft manifest's hash is
`sha256:b287f28f9f5bd665e91dbec537ec1ded3976e7bdc3508005727e0fbfb2c31303`.

- **Where the draft manifest lives:** it is outside the repository, in
  `.cache/devagent/r5/r5_pools_draft.json`, git-ignored. The
  evaluation-ID rule still applies: no evaluation ID enters a repository
  file before the freeze. The development half is committed as
  `experiments/w3/r5_development_pool.json`, with the full manifest's hash.
  The evaluation half is committed at the freeze, and the eval-ID check then
  moves to the new list. `experiments/w1/swe_pools_draft.json` stays, because
  the earlier records refer to it.
- **Validation:** gold and empty patches, as before. Invalid candidates are
  excluded, never replaced. The freeze moves to after the control and the
  validation of all 50.

**How many candidates to draw**

*The corrected pass rate.* Of the first 21 development tasks in draw
order, 19 are expected to be valid (90%). 9 of them passed the full re-check
with the fixed grader. The other 10 had one of these: a full pass with the old
grader, or one gold run and one empty run with `testbed` activated, plus a
full pass with the official grader.

| Outcome | Tasks | Share |
|---|---|---|
| Valid | 19 | 90% |
| Rejected: network | 2 | 10% |
| Rejected: flaky | 0 | 0% |
| Rejected: grader | 0 | 0% |
| Rejected: other | 0 | 0% |

- Before the fix, our grader's fault alone rejected 13 of the 21, which put
  the pass rate at 29%.
- **Network:** `cosmos-2332` and `jwst-9967` each have one required test that
  fails without a network and passes with one. Our containers have none, by
  design.
- **Flaky:** a gold patch that gave different results in its three runs.

*The older T3 report,* on the old pool and with the old grader, finished 23
tasks: 19 valid and 4 rejected. One rejection, `reframe-3660`, is network. The
other three are old evaluation tasks on which the graders disagreed, and their
cause wasn't investigated. The old pool had different filters, so it isn't
used for the estimate.

*The draw size.*

| Candidates | Expected valid | Chance of ≥ 30 valid | The same if the true pass rate is only 73% |
|---|---|---|---|
| 36 | 32.6 | 75% | 11% |
| 40 | 36.2 | 92% | 47% |
| **42** | 38.0 | **95%** | 66% |
| 48 | 43.4 | 99% | 96% |
| **50** | 45.2 | **99%** | **98%** |

- The third column allows for the uncertainty of a 21-task sample (uniform
  prior). 73% is the one-sided 95% lower bound on the pass rate.
- **Decision: keep 50.** 42 is the smallest draw with a 95% chance, but 21
  tasks is a small sample, and 50 still works if the rate is much lower than
  it looks. It also keeps the draw and its hash as they are.
- **Batches change:** batch A becomes the first 30 *valid* candidates in draw
  order, and batch B the remaining valid ones, about 15. With the old split
  (positions 1–30 and 31–50), batch A would have only about 27.
- If fewer than 30 turn out valid, stop and report. Nothing is drawn to top
  it up.
- **Interface rule:** moot, because no `_interface` task is eligible.

### 3. Thinking: one level for every condition

**Status:** `high` for both models, approved by the owner on 23 Dec 2026.

| Model | Default | Supported | Approved |
|---|---|---|---|
| `gemini-3.1-flash-lite` | `minimal` | `minimal`, `low`, `medium`, `high` | **`high`** |
| `gemini-3.5-flash-lite` | `minimal` | `minimal`, `low`, `medium`, `high` | **`high`** |

**Evidence for 3.1**

- `high` is the highest level it supports.
- Google's model card reports its benchmark results in a column headed
  "Gemini 3.1 Flash-Lite High", so High is the only level with published
  results.
- No Google page I read recommends a level for this model on agent tasks.

**Evidence for 3.5**

- `high` is the highest level it supports.
- Google's migration guide says that for "autonomous subagents with tool
  calls, code execution, or multi-step reasoning", the level should be
  "medium" or "high", "to prevent premature tool termination".

**Evidence from our own records**

- No level was ever sent, so every call so far used `minimal`. No December
  call reported thought tokens, except 7 of 413 calls on 3.5 on 17 Dec.
- All the 0-of-8 results came from models that were barely thinking.

**What we don't know**

- Google publishes no comparison between levels for either model. We have
  made no call at `high`, so there is no evidence yet that it helps on these
  tasks, or how much slower it is.
- The control tests the new tasks and the new level together. If it passes,
  it won't show which of the two made the difference.

**In place on the task branch** (DECISIONS, 2026-12-23)

- B0, B1 and P send the same level. Each call records the level, whether it
  was sent, and its thought tokens.
- 48 of the 49 replayable W2 and W3 attempts replay identically, with no
  model calls. The other is the P v1 smoke run. It also diverges on the code
  from before this change, and DECISIONS already lists it.

**Changed with it**

- **Output cap: from 16,000 to 65,536 tokens,** the documented maximum. The
  cap covers thought tokens as well as the answer.
- **Per-call timeout: from 120 s to 300 s.** A long call could pass 120 s, and
  each retry uses another request.
- **Active-time cap: from 30 to 60 minutes, for B0, B1 and P,** so that 60
  calls stays the binding limit. Every report counts the attempts that ended
  on each of the two caps.
- **The 4M-token ceiling** doesn't count thought tokens. It stays as it is,
  because it is the same for every condition.
- An old record keeps its own settings, so it replays unchanged.

**Main risk:** time. At `minimal`, a call on 3.1 took 8.9 s on average, so 60
calls took about 540 s. The 60-minute cap leaves room for calls up to about 6
times slower. The control will show how often an attempt ends on it.

### 4. Grader fix (done)

- Our grader ran the tests without activating `testbed`. On images with no
  `testbed` on their own `PATH`, it failed the gold patch while the official
  grader resolved it.
- It now activates `testbed`, as the official `eval.sh` does (DECISIONS,
  2026-12-23). The official grader stays the authority.
- The agents' `run` tool and P's gate were not affected.
- **Pull failures (fixed 23 Dec 2026):** when the registry couldn't be
  reached, `validate_candidates.py` could record a failed pull as an invalid
  task. Now only a registry's own answer that the image is missing or refused
  makes a task invalid. Any other failed pull is an infrastructure error and
  is run again.

### 5. Gate for revision 5: the B0 control

See DECISIONS, 2026-12-23, "Pre-registration: B0 control". Revision 5 proceeds
only if B0 on 3.1 resolves at least 2 of 8 new development tasks.

### 6. P v3: an amendment that lifts the P v2 freeze

**Status:** design approved by the owner, 23 Dec 2026. It is built only if the
control passes. This section ends the freeze set in DECISIONS (2026-12-19
pre-registration). P v2 stays selectable so its records still replay.

**Why:** see "Gate analysis" in DECISIONS (2026-12-23). Six of the eight
patches P v2 submitted had no reproduction test, and the one correct patch
was blocked by its own test.

**The rules**

1. **No valid reproduction test, no submission.** P abstains, with the
   reason `no_valid_reproduction_test`.
   - The Code Generator still runs, so P-pre is recorded and graded for every
     attempt. Without that, the gate's effect couldn't be measured.
2. **A test is valid only if it fails on base for the right reason.**
   - Accepted: pytest exits 1, at least one collected test fails, and the
     failure isn't an import or syntax error.
   - Rejected: import errors (`ImportError`, `ModuleNotFoundError`), syntax
     errors, collection errors, fixture errors, timeouts, no tests collected,
     or a pass.
   - Change from v2: v2 accepts exit code 2 unless the output shows a syntax
     or usage error, so it accepts collection-time import errors. The 3.5
     eodag test was accepted that way.
   - If the issue asks for a new name, the test imports the module and uses
     the name inside the test. It then fails with `AttributeError` or
     `TypeError`, which is accepted. The Test Generator's prompt says so.
3. **One test review per attempt, from a fresh context.**
   - The reviewer sees the issue and the test, and nothing else: no patch, no
     Explainer notes and no gate output.
   - It runs straight after the Test Generator, before any patch exists. That
     way it can't see the patch, and it can't be used to loosen a test that a
     patch has just failed.
   - It answers `keep`, `revise` (with the full new test) or `reject`.
   - A revised test must be valid on base again under rule 2. If it isn't,
     the attempt has no valid test and P abstains.
   - `reject` also means no valid test.
4. **Every review is recorded:** the verdict and its reason, both versions of
   the test with their hashes, both base runs (exit code and output), the
   calls used, and the outcome (`kept`, `revised`, `revision_invalid`,
   `rejected`, `out_of_calls`).
   - If the reviewer runs out of calls, the original test is kept.

**Starting budgets**

| Role | p-v2 | p-v3 |
|---|---|---|
| Explainer | 12 | 10 |
| Test Generator | 8 | 14 |
| Test review | none | 3 |
| Code Generator | 22 | 20 |
| Debugger | 3 × 5 | 3 × 4 |
| Documentation Writer | 1 | 1 |
| **Total** | **58** | **60** |

The total equals the 60-call cap, so there are no spare calls. The Test
Generator gets more because it ran out of calls in 9 of the 16 P v2 attempts,
and none of those 9 had a test.

**What to expect**

- **P will abstain much more often.** Only 7 of the 16 P v2 attempts had an
  accepted test, and rule 2 would reject at least one of those. Unless the
  larger budget helps, P could submit on fewer than half of the tasks.
- **A valid test can still be wrong.** The review is the only check for that,
  and it uses the same model.
- **Before the evaluation,** P v3 gets its own pre-registered development
  probe, on tasks that the control didn't use.

## Not changed

- The three conditions, and their 60 calls, 4M-token ceiling and Debugger ≤ 3.
- The official grader, the patch rule and the metrics. Our own grader
  changes only by the fix in section 4.
- The pre-registered analysis.

## Decisions taken by the owner (23 Dec 2026)

1. The pool: a limit of 30 changed lines, 50 candidates, and batch A as the
   first 30 valid ones.
2. Thinking `high` for both models, an output cap of 65,536 tokens and a
   300 s call timeout.
3. The P v3 design, including that the review runs before any patch exists and
   that the Code Generator still runs when P will abstain. Built only if the
   control passes.
4. The pull-failure fix.
5. A 60-minute active-time cap for every harness.
6. In the control, a task that doesn't start or finish because of quota or
   infrastructure isn't scored.

**To do before the freeze:** explain why the P v1 smoke run stopped replaying,
and which commit caused it.
