# Week 3 report: the probes, validation and the engineered harness

Branch `feat/w3-harness`, 17–26 Dec 2026. Every number comes from a file in
[`experiments/w3/`](../../experiments/w3/) or an entry of [DECISIONS.md](../DECISIONS.md), named
beside it. **All model results here are development results, not evaluation results.** Evaluation
tasks are never named.

## Summary

- **The first plan failed its gate.** On the 8 Week 2 development tasks, B1, P v1 and P v2 each
  resolved 0 of 8 on every model they ran on.
- **Revision 5 changed the model, the tasks and the thinking level together.** B0 then resolved 4
  of 8 new tasks on `gemini-3.1-flash-lite`, and the plan went on. Which of the changes made the
  difference isn't known.
- **P v3 is built, checked once and frozen.** On 5 development tasks, P submitted 1 wrong patch
  and B1 submitted 2. Both resolved the same 2 tasks. Five tasks can't show that one is better.
- **46 of the 50 evaluation candidates are valid.** Batch A has 30 tasks, and batch B 16.
- **The runner survived two rehearsals.** Each condition was stopped in the middle of an attempt
  and resumed by cron. All 6 attempts replay identically with no model calls.
- **Projection for the main run:** 3,057 requests in 7 days, or about 3,400 in 8 days with
  re-runs.

## 1. Status per task

| Task | Status | Main commits |
|---|---|---|
| T1 floor probe on 3.5 | Done: 0 of 8, NO-GO | `0200cff`, `b62fadd`, `145af97`, `01d23a9` |
| T2 unattended runner | Done, then extended: outage waits, code lock, crash halts, clean-up after a kill | `f56b03c`, `fc11f52`, `0d7bfa2`, `833a467`, `ab45335` |
| T3 validation of 50 candidates | Done, on the new pool | `e75c7df`, `be25c10`, `7f14c78`, `48184ec`, `e2b1308` |
| T4 tools v2 | Done | `9c5a73e` |
| T5 pipeline (P) | Done, in three versions. P v3 is the frozen one | `60f9fac`, `c7957c3`, `5d694f0`, `eb45781`, `de0965f` |
| T6 reproduction-test validity | **Partly done.** Test files are saved for every condition. Validity is measured for P only | `08d3a3d`, `80efcc3` |
| T7 tampering detector | Done | `08d3a3d`, `41214f3` |
| T8 dry run | **Changed:** 2 rehearsals on 1 task instead of 5 tasks once | `3e37fa0`, `38c5a02`, `08fdcdb` |
| T9 pre-registration | Done, and frozen on 26 Dec on `feat/w4-evaluation` (`a14cbe5`) | `7df12a9`, `4585553`, `4597ac3` |

**Tests:** CI passes on `6285cda`, with 2,529 non-Docker tests, lint, format and the full-history
secret scan. On 25 Dec, 13 of the 22 Docker tests passed. The other 9 were skipped because their
images weren't on the machine.

**Replays:** on 25 Dec, all 74 stored attempts that can be replayed were identical, with no model
calls. One can't be: the P v1 smoke run. A later change to the gate's choice of related tests caused
that, and the run's result stands (DECISIONS, 2026-12-24).

## 2. The probes and the decision

### The old tasks: 0 of 8 everywhere

| Run | Model | Resolved | What stood out | Source |
|---|---|---|---|---|
| B1, T1 probe, 17 Dec | 3.5 | 0 of 8 (7 completed) | 6 of 7 ended at the call cap. 3 never edited a file | [`probe_summary.md`](../../experiments/w3/probe_summary.md) |
| P v1, 18 Dec | 3.5 | 0 of 8 (6 completed) | All 6 abstained with an empty patch | [`p_probe_summary.md`](../../experiments/w3/p_probe_summary.md) |
| P v2, 22 Dec | 3.5 | 0 of 8 | 2 submitted, both wrong | [`p_select_35_summary.md`](../../experiments/w3/p_select_35_summary.md) |
| P v2, 22 Dec | 3.1 | 0 of 8 | 6 submitted, all wrong. The gate held back one correct patch | [`p_select_31_summary.md`](../../experiments/w3/p_select_31_summary.md) |

