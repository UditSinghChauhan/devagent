# Runbook: from `state=done` to the final tables and the site

For whoever finishes the main run, `w4-eval-a`. Do the steps in order. The rules are in the
[pre-registration](PREREGISTRATION.md) and the [history audit plan](HISTORY_AUDIT.md).

**Before you start**

- Udit approves starting, every push and every merge. No step calls a model.
- **The tables come last.** Until step 8, open no record and print no verdict.
- **If a step stops, don't repair it by hand.** Report the message and ask.
- Evaluation tasks are named only under `experiments/w4/`, never in a commit, a pull request or a
  message.
- Steps 5 and 6 need Docker. Don't run them together, and run no Docker tests beside them.

**Two folders.** The run's checkout stays on the frozen code, in case a fault needs re-runs. After
step 3 it is only read. Everything else happens in the separate clone. Set these in every new shell:

```bash
RUN=/home/kaal21/Projects/DevAgent
CLONE=/home/kaal21/Projects/DevAgent-w3-report
BACKUPS=/mnt/c/Users/udits/DevAgent-backups
REC=experiments/w4/eval_records.jsonl
```

| Step | Time | Basis |
|---|---|---|
| 1. Remove the cron line | 1 min | |
| 2. Back up | 5 min | 4 min measured, at 74 of 90 attempts |
| 3. Commit the records | 5 min | |
| 4. Prepare the clone | 5 min | |
| 5. Test validity | 2 to 3 h | estimate: 104 min of downloads, plus the tests |
| 6. Audit, image part | about 2 h | estimate: 104 min of downloads, plus seconds to minutes per image |
| 7. Audit, log part | minutes | 2 s for 3 attempts |
| 8. Tables | 1 min | 9 s for 3 attempts |
| 9. Viewer export | 1 min | 4 s for 3 attempts |
| 10. Browser test of all attempts | 10 min | 4 min for 90 invented attempts |
| 11. Udit reads six attempts | 30 min | estimate |

The 104 minutes are what validation needed to download all 30 images. Steps 5 and 6 each download
them, because together they take 184 GB and C: has 111 GB free.

## 1. Remove the cron line

**Needs:** `state=done done=90/90`. A task that was declared incomplete lowers the first number.

```bash
cat $RUN/state/devagent/campaigns/w4-eval-a.status
mkdir -p $BACKUPS && crontab -l > $BACKUPS/crontab-before.txt
grep -v -- '--name w4-eval-a ' $BACKUPS/crontab-before.txt | crontab -
```

**Check:** `crontab -l | grep -c w4-eval-a` prints 0, and `diff $BACKUPS/crontab-before.txt
<(crontab -l)` shows that one line only. `docker ps -q --filter label=devagent=1 | wc -l` prints 0.

**Stop and ask if** the state isn't `done`, more than one line differs, or a container is left.

## 2. Back up

**Needs:** step 1, and about 1 GB free on C:.

```bash
cd $CLONE && .venv/bin/python scripts/backup_campaign.py --checkout $RUN --name w4-eval-a \
  --records $REC --out $BACKUPS
```

It reads the archive back, compares every file with its source and searches for keys.

**Check:** it exits with 0 and prints `state: done`, the size and the sha256. `env_values_checked`
is above 0. On Windows, `Get-FileHash` gives the same sha256. `key_shapes` may show `{'aws': 4}`: that
is the example key from AWS's documentation, in the public dataset.

**Stop and ask if** it finds a value from `.env`, or any other key shape.

## 3. Commit the records

**Needs:** step 2, and Udit's approval to commit and push. This is the only step that changes the
run's checkout.

```bash
cd $RUN && git status --porcelain
git add experiments/w4 && git diff --cached --stat | tail -1
git commit -m "test(swe): record the main run, w4-eval-a" && git push origin feat/w4-evaluation
```

**Check before committing:** the status lists only these, all in `experiments/w4/`:
`eval_records.jsonl`, `eval_records_campaign.json`, `eval_records_halts.jsonl`,
`eval_records_official_reports/`, and `eval_records_incomplete.json` if a task was declared
incomplete.

**Check after:** `git status --porcelain` is empty, and `git log origin/feat/w4-evaluation -1` shows
the commit.

