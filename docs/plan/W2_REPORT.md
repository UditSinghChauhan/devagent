# Week 2 report: baselines, grading and the campaign runner

Branch `feat/w2-baselines`, 12–13 Dec 2026. Every number below traces to a
file in [`experiments/w2/`](../../experiments/w2/), named next to it. The
development numbers are development results, not evaluation results.

**Summary:**

- B0 (mini-swe-agent 2.4.6 through our gateway and sandbox) and B1 (our
  single-agent tool loop) both run end to end on `gemini-3.1-flash-lite`.
  They share caps, an active-time clock, the patch rule and graders.
- Both graders agree on all 18 graded attempts (16 development, 2 smoke).
- The campaign runner resumes after quota stops, kills and container
  failures. Replay from the cache reproduces all 18 records, with 0 provider
  calls.
- **Development result: 0 of 16 attempts resolved.** Every miss fails at
  least one FAIL_TO_PASS test. No harness fault found in grading, patch
  application or replay; agent-side behaviour audited below (§2, "Agent-side
  audit").
- **W4 batch A projection: 9–10 days at 500 requests/day; 9–11 days with a
  10% buffer; at most 11 days if every attempt hits the call cap.**
- Quota: 410 and 424 requests on 3.1 on the two W2 Pacific days, both under
  450. 0 requests to 3.5 in W2 ([`ledger.json`](../../experiments/w2/ledger.json)).

## 1. Status per task

The hashes are commits on this branch, all in the owner's identity with no
AI trailers.

| Task | Status | Commits |
|---|---|---|
| T1 tool layer | Done | `68ec79b` |
| T2 patch rule | Done. Rule `w2-v2`: files untracked at container start and test-run artifacts left out; `--binary`. Checked on 10 real images, and on 14 development gold patches (37 files, 0 dropped) | `72273f5`, `2323dd3`, `d6db00d` |
| T3 task prompt | Done. v2 (below) is mini-swe-agent's prompt plus tool mechanics only. pyright check that evaluation material cannot reach the prompt builder | `982f0ee`, `21118ef`, `3a37e52` |
| T4 B1 | Done | `4c6ef38`, `1216f44`, `ae5a273` |
| T5 B0 | Done, in-process in the 3.10 environment (no 3.11 subprocess needed) | `c56e39e`, `443637a`, `425dd29`, `ae5a273`, `51d0619` |
| Quota configuration | 3.5 capped at 0; 3.1 at 450/day | `f345b7b`, `2d9e3c0`, `e7a43af` |
| T6 grading | Done | `897ca96` |
| T7 campaign runner | Done; `--mode eval` built and unit-tested, not run | `dd5b7d5`, `5291b81`, `cf8f13e`, `ed97304` |
| T8 metrics and summary | Done | `16a49fa`, `168db2c`, `dfba307` |
| T9 development run | Done: 8 tasks × {B0, B1}, plus the smoke run | `f669263`, `ccd5b7a` |
| Decisions | Recorded in `docs/DECISIONS.md` | `3c45288`, `ce89a00`, `9f1a385`, `aa05d81` |

**Tests** (pytest's own counts):

- offline suite: **1,822 passed** (`pytest -m "not docker"`, 21 deselected);
- Docker-marked tests: **13 passed, 8 skipped** (`pytest -m docker`; the 8 skips need task images the campaign pruned);
- together: **1,835 passed, 8 skipped**.

W1 ended at 1,593 passed and 9 skipped. CI runs the offline suite. New and
changed modules have 92–100% line coverage (`coverage run` over the offline
suite: campaign 93%, grading 100%, metrics 99%, baseline 92%, baseline_b0
94%, prompting 100%, manifest 99%, patch 100%, tools 98%).

## 2. Development numbers

Source: [`dev_summary.md`](../../experiments/w2/dev_summary.md) and
`dev_summary.json`, computed from
[`dev_records.jsonl`](../../experiments/w2/dev_records.jsonl).

- **Tasks:** the 10 validated in W1, minus the smoke task
  `huggingface__huggingface_hub-4056`, minus
  `koxudaxi__datamodel-code-generator-3071`, held back as the first in the
  seed-0 draw order (`dev_records_campaign.json`).
- **Model:** `gemini-3.1-flash-lite`, with the provider's default
  temperature.
- **Caps:** 60 calls, 1.5M tokens and 1,800 s of active time per attempt.
  After the review, calls are the only budget and tokens a reported metric
  with a 4M safety ceiling (§6); W2's records keep the caps they ran under.

| | B0 | B1 |
|---|---|---|
| Scored attempts | 8 | 8 |
| Resolved | 0 | 0 |
| Resolved rate, Wilson 95% CI | 0.0%–32.4% | 0.0%–32.4% |
| Submitted | 3 | 5 |
| Abstained | 0 (B0 has no abstain) | 0 |
| No decision (cap hit) | 5 (calls 3, tokens 2) | 3 (tokens 2, calls 1) |
| Precision / false-fix rate | 0% / 100% of 3 | 0% / 100% of 5 |
| Calls per attempt: median, max (mean) | 55, 60 (50.0) | 48, 60 (47.8) |
| Tokens per attempt: median, max | 993,687, 1,524,472 | 1,080,181, 1,529,953 |
| Active seconds per attempt: median, max | 181.8, 347.2 | 104.4, 270.1 |
| Patches that did not apply | 0 | 0 |
| Graders agree | 8/8 | 8/8 |

**Reliability:**

- **503s:** one per condition, absorbed by a retry.
- **DNS failures:** B0's `schemathesis__schemathesis-3778` attempt was
  interrupted three times by local DNS failures (`ProviderConnectionError`,
  12 failed provider attempts). Those 3 attempts are kept as superseded
  infrastructure endings and are not scored. The fourth run was scored.
- **Other provider events:** no 429s, no turns over 60 s and no resumes.

**Why nothing resolved** (each record's `grading.ours.report`):

- Every one of the 16 attempts still fails at least one FAIL_TO_PASS test.
  Only `celestoai__smolvm-172` came close: 2/8 (B1) and 3/8 (B0).
- 14 of 16 left the PASS_TO_PASS tests intact. The other two are B0 edits
  that broke the suite: 140 failures on `schemathesis__schemathesis-3778`
  and 123 on `cs-si__eodag-2176`.
- The patches applied in every case, and both graders agree.
- No harness fault found in grading, patch application or replay;
  agent-side behaviour audited below.

**Other observations:**

- **B0's own `patch.txt`:** on all 4 submitted B0 attempts (3 development
  and 1 smoke), it gets the same verdict as the uniform patch
  (`grading.native`).
- **The token cap binds:** most attempts run near it. Input tokens grow with
  every turn, so an attempt reaches 1.5M at about 51–59 calls. B1 averaged
  about 22,000 tokens per call (1,048,674 per attempt over 47.8 calls).
- **Exact replay:** the replay check reproduces all 16 development records
  and both smoke records with 0 provider calls
  ([`dev_records_replay.json`](../../experiments/w2/dev_records_replay.json),
  [`smoke_records_replay.json`](../../experiments/w2/smoke_records_replay.json)).

The paired test (McNemar) is undefined with no discordant pairs. Wilcoxon on
tokens gives p = 0.742; with 8 tasks neither test means anything.

**Smoke run**
([`smoke_summary.md`](../../experiments/w2/smoke_summary.md)): on
`huggingface__huggingface_hub-4056`, both conditions submitted and neither
resolved.

| | B0 | B1 |
|---|---|---|
| Calls | 25 | 13 |
| Input / output tokens | 189,161 / 2,602 | 113,786 / 2,577 |
| Model turns that sent a thought signature back | 25 of 25 | 13 of 13 |
| T7 fields missing | none | none |

Tool schemas were accepted, and there were 0 requests to 3.5.

### Agent-side audit (added after review, 0 model calls)

Source: [`dev_audit.json`](../../experiments/w2/dev_audit.json), written by
`scripts/audit_campaign.py` from the records, each attempt's final state in
the campaign cache and the pinned dataset copy. The file gives each
definition and every attempt's row.

| | B0 | B1 |
|---|---|---|
| Actions (bash commands / tool calls) | 397 | 382 |
| Tool errors | 0 (no format errors, exceptions or timeouts) | 5 (1.3%) |
| Truncated output | 17 (4.3%) | 12 (3.1%): 6 `run`, 6 `view` |
| Non-zero exits | 32 | 73 (46 are one repeated `search`, below) |
| Attempts that invoked a test runner | 2/8 | 0/8 |
| … ran a whole suite | 1/8 (`macbre__sql-metadata-625_interface`) | 0/8 |
| … named a FAIL_TO_PASS file or test | 1/8 (`pyinfra-dev__pyinfra-1679_interface`) | 0/8 |

- **B1's 5 tool errors** are all on `celestoai__smolvm-172`, and all are
  correct refusals. Two `edit` calls had an empty `old` and failed argument
  validation; in three, the `old` text was not in the file (its indentation
  did not match).
- **Did any attempt run a FAIL_TO_PASS test?** Only one test could have been
  run. On these 8 tasks the FAIL_TO_PASS lists hold 22 tests with 21
  distinct names, and 20 of those names are added by the hidden test patch,
  so they do not exist at the base commit. The one that does is on pyinfra,
  and B0's attempt there ran its file
  (`tests/test_connectors/test_sshuserclient.py`, on the unpatched tests).
  The agents could still have written or run tests of their own. B1 never
  invoked a test runner: its checks were ad hoc scripts run with `python`.
  B0 did so on 2 of 8 attempts. The test runner pattern counts `pytest`,
  `python -m pytest|unittest`, `tox` and `nox` at command position only, so
  `import pytest` in a heredoc does not count.
- **`ultraplot__ultraplot-696`, B1** spent 46 of its 60 calls on the same
  `search` for `def add\(self,` in `ultraplot/legend.py`. The exec log shows
  each exited 1 with empty stderr: no match, not a tool fault. The agent
  repeated it until the call cap.
- **One harness defect, not in grading.** When B1's `view` output exceeds
  16,000 characters, the harness keeps the first and last 8,000 and puts a
  `[... N characters truncated by the harness ...]` marker between them. The
  header still says, for example, "lines 1-400 of 551". That is 6 of 382 B1
  calls. On `lsdb` and `docsight` the agent then re-ran the same view. It
  affects what B1 saw, not grading, patch application or replay. It is not
  fixed: changing B1's tool mid-study needs the owner's decision (§5,
  decision needed 1).

Three transcripts:

1. **`celestoai__smolvm-172`, B1** (submitted at 40 calls and 1.33M tokens;
   2 of 8 FAIL_TO_PASS pass, 1 PASS_TO_PASS fails). It read the CLI, the
   setup module and the shell script, edited all three, and submitted. It
   never ran a test or the CLI. At one point it wrote its reasoning into the
   code (`# Wait, let's look at system-setup.sh and install-firecracker.sh
   again.` followed by `pass`) and replaced it later. It also rewrote
   `run_setup`, the function that the failing PASS_TO_PASS test
   (`test_run_setup_inherits_stdio_and_does_not_capture_output`) covers.
2. **`itsdnns__docsight-437`, B1, ended by the token cap** (51 calls, 1.52M
   tokens; 0 of 5 FAIL_TO_PASS, PASS_TO_PASS intact). 41 of the 51 calls
   were reads and searches before the first edit: `grep -r` sweeps over
   `app/` and two full views of `main.js`. Input per call grew from about
   2,000 to 44,800 tokens. It then edited through `sed -i` (including
   `s/false/False/` over `routes.py`) and three `fix_*.py` scripts, adding an
   `errors_supported` flag. The FAIL_TO_PASS tests (for example
   `test_unsupported_error_counters_remain_none`) ask instead that
   unsupported counters stay `None`. The cap ended it mid-edit, without a
   test run, and the three scripts are in its graded patch.
3. **`schemathesis__schemathesis-3778`, B0**, the scored fourth run (token
   cap at 59 calls and 1.51M tokens; 0 of 1 FAIL_TO_PASS, 140 PASS_TO_PASS
   failures). It wrote a Flask server and a reproduction script, then
   rewrote `utils.py` with a heredoc to change `is_binary_format`. To debug,
   it inserted `print("DEBUG ...")` lines with `sed`. One landed inside
   `change_type`'s parameter list in `mutations.py`. It saw the damage and
   ran `git checkout` on the file, then, in the same command, inserted the
   print the same way again (with `sed`, then `fix_mutations.py`). The cap
   ended the attempt there. The graded `mutations.py` has two `print` calls
   inside `def change_type(`, which Python cannot parse. The 140
   PASS_TO_PASS failures are consistent with that module failing to import;
   the record keeps no test log to confirm it. The patch also carries
   `fix_is_binary_format.py`, `fix_mutations.py`, `reproduce_issue.py`,
   `run_schemathesis.py` and `swagger.yml`.

**Read:** the misses come from the agents' behaviour on this model. They
rarely tested; one looped on a search; edits were made with shell
one-liners and left a module unparsable; and several attempts submitted, or
were capped, without checking. The tools refused only malformed calls. The
one harness defect found (the `view` header) is listed for decision.

## 3. Updated W4 projection

Batch A is 30 tasks × 3 conditions (B0, B1, P) on the evaluation model at
500 requests/day.

- **B0 and B1:** measured, as the mean calls per attempt over T9's 8 scored
  attempts each (`dev_summary.json`, `calls_per_attempt.mean`).
- **P:** a planning estimate of B1 × 0.8–1.2.

| | Requests per task |
|---|---|
| B0 (measured, 8 attempts) | 50.0 |
| B1 (measured, 8 attempts) | 47.8 |
| P (B1 × 0.8 to B1 × 1.2) | 38.2 to 57.4 |
| **Per task, 3 conditions** | 50.0 + 47.8 + 38.2 = **136.0** to 50.0 + 47.8 + 57.4 = **155.2** |
| **Batch A (× 30)** | **4,081 to 4,655 requests** |
| **Days at 500/day** | 4,081 / 500 = 8.2 to 4,655 / 500 = 9.3, so **9–10 days** |
| With W1's 10% buffer | 4,489 to 5,120 requests; 9.0 to 10.2, so **9–11 days** |
| Ceiling: every attempt at the 60-call cap | 60 × 3 × 30 = 5,400 requests; 10.8, so **11 days** |

The buffer is about W1's size of overhead. In W2 the ledger counted 834
requests against 820 calls in scored attempts. The difference is 38 calls
answered from the cache, 38 calls in superseded re-runs, and about 14 failed
connection attempts during the DNS outage.

The W1 projection was 6–11 days with B1 and P estimated. The measured calls
narrow it to 9–11. The ceiling falls from W1's 27 days (150-call cap) to 11,
because W2's cap is 60 calls.

Three caveats:

- These calls were measured on 3.1, a weaker model than the evaluation
  model. 3.5 may need fewer calls per attempt, or more.
- With 8 of 16 attempts ending at a cap, the mean is held down by the cap
  itself.
- At about 21,000 tokens per call, the 250,000 tokens/minute limit allows
  about 12 calls per minute. It slows the wall clock, not the days.

## 4. Decisions recorded in `docs/DECISIONS.md` this week

- Tool output limits and path containment (T1).
- Patch extraction: one harness-side rule for every condition, test files
  left out. Then rule `w2-v2`: files untracked at container start and
  test-run artifacts are ignored.
- Gold patches under the patch rule; the same check is part of W4
  validation.
- Interface rule: no condition is shown `interface`.
- Owner decisions on the patch rule, B0's grading and `interface`.
- W2 quota configuration.
- B0 runs mini-swe-agent in-process, through our gateway and sandbox.
- B1's loop: caps, resume and the no-tool reply.
- B1's prompt v2: mini-swe-agent's guidance plus tool mechanics only. The
  full line diff is in that entry, and the fingerprints are:
  - system `f7a93a747fb95c5a`;
  - task `064d04b105714ad3`;
  - no-tool reply `18c32989b8f49ce8`;
  - truncated reply `7173e1f9997742aa`.
- Outcome classes, and B1's behaviour on a response with no tool call.
- One time cap for both conditions (active time); temperature is the
  provider default for both.
- Campaign quota rules: the 60-call floor, server quota, infrastructure
  endings and grading.
- The campaign runner: files, resume, modes and the replay check.

## 5. Deviations, decisions needed, risks

### Deviations

1. **Files beyond the brief.** As approved at Stage 1: `swe/patch.py`, the
   gold-patch script and the test helpers.
2. **A container failure stops the campaign; it is not re-run.** When Docker
   fails to start or stop a container (`SandboxError`), the campaign stops
   and keeps the checkpoint, and the next run resumes the attempt. Earlier
   this week, every harness failure counted as an infrastructure ending and
   was re-run. Stopping and resuming loses nothing. Patch-extraction failures
   inside an attempt are still infrastructure endings. Recorded in
   `DECISIONS.md`.
3. **T9 took two Pacific days.** The 60-call floor stopped it on day 1 with
   40 calls left, and it resumed on day 2.
   - Two local DNS outages interrupted it. The first produced the three
     superseded B0 attempts above. The second made the resumed run's
     preflight refuse to start, because the Hub's revision could not be
     checked. No calls were lost to that refusal.
4. **The smoke run stopped once at grading**, on a bug in the copy of the
   official grader's report. It was fixed with a test that fails first
   (`ed97304`). The resume regraded the finished B0 attempt without calling
   the model.
5. **Coverage was measured with `coverage run`.** `pytest-cov` fails on this
   machine while importing `ZoneInfo` under Python 3.10. CI does not measure
   coverage.
6. **The ledger's two 3.5 requests are W1's.** They are dated 2026-12-11, from
   W1's provider probe. W2 made none.

### Decisions needed

After the PR #4 review, decisions 1 and 2 of the first version are
approved and recorded (§6). Decision 3 is deferred: the 3.5 probe is its own
reviewed change in W3. One item is new:

1. **B1's `view` header after harness truncation** (§2, "Agent-side
   audit"). When a view exceeds 16,000 characters, the header still names
   the full line range although the middle was cut. Options: (a) leave B1's
   tool unchanged for the rest of the study and report it, as here; (b) fix
   the header (name the lines actually shown) before W4, as a versioned tool
   change recorded per attempt. W2's records would keep the old tool.
   **Recommendation: (b)**, before any evaluation run, since it is a
   harness error in what B1 is told.

Resolved at the review (kept for the record):

1. **Scratch files in the graded patch.** Approved: option (a), with W4
   counts per condition; rule `w2-v3` also drops `*.orig`, `*.rej`, `*.bak`.
   - What happens: under rule `w2-v2` the uniform patch keeps every
     non-test file the agent left. Graded patches carried reproduction
     scripts, `fix_*.py` helpers, generated catalog data, `.png`, `.orig` and
     `.rej` files. B0's attempt on `astronomy-commons__lsdb-1349` carried 31
     files outside `src/` (34 in all).
   - The prompt asks both agents to remove them. Attempts that end at a cap
     never get to.
   - None of this changed a verdict in W2, because every attempt already
     failed a FAIL_TO_PASS test. But an untracked script can break test
     collection or a PASS_TO_PASS test for both conditions in W4.
   - Options:
     - (a) keep `w2-v2` for W4 and report, per condition, how many graded
       patches carry files outside the repository's source tree;
     - (b) narrow the rule to files tracked at the base commit plus new
       files under the package's source directories.
   - **Recommendation: (a).** It stays uniform and needs no per-repository
     knowledge. (b) needs a source-directory rule that the gold-patch check
     would have to validate for all 50 tasks.
2. **The token cap binds before the call cap.** Approved: calls are the
   only budget; tokens a reported metric with a 4M safety ceiling. 4 of the 8 cap endings were
   on tokens, at 51–59 calls, because the whole conversation is resent each
   turn.
   - Options: keep 1.5M tokens and 60 calls (current), or make calls the
     only cap.
   - This is a methodology choice about what "budget" means; it changes no
     code beyond the `Caps` defaults.
3. **0/16 on 3.1 gives no signal about prompts.** Deferred: the 3.5 probe
   will be its own reviewed change in W3; nothing was run.
   - If 3.5 also resolves close to nothing, the study has a floor effect.
   - Option: in W4, before batch A, run 2–3 development tasks on 3.5 to see
     the resolve rate. That needs the 3.5 budget lifted in its own reviewed
     change, which is the owner's decision.

### Risks

- **Network on the campaign machine.** Two DNS outages in two days. The
  runner handled both: superseded re-runs, a refused preflight, and resume.
  But a W4 day can lose hours to them. (Fixed after the review: the Hub
  check is gone, and tasks and the official grader read the pinned local
  copy offline.)
- **Model change.** Every development number is from 3.1. Calls per attempt
  on 3.5 may differ, and so may the projection.
- **The cache misses a little on re-runs.** A re-run from scratch hits the
  cache only while command outputs repeat exactly. In W2 the third re-run
  left the cached path after 8 calls. Re-runs can cost close to a full
  attempt.
- **The replay check needs local state.** It depends on the persistent
  response cache and the exec logs under `.cache/`. (Fixed after the
  review: the ledger now lives in `state/devagent/`, and deleting `.cache/`
  leaves it.)

## 6. Changes after the PR #4 review (14 Dec 2026)

0 model calls. The rate-limit ledger is unchanged by every step below.

| Change | Commits |
|---|---|
| Ledger in `state_dir` (`state/devagent/ratelimit/ledger.json`), refused inside the cache; the old ledger adopted once, per-day counts identical | `17608ef` |
| Patch rule `w2-v3`: also leaves out `*.orig`, `*.rej`, `*.bak`. Gold check re-run first: 14 tasks, 37 gold files, 0 dropped | `8fafc62` |
| Dataset pinned to `34d5a58864acf91613740a09ec5d205228dcfa39`: loader, manifest and both official graders refuse an unpinned revision; tasks and grading read a verified local copy offline (1,720 rows, sha256 `66eef490…`); recorded in the run header, each record and each official verdict | `feb8765` |
| Fix: the official grader gets the task's one row of the copy. The dataset lists each task twice (month and `test`), and the fork would have evaluated it twice. Found while checking the pin against the fork's own loader | `744b7a7` |
| Fix: a B1 attempt records its own patch rule in its prompt record. Found by the replay: after `w2-v3`, every W2 B1 record replayed as "different" | `4357e18` |
| Calls are the only budget; tokens a metric with a 4,000,000 safety ceiling (60 × W2's largest call, 65,438) | `6cf70dd` |
| Agent-side audit (`scripts/audit_campaign.py`, `dev_audit.json`, `smoke_audit.json`) | `0e25361` |
| Replays re-run at the review head: w2-dev 16/16 and w2-smoke 2/2 identical, 0 provider calls | `ce4557f` |
| `DECISIONS.md` entries; plan §3.2 decision 6 updated | `e1100d3`, `77a3933` |

**Tests** after the review: offline suite **1,900 passed** (21
deselected); Docker-marked tests **13 passed, 8 skipped** (the same skips:
pruned images). Every fix has a test that failed before it.

**Not verified end to end:** a full official grading run from the local
copy. The fork's loader was run on the one-row file with the network
namespace removed and read exactly the task's row. A Docker evaluation
needs a task image, and W2 pruned them all.
