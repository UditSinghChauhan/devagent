# Pre-registration: B0, B1 and P on 30 fresh GitHub issues

> **DRAFT, 24 Dec 2026. Not approved and not frozen.** Choices still open are in
> section 10. Values in `<angle brackets>` are filled in at the freeze.
>
> **Written while P v3's development check was running.** Four of its ten attempts had
> been scored by then, and the outcomes of the first three had been seen. No result of
> that check is used here, and none may be used to change the analysis.

## 1. Question

With the same model, tasks, budgets and grader, does an engineered harness with a
verification gate (P) submit fewer wrong patches than a plain single agent (B1), and
what does that cost in correct ones?

| Condition | What it is | Part in the analysis |
|---|---|---|
| **B1** | One agent with DevAgent's tools, no roles and no gate | Compared with P |
| **P** (`p-v3`) | A pipeline of roles: a reviewed reproduction test, a gate, up to three repair rounds. Without a valid test it abstains | Compared with B1 |
| **P-pre** | P's patch from before the gate, graded from the same attempt. Not a separate run | Measures the gate |
| **B0** | mini-swe-agent, bash only | Reference: described, never tested |

## 2. Hypotheses

- **Primary:** the share of tasks with a wrong submission differs between P and B1. We
  expect it to be lower for P.
- **Gate signal:** the first gate accepts correct P-pre patches more often than wrong
  ones.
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
| B0 | mini-swe-agent 2.4.6, config fingerprint `<b0-config>` |
| Prompt fingerprints | B1 `<b1-prompts>`, P `<p-prompts>` |
| Official grader | SWE-rebench's SWE-bench fork, `<grader-commit>` |
| Dataset | `nebius/SWE-rebench-leaderboard`, revision `<dataset-revision>`, local copy `<dataset-sha256>` |
| Task manifest | `<manifest-hash>` |
| Code | `<git-revision>`, clean tree |

**Active time** leaves out rate-limiter waits, failed requests and the waits before
their retries, in the same way for all three conditions. Successful calls and tool runs
count in full (see decision 7 for calls answered from the cache).

## 4. Tasks

- **Pool:** issues created on or after 1 Feb 2025 (the model's knowledge cutoff is
  January 2025), whose reference fix changes **one non-test source file by at most 30
  lines**. 50 candidates were drawn with seed 0.
- **Validation, without a model:** under both graders, the reference patch must resolve
  the task three times out of three and an empty patch must not. Invalid candidates are
  left out and never replaced.
- **Batch A, the 30 tasks of this evaluation:** the first 30 valid candidates in draw
  order.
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
| Lower for P, p < 0.05 | P resolves at least as many | P submits fewer wrong patches, with no loss seen in this sample |
| Lower for P, p < 0.05 | P resolves fewer | P trades correct patches for fewer wrong ones; both numbers are given |
| p ≥ 0.05 | any | No difference shown. This is not evidence that they are equal |
| Higher for P, p < 0.05 | any | P submits more wrong patches |

"No loss seen" is not a claim that nothing was lost: 30 tasks can't show that.

## 7. Gate signal

One row per P attempt, from the **first** gate decision:

| | Accepted at the first gate | Not accepted |
|---|---|---|
| **P-pre correct** (official grader) | a | b: correct patches lost |
| **P-pre wrong** | c | d: wrong patches stopped |

- **No valid test counts as not accepted.**
- **Test:** Fisher's exact test, two-sided.
- **Also reported:** b and d as counts and shares, first at the first gate and then at
  the end of the attempt. The Debugger can still turn a rejected patch into a submission.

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

**The gate test depends on how many P-pre patches are correct.** With 6 correct and 24
wrong, a gate that accepts 80% of the correct ones and 20% of the wrong ones reaches
p < 0.05 79% of the time. At 60% and 20% it is 45%.

**What the results cover:**

- **Small, single-file Python fixes** with a hidden test suite. Not larger changes, new
  features or work across files.
- **One model at one thinking level,** with one attempt per task, so variation between
  attempts isn't measured.
- **Tasks whose tests run without a network.** The others were left out in validation.
- P's design was developed on tasks from the same dataset. None of them is in the
  evaluation.

## 10. Decisions needed

Each has a proposal. The text above follows the proposals.

1. **Two-sided or one-sided primary test?** Proposed: two-sided, so a harmful gate would
   show too.
2. **Correction for several tests?** Proposed: none. There is one primary test, and the
   gate signal and secondary results are labelled as such.
3. **Which attempts go in the gate table?** Proposed: those with a non-empty P-pre. An
   empty one is always "wrong" and "not accepted", so it would make the gate look better
   than it is. Empty ones are counted separately, and the table is repeated with only the
   patches that the Code Generator declared done.
4. **Batch B** (the remaining valid candidates, after v1). The plan pools it with batch A
   in the final report. Proposed: batch A's result stands as the only test of the
   primary hypothesis, and the pooled numbers are descriptive, because a second test on
   overlapping data raises the false-positive rate.
5. **A task that can't be completed in every condition,** such as one whose image
   disappears. Proposed: leave it out for all three, report it, and show the primary
   result both ways if B1 and P were both scored.
6. **`metrics.py` doesn't follow section 5 yet.** It counts a resolved capped diff as
   resolved, counts an empty submission as a submission, and has no per-task test of
   wrong submissions and no Fisher test. Proposed: change it, with tests, before the
   freeze.
7. **Calls answered from the cache in a re-run.** After an infrastructure ending, the
   re-run gets the earlier answers in almost no time, so its active time is too low and
   its time cap is looser. The original durations are in the records. Proposed: add them
   to the active time, for all three conditions.
8. **Test validity for B0 and B1.** Their tests are saved, but running them isn't built.
   Proposed: report validity for P in v1, and for B0 and B1 later from the saved files.
9. **Faults found during the run.** Proposed: a fault that changes what a condition does
   stops the run. After the fix, all three conditions are run again on every affected
   task, and both sets of records are kept.
