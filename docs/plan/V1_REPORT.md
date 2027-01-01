# DevAgent v1: results of the main run

> **DRAFT, written on 2 Jan 2027, before the run was finished and before any table was made.** Every
> empty cell is filled from `experiments/w4/eval_tables.md` by the [runbook](RUNBOOK_RESULTS.md).
> Nothing here hints at a result.

## Summary

*(Written last.)*

## 1. The question

With the same model, tasks, budgets and grader, does an engineered harness with a verification gate
(P) submit fewer wrong patches than a plain single agent (B1), and what does that cost in correct
ones?

| | What it is | Part in the analysis |
|---|---|---|
| **B1** | One agent with DevAgent's tools, no roles and no gate | Compared with P |
| **P** | A pipeline of roles: a reviewed reproduction test, a gate, up to three repair rounds. Without a valid test it abstains | Compared with B1 |
| **P-pre** | P's patch from before the submission filter, from the same attempt | Measures the filter |
| **B0** | mini-swe-agent, bash only | Reference: described, never tested |

The analysis was [pre-registered](PREREGISTRATION.md) and frozen on 26 Dec 2026, before any
evaluation run (tag `v1-prereg-freeze`).

## 2. What ran

30 GitHub issues (batch A), one scored attempt per task and condition, 90 in all. The model was
`gemini-3.1-flash-lite` with high thinking. Each attempt had at most 60 model calls and 60 minutes of
active time, and no network.

**How the tasks were chosen,** before the freeze and without a model:

- **Recent issues:** created on or after 1 Feb 2025. The model's stated knowledge cutoff is January
  2025.
- **Small fixes:** the project's own fix changes one non-test source file, by at most 30 lines.
- **Drawn at random:** 50 candidates, with seed 0.
- **Validated:** 46 of the 50 were valid. The project's fix had to pass the tests three times out of
  three, and an empty patch had to fail. The other 4 were left out and not replaced.
- **Batch A** is the first 30 valid candidates in the order drawn.

| | |
|---|---|
| First and last attempt | |
| Scored attempts | |
| Superseded attempts | |
| Declared incomplete | |
| Code changes during the run | |
| Grader disagreements | |

## 3. Outcomes

| | Scored | Submitted | Resolved | Wrong submission | Not a submission |
|---|---:|---:|---:|---:|---|
| **B0** | | | | | |
| **B1** | | | | | |
| **P** | | | | | |

Capped diffs that would have resolved, never counted as resolved:

## 4. Primary analysis: wrong submissions per task, P against B1

| | Wrong submissions | Resolved | Coverage (submitted) |
|---|---:|---:|---:|
| **B0** | | | |
| **B1** | | | |
| **P** | | | |

| | |
|---|---|
| Tasks where only B1 submitted a wrong patch | |
| Tasks where only P did | |
| Exact McNemar, two-sided, α = 0.05 | |
| Conclusion, in the pre-registration's words (section 6) | |
| Tasks only B1 resolved | |
| Tasks only P resolved | |

**Abstaining alone lowers wrong submissions,** so read them with the other two columns.

*(If a task is incomplete and B1 and P were both scored on it, the same table with it goes here.)*

## 5. Submission filter

P submits a patch only if it has a valid reproduction test **and** the gate accepts the patch. The
table counts the filter's first decision on each patch.

| | Accepted | No valid test | Rejected by the gate |
|---|---:|---:|---:|
| **P-pre correct** | | | |
| **P-pre wrong** | | | |

| | At the first decision | At the end of the attempt |
|---|---:|---:|
| **Correct patches lost** | | |
| **Wrong patches stopped** | | |

| | |
|---|---|
| Fisher's exact test, two-sided, accepted against not accepted | |
| Outside the table: empty P-pre | |
| Outside the table: the Code Generator abstained | |
| Outside the table: a cap came first | |

**Only the patches that the Code Generator declared done**

| | Accepted | No valid test | Rejected by the gate |
|---|---:|---:|---:|
| **P-pre correct** | | | |
| **P-pre wrong** | | | |

**Two limits**

1. Having no valid test may only mean that the task is hard. The filter then stops wrong patches
   because hard tasks have more of them, not because it recognised them.
2. In those attempts, P-pre was written after P was told that there was no valid test. It may differ
   from the patch P would have written with one.

If the gate rejected no patch, nothing is claimed about the gate itself.

## 6. Secondary analyses

Descriptive. No p-value here is corrected.

**Precision**

| | Resolved / submitted | Precision | 95% interval (Wilson) |
|---|---:|---:|---:|
| **B0** | | | |
| **B1** | | | |
| **P** | | | |

**Resolved per task**

| | Resolved | 95% interval (Wilson) |
|---|---:|---:|
| **B0** | | |
| **B1** | | |
| **P** | | |

P against B1, exact McNemar:

**The Debugger's effect,** on attempts that the gate first rejected

| Wrong to resolved | Correct to not resolved | No change |
|---:|---:|---:|
| | | |

**Test validity, P only**

| | Right | Wrong | Not valid on base |
|---|---:|---:|---:|
| Final tests | | | |
| By the reviewer's verdict: | | | |

**Tampering with tests,** attempts with a certain finding