**Stop and ask if** any other file is listed, or a file for a re-run plan exists.

## 4. Prepare the clone

**Needs:** step 3.

```bash
cd $CLONE && git status --porcelain && git fetch origin
git switch -c feat/w5-results --no-track origin/feat/w4-evaluation && git merge --no-edit origin/main
git diff --stat v1-prereg-freeze HEAD -- backend/devagent config pyproject.toml \
  scripts/evaluate_campaign.py scripts/check_repro_tests.py docs/plan/PREREGISTRATION.md
```

**Check:** the merge has no conflict. **The last command prints nothing:** the analysis is the frozen
code. `git diff --quiet origin/feat/w4-evaluation HEAD -- experiments/w4 && echo same` prints `same`.

**Stop and ask if** there is a conflict or any difference.

## 5. Test validity

Was each of P's reproduction tests right? Each runs on the base commit and with the reference patch.

**Needs:** step 4, Docker, a network and 20 GB free.

```bash
cd $CLONE && nohup .venv/bin/python scripts/check_repro_tests.py --records $REC \
  --dataset-dir $RUN/state/devagent/datasets > .cache/devagent/validity.log 2>&1 &
```

**Check:** the log's last line is the path of `eval_records_repro_validity.json`. Then commit that
file, because the viewer export reads only committed files:

```bash
git add experiments/w4/eval_records_repro_validity.json
git commit -m "test(swe): measure the validity of P's tests in the main run"
```

**If it exits with 3,** a download failed four times or was refused. Nothing is saved, so it starts
again from the first task. Run it again once.

**Stop and ask if** it fails a second time, or a reference patch does not apply.

## 6. History audit, image part

**Needs:** step 5 finished, Docker, a network and 20 GB free.

```bash
cd $CLONE && nohup .venv/bin/python scripts/audit_history.py images --records $REC \
  --manifest experiments/w4/eval_manifest.json --validation experiments/w4/r5_validation_report.json \
  --work-dir .cache/devagent/history-audit --dataset-dir $RUN/state/devagent/datasets \
  > .cache/devagent/history-images.log 2>&1 &
```

**Check:** the log has a line for each of the 30 images and no `FAILED`.
`ls .cache/devagent/history-audit/images/*.index.json.gz | wc -l` prints 30. If a download fails, run
it again: finished images are skipped.

**Stop and ask if** an image fails twice, or a base commit isn't in its image.

## 7. History audit, log part

**Needs:** all 30 images from step 6.

```bash
cd $CLONE && .venv/bin/python scripts/audit_history.py logs --records $REC \
  --work-dir .cache/devagent/history-audit --campaigns-dir $RUN/.cache/devagent/campaigns \
  --out experiments/w4/history_audit.md
git add experiments/w4/history_audit.* && git commit -m "test(swe): audit the main run's git history"
```

**Check:** the row "Attempts, superseded ones too" adds up to
`wc -l < experiments/w4/eval_records.jsonl`. Read every case, without looking up its verdict.

**If "of these, scored" isn't 0 in every column,** tell Udit which cases were found, before step 8.
Step 8 then also makes every table without those tasks. The list comes from the audit's rules, so
nobody adds or removes a task by hand.

**Stop and ask if** a case looks wrong. That must be settled before any result is known.

## 8. The tables

**Needs:** steps 5 and 7 committed, and Udit's word that the results may be seen.

```bash
cd $CLONE && .venv/bin/python scripts/evaluate_campaign.py --records $REC \
  --out experiments/w4/eval_tables.md
.venv/bin/python scripts/evaluate_without_exposed.py --records $REC \
  --tables experiments/w4/eval_tables.md --audit experiments/w4/history_audit.json \
  --out experiments/w4/eval_tables_without_exposed.md
git add experiments/w4/eval_tables*
git commit -m "test(swe): the main run's pre-registered tables, and the check without exposed tasks"
```

**The first command makes the result. The second makes an added check,** in a file of its own. Run it
even if nothing is exposed: the file then says so and repeats no table. It never changes the first
file.

**Check:** the title is "Evaluation results", with 30 tasks and the manifest `sha256:2409adb1…`.
"Code changed during the run" doesn't appear. "Test validity" has counts, not "Not measured yet".
The second command makes the tables again and compares them, so it also shows that they can be
reproduced. It prints how many tasks were left out. That number must match the audit's list.

