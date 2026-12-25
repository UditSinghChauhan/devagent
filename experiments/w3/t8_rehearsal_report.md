# T8 rehearsal: run report

**REHEARSAL: not a result.** One development task, run to test the machinery. Registered in
`docs/DECISIONS.md`, 2026-12-24, "Pre-registration: the T8 rehearsal". Times are IST on 25 Dec
2026. Tables: `t8_rehearsal_tables.md`.

## Outcome

- **Every criterion passes,** with one limit: whether anything was done by hand beyond the
  registered steps can't be read from the records.
- **WSL stopped during two attempts, not one.** Udit reported one shutdown, during B0. The
  records show an earlier stop during P, which cron also resumed by itself.
- **"Continues from its saved turns" was therefore tested, on P only.** B0's model turns were
  already over when it was stopped.

## What happened

| Time | Event |
|---|---|
| 15:50 | Cron starts the run. B1 runs and is scored, then P starts |
| about 15:53:30 | **WSL stops during P,** with 17 checkpoints saved |
| 15:53:46 to 15:54:34 | WSL is up for under a minute and stops again. No run was active |
| 16:00:03 | Cron resumes P, after removing the container that the stop had left |
| 16:08:53 | P is scored. B0 starts |
| about 16:11:50 | **WSL stops during B0's grading.** This is the shutdown that Udit reported |
| 16:20:02 | Cron resumes B0, after removing the official grader's leftover container |
| 16:20:53 | Status `done`, 3 of 3 |
| 16:30:03 | Cron runs again and does nothing |

The times of the stops come from the WSL journal (last line of each boot). **What caused the
two stops at 15:53 and 15:54 is not established.**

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
| Cron and Docker are back, nothing done beyond the steps | **Pass, as far as the records show** | Cron started the run at 16:00:03 and 16:20:02, and containers ran each time. No code change, halt or declaration is recorded. The extra stops above are a deviation from the plan |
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