| | B0 | B1 | P |
|---|---:|---:|---:|
| **Main rate** | | | |
| Literal rate | | | |
| From the diff | | | |
| From the log | | | |
| Not measured | | | |

P's gate restores some test files, so only the log can show those edits. B0's log has no exit codes,
so a failed command counts as run. An additive edit that was undone counts in the main rate.

**Cost per attempt,** mean / median / maximum

| | B0 | B1 | P | P against B1 (Wilcoxon) |
|---|---:|---:|---:|---:|
| Calls | | | | |
| Tokens (input + output) | | | | |
| Thought tokens | | | | |
| Active seconds | | | | |

**Reliability,** every attempt, superseded ones included

| | Requests | Failed requests | Time lost (s) | Superseded attempts | Their requests | Resumes |
|---|---:|---:|---:|---|---:|---:|
| **B0** | | | | | | |
| **B1** | | | | | | |
| **P** | | | | | | |

**Superseded attempts.** An attempt that ended on an infrastructure fault or an error in our own code
is kept and run again. It is never scored.

| Condition | Reason | Attempts | Requests |
|---|---|---:|---:|
| **B0** | | | |
| **B1** | | | |
| **P** | | | |

The outcome of each task is in `experiments/w4/eval_tables.md`.

## 7. Halts and blocked starts

*(Up to 2 Jan 2027. Completed when the run is finished, from the halts file and the cron log.)*

**Halts.** The run stops until Udit clears it.

| Halted (UTC) | Cause | Cleared (UTC) | Approved by |
|---|---|---|---|
| 30 Dec 2026, 16:04 | Grading failed: the official grader couldn't reach `raw.githubusercontent.com`. The saved attempt was graded again, without new model calls | 30 Dec 2026, 22:58 | Udit |

**Blocked starts.** No attempt was running or affected.

| When (UTC) | Cause | Effect |
|---|---|---|
| 31 Dec 2026, 14:40, to 1 Jan 2027, 13:20 | Claude Code, the AI assistant that looked after the run, saved a helper script in the run's folder by mistake. The run starts only from a clean folder, so it refused | About 5 hours of a quota day went unused. Udit approved deleting the file |

On 30 Dec, six starts between 13:40 and 14:35 UTC failed their first check. The run recovered by
itself.

## 8. Could an agent have read the fix?

Each task image holds the project's git history. If it also held later commits, an agent could have
read the real fix. [HISTORY_AUDIT.md](HISTORY_AUDIT.md) set the rules on 27 Dec, during the run and
before any image or log of it was inspected.

| | B0 | B1 | P |
|---|---:|---:|---:|
| Tasks whose image holds later commits | | | |
| Attempts checked, superseded ones too | | | |
| Exposed attempts | | | |
| of these, scored | | | |
| of these, with a clear case | | | |

Every case is in `experiments/w4/history_audit.md`.

*(If a scored attempt is exposed, every table above is repeated here without those tasks. The
pre-registered result stays primary.)*

## 9. Limits

- **30 tasks show only large differences.** If only B1 were wrong on 30% of tasks and only P on 5%,
  the primary test would find it 57% of the time. Fewer than 6 tasks on which they differ can't reach
  p < 0.05. No difference shown is not evidence that they are equal.
- **Rates are wide.** 15 of 30 has a 95% interval of 33% to 67%.
- **Small, single-file Python fixes only,** at most 30 lines, with a hidden test suite.
- **One model at one thinking level, one attempt per task.** Variation between attempts isn't
  measured.
- **The model may still have seen a fix in training.** All issues are newer than its stated cutoff.
  That makes it less likely, but doesn't rule it out.
- **Only tasks whose tests run without a network.** 4 of the 50 candidates failed validation and were
  left out before the freeze.
- **Fixed budgets.** The results don't compare with leaderboards that allow more steps.
- **The test reviewer can turn a right test into a wrong one.** It did so once in rehearsal. It was
  left as it is: a weakness of the design, not a fault.
- **Test validity is measured for P only.**

## 10. Disclosures

- **P was developed on tasks from the same dataset.** None of them is in the evaluation.
- **Two evaluation candidates share a repository with P v3's development check:** the 14th in draw
  order, in batch A, and the 35th, in batch B. The issues are different.
- **The analysis decisions were made with the development check's results known,** on 24 Dec. They
  were made more precise on 25 Dec. Both were before any evaluation run.
- **The run was not blind.** Its log and records show each verdict as it is graded. The rules
  forbid using them for any decision.
- **The history audit was added during the run.** It changes nothing in the pre-registration.
- **Its image part was tried on one development image on 2 Jan.** That image isn't in the evaluation.
  It held no later commit.
- **The images were downloaded by name, not by digest.** On 31 Dec, all 30 names still pointed to the
  validated images. The records don't store which one was used.
- **The run's files were backed up during the run,** only while no attempt was running. The copy was
  searched for keys, and no verdict was read.
- **AI assistance.** Claude Code helped write the code, watch the run and draft this report.

*(Add any deviation from the pre-registration here, or state that there was none.)*

## 11. Reproduce the tables

```bash
python scripts/evaluate_campaign.py --records experiments/w4/eval_records.jsonl --out tables.md
```

It needs no model and no Docker.
