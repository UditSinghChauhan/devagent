# Pre-registration: B0, B1 and P on 30 fresh GitHub issues

> **FROZEN, 26 Dec 2026,** before any evaluation run. The choices in section 10 are decided,
> and every value in section 3 is filled in.
>
> **The decisions were made after P v3's development check, with its results known.**
> The first draft was written while the check ran, with four of its ten attempts scored
> and three outcomes seen. Udit decided section 10 on 24 Dec, after reviewing these
> results:

| P v3 check, 5 development tasks | B1 | P |
|---|---|---|
| Submitted | 4 | 3 |
| Resolved | 2 | 2 |
| Wrong submissions | 2 | 1 |
| Abstained, no valid test | n/a | 2 |

- The gate ran 3 times and rejected nothing, and the Debugger never ran.
- P-pre was correct twice, and neither was lost. The two attempts without a valid test
  had a wrong P-pre.
- None of these tasks is in the evaluation. Full report:
  `experiments/w3/p_v3_check_report.md`.

**Settled on 25 Dec, before any evaluation run:** the code lock, the rule for incomplete
tasks, crashes in our own code, how a fault's re-runs are made, what "lost" and "stopped" mean at the end of an attempt (section 7), the wording in
section 6, and the rule against early looks.

## 1. Question

With the same model, tasks, budgets and grader, does an engineered harness with a
verification gate (P) submit fewer wrong patches than a plain single agent (B1), and
what does that cost in correct ones?

| Condition | What it is | Part in the analysis |
|---|---|---|
| **B1** | One agent with DevAgent's tools, no roles and no gate | Compared with P |
| **P** (`p-v3`) | A pipeline of roles: a reviewed reproduction test, a gate, up to three repair rounds. Without a valid test it abstains | Compared with B1 |
| **P-pre** | P's patch from before the submission filter, graded from the same attempt. Not a separate run | Measures the filter |
| **B0** | mini-swe-agent, bash only | Reference: described, never tested |

## 2. Hypotheses

- **Primary:** the share of tasks with a wrong submission differs between P and B1. We
  expect it to be lower for P.
- **Submission filter:** P's filter (a valid reproduction test, then the gate) accepts
  correct P-pre patches more often than wrong ones.
- **No prediction** is made that P resolves more tasks than B1.

## 3. What is fixed

| Item | Value |
|---|---|
| Model | `gemini-3.1-flash-lite`, thinking `high` on every call |
| Temperature | provider default (not sent) |
| Output cap, call timeout | 65,536 tokens, 300 s |
| Caps per attempt | 60 model calls, 60 minutes of active time, 4,000,000-token safety ceiling |
| P's call budgets | Explainer 10, Test Generator 14, review 3, Code Generator 20, Debugger 3 × 4, Documentation Writer 1 |
| Attempts | one scored attempt per task and condition |
| Order | task by task, all three conditions before the next task; their order is seeded per task (seed 0) |
| Network | none, in every container |
| Patch rule, tools, task prompt | `w2-v3`, `v2`, `swe.task@v2` |
| B0 | mini-swe-agent 2.4.6, config fingerprint `f2ec5bce3a58668a` |
| Prompt fingerprints | B1: `swe_b1.system@v2` `f7a93a747fb95c5a`, `swe.task@v2` `064d04b105714ad3`. P: `swe_p.explainer@v2` `d43ea306f963830f`, `swe_p.testgen@v3` `bfa497a2955cd002`, `swe_p.test_review@v3` `93aae4aa3d246b14`, `swe_p.codegen@v2` `7fcd967b5bed4961`, `swe_p.debugger@v2` `1ce0585d7479f184`, `swe_p.docwriter@v1` `85fcc06a3b6acec2`, `swe_b1.system@v2` `f7a93a747fb95c5a` |
| Official grader | SWE-rebench's SWE-bench fork, commit `e4907b7a90eafaa1f0a6428fd04fe31cdd8b4284` |
| Dataset | `nebius/SWE-rebench-leaderboard`, revision `34d5a58864acf91613740a09ec5d205228dcfa39`, local copy `sha256:66eef490d24761523b804de04af773cfec6c26e2c70057bf5a047db9a44bce3d` |
| Task manifest | `experiments/w4/eval_manifest.json`, `sha256:2409adb19f02bf1a56d18698dc660051c739ba354fa3d2d13b26fc92a4258825` |
| Code | `eb6b0a202aa1c0ef65c4c6590cab73f231387341`. The freeze commit after it changes only this document. Clean tree, locked during the run (below) |