Every run had its rule registered first: at least 2 of 8 to go on. Tasks that weren't completed
count as not resolved.

**What the records showed** (DECISIONS, 2026-12-23, "Gate analysis"):

- **P v2's gate said nothing about correctness.** 6 of the 8 patches it passed had no reproduction
  test. For 3 of those 6 it ran no test at all.
- **It blocked the only correct patch,** because the reproduction test was itself wrong.
- **The models were barely thinking.** No thinking level had been sent, so both ran at their
  default, `minimal`.

### Revision 5 and the control

[Revision 5](PLAN_REVISION_5.md) made four changes, approved on 23 Dec:

| | Before | After |
|---|---|---|
| Evaluation model | `gemini-3.5-flash-lite` | `gemini-3.1-flash-lite` |
| Thinking | not sent (`minimal`) | `high`, for B0, B1 and P |
| Tasks | the Week 1 pool | a new seeded draw from 362 tasks: one source file, at most 30 changed lines |
| Active-time cap | 30 minutes | 60 minutes |

**The control:** B0 on 8 new development tasks, on both models
([`b0_control_summary.md`](../../experiments/w3/b0_control_summary.md)).

| Model | Resolved | Submitted | Ended at the call cap |
|---|---|---|---|
| `gemini-3.1-flash-lite` | **4 of 8** | 8 | 0 |
| `gemini-3.5-flash-lite` | 4 of 8 | 6 | 2 |

**3.5 has 4 of 8 under the pre-registration's rule,** which never counts an attempt that ends on a cap
as resolved. A fifth attempt ended at the call cap, and its diff would have resolved. The control's own
summary counts it as resolved and so says 5 of 8. The decision used 3.1 and is unchanged.

The rule was at least 2 of 8 on 3.1, so revision 5 went on and P v3 was built.

## 3. P v3 and its development check

**What changed from P v2:** no valid reproduction test means no submission. A test counts only if it
fails on the base commit for the right reason. A reviewer who sees only the issue and the test
checks it once, before any patch exists.

**The check:** B1 and P on 5 development tasks that the control hadn't used, 24 Dec
([report](../../experiments/w3/p_v3_check_report.md),
[summary](../../experiments/w3/p_v3_check_summary.md)).

| | B1 | P |
|---|---|---|
| Resolved | 2 of 5 | 2 of 5, the same tasks |
| Submitted | 4 | 3 |
| Wrong submissions | 2 | 1 |
| Abstained | 0 | 2 |
| Ended at the call cap | 1 | 0 |
| Calls per attempt, mean | 33.0 | 36.0 |
| Tokens per attempt, mean | 668,611 | 434,023 |
| Tokens per call | 20,261 | 12,056 |

- **P held back 2 wrong patches and no correct one.** Both were stopped for having no valid test.
  The gate passed all 3 patches it saw, and the Debugger never ran.
- **A valid test didn't prevent P's wrong submission.** The test passes with P's patch and with the
  gold patch, but a hidden test still fails with P's.
- **No fault on the registered list was found,** so P v3 was frozen as it was.

**P's calls and tokens per role,** over those 5 attempts:

| Role | Calls | Input tokens | Output tokens |
|---|---|---|---|
| Code Explainer | 44 | 384,528 | 2,886 |
| Test Generator | 46 | 555,994 | 6,275 |
| Test Reviewer | 3 | 2,288 | 223 |
| Code Generator | 84 | 1,144,391 | 71,437 |
| Debugger | 0 | 0 | 0 |
| Documentation Writer | 3 | 1,883 | 210 |
| **Total** | **180** | **2,089,084** | **81,031** |

Thought tokens aren't included in either token table.

