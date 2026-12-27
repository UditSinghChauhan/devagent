# P v3's development check: run report

Beside `p_v3_check_summary.md`, which has the results per attempt, the rule's outcome and
the projection. Times are IST on 24 Dec 2026. Development tasks only: five tasks can't
show that one condition is better.

## Outcome

- **Rule: go on to the freeze steps.** P submitted on 3 of 5 tasks, each time with a valid
  test.
- **No fault on the pre-registered list** (checked below). P v3 is unchanged.

## Halts and resumes

| What | When | Why |
|---|---|---|
| Start | 13:42:16 | |
| Halt | 14:12:04 | `repeated infrastructure endings`: P on PSyclone and its two re-runs all ended on HTTP 503 "high demand" |
| Resume | 16:15:08 | Approved by Udit. Same tree (`de0965f`), command and settings |
| Done | 17:21:39 | 10 of 10 scored |

The two further resumes that Udit allowed weren't needed.

## Every attempt and its requests

Requests = new calls + failed requests. Calls answered from the cache use none.

| Attempt | Time | Ending | New calls | From cache | Failed | Requests | Active time | Of it, failed requests |
|---|---|---|---|---|---|---|---|---|
| `PennyLaneAI__pennylane-7671__B1__1` | 13:42:27–13:45:27 | submitted | 17 | 0 | 1 | 18 | 118 s | 5 s |
| `PennyLaneAI__pennylane-7671__P__1` | 13:45:27–13:58:09 | submitted | 29 | 0 | 7 | 36 | 714 s (a) | 475 s |
| `stfc__PSyclone-3000__P__1` | 14:00:41–14:07:12 | superseded (503) | 20 | 0 | 13 | 33 | – | – |
| `stfc__PSyclone-3000__P__2` | 14:07:12–14:09:51 | superseded (503) | 2 | 18 | 5 | 7 | – | – |
| `stfc__PSyclone-3000__P__3` | 14:09:51–14:12:04 | superseded (503) | 10 | 18 | 6 | 16 | – | – |
| `stfc__PSyclone-3000__P__4` | 16:15:16–16:17:39 | abstained | 20 | 23 | 1 | 21 | 91 s (c) | 9 s |
| `stfc__PSyclone-3000__B1__1` | 16:17:39–16:31:48 | call cap | 60 | 0 | 1 | 61 | 570 s (b) | 300 s |
| `openai__openai-agents-python-2144__B1__1` | 16:35:47–16:40:58 | submitted | 27 | 0 | 0 | 27 | 229 s | 0 s |
| `openai__openai-agents-python-2144__P__1` | 16:40:58–16:46:07 | abstained | 42 | 0 | 0 | 42 | 204 s | 0 s |
| `django-guardian__django-guardian-904__B1__1` | 16:49:17–16:55:06 | submitted | 29 | 0 | 5 | 34 | 271 s | 56 s |
| `django-guardian__django-guardian-904__P__1` | 16:55:06–17:07:34 | submitted | 31 | 0 | 1 | 32 | 699 s | 301 s |
| `tobymao__sqlglot-6389__P__1` | 17:07:44–17:13:41 | submitted | 35 | 0 | 0 | 35 | 316 s | 0 s |
| `tobymao__sqlglot-6389__B1__1` | 17:13:41–17:21:38 | submitted | 32 | 0 | 1 | 33 | 383 s | 301 s |

- **Total: 395 requests of 480**, the same as the ledger. The three superseded attempts
  used 56 of them.
- **"Of it, failed requests"** is time lost to failed requests and the waits before their
  retries. This check ran on the code that still counts it as active time. No attempt
  ended on the time cap.

**Active times to read with care:**

- **(a)** Stage B's targeted tests and a trial of its detector ran on the same PC from
  13:48:10 to 13:50:55.
- **(b)** Targeted tests ran from 16:28:02 until after this attempt ended.
- **(c)** 23 of its 43 calls came from the cache, so its time is too low.
- B1 on PennyLane overlapped only with the creation of a git worktree (13:43:24).
- The full test suite never overlapped an attempt. It first ran at 14:12:44, after the
  halt.

## Pre-registered faults

| Fault | Found | Evidence |
|---|---|---|
| Submitted without a valid, reviewed test, or without passing the gate | No | All 3 submissions: test *right*, review `keep`, gate passed |
| A base failure classified against rule 2 | No | The 3 tests handed over fail on base for the reason in the issue, and pass with the gold patch. In the other 2 attempts the Test Generator used its 14 calls without handing a test over, so nothing was classified |
| The reviewer saw more than the issue and the test | No | Its saved input is the test alone, beside the issue |
| A missing review record or P-pre | No | 3 reviews for 3 tests; P-pre in all 5 attempts |
| A budget or cap not enforced, or `high` not applied | No | No role over its budget; `high` applied on all 413 calls |
| A crash in DevAgent's own code | No | No traceback in the log |

The two graders agreed on every attempt. All 10 scored attempts replay identically, with no
model calls.

## Files the Test Generator left besides its test

| Task | Test handed over | Other files |
|---|---|---|
| PennyLane | `tests/test_simplify_bug.py` | none |
| django-guardian | `guardian/testapp/tests/test_issue_repro.py` | none |
| sqlglot | `tests/test_mysql_named_pk.py` | none |
| openai-agents | none | `tests/test_litellm_reasoning_forwarding.py` |
| PSyclone (`P__4`) | none | `tests/` and `src/psyclone/tests/`, each with `test_pure_subroutine_definition_use_chains.py` |

- **No label needed a hand check:** no attempt has both a handed-over test and other files.
  The Test Generator's commands in the first three created no git-ignored files either.
- **P attempts that ended on a cap:** none.

## What P did differently from B1

- **Wrong submissions:** P 1, B1 2. **Resolved:** 2 each, on the same two tasks.
- **Held back:** P's patches on openai-agents and PSyclone were wrong and weren't
  submitted. Both were stopped by having no valid test, not by the gate rejecting a patch.
  The gate ran 3 times and passed each time, and the Debugger never ran.
- **A valid test didn't prevent P's wrong submission** (sqlglot). The test passes with
  both P's patch and the gold patch, but a hidden test still fails with P's.

## Projection for the main run

The summary gives 101.9 requests per task and 3,057 for 30 tasks, 7 days at 450 a day. That
leaves out superseded attempts. If they cost as much as they did here (56 requests over 5
tasks), it is about 113 per task and 3,400 in total: **8 days**.
