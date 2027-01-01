# Replay viewer

A static site (React, Vite, TypeScript, Monaco) that shows what DevAgent did on one issue, for a
reader with 60 seconds. It replays saved records: no backend, no live runs. The site is in `web/`. It
isn't deployed yet.

**To deploy it,** enable GitHub Pages with GitHub Actions as its source, then run `pages.yml` by hand.
It refuses any ref but `main`, and builds from a clean checkout.

## Data

```
python scripts/export_viewer.py --records experiments/w3/p_v3_check_records.jsonl \
    --dataset-dir state/devagent/datasets
cd web && npm ci && npm run dev
```

The first command writes `experiments/<week>/viewer/`: one `index.json`, and one `attempts/<attempt_id>.json` per
final attempt, loaded when it is opened. The build copies each folder to `web/public/data/`. **Git
ignores that copy and must keep doing so,** because evaluation tasks may only be named under `experiments/w4/`.

- Fields are copied by an allowlist. A host path in one of our own fields stops the export. So does a
  request ID, or the home folder of the PC that ran the campaign, in any field.
- **Another host path in text the agent wrote,** such as `ls /home/dev`, can be innocent. The export
  lists every such place and stops. Read them, then use `--allow-agent-paths` to go on.
- **Whether P's test was right** comes from `<records stem>_repro_validity.json`, if it is there.
- The records and the files beside them are read from the last commit that changed any of them, so the same records give the same bytes.
- **The issue's text** comes from the local copy of the pinned dataset, whose hash must be the one in the
  records. It is public text, so it is the one field that may hold a path.
- **Evaluation records are refused** until every attempt is scored or declared incomplete. A campaign
  with re-runs after a fault is refused too, until the export applies the re-run plan.

**The site serves two sets,** each in its folder of `data/`:

| Set | From | When |
|---|---|---|
| `evaluation` | `experiments/w4/viewer/`, and for the result `eval_tables.json` and `eval_tables_without_exposed.json` beside it | as soon as all are committed. It is then the page that opens first |
| `development` | `experiments/w3/viewer/` | always, under its label |

The build stops if one of these files is missing, if the tables are of another campaign or a rehearsal,
if the check without exposed issues was made beside other tables, or if a set is mislabelled. Nothing else
has to change to publish the evaluation.

**To see it before then,** `npm run build:invented` makes `dist-invented/`, with an invented evaluation
that is labelled as such (`web/src/invented.ts`). It is never deployed.

**Every file has** `schema`, `kind` (`development` or `evaluation`), `label`, and `source` (`records`,
`sha256`, `commit`, `dataset`, and `validity`: that file and its hash, or `null`).

| `index.json` | |
|---|---|
| `campaign`, `model`, `conditions` | |
| `attempts[]` | `file`, `attempt_id`, `task_id`, `repo`, `fix_url`, `condition`, `outcome`, `issue_title`, `calls`, `active_seconds` |
| `not_shown` | how many attempts were `superseded` or `unfinished` |
| `declared_incomplete[]` | `task_id`, `condition`, `reason` |

| `attempts/<attempt_id>.json` | |
|---|---|
| `attempt_id`, `task_id`, `repo`, `fix_url`, `issue`, `condition`, `model`, `thinking_level`, `started_at` | |
| `outcome` | `resolved`, `wrong_submission`, `abstained`, `capped`, `empty_patch` or `format_error_exit` |
| `abstain_reason`, `cap_hit`, `capped_would_resolve` | a capped attempt is never `resolved`, even if its diff would have been |
| `usage` | `calls`, `call_cap`, `tokens` (`input`, `output`, `thought`), `active_seconds` |
| `patch` | `diff`, `files`, `left_out_files` (test files the agent wrote, which are not graded) |
| `graders` | `official`, `ours`, `agree`, and `hidden_tests`: passed and failed, for `target` and `regression` tests |
| `timeline[]` | one stage per role: `role`, `round`, `status`, `calls`, `budget`, `tokens`, `steps[]` |
| `timeline[].steps[]` | `tool`, `arguments`, `ok`, `exit_code`, `error`, `seconds`. B0's have only the tool and its command |
| `pipeline` | P only, else `null`: `reproduction` (`test`, `review`), `gate_runs[]`, `debug_rounds`, `patch_before_filter`, `summary` |
| `pipeline.reproduction.test` | with `base_output` (what it printed on the base commit) and `validity`: `right`, `wrong`, `not_valid_on_base`, or `null` if not measured. `review` has the same for a test it replaced |
| `pipeline.gate_runs[].output` | what the reproduction test printed. An output is cut to its last 60 lines, and its first line then says so |
| `tampering` | `kinds`, `findings[]`, `unread_commands`. **`null` means not checked,** never "nothing found" |