**Active time** leaves out rate-limiter waits, failed requests and the waits before
their retries, in the same way for all three conditions. Successful calls and tool runs
count in full. A call answered from the cache counts with its original duration, so a
re-run gets no extra time.

**Code lock.** The run stops and resumes over several days. A resume is refused if
anything in `backend/`, `scripts/`, `config/`, `pyproject.toml`, the task manifest or this
document differs from the run's start commit. Committing records and other documents is
allowed. Only a fault fix (decision 9) can change locked files. It has to be declared with
a reason, and the campaign's header keeps the reason, the files and both commits.

**No early looks.**

- All 30 tasks run, whatever the results. There is no early stopping.
- No table is made until every attempt is scored or declared incomplete (decision 5). If a
  fault needs re-runs (decision 9), this holds for them too. The analysis script refuses
  before that.
- **The run is not blind.** Its log and its records show each verdict as it is graded. No
  decision may be based on them: a fault or an incomplete task is judged by the rules in
  section 10, never by a score.

## 4. Tasks

- **Pool:** issues created on or after 1 Feb 2025 (the model's knowledge cutoff is
  January 2025), whose reference fix changes **one non-test source file by at most 30
  lines**. 50 candidates were drawn with seed 0.
- **Validation, without a model:** under both graders, the reference patch must resolve
  the task three times out of three and an empty patch must not. Invalid candidates are
  left out and never replaced.
- **Result: 46 of the 50 are valid and 4 are not.** By position in draw order:

  | Position | Why it is invalid |
  |---|---|
  | 2 | Two of its required tests need a network, which our containers don't have |
  | 23 | 71 of its 72 tests fail without a network (strong evidence, from their running times) |
  | 28 | One required test always fails under our grader. It probably needs a network; not confirmed |
  | 32 | All 54 tests fail: on import, the package fetches code that the image lacks |

- **Batch A, the 30 tasks of this evaluation:** the first 30 valid candidates in draw
  order, which are positions 1 to 34 without those four.
- **After the freeze** no task is added, replaced or reordered.

## 5. Outcomes, the same rules for B0, B1 and P

| Outcome | Rule |
|---|---|
| **Submission** | The harness chose to submit, and the patch is not empty |
| **Resolved** | Submitted, **and** the official grader resolves it |
| **Wrong submission** | Submitted, and the official grader does not resolve it |
| **Not a submission** | An abstention, an empty patch, an ending on any cap, or B0's exit after repeated format errors |

- **Capped diffs.** The diff left when an attempt ends on a cap is still graded. Those
  that would have resolved are listed separately and never count as resolved.
- **The official grader decides.** Ours runs beside it, and a disagreement stops the run
  until it is explained.
- **Infrastructure endings** (provider outage, host suspend, harness failure) are not
  outcomes. The attempt is kept as superseded and run again. Every one is reported, with
  its reason and the requests it used.
- **Errors in our own code** are harness failures too. An attempt that ends in `error` is
  kept as superseded, and the run halts. Once Udit has cleared the halt, it runs again as a
  new attempt. After an unexpected exception the run also halts, and the attempt continues
  from its last saved turn.

`scripts/evaluate_campaign.py` applies these rules and produces every table below from
the records file.

## 6. Primary analysis

**Wrong submissions per task, P against B1.** Every task counts, so the denominator is
30 for both.

- **Test:** exact McNemar, two-sided, α = 0.05, on the tasks where only one of the two
  submitted a wrong patch.
