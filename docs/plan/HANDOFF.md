# Handoff: Week 3, 25 Dec 2026

For the next session on DevAgent v1. Read this first, then
[PREREGISTRATION.md](PREREGISTRATION.md), [PLAN_REVISION_5.md](PLAN_REVISION_5.md) and the
entries of [DECISIONS.md](../DECISIONS.md) from 24 and 25 Dec. Evaluation tasks are never named
here.

## 1. Current state

- **Branch:** `feat/w3-harness`. `feat/w3-metrics` is merged into it. `main` is
  untouched.
- **P v3's development check is done, reviewed and accepted.** P v3 is frozen. Report:
  `experiments/w3/p_v3_check_report.md`.
- **Pre-registration:** all nine decisions are made, and the rules for the main run were
  added on 25 Dec. It is a draft until the freeze.
- **Crashes and re-runs are handled** (DECISIONS, 2026-12-25, the last two entries). A crash
  halts the run instead of repeating every hour, and a fault's re-runs have a mode of their
  own. Nothing is open before the freeze.
- **Scope is closed.** Until the freeze, change code only for a fault that would break the run
  or make a result wrong. List anything else in section 6.
- **Validation of the 50 evaluation candidates:** finished. 46 are valid and 4 invalid
  (positions 2, 23, 28 and 32). Batch A has 30 tasks and batch B 16.
- **Both rehearsals, T8 and T8b, are done.** Every criterion passed, T8's as far as its records
  show. Every condition was stopped in the middle of an attempt and resumed by cron. Report:
  `experiments/w3/t8_rehearsal_report.md`. The crontab is empty again.
- **Nothing is running, and no model run is approved.**

**Settings for B0, B1 and P:** `gemini-3.1-flash-lite`, thinking `high`, 65,536 output
tokens, 300 s per call, 60 calls, 60 minutes of active time.

## 2. Next steps

1. **The rehearsals are reviewed and accepted.** In T8, Udit ran `wsl --shutdown` twice: at
   about 15:53 during P, as registered, and once more during B0. What stopped WSL at 15:54 is
   not established; no attempt was running. After `wsl --shutdown` or a restart, Ubuntu has to
   be opened again and Docker Desktop has to be running, or cron can't resume.
2. **The freeze,** if approved: build the manifest with `--status frozen
   --freeze-in-repository` (section 3), commit it, fill in the `<...>` values of
   `PREREGISTRATION.md`, and move the evaluation-ID test
   (`backend/tests/test_swe_candidates.py`) to the new list. That test still checks the
   old one, so until then check new files against the draft by hand.
3. **The main run,** if approved: about 3,057 requests over 7 days, or 3,400 over 8 days
   with re-runs. It must pass `--conditions B0 B1 P`; anything else is refused. Once it has
   started, don't change `backend/`, `scripts/`, `config/`, `pyproject.toml`, the manifest
   or `PREREGISTRATION.md`: the resume would be refused. Don't leave any other uncommitted
   file in the repository either: it halts the run. If a fault is found, follow DECISIONS,
   2026-12-25, "Re-runs after a fault".
4. **Week 3 report** (`docs/plan/W3_REPORT.md`) and the draft PR. Don't merge it.

## 3. Evaluation files

All in `.cache/devagent/r5/`, git-ignored, and they name evaluation tasks. They stay out
of the repository until the freeze. **Don't delete `.cache`:** these are the only copies.

| File | What it is |
|---|---|
| `r5_pools_draft.json` | the 50 candidates in draw order, hash `sha256:b287f28f…c31303` |
| `r5_validation_report.json`, `.md` | the validation |
| `r5_eval_manifest.json` | batches A and B, built from the two above |

Build the manifest again, and check what batch A selects without starting anything:

```bash
cd /home/kaal21/Projects/DevAgent
.venv/bin/python scripts/build_eval_manifest.py \
  --pools-file .cache/devagent/r5/r5_pools_draft.json \
  --validation .cache/devagent/r5/r5_validation_report.json \
  --out .cache/devagent/r5/r5_eval_manifest.json --status frozen
.venv/bin/python scripts/run_campaign.py --mode eval --name eval-check \
  --manifest .cache/devagent/r5/r5_eval_manifest.json --batch A \
  --conditions B0 B1 P --records experiments/w4/eval_records.jsonl --check-only
```

## 4. Working rules

**Approval**

- No model run without Udit's approval. Nothing is approved now, the freeze included.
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

## 5. Tests

```bash
.venv/bin/python -m pytest -q -m "not docker" backend/tests
.venv/bin/ruff check .
```

On 25 Dec all 2,529 non-Docker tests passed, and all 74 stored attempts that can be
replayed were identical. Of the 22 Docker tests, 13 passed and 9 were skipped, because their
images aren't on this machine and the tests never pull. The suite takes several minutes. The pipeline tests are the slow ones, so run
the files side by side. Under heavy load a test with a real-time limit can fail; run it
alone before looking further.

The P v1 smoke run doesn't replay with today's code. The cause is known (DECISIONS,
2026-12-24).

**Never run the Docker tests while the validation or a campaign is running.** One of
them, `test_cleanup_removes_a_leftover_container`, removes every DevAgent container,
including the one in use.

## 6. For after v1

Found on 25 Dec, harmless to the run and its results, and not changed:

- A refusal (a changed file, a wrong manifest) exits with 2 and leaves the status file as it
  was, so cron tries again every hour. No call is made.
- A kill in the instant between writing a superseded record and putting its checkpoint away
  would write that record twice. No score changes, but its requests would count twice.
- A kill in the instant between saving an attempt's state and writing the checkpoint line in its
  exec log would drop that turn's commands from the log. The score is right, but the attempt
  might not replay. Found by reading the code, not seen in a run.
