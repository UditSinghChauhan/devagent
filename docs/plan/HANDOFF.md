# Handoff: Week 4, 26 Dec 2026

For the next session on DevAgent v1. Read this first, then
[PREREGISTRATION.md](PREREGISTRATION.md), [PLAN_REVISION_5.md](PLAN_REVISION_5.md) and the
entries of [DECISIONS.md](../DECISIONS.md) from 24 to 26 Dec. Evaluation tasks are never named
here.

## 1. Current state

- **The evaluation is frozen, and Udit approved the main run on 26 Dec,** before any evaluation
  call. It runs from cron as `w4-eval-a`: section 3. `crontab -l` and the status file show
  whether it is on.
- **Branch:** `feat/w4-evaluation`, from `feat/w3-harness`. `main` is untouched.
- **Frozen on 26 Dec:** the manifest `experiments/w4/eval_manifest.json`
  (`sha256:2409adb1…258825`), the code at `eb6b0a2`, and `PREREGISTRATION.md`.
- **Batch A has 30 tasks,** batch B 16. Of the 50 candidates, 4 are invalid (positions 2, 23,
  28 and 32).
- **P v3 is frozen.** Its development check and both rehearsals, T8 and T8b, are reviewed and
  accepted. Reports: `experiments/w3/p_v3_check_report.md` and
  `experiments/w3/t8_rehearsal_report.md`.
- **Scope is closed.** Change code only for a fault that would break the run or make a result
  wrong. List anything else in section 7.

**Settings for B0, B1 and P:** `gemini-3.1-flash-lite`, thinking `high`, 65,536 output
tokens, 300 s per call, 60 calls, 60 minutes of active time.

## 2. Next steps

1. **The main run,** approved: section 3. About 3,057 requests over 7 days, or 3,400
   over 8 days with re-runs.
2. **After it:** `check_repro_tests.py`, `evaluate_campaign.py` and a replay of the records.
3. **Week 3 report** (`docs/plan/W3_REPORT.md`) and the draft PR. Don't merge it. While the run
   is on, work in a separate clone with its own virtual environment, no `.env` and no model calls.
4. **v1 report:** it must state that two evaluation candidates, the 14th in draw order (batch A)
   and the 35th (batch B), come from repositories that P v3's development check also used, with
   different issues. No task is shared. DECISIONS, 2026-12-26, "The main run is approved".

## 3. The main run

**Approved by Udit on 26 Dec 2026:** batch A, B0, B1 and P, 90 attempts, with exactly the cron
line below. Batch B and re-runs aren't part of it. Run everything here in Ubuntu, from
`/home/kaal21/Projects/DevAgent`.

### Start

1. The branch is pushed, `git status --short` prints nothing, and Docker Desktop is running.
2. Check the selection. It must print 30 tasks, `sha256:610677c6…06a733`, and the manifest
   `sha256:2409adb1…258825`:

   ```bash
   .venv/bin/python scripts/run_campaign.py --mode eval --name w4-eval-a --manifest experiments/w4/eval_manifest.json --batch A --conditions B0 B1 P --seed 0 --model gemini-3.1-flash-lite --records experiments/w4/eval_records.jsonl --check-only
   ```

3. Add this line with `crontab -e`:

   ```
   */10 * * * * cd /home/kaal21/Projects/DevAgent && .venv/bin/python scripts/campaign_cron.py --lock state/devagent/cron/w4-eval-a.lock --status-file state/devagent/campaigns/w4-eval-a.status -- --mode eval --name w4-eval-a --manifest experiments/w4/eval_manifest.json --batch A --conditions B0 B1 P --seed 0 --model gemini-3.1-flash-lite --records experiments/w4/eval_records.jsonl >> .cache/devagent/logs/cron-w4-eval-a.log 2>&1
   ```

### Progress

```bash
cat state/devagent/campaigns/w4-eval-a.status
grep 'cron:' .cache/devagent/logs/cron-w4-eval-a.log | tail -3
```

- **Don't read the rest of the log, or the records, to follow the run.** They show each verdict,
  and no decision may be based on one.
- The status file is written after each attempt, so there is none until the first one is
  scored. `done=12/90` counts scored attempts.

| `state=` | Meaning | What to do |
|---|---|---|
| `running` | Attempts are being made | Nothing |
| `waiting` | Quota, a provider outage, the network or Docker. `last_error` says which | Nothing, unless Docker Desktop is off. The daily quota returns at midnight Pacific, 13:30 IST |
| `halted` | Cron won't go on by itself | **Stop and ask Udit** |
| `done` | Every attempt is scored or declared incomplete | Remove the cron line |

If the log says `run_campaign exited 2` each time, the start was refused, for example over a
changed file. The status file doesn't show this.

### While it is on

- **Don't change** `backend/`, `scripts/`, `config/`, `pyproject.toml`, the manifest or
  `PREREGISTRATION.md`: the resume would be refused.