## 4. Validation of the evaluation candidates

For each of the 50 candidates, the gold patch was graded three times and the empty patch once, each
by both graders. No model was involved. The rule was registered first: invalid candidates are
excluded and never replaced.

| | Candidates |
|---|---|
| **Valid** | **46** |
| Invalid | 4: positions 2, 23, 28 and 32 in draw order |
| Batch A: the first 30 valid ones, positions 1 to 34 | 30, `sha256:610677c6…06a733` |
| Batch B: the other valid ones | 16, `sha256:51ec1dc1…411601` |

- **Why four are invalid:** their tests failed in our containers, which have no network. For
  position 2 the cause is confirmed. For 23 and 32 the evidence is strong. For 28 it is only
  probable.
- **The patch rule dropped no gold file,** and no gold patch touches pytest configuration.
- **Batch A's list isn't printed here,** because evaluation tasks may only be named in
  `experiments/w4/`. It is in `experiments/w4/eval_manifest.json` on `feat/w4-evaluation`.
- **Disk:** the 50 images add up to 332 GB, counting shared layers each time. They were pulled and
  removed one at a time, so batch A's images were not kept. The main run downloads each one again.

**The first validation is not used.** It covered the Week 1 pool, stopped at 20 of 50 candidates, and
ran with a fault in our grader: it didn't activate the `testbed` environment and so rejected some
correct patches. The fault was fixed in `7f14c78` before the new pool was validated.
[`validation_report.md`](../../experiments/w3/validation_report.md) keeps that record.

## 5. The rehearsals

**REHEARSAL: not a result.** One development task, on the main run's own path, with cron
([report](../../experiments/w3/t8_rehearsal_report.md)).

| | T8 | T8b |
|---|---|---|
| How it was stopped | `wsl --shutdown` twice, by Udit: during P as registered, and during B0's grading | The runner killed once in the middle of each attempt |
| Resumed by cron | yes | yes, 3 of 3 |
| Scored, graders agree | 3 of 3 | 3 of 3 |
| Resolved | 0 of 3 | 0 of 3 |
| Calls: B0, B1, P | 14, 17, 40 | 18, 23, 51 |
| Requests in the ledger, against the records | 72 and 71 | 95 and 92, one lost per kill |
| Identical replay, no model calls | 3 of 3 | 3 of 3 |

Test files and tampering were recorded on all 6 attempts, and no tampering was found.

**Not tested:** a kill while an agent's command runs, a stop before the official grader has written
its report, and an attempt that reaches a cap.

## 6. Projection for the main run

30 tasks, B0, B1 and P, at 450 requests a day:

| | Mean requests per task | Measured on |
|---|---|---|
| B0 | 27.9 | the control, 8 tasks |
| B1 | 34.6 | P v3's check, 5 tasks |
| P | 39.4 | P v3's check, 5 tasks |
| **All three** | **101.9** | |

- **Batch A: 3,057 requests, 7 days.**
- **With re-runs after provider errors: about 3,400 requests, 8 days,** if they cost as much as in
  P v3's check.
- **At most 5,400 calls, 12 days,** if every attempt used all 60 calls, before failed requests.

The means come from few tasks, and B0's come from different tasks than the others.

## 7. Requests used

By Pacific day, from the rate-limit ledger:

| Day | 3.1 | 3.5 | What ran |
|---|---|---|---|
| 17 Dec | 44 | 435 | P v1 smoke run; T1 probe |
| 18 Dec | 30 | 293 | P v2 smoke run; P v1 probe |
| 22 Dec | 414 | 474 | P v2 on both models |
| 23 Dec | 223 | 408 | B0 control on both models |
| 24 Dec | 395 | 0 | P v3's check |
| 25 Dec | 167 | 0 | T8 and T8b |

- **3.1 never passed 450 in a day.**
- **3.5 was used on four days, not one.** Each had its own registered allowance of 480 requests, and
  none was exceeded. It has been back at 0 since 24 Dec.

