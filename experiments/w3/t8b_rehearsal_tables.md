# REHEARSAL: not a result

`t8b-rehearsal` on `gemini-3.1-flash-lite`, 1 tasks. Manifest `sha256:21df4170f1856ad74f43655ee779b10aa0d9ce6f4936e7d8a5c3630b391fe563`, batch A. Rules: `docs/plan/PREREGISTRATION.md`.

Code: f03ae43. Grader disagreements: 0.

## Outcomes

|  | Scored | Submitted | Resolved | Wrong submission | Not a submission |
|---|---|---|---|---|---|
| **B0** | 1 | 1 | 0 | 1 | none |
| **B1** | 1 | 1 | 0 | 1 | none |
| **P** | 1 | 0 | 0 | 0 | abstained 1 |

Capped diffs that would have resolved (never counted): none.

## Primary analysis: wrong submissions per task, P against B1

|  | Wrong submissions | Resolved | Coverage (submitted) |
|---|---|---|---|
| **B1** | 1 of 1 | 0 of 1 | 1 of 1 (100%) |
| **P** | 0 of 1 | 0 of 1 | 0 of 1 (0%) |

- Only B1 wrong: 1; only P wrong: 0. Exact McNemar, two-sided: p = 1.000.
- **No difference shown. This is not evidence that they are equal.** Only B1 resolved: 0 tasks; only P resolved: 0 tasks.
- Abstaining alone lowers wrong submissions, so read them with the other two columns.

## Submission filter

What P did first with its patch from before the filter (P-pre). A patch passes only with a valid reproduction test and the gate's approval.

|  | Accepted | No valid test | Rejected by the gate |
|---|---|---|---|
| **P-pre correct** | 0 | 0 | 0 |
| **P-pre wrong** | 0 | 0 | 1 |

- Correct patches lost: 0 of 0 at the first decision; at the end, 0 of 0 did not end as resolved.
- Wrong patches stopped: 1 of 1 (100%) at the first decision; at the end, 1 of 1 (100%) were followed by no submission.
- Fisher's exact test, two-sided, accepted against not accepted (both columns): p = n/a.
- Outside the table: 0 empty, 0 where the Code Generator abstained, 0 ended by a cap first.

**Limits.** Having no valid test may only mean that the task is hard, not that the filter saw a wrong patch. And P-pre in those attempts was written after P was told that there was no valid test, so it may differ from the patch P would have written with one.

### Only the patches that the Code Generator declared done

|  | Accepted | No valid test | Rejected by the gate |
|---|---|---|---|
| **P-pre correct** | 0 | 0 | 0 |
| **P-pre wrong** | 0 | 0 | 0 |

- Correct patches lost: 0 of 0 at the first decision; at the end, 0 of 0 did not end as resolved.
- Wrong patches stopped: 0 of 0 at the first decision; at the end, 0 of 0 were followed by no submission.
- Fisher's exact test, two-sided, accepted against not accepted (both columns): p = n/a.
- Outside the table: 0 empty, 0 where the Code Generator abstained, 0 ended by a cap first.

## Precision

Secondary and descriptive from here on. No p-value is corrected.

|  | Resolved / submitted | Precision | 95% interval (Wilson) |
|---|---|---|---|
| **B0** | 0 / 1 | 0% | 0% to 79% |
| **B1** | 0 / 1 | 0% | 0% to 79% |
| **P** | 0 / 0 | n/a | n/a |

## Resolved per task

|  | Resolved | 95% interval (Wilson) |
|---|---|---|
| **B0** | 0 of 1 (0%) | 0% to 79% |
| **B1** | 0 of 1 (0%) | 0% to 79% |
| **P** | 0 of 1 (0%) | 0% to 79% |

Only P resolved: 0; only B1: 0. Exact McNemar: p = n/a.

## The Debugger's effect

1 attempts went from a first rejection to the Debugger: 0 from wrong to resolved, 0 from correct to not resolved, 1 unchanged.

## Test validity (P only)

- Final tests: wrong 1.
- Reviewer's outcome `revised`: right -> wrong 1.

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
| Calls | 18.0 / 18.0 / 18 | 23.0 / 23.0 / 23 | 51.0 / 51.0 / 51 | p = 1.000 |
| Tokens (input + output) | 186,482.0 / 186,482.0 / 186,482 | 481,965.0 / 481,965.0 / 481,965 | 738,311.0 / 738,311.0 / 738,311 | p = 1.000 |
| Thought tokens | 2,746.0 / 2,746.0 / 2,746 | 2,802.0 / 2,802.0 / 2,802 | 18,422.0 / 18,422.0 / 18,422 | p = 1.000 |
| Active seconds | 46.4 / 46.4 / 46 | 59.7 / 59.7 / 60 | 298.9 / 298.9 / 299 | p = 1.000 |

## Reliability

Every attempt, superseded ones included.

|  | Requests | Failed requests | Time lost (s) | Superseded attempts | Their requests | Resumes |
|---|---|---|---|---|---|---|
| **B0** | 18 | 0 | 0.0 | none | 0 | 1 |
| **B1** | 23 | 0 | 0.0 | none | 0 | 1 |
| **P** | 51 | 0 | 0.0 | none | 0 | 1 |

## Per task

| Task | B0 | B1 | P |
|---|---|---|---|
| `koxudaxi__datamodel-code-generator-3071` | wrong submission | wrong submission | abstained |