- **Leave no other uncommitted file in the repository:** it halts the run.
- **A commit while the runner is working halts the run too.** To commit records, or another
  document that isn't locked, stage it and use the run's own lock. If the runner is working,
  this does nothing:

  ```bash
  flock -n state/devagent/cron/w4-eval-a.lock git commit -m "..." || echo "not committed"
  ```

- Don't run the Docker tests, or the full test suite, on this machine: the load counts as active
  time for the agents. Use CI for the full suite.
- If `done=` hasn't moved for a day, stop and tell Udit. Fix nothing.

### Stop

```bash
crontab -l | grep -v w4-eval-a | crontab -
```

This removes the line, and an attempt that is running goes on. To end that one as well:

```bash
pkill -KILL -f '^\.venv/bin/python scripts/campaign_cron\.py --lock state/devagent/cron/w4-eval-a\.lock'
```

At most one model call is lost. The next start removes the container that is left and
continues from the last saved turn, as in T8b.

### Resume

- **After a stop:** add the same cron line again.
- **After a restart or `wsl --shutdown`:** open Ubuntu, leave the window open, and see that
  Docker Desktop is running. Cron does the rest.
- **After a halt:** only with Udit's approval. Then delete that one status file, nothing else in
  `state/`, and cron resumes:

  ```bash
  rm state/devagent/campaigns/w4-eval-a.status
  ```

- **A fault in the code, or a task that can't be completed:** DECISIONS, 2026-12-25, "Rules for
  the main run", "Crashes in the main run" and "Re-runs after a fault".

## 4. Evaluation files

In `experiments/w4/`, committed on 26 Dec. They name evaluation tasks.

| File | What it is |
|---|---|
| `eval_manifest.json` | the frozen manifest: batches A and B, built from the two below |
| `r5_pools_draft.json` | the 50 candidates in draw order, hash `sha256:b287f28f…c31303` |
| `r5_validation_report.json`, `.md` | the validation |

**Never delete `.cache` or `state/`.** They hold the response cache, the exec logs, the ledger and
the dataset copy.

## 5. Working rules

**Approval**

- No model run without Udit's approval. Only the main run `w4-eval-a` is approved now.
- A runner halt means stop and ask.
- Stop for review after each stage. Report changes, commit hashes, tests and
  decisions needed.
- No DNS changes, no changes to Windows settings, no Docker disk compaction.
- Don't restart T3 (the old validation), and don't investigate its three old
  evaluation tasks.

**Git**

- Work and push on the task branch only. Never push to or merge into `main`.
- Conventional Commits, with the configured Git identity. No Co-Authored-By or AI
  attribution.
- Never edit `paper/` or `experiments/pilot-*`. Keep every research artifact.
- Secrets only in `.env`.

**Evaluation integrity**

- No evaluation-task ID in the repository, in commits or in messages, except in files under
  `experiments/w4/`. A test checks the files. Write "the Nth evaluation candidate in draw order".
- The gold patch never reaches a prompt or a tool.
- The official grader is the authority.
- P v3 is frozen. Its one development check is done and accepted. Change only faults
  that break the approved design, never things that would merely raise the score.
  DECISIONS lists what counts as a fault.
- Not approved: a diff or whole-file tool for the agents, and parsing tool calls
  written as text.

**Quota and machine**

- 3.1: 450 requests per Pacific day, except registered dates. 3.5: 0.
- Campaigns run from a clean, committed and pushed tree. No repository edits while
  one runs.
- Pull and prune one image at a time. Keep the control images.
- WSL has 10 GB of memory. Don't run the validation and a campaign together.

## 6. Tests

```bash
.venv/bin/python -m pytest -q -m "not docker" backend/tests
.venv/bin/ruff check .
```

On 26 Dec all 2,530 non-Docker tests passed. On 25 Dec all 74 stored attempts that can be
replayed were identical, and of the 22 Docker tests 13 passed and 9 were skipped, because their
images aren't on this machine and the tests never pull. The suite takes several minutes. The
pipeline tests are the slow ones, so run the files side by side. Under heavy load a test with a
real-time limit can fail; run it alone before looking further.

The P v1 smoke run doesn't replay with today's code. The cause is known (DECISIONS,
2026-12-24).

**Never run the Docker tests while the validation or a campaign is running.** One of
them, `test_cleanup_removes_a_leftover_container`, removes every DevAgent container,
including the one in use.

## 7. For after v1

Found on 25 Dec, harmless to the run and its results, and not changed:

- A refusal (a changed file, a wrong manifest) exits with 2 and leaves the status file as it
  was, so cron tries again every time. No call is made.
- A kill in the instant between writing a superseded record and putting its checkpoint away
  would write that record twice. No score changes, but its requests would count twice.
- A kill in the instant between saving an attempt's state and writing the checkpoint line in its
  exec log would drop that turn's commands from the log. The score is right, but the attempt
  might not replay. Found by reading the code, not seen in a run.