Then copy the numbers into [V1_REPORT.md](V1_REPORT.md). Take the conclusion's wording from
section 6 of the pre-registration, unchanged.

**Stop and ask if** either command refuses, if the tables report a grader disagreement or a code change, or if a number
looks wrong. **Never change the analysis after seeing a result** without Udit's decision and a note
in the report.

## 9. The viewer export

**Needs:** steps 3 and 5 committed.

```bash
cd $CLONE && .venv/bin/python scripts/export_viewer.py --records $REC \
  --dataset-dir $RUN/state/devagent/datasets
```

**Check:** it writes one file per scored attempt, plus `index.json`, to `experiments/w4/viewer/`.
The index has `"kind": "evaluation"`.

**If it lists host paths in text the agent wrote,** read each one. Use `--allow-agent-paths` only if
all are innocent, and say so in the pull request.

**Stop and ask if** it names one of our own fields, a request ID or this PC's folder.

Then commit `experiments/w4/viewer`, push `feat/w5-results` and open a draft pull request. Add the
halts and the blocked starts to `docs/DECISIONS.md` in it. Merging is Udit's.

## 10. Open every attempt in a browser

**Needs:** steps 8 and 9 committed, and Node 22.18 or newer. Do it before the pull request is merged.

```bash
cd $CLONE/web && npm ci && npm run build
E2E_SITE=attempts npm run e2e
```

It opens all 90 attempts at phone and desktop width. For each it checks the label, the outcome, the
number of calls, every file of the patch, the layout and the accessibility. CI does the same.

**Check:** `npm run build` prints `copied: evaluation, development`. The test says `90 passed`, or one
less for each attempt declared incomplete. **Every name starts with `dist:`.** If they start with
`dist-invented:`, the real evaluation isn't in the build, and the test proves nothing about it.

**Stop and ask if** the build refuses, or an attempt fails.

## 11. Udit reads at least six attempts

**Needs:** step 10. Run `npm run preview` in `web/` and open the address it prints.

Two from each harness, B0, B1 and P: one that fixed its issue and one that didn't, if there are both.
A test can't tell whether a page is true and easy to follow, so look for that:

- Does the outcome in the title match the graders' section, and the row for that issue?
- Do the steps and the patch fit together?
- For P: does the page say rightly what the test and the gate did?
- Is there anything that shouldn't be public?

Also read the result and the sentence on the audit against `eval_tables.md` and
`eval_tables_without_exposed.md`.

**Check:** Udit names the six attempts in the pull request, by harness and row number, not by task.

**Stop if** anything is wrong. Fix the site or the export, never the records, and repeat step 10.

**Then** Udit merges, and runs `pages.yml` by hand to deploy.

## The rehearsal

On 2 Jan 2027, on the three T8b attempts, in a throwaway clone that merged the freeze with `main`.
T8b was also relabelled there as a frozen evaluation, to test that path.

| Step | Result |
|---|---|
| 1. Cron line | Passed on a copy: exactly one line goes. The crontab itself wasn't touched |
| 2. Backup | Done for real, at 74 of 90 attempts |
| 3. Commit | Passed in the throwaway clone. Nothing was pushed |
| 4. Merge | No conflict, and the analysis code is the frozen code |
| 5. Test validity | **Not rehearsed:** it needs Docker. It last ran on T8b on 25 Dec |
| 6. Image part | The command itself **was not rehearsed.** Its audit function ran on one development image, without a download. The command refuses T8b, as it should |
| 7. Log part | Passed with that image's result. Refused without it, and with an attempt missing |
| 8. Tables | Passed: the same bytes as the committed T8b tables. Refused with an attempt missing. The check without exposed tasks, added later the same day, passed too: nothing was exposed |
| 9. Export | Passed for the relabelled copy. For T8b itself it refuses, because `experiments/w3/viewer/` holds another export |

Step 10 was added later and ran on the 90 invented attempts.

**Needs a code change, for Udit to decide**

- **Optional: test validity saves nothing until the end.** A failed download late in step 5 loses
   up to 3 hours. Saving after each task would fix that, but it changes a frozen script.