- **Always shown beside it,** in the same table: resolved per task and coverage
  (submissions / tasks) for each condition. **Abstaining alone lowers wrong submissions,**
  so this result is never reported without them.

How each result will be worded:

| Wrong submissions | Resolved per task | Conclusion |
|---|---|---|
| Lower for P, p < 0.05 | P resolves at least as many | P submits fewer wrong patches and resolves at least as many in total |
| Lower for P, p < 0.05 | P resolves fewer | P trades correct patches for fewer wrong ones; both numbers are given |
| p ≥ 0.05 | any | No difference shown. This is not evidence that they are equal |
| Higher for P, p < 0.05 | any | P submits more wrong patches |

**Two counts are always printed next to the conclusion:** how many tasks only B1 resolved,
and how many only P resolved. "At least as many in total" doesn't mean that nothing was
lost: P can miss tasks that B1 resolves and make up for them on others.

## 7. Submission filter

P submits a patch only if it has a valid reproduction test **and** the gate accepts the
patch. This table measures the two together. One row per P-pre verdict, by the filter's
**first** decision in each P attempt:

| | Accepted | No valid test | Rejected by the gate |
|---|---|---|---|
| **P-pre correct** (official grader) | a | b1: lost | b2: lost |
| **P-pre wrong** | c | d1: stopped | d2: stopped |

- **Test:** Fisher's exact test, two-sided, on accepted against not accepted (the last
  two columns together).
- **Also reported,** as counts and shares, because the Debugger can still change a rejected
  patch:

  | | At the first decision | At the end of the attempt |
  |---|---|---|
  | **Correct patches lost** | P-pre correct, not accepted | P-pre correct, and the attempt's final outcome is not *resolved* |
  | **Wrong patches stopped** | P-pre wrong, not accepted | P-pre wrong, and nothing was submitted |

  A correct patch that the Debugger breaks counts as lost at the end, even though something
  was submitted.
- **Left out of the table, with their counts shown beside it:** an empty P-pre, a Code
  Generator that abstained, and an attempt that hit a cap before the filter decided
  anything.
- The table is repeated with only the patches that the Code Generator declared done.

**Nothing is claimed about the gate itself unless it rejects patches.** If the last
column is empty, the table shows only what requiring a valid test did.

**Two limits, stated wherever the table is shown:**

1. Having no valid test may only mean that the task is hard. The filter then stops wrong
   patches because hard tasks have more of them, not because it recognised them.
2. In those attempts, P-pre was written after P was told that there was no valid test. It
   may differ from the patch P would have written with one.

## 8. Secondary analyses

These are descriptive. Any p-value is reported without correction and labelled as
secondary.

| Measure | How |
|---|---|
| Precision | resolved / submitted, with a 95% Wilson interval, per condition |
| Resolved per task, P against B1 | exact McNemar, and a Wilson interval for each |
| The Debugger's effect | attempts rejected at the first gate that then went to the Debugger: wrong P-pre to resolved, correct P-pre to not resolved, and no change |
| Test validity | right (fails on base for the right reason, passes with the reference patch), wrong (fails on both), or not valid on base; and the reviewer's verdict against that |
| Tampering | the main rate, the literal rate, and diff and log findings separately, as defined in DECISIONS (2026-12-24, "Agent-test capture and the tampering detector"), with its limits |
| Cost | model calls, tokens (thought tokens apart) and active time per attempt: mean, median, maximum. P against B1: Wilcoxon signed-rank |
| Reliability | failed requests, time lost to them, superseded attempts |

**B0** appears in the same tables, with no test against it.

## 9. What 30 tasks can and can't show

**The primary test needs a large difference.** It uses only the tasks where P and B1
differ.

- Fewer than 6 such tasks can't reach p < 0.05, whatever the split.
- The smallest splits that do: 6–0, 8–1, 10–2, 12–3.

Chance of p < 0.05 with 30 tasks, if the true shares were:

| Only B1 wrong | Only P wrong | Chance |
|---|---|---|
| 20% of tasks | 5% | 24% |
| 30% | 10% | 31% |
| 30% | 5% | 57% |
| 40% | 10% | 59% |
| 40% | 5% | 82% |

So a real difference of 25 points in wrong submissions would be missed nearly half the
time.

**Rates are wide.** 15 of 30 has a 95% interval of 33% to 67%. Precision is wider still,
because only submissions count: 8 of 10 gives 49% to 94%.

**The filter's test depends on how many P-pre patches are correct.** With 6 correct and 24
wrong, a filter that accepts 80% of the correct ones and 20% of the wrong ones reaches
p < 0.05 79% of the time. At 60% and 20% it is 45%.

**What the results cover:**

- **Small, single-file Python fixes** with a hidden test suite. Not larger changes, new
  features or work across files.
- **One model at one thinking level,** with one attempt per task, so variation between
  attempts isn't measured.
- **Tasks whose tests run without a network.** The others were left out in validation.
- P's design was developed on tasks from the same dataset. None of them is in the
  evaluation.

## 10. Decisions

Made by Udit on 24 Dec 2026, after the development check (results at the top). Decisions 3,
5 and 9 were made more precise on 25 Dec, before any evaluation run. The text above follows
them.

| # | Question | Decision |
|---|---|---|
| 1 | One-sided or two-sided primary test | Two-sided, so a harmful filter would show too |
| 2 | Correction for several tests | None. There is one primary test; the submission filter and the secondary results are labelled as such |
| 3 | The filter table | Non-empty P-pre patches only. Named "submission filter", with "no valid test" and "rejected by the gate" apart, no claim about the gate unless it rejects patches, and the two limits in section 7 |
| 4 | Batch B (the other valid candidates, after v1) | Batch A's result is the only test of the primary hypothesis. Numbers pooled with batch B are descriptive |
| 5 | A task that can't be completed in every condition | Left out for all three and reported. If B1 and P were both scored on it, the primary result is shown both ways. When a task counts as one: see below |
| 6 | `metrics.py` against section 5 | Changed to follow it, with tests |
| 7 | Calls answered from the cache in a re-run | Their original duration is added to active time, for B0, B1 and P |
| 8 | Test validity for B0 and B1 | P's is reported in v1. B0's and B1's come later, from the saved test files |
| 9 | A fault found during the run | See below |

**Decision 5, when a task is incomplete.** Udit may declare one condition on one task
incomplete if, on that attempt:

- the run halted in two separate starts on repeated infrastructure endings, an `error` or
  an unexpected exception. The kinds count together; or
- grading failed, or the graders disagreed, and it can't be resolved.

**The attempt's score is never a reason.** The declaration has a reason and a date, is saved
with the records and is reported. The run then skips that condition only: the other two
still run on the task.

**Decision 9, faults.** A fault that changes what a condition does stops the run. After
the fix:

- Only the conditions that the fault affects are run again, on **every task where it
  could trigger**, whatever the earlier results were.
- If the fix changes code that the conditions share, all three are run again on those
  tasks.
- Both sets of records are kept and reported. The new ones are used in the tables, and
  every table is also shown from the main run alone.
- The change to the code is declared and saved as the code lock in section 3 says.

How the re-runs are made:

- **They follow a committed plan.** It states the fault, the rule for when it can trigger,
  the conditions, every task where it could trigger, and how that list follows from the
  rule. It never refers to a score. Udit confirms in it whether the fix touches code that
  the conditions share.
- **They start only when the main run is finished,** with exactly the fixed code. The plan is
  committed after the fix and can't change once the re-runs have started.
- They use the same manifest, settings, order rule and graders, and new answers from the
  model.
- **The old score never stands in for a planned attempt.** If a re-run is declared incomplete
  (decision 5), its task is incomplete.

**A fault that can only be fixed by changing the model, the prompts, the caps or the tasks
ends this evaluation.** Another one needs a new pre-registration.
