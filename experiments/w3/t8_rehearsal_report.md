# T8 rehearsal: run report

**REHEARSAL: not a result.** One development task, run to test the machinery. Registered in
`docs/DECISIONS.md`, 2026-12-24, "Pre-registration: the T8 rehearsal". Times are IST on 25 Dec
2026. Tables: `t8_rehearsal_tables.md`.

## Outcome

- **Every criterion passes,** with one limit: whether anything was done by hand beyond the
  registered steps can't be read from the records.
- **WSL was shut down during two attempts, not one.** Udit ran `wsl --shutdown` both times:
  during P, as registered, and once more during B0, which was extra. Cron resumed both by
  itself. (Confirmed by Udit on 26 Dec. This report first said that the cause of the stop
  during P wasn't known.)
- **"Continues from its saved turns" was therefore tested, on P only.** B0's model turns were
  already over when it was stopped.

## What happened

| Time | Event |
|---|---|
| 15:50 | Cron starts the run. B1 runs and is scored, then P starts |
| about 15:53:30 | **WSL stops during P,** with 17 checkpoints saved. This is the registered shutdown, by Udit |
| 15:53:46 to 15:54:34 | WSL is up for under a minute and stops again. No run was active |
| 16:00:03 | Cron resumes P, after removing the container that the stop had left |
| 16:08:53 | P is scored. B0 starts |
| about 16:11:50 | **WSL stops during B0's grading.** This is the extra shutdown, also by Udit |
| 16:20:02 | Cron resumes B0, after removing the official grader's leftover container |
| 16:20:53 | Status `done`, 3 of 3 |
| 16:30:03 | Cron runs again and does nothing |

The times of the stops come from the WSL journal (last line of each boot). **What caused the
stop at 15:54 is not established.** No attempt was running then.

### What was left of B0 at the restart

- **Finished before the stop:** the attempt (submitted, last state saved at 16:09:55), and
  the grading of its uniform patch by both graders.
- **B0's native submission** differs from the uniform patch, so it is graded separately. Our
  grader was done. The official one had written its test output and its `report.json` at
  16:11:49 and was stopping its container.
- **Left:** that container's cleanup, collecting the verdict, and writing B0's record.
- **After the restart** the grading was repeated from the start, with no model call. The
  official grader reused its two reports. Both belong to complete test runs: 6 failed, 526
  passed and 2 skipped in each, with the end marker present.

A stop before the official grader has written its report wasn't tested.

## Criteria

| Criterion | Result | Evidence |
|---|---|---|
| Only this task is selected; hash and status are in the header and every record | **Pass** | One task in the header. Header and all 3 records: `sha256:21df4170…91fe563`, `rehearsal`, commit `14c3b0c`, clean tree |
| Cron and Docker are back, nothing done beyond the steps | **Pass, as far as the records show** | Cron started the run at 16:00:03 and 16:20:02, and containers ran each time. No code change, halt or declaration is recorded. The shutdown during B0 and the stop at 15:54 weren't in the plan |
| Cron resumes without help | **Pass** | Both resumes are in the cron log. The campaign's own files didn't stop them |
| The stopped attempt continues from its saved turns | **Pass on P. Not tested on B0** | P's exec log has `{"resume": 1}` after 17 saved checkpoints. 24 more follow, with new model calls: 40 in all, none from the cache. B0 has no resume marker |
| The finished attempt isn't repeated | **Pass** | One record each. B1 has 0 resumes and no call after 15:52:14 |
| No leftover container | **Pass** | Both commands print nothing |
| All scored, graders agree, status `done`, the next cron run does nothing | **Pass** | 3 of 3 scored, 0 disagreements. Cron at 16:30:03: "status is done; not running" |
| Identical replay, 0 provider calls | **Pass** | 3 of 3, 0 calls (`t8_rehearsal_records_replay.json`) |
| Requests match the ledger, apart from at most one | **Pass** | 71 in the records, 72 in the ledger. The extra one fits the call that the stop during P cut off |
| Tables complete and headed "REHEARSAL: not a result" | **Pass** | `t8_rehearsal_tables.md`, with P's test validity (1 of 1 measured) |

## Attempts

In the order they ran.

| Attempt | Ending | Model calls | Checkpoints | Resumes | Active time | Official | Ours |
|---|---|---|---|---|---|---|---|
| B1 | submitted | 17 | 17 | 0 | 37 s | not resolved | not resolved |
| P | submitted | 40 | 41 | 1 | 498 s | not resolved | not resolved |
| B0 | submitted | 14 | 15 | 0 | 59 s | not resolved | not resolved |

No provider error, no superseded attempt. A checkpoint is not the same as a model call: P and
B0 also save once or more without one.

P v3 isn't changed for anything these scores show.

# T8b: the second rehearsal

**REHEARSAL: not a result.** The same task and path, with the runner killed once in the middle
of each attempt. Registered in `docs/DECISIONS.md`, 2026-12-25, "Pre-registration: the second
rehearsal, T8b". Run from `f03ae43`. Tables: `t8b_rehearsal_tables.md`.

## Outcome

**Every criterion passes, for all three attempts.** All were killed before they finished, so
none is "not tested". No halt, no provider error, no superseded attempt. 95 requests in the
ledger, of the 180 calls allowed.

| Time | Event |
|---|---|
| 16:40:03 | Cron starts the run |
| 16:40:22 | **B1 killed** |
| 16:50:03 | Cron resumes B1. It is scored at 16:52:55, then P starts |
| 16:53:32 | **P killed** |
| 17:00:03 | Cron resumes P. It is scored at 17:06:32, then B0 starts |
| 17:06:45 | **B0 killed** |
| 17:10:04 | Cron resumes B0. Status `done` at 17:13:17 |
| 17:20:04 | Cron runs again and does nothing |

## Criteria for each killed attempt

"Before" is the copy that the kill script made of the attempt's files right after the kill.

| | B1 | P | B0 |
|---|---|---|---|
| Saved turns at the kill | 5 | 15 | 5 |
| Model calls: before, new after the resume, total | 5 + 18 = 23 | 14 + 37 = 51 | 5 + 13 = 18 |
| Active time: before, then at the end | 8.1 s, 59.7 s | 33.2 s, 298.9 s | 10.3 s, 46.4 s |
| Requests lost | 1 | 1 | 1 |
| Container left by the kill, `devagent-swe-…` | `429484a641fd` | `abe002cb42dd` | `70b29758f8d7` |
| Ending | submitted | abstained | submitted |
| Official and ours | both not resolved | both not resolved | both not resolved |

| Criterion | Result | Evidence |
|---|---|---|
| Continues from its last saved turn | **Pass**, 3 of 3 | The exec log up to `{"resume": 1}` equals the copy's, and the calls from before the kill are unchanged in the final state |
| New model calls after the resume | **Pass**, 3 of 3 | 18, 37 and 13, none from the cache. No request ID is shared with T8 |
| At most one turn lost | **Pass**, 3 of 3 | One each: the model call that was in progress |
| The caps still count what came before | **Pass**, 3 of 3 | The first save after each resume has one call more than at the kill, and a longer active time. Neither started again from zero |
| The kill's container is removed at the next start | **Pass**, 3 of 3 | The cron log names each one as removed, and the script saw it disappear |
| Scored, and the graders agree | **Pass**, 3 of 3 | 0 disagreements. P abstained, so its final patch is empty; the graders also agree on its patch from before the gate, and on B0's native submission |
| Identical replay, 0 provider calls | **Pass**, 3 of 3 | `t8b_rehearsal_records_replay.json` |

## Criteria for the run

| Criterion | Result | Evidence |
|---|---|---|
| Requests match, apart from at most one per kill | **Pass** | 92 in the records, 95 in the ledger (72 before the run, 167 after): one per kill |
| Status `done`, no container left | **Pass** | 3 of 3. Both `docker ps` commands print nothing |

Only the runner was killed: three processes, each matched by its whole command line, folder and
user. WSL and Docker stayed up throughout.

## Limits

- **Each kill came just after a save, during the next model call.** A SIGKILL while an agent's
  command runs, or during grading, wasn't tested here. T8's second stop did interrupt B0's
  grading.
- A cap wasn't reached, so only the counting towards it was tested.

P v3 isn't changed for anything these scores show.
