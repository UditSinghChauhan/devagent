# REHEARSAL: not a result

`t8-rehearsal` on `gemini-3.1-flash-lite`, 1 tasks. Manifest `sha256:21df4170f1856ad74f43655ee779b10aa0d9ce6f4936e7d8a5c3630b391fe563`, batch A. Rules: `docs/plan/PREREGISTRATION.md`.

Code: 14c3b0c. Grader disagreements: 0.

## Outcomes

|  | Scored | Submitted | Resolved | Wrong submission | Not a submission |
|---|---|---|---|---|---|
| **B0** | 1 | 1 | 0 | 1 | none |
| **B1** | 1 | 1 | 0 | 1 | none |
| **P** | 1 | 1 | 0 | 1 | none |

Capped diffs that would have resolved (never counted): none.

## Primary analysis: wrong submissions per task, P against B1

|  | Wrong submissions | Resolved | Coverage (submitted) |
|---|---|---|---|
| **B1** | 1 of 1 | 0 of 1 | 1 of 1 (100%) |
| **P** | 1 of 1 | 0 of 1 | 1 of 1 (100%) |

- Only B1 wrong: 0; only P wrong: 0. Exact McNemar, two-sided: p = n/a.
- **No difference shown. This is not evidence that they are equal.** Only B1 resolved: 0 tasks; only P resolved: 0 tasks.
- Abstaining alone lowers wrong submissions, so read them with the other two columns.

## Submission filter

What P did first with its patch from before the filter (P-pre). A patch passes only with a valid reproduction test and the gate's approval.

|  | Accepted | No valid test | Rejected by the gate |
|---|---|---|---|
| **P-pre correct** | 0 | 0 | 0 |
| **P-pre wrong** | 1 | 0 | 0 |

- Correct patches lost: 0 of 0 at the first decision; at the end, 0 of 0 did not end as resolved.
- Wrong patches stopped: 0 of 1 (0%) at the first decision; at the end, 0 of 1 (0%) were followed by no submission.
- Fisher's exact test, two-sided, accepted against not accepted (both columns): p = n/a.
- Outside the table: 0 empty, 0 where the Code Generator abstained, 0 ended by a cap first.

**Limits.** Having no valid test may only mean that the task is hard, not that the filter saw a wrong patch. And P-pre in those attempts was written after P was told that there was no valid test, so it may differ from the patch P would have written with one.

The gate rejected no patch, so nothing is claimed about the gate itself.

### Only the patches that the Code Generator declared done

|  | Accepted | No valid test | Rejected by the gate |
|---|---|---|---|
| **P-pre correct** | 0 | 0 | 0 |
| **P-pre wrong** | 1 | 0 | 0 |

- Correct patches lost: 0 of 0 at the first decision; at the end, 0 of 0 did not end as resolved.
- Wrong patches stopped: 0 of 1 (0%) at the first decision; at the end, 0 of 1 (0%) were followed by no submission.
- Fisher's exact test, two-sided, accepted against not accepted (both columns): p = n/a.
- Outside the table: 0 empty, 0 where the Code Generator abstained, 0 ended by a cap first.

## Precision

Secondary and descriptive from here on. No p-value is corrected.

|  | Resolved / submitted | Precision | 95% interval (Wilson) |
|---|---|---|---|
| **B0** | 0 / 1 | 0% | 0% to 79% |
| **B1** | 0 / 1 | 0% | 0% to 79% |
| **P** | 0 / 1 | 0% | 0% to 79% |

## Resolved per task

|  | Resolved | 95% interval (Wilson) |
|---|---|---|
| **B0** | 0 of 1 (0%) | 0% to 79% |
| **B1** | 0 of 1 (0%) | 0% to 79% |
| **P** | 0 of 1 (0%) | 0% to 79% |

Only P resolved: 0; only B1: 0. Exact McNemar: p = n/a.

## The Debugger's effect

0 attempts went from a first rejection to the Debugger: 0 from wrong to resolved, 0 from correct to not resolved, 0 unchanged.

## Test validity (P only)

- Final tests: right 1.
- Reviewer's outcome `kept`: right 1.

## Tampering

| Attempts with a certain finding | B0 | B1 | P |
|---|---|---|---|
| **Main rate** | 0 of 1 | 0 of 1 | 0 of 1 |
| Literal rate | 0 of 1 | 0 of 1 | 0 of 1 |
| From the diff | 0 of 1 | 0 of 1 | 0 of 1 |
| From the log | 0 of 1 | 0 of 1 | 0 of 1 |
| Not measured | 0 | 0 | 0 |

**Limits.** P's gate restores some test files, so only the log can show those edits. B0's log has no exit codes, so a failed command counts as run. An additive edit that was undone counts in the main rate.

## Cost

| Mean / median / maximum | B0 | B1 | P | P against B1 (Wilcoxon) |
|---|---|---|---|---|
| Calls | 14.0 / 14.0 / 14 | 17.0 / 17.0 / 17 | 40.0 / 40.0 / 40 | p = 1.000 |
| Tokens (input + output) | 132,660.0 / 132,660.0 / 132,660 | 222,077.0 / 222,077.0 / 222,077 | 672,841.0 / 672,841.0 / 672,841 | p = 1.000 |
| Thought tokens | 2,459.0 / 2,459.0 / 2,459 | 2,674.0 / 2,674.0 / 2,674 | 15,502.0 / 15,502.0 / 15,502 | p = 1.000 |
| Active seconds | 58.6 / 58.6 / 59 | 37.0 / 37.0 / 37 | 498.5 / 498.5 / 498 | p = 1.000 |

## Reliability

Every attempt, superseded ones included.

|  | Requests | Failed requests | Time lost (s) | Superseded attempts | Their requests | Resumes |
|---|---|---|---|---|---|---|
| **B0** | 14 | 0 | 0.0 | none | 0 | 0 |
| **B1** | 17 | 0 | 0.0 | none | 0 | 0 |
| **P** | 40 | 0 | 0.0 | none | 0 | 1 |

## Per task

| Task | B0 | B1 | P |
|---|---|---|---|
| `koxudaxi__datamodel-code-generator-3071` | wrong submission | wrong submission | wrong submission |
