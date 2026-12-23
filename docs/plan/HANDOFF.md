# Handoff: Week 3, 23 Dec 2026 (evening IST)

For the next session on DevAgent v1. Read this first, then
[PLAN_REVISION_5.md](PLAN_REVISION_5.md) and the last five entries of
[DECISIONS.md](../DECISIONS.md). Evaluation tasks are never named here.

## 1. Current state

- **Branch:** `feat/w3-harness`, pushed. `main` is untouched. P v3 and the download
  retry are already in it, so the worktrees `DevAgent-pv3` and `DevAgent-retry` and
  their branches are no longer needed. They haven't been removed.
- **Evaluation model:** `gemini-3.1-flash-lite`. The B0 control passed its rule.
  3.5 was a harness check only and is back at 0 requests from 24 Dec.
- **Settings for B0, B1 and P:** thinking `high`, 65,536 output tokens, 300 s per
  call, 60 calls, 60 minutes of active time.

| B0 control (8 development tasks) | Resolved | Calls | Cap hits |
|---|---|---|---|
| 3.1 | 4 | 218 | 0 |
| 3.5 | 5 | 358 | 2 (calls) |

- **P v3** is built, tested and frozen except for faults (section 5). It hasn't made
  a model call yet.
- **Next model run:** P v3's one development check, on 24 Dec (Pacific). It is
  pre-registered (DECISIONS, 2026-12-24, with an amendment about P-pre).
  **Don't start it until Udit confirms that the amendment (Stage A) is reviewed.**

## 2. What is running

| What | Validation of the 50 evaluation candidates (no model calls) |
|---|---|
| Process | `scripts/validate_candidates.py`, detached from any session |
| Log | `.cache/devagent/logs/r5-eval-validation.log` |
| Report | `.cache/devagent/r5/r5_validation_report.json` and `.md`, rewritten after every task |

Nothing else is running. Both files name evaluation tasks. They are git-ignored and
stay out of the repository until the freeze.

It stops when Docker Desktop quits, WSL shuts down or the PC restarts, and it freezes
while the PC sleeps. On 23 Dec the PC was in standby from 16:58 to 20:08 IST. Keep
it plugged in, with the lid open.

All commands below run in an Ubuntu (WSL) shell:

```bash
cd /home/kaal21/Projects/DevAgent
```

**Progress:**

```bash
pgrep -af validate_candidates.py          # empty: not running
grep -c '^    valid' .cache/devagent/logs/r5-eval-validation.log
tail -3 .cache/devagent/logs/r5-eval-validation.log
```

**Pause** (the current task finishes first, which can take half an hour, so do it well
before 13:30 IST):

```bash
touch .cache/devagent/r5/r5_validation_report.pause
while pgrep -f validate_candidates.py >/dev/null; do sleep 5; done; echo paused
```

**Start or resume** (finished tasks are skipped). Run it only if `pgrep` shows
nothing:

```bash
rm -f .cache/devagent/r5/r5_validation_report.pause
setsid nohup .venv/bin/python -u scripts/validate_candidates.py \
  --pool evaluation --w3-validation \
  --pools-file .cache/devagent/r5/r5_pools_draft.json \
  --out .cache/devagent/r5/r5_validation_report.json --wait-hours 6 \
  >> .cache/devagent/logs/r5-eval-validation.log 2>&1 < /dev/null &
```

Always pass `--out`. The default would overwrite the old
`experiments/w3/validation_report.*`.

## 3. The P v3 check

**When:** 13:30 IST on 24 Dec to 13:30 IST on 25 Dec, which is 24 Dec Pacific.

**What:** B1 and P v3 on five development tasks, on 3.1, at most 480 requests that
day.

### Start

Only after Udit has confirmed the Stage A review.

1. Pause the validation (section 2), unless it has finished.
2. Check that the tree is clean and pushed. Both commands must print nothing:

   ```bash
   git status --porcelain
   git fetch -q && git diff --stat HEAD origin/feat/w3-harness
   ```

3. Start the check. The first line stops it on the wrong Pacific date:

   ```bash
   [ "$(TZ=America/Los_Angeles date +%F)" = 2026-12-24 ] && \
   setsid nohup .venv/bin/python -u scripts/run_campaign.py --mode dev \
     --name w3-p-v3-check --select w3-p-v3-check \
     --model gemini-3.1-flash-lite --conditions B1 P --seed 0 \
     --records experiments/w3/p_v3_check_records.jsonl \
     >> .cache/devagent/logs/p-v3-check.log 2>&1 < /dev/null &
   ```

**Watch it** (read-only):

```bash
tail -5 .cache/devagent/logs/p-v3-check.log
cat state/devagent/campaigns/w3-p-v3-check.status
```

Don't edit any repository file or commit while it runs.

### When it stops

The status file's `state` says what to do:

| State | Meaning | Do |
|---|---|---|
| `done` | all ten attempts are scored | go to "Report" |
| `waiting`, `daily call floor`, `ledger quota` or `server quota` | the day's quota is used up | on 25 Dec (Pacific, from 13:30 IST on 25 Dec), run the start command with the date changed to `2026-12-25`. The normal 450 applies |
| `waiting`, any other reason | DNS, Docker or a download failed | fix the cause, then run the same command. After 13:30 IST on 25 Dec, change the date as above |
| `halted` | something needs review | **stop and ask Udit. Never resume on your own** |

### Report