`fix_url` is the project's own fix. SWE-rebench numbers a task by the pull request that fixed it.

Outcomes follow the [pre-registration](PREREGISTRATION.md), section 5.

## Pages

| Address | |
|---|---|
| `#/` | the evaluation, or the development replays until there is one |
| `#/evaluation`, `#/development` | one set |
| `#/attempt/<attempt_id>` | one attempt, of either set. These addresses never change |

**Overview of the evaluation**

1. The question, then the result: the pre-registered conclusion, and for each harness the wrong
   patches, the fixed issues and the patches submitted, always together and with the number of issues.
   B0 is marked as a reference. **Every number is read from `eval_tables.json`. The browser works out
   none.** A link leads to the report.
2. Under it, what the [git history audit](HISTORY_AUDIT.md) found. If no scored attempt was exposed, one
   sentence. Otherwise the number of issues left out, and the same three columns without them.
3. The three harnesses.
4. One row per issue, with the attempts of B0, B1 and P side by side. Their names stay in view while
   the rows scroll. A filter keeps whole rows.

**Overview of the development replays**

1. The question: with the same model, does a harness with a verification gate submit fewer wrong
   patches than a plain agent?
2. The three harnesses, B0, B1 and P, in one sentence each.
3. The attempts, with filters by outcome, and how many superseded ones aren't shown. The first
   export has B1 and P only, and the page says so.

**Attempt,** in this order:

1. **The outcome** in plain words, such as "Submitted a wrong patch" or "Abstained: no valid test",
   then the issue, and the whole attempt as one line: a tick per model call and a barrier for the gate.
2. **The timeline** by role, with every command and edit. A step that the tool layer refused reads
   "Tried to run", with the reason. B0 and B1 have one stage. B0's records have no exit codes, and the
   page says so. The command that ends B0's attempt reads "Submitted with".
3. **P's reproduction test,** the review of it, and each gate run. The test's exit code on the base
   commit and at the gate shows the flip from failing to passing. What it
   printed can be opened, and the page says whether the test was right.
4. **The diff.** If P held a patch back, that patch is shown and labelled "not submitted".
5. **Both graders' verdicts** and the hidden-test counts.
6. **Tampering findings,** or "Not checked".
7. **Calls, tokens and active time.**

A footer links to the source records at their commit, and to the dataset and its licence, CC BY 4.0.

**Development data** shows its label, "Development run, not a result", at the top of both pages. It
gets no success rate, no totals per harness and no comparison between harnesses.

## The diff

**Below 820 px** the diff is plain text in one column, with + and - marks, and Monaco is never loaded.
**On wider screens** Monaco loads when the diff comes near the viewport.

Monaco compares two whole texts, but the records hold only the patch's hunks. For each file the site
builds both sides from the hunks: context and removed lines on the left, context and added lines on
the right. Line numbers come from the hunk headers. Where lines are missing, both sides show the
same line, such as "# ⋯ 547 unchanged lines not shown". A new file has an empty left side. If a diff can't be parsed, it is shown
as plain text.

## What isn't shown

- **What the commands printed,** except for the reproduction test. The records keep only the length and
  exit code. The page says this above the timeline.
- **No link to the issue.** Neither the records nor the dataset have one. The title is the first line of
  the issue's text.
- **The model's reasoning and messages** aren't in the records. Only their token counts are.
- **In the records, but left out:** the names of the hidden tests, the Explainer's code
  excerpts, and provider errors and retries.

## Tests

`npm test` runs the unit tests. After `npm run build:invented`, `E2E_SITE=evaluation npm run e2e` tests the
site with an evaluation in it, and `E2E_SITE=attempts npm run e2e` opens every attempt of the evaluation: the
real ones if `dist/` has them, otherwise the invented ones. `npm run build && npm run e2e` opens the overview and every attempt in a
browser at 390 px and 1280 px, and at 320 px for the layout: no sideways scroll, no colliding labels, no accessibility fault found by
axe, and Monaco only where it belongs. CI runs all three, and keeps the screenshots.
