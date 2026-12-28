# Replay viewer

A static site (React, Vite, TypeScript, Monaco) that shows what DevAgent did on one issue, for a
reader with 60 seconds. It replays saved records: no backend, no live runs. The site is in `web/`. It
isn't deployed yet.

## Data

```
python scripts/export_viewer.py --records experiments/w3/p_v3_check_records.jsonl \
    --dataset-dir state/devagent/datasets
cd web && npm ci && npm run dev
```

The first command writes `experiments/<week>/viewer/`: one `index.json`, and one `attempts/<attempt_id>.json` per
final attempt, loaded when it is opened. The build copies the folder to `web/public/data/`. **Git
ignores that copy and must keep doing so,** because evaluation tasks may only be named under `experiments/w4/`.

- Fields are copied by an allowlist. A host path or a request ID in any value stops the export.
- The records are read from the last commit that changed them, so the same records give the same bytes.
- **The issue's text** comes from the local copy of the pinned dataset, whose hash must be the one in the
  records. It is public text, so it is the one field that may hold a path.
- **Evaluation records are refused** until every attempt is scored or declared incomplete. A campaign
  with re-runs after a fault is refused too, until the export applies the re-run plan.

**Every file has** `schema`, `kind` (`development` or `evaluation`), `label`, and `source` (`records`,
`sha256`, `commit`, `dataset`).

| `index.json` | |
|---|---|
| `campaign`, `model`, `conditions` | |
| `attempts[]` | `file`, `attempt_id`, `task_id`, `repo`, `condition`, `outcome`, `issue_title`, `calls`, `active_seconds` |
| `not_shown` | how many attempts were `superseded` or `unfinished` |
| `declared_incomplete[]` | `task_id`, `condition`, `reason` |

| `attempts/<attempt_id>.json` | |
|---|---|
| `attempt_id`, `task_id`, `repo`, `issue`, `condition`, `model`, `thinking_level`, `started_at` | |
| `outcome` | `resolved`, `wrong_submission`, `abstained`, `capped`, `empty_patch` or `format_error_exit` |
| `abstain_reason`, `cap_hit`, `capped_would_resolve` | a capped attempt is never `resolved`, even if its diff would have been |
| `usage` | `calls`, `call_cap`, `tokens` (`input`, `output`, `thought`), `active_seconds` |
| `patch` | `diff`, `files`, `left_out_files` (test files the agent wrote, which are not graded) |
| `graders` | `official`, `ours`, `agree`, and `hidden_tests`: passed and failed, for `target` and `regression` tests |
| `timeline[]` | one stage per role: `role`, `round`, `status`, `calls`, `budget`, `tokens`, `steps[]` |
| `timeline[].steps[]` | `tool`, `arguments`, `ok`, `exit_code`, `error`, `seconds`. B0's have only the tool and its command |
| `pipeline` | P only, else `null`: `reproduction` (`test`, `review`), `gate_runs[]`, `debug_rounds`, `patch_before_filter`, `summary` |

Outcomes follow the [pre-registration](PREREGISTRATION.md), section 5.

## Pages

**Overview**

1. The question: with the same model, does a harness with a verification gate submit fewer wrong
   patches than a plain agent?
2. The three harnesses, B0, B1 and P, in one sentence each.
3. The attempts, with filters by outcome, and how many superseded ones aren't shown. The first
   export has B1 and P only, and the page says so.

**Attempt,** in this order:

1. **The outcome** in plain words, such as "Submitted a wrong patch" or "Abstained: no valid test",
   then the issue, and the whole attempt as one line: a tick per model call and a barrier for the gate.
2. **The timeline** by role, with every command and edit. B0 and B1 have one stage.
3. **P's reproduction test,** the review of it, and each gate run. The test's exit code on the base
   commit and at the gate shows the flip from failing to passing.
4. **The diff.** If P held a patch back, that patch is shown and labelled "not submitted".
5. **Both graders' verdicts** and the hidden-test counts.
6. **Calls, tokens and active time.**

A footer links to the source records at their commit.

**Development data** shows its label, "Development run, not a result", at the top of both pages. It
gets no success rate, no totals per harness and no comparison between harnesses.

## The diff in Monaco

Monaco compares two whole texts, but the records hold only the patch's hunks. For each file the site
builds both sides from the hunks: context and removed lines on the left, context and added lines on
the right. Line numbers come from the hunk headers. Where lines are missing, both sides show the
same line, such as "# ⋯ 547 unchanged lines not shown". A new file has an empty left side. If a diff can't be parsed, it is shown
as plain text.

## What isn't shown

- **Command outputs aren't included.** The records keep only their length and exit code. The page says
  this above the timeline.
- **No link to the issue.** Neither the records nor the dataset have one. The title is the first line of
  the issue's text.
- **The model's reasoning and messages** aren't in the records. Only their token counts are.
- **In the records, but left out:** the test output from the base commit and the gate, the names of the
  hidden tests, the Explainer's code excerpts, provider errors and retries, and tampering findings.
- **In a file beside the records:** whether P's test also passes with the reference fix.