1. Run P's reproduction tests on base and with the gold patch, then the summary.
   Neither makes a model call. The first downloads the images again, one at a time.

   ```bash
   .venv/bin/python scripts/check_repro_tests.py \
     --records experiments/w3/p_v3_check_records.jsonl
   .venv/bin/python scripts/summarise_p_v3_check.py \
     --records experiments/w3/p_v3_check_records.jsonl \
     --out experiments/w3/p_v3_check_summary.md
   ```

2. List the files the Test Generator left besides its test (read-only, from the saved
   steps):

   ```bash
   .venv/bin/python - w3-p-v3-check <<'EOF'
   import sqlite3, sys
   from pathlib import Path
   sys.path.insert(0, "backend")
   from langgraph.checkpoint.sqlite import SqliteSaver
   from devagent.swe.patch import changed_paths

   for db in sorted(Path(".cache/devagent/campaigns", sys.argv[1], "pipeline").glob("*.sqlite")):
       saver = SqliteSaver(sqlite3.connect(f"file:{db}?mode=ro", uri=True, check_same_thread=False))
       saver.is_setup = True  # read-only: create no tables
       steps = [c.checkpoint["channel_values"].get("p")
                for c in saver.list({"configurable": {"thread_id": db.stem}})]
       after = [p for p in steps if p and any(r["role"] == "testgen" for r in p["finished_roles"])]
       if not after:
           print(db.stem, "the Test Generator did not finish")
           continue
       p = after[-1]  # newest first: the step where it finished
       test = p["repro"]["path"] if p["repro"] else None
       left = [f for f in changed_paths(p["snapshot"]) if f != test]
       print(db.stem, "test:", test, "| other files:", left or "none")
   EOF
   ```

   Where a test was handed over and other files are listed, check its validity label by
   hand: `check_repro_tests.py` copies only the test. Files that git ignores aren't
   listed; look for them in the attempt's `run` commands. Put the list and the result
   of each hand check in the report.
3. Commit and push the records, the campaign header, the official reports, the
   validity file and the summary.
4. Resume the validation (section 2).
5. Report each attempt's result, P-pre result, test validity against the gold patch,
   calls, time, thought tokens and cap hits. Then give the updated main-run
   projection. The summary has all of it, and lists P attempts that ended on a cap
   apart from submissions.

**The rule:** if P submits on 0 of 5 tasks, or ever submits without a valid test, stop
and report. Otherwise go on to the freeze steps, whatever the resolved count. The
summary prints the outcome.

## 4. Open items before the freeze

1. **Finish validating the 50 candidates.** At least 30 must be valid. If not, stop
   and report. Nothing is drawn to top it up.
2. **Look at every invalid candidate by hand.** The report gives the reasons. If the
   PC slept while a task ran, its failure may not be real. Report it and propose a
   re-run. So far there is one, the second in draw order: two of its required tests
   need a network, which our containers don't have. Udit accepted it as a network
   rejection.
3. **P v1 smoke run:** explain why it stopped replaying, and which commit caused it.
   It already diverged at fc11f52. DECISIONS, 2026-12-18, "Cache keying", has the
   first note.
4. **Update the main-run projection** from the check.
5. **Pre-registration of the evaluation:** `docs/plan/PREREGISTRATION.md` (Week 3
   brief, T9) isn't written yet.
6. **The brief's T6 to T8** (decided by Udit, 23 Dec):
   - **T6 capture and T7 (tampering detector), "Stage B":** only after Stage A is
     approved, in a separate worktree on `feat/w3-metrics`. Not merged into
     `feat/w3-harness` while the check runs.
   - **T8:** cut to one development task with B0, B1 and P, after the check and after
     Stage B is merged. It needs its own approval.
7. **The freeze itself:** commit the evaluation half of the manifest
   (`.cache/devagent/r5/r5_pools_draft.json`, hash `sha256:b287f28f…c31303`), and move
   the evaluation-ID test (`backend/tests/test_swe_candidates.py`) to the new list.
   That test still checks the old one, so until then check new files against the
   draft by hand.
8. **Week 3 report** (`docs/plan/W3_REPORT.md`) and the draft PR. Don't merge it.

`.cache/devagent/r5/r5_pools_draft.json` is the only copy of the evaluation list.
Don't delete `.cache`.

## 5. Working rules

**Approval**

- No model run without Udit's approval. The check above is approved, and nothing
  after it is.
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

- No evaluation-task ID in the repository, in commits or in messages, except in
  `experiments/w3/validation_report.*`, `experiments/w1/swe_pools_draft.json` and
  `experiments/w1/swe_stats.json`. Write "the Nth evaluation candidate in draw order".
- The gold patch never reaches a prompt or a tool.
- The official grader is the authority.
- P v3 gets one development check. After it, change only faults that break the
  approved design, never things that would merely raise the score. DECISIONS lists
  what counts as a fault.
- Not approved: a diff or whole-file tool for the agents, and parsing tool calls
  written as text.

**Quota and machine**

- 3.1: 450 requests per Pacific day, except registered dates (480 on 24 Dec). 3.5: 0.
- Campaigns run from a clean, committed and pushed tree. No repository edits while
  one runs.
- Pull and prune one image at a time. Keep the control images.
- WSL has 10 GB of memory. Don't run the validation and a campaign together.

## 6. Tests

```bash
.venv/bin/python -m pytest -q -m "not docker" backend/tests   # about 8 minutes
.venv/bin/ruff check .
```

On 23 Dec, all 2,258 non-Docker tests passed. Of the 21 Docker tests (`-m docker`),
12 passed and 9 were skipped, because their images aren't on disk and those tests
never download.

**Never run the Docker tests while the validation or a campaign is running.** One of
them, `test_cleanup_removes_a_leftover_container`, removes every DevAgent container,
including the one in use.