## 8. Decisions

The full text is in DECISIONS.md. The ones that shape the evaluation:

- **A halt means stop and ask** (18 Dec). Nothing resumes without Udit's approval.
- **Cache keys include the campaign and the occurrence** (18 Dec), so no attempt can be answered with
  another one's responses. An audit of the 32 scored attempts before the change found none that was
  ([`cache_origin_audit.md`](../../experiments/w3/cache_origin_audit.md)).
- **Revision 5** (23 Dec), and P v3's design in it.
- **Provider outages wait instead of halting** (24 Dec), for up to 24 hours.
- **Failed requests don't count as active time** (24 Dec). Answers from the cache count at their
  original duration.
- **Rules for the main run** (25 Dec): the code is locked, no table is made before the run is done,
  and incomplete tasks and re-runs after a fault have fixed rules.

No decision is needed for this report.

## 9. Deviations from the Week 3 brief

1. **The model and the tasks changed** after the NO-GO, through revision 5.
2. **Reproduction-test validity is reported for P only.** B0's and B1's test files are saved, and can
   be measured later without a new run (pre-registration, decision 8).
3. **T8 used 1 task instead of 5.** It tested stopping and resuming, which 5 undisturbed tasks would
   not have. P v3's check covered 5 tasks, without B0 and before T6 and T7 were merged.
4. **Batch A's images weren't kept on disk.**
5. **3.5 was used on four days** (section 7).
6. **The schedule moved by about a day.** The freeze was on 26 Dec.

## 10. Risks

- **P may abstain often.** It did on 2 of 5 tasks in its check. Fewer wrong submissions alone would
  not show that P is better, so the pre-registration always shows them beside resolved tasks and
  coverage.
- **The test reviewer can make a test worse.** In T8b it turned a right test into a wrong one. The
  gate then rejected P's patch, which was wrong anyway. P v3 stays as it is: this is a weakness of
  the design, not a fault that breaks it.
- **30 tasks show only large differences.** If only B1 were wrong on 30% of tasks and only P on 5%,
  the primary test would find it 57% of the time (pre-registration, section 9).
- **The results cover small, single-file Python fixes** whose tests need no network, with one model
  and one attempt per task.
- **The run depends on one PC.** It pauses if the PC sleeps, or if WSL or Docker Desktop stops.
  Provider errors were common too: P v3's check halted once on HTTP 503.
- **The task images may hold the fix.** No agent code reads the gold patch, but whether the images
  hold later upstream commits, which an agent could read with git, has not been checked.
  [HISTORY_AUDIT.md](HISTORY_AUDIT.md) says how this will be checked after the main run.

## 11. PR checklist

| Item | State |
|---|---|
| CI green, with the full-history secret scan | Yes, on `6285cda` |
| New modules at 85% coverage or more | Yes: 95.7% of lines over the 17 new modules, lowest 91.5% (`pipeline/gate.py`). Measured on `542eed3` outside this machine, 2,529 non-Docker tests passed, Python 3.13 |
| 3.5 only on registered dates, 3.1 at most 450 a day | Yes (section 7) |
| No evaluation task named outside the allowed files | Yes, checked by a test. It moved to the new list on `feat/w4-evaluation` |
| Week 2 and 3 replays pass | Yes, apart from the P v1 smoke run (section 1) |
| The gold patch never reaches a prompt or a tool | Prompts: yes, by test (`test_swe_prompting.py`). Tools: no agent code reads it, but I found no test for that. Whether the task images hold later upstream commits has not been checked (section 10, [HISTORY_AUDIT.md](HISTORY_AUDIT.md)) |
| No AI trailers | Yes |
| Draft PR | Open: [#6](https://github.com/UditSinghChauhan/devagent/pull/6) |

**The main run started on 26 Dec** from `feat/w4-evaluation`, with Udit's approval. This report holds
nothing from it.
