# Week 1 Brief: Foundation and De-risk (12–18 Dec 2026), revision 2

**For:** Claude Code, working in the local DevAgent repo (WSL)
**Read first:** `docs/plan/DEVAGENT_V1_PLAN.md` (master plan, revision 2), `README.md`, `docs/DECISIONS.md`
**Branch:** `feat/w1-foundation` (created from `main`)
**Revision 2:** the provider is Google Gemini. Mistral is removed and Gemma is not used.

## Working agreement (read before touching anything)

1. Commit in the repo owner's git identity, using Conventional Commits. **Do not add `Co-Authored-By` or any AI attribution trailers.**
2. Never push to or merge into `main`. Push the feature branch and open a PR; the owner reviews and merges.
3. Keep every existing test green (`pytest backend/tests`, currently about 1,100 tests). Do not edit `experiments/pilot-01/` or `experiments/pilot-02/`.
4. Agents must never import a vendor SDK, and `memory/` and `agents/` must not import each other. The existing AST tests enforce this; do not weaken them.
5. Secrets go only in `.env`. Never print, log or commit a key. The Gemini key is `DEVAGENT_PROVIDER_API_KEY`.
6. **Model quotas are scarce.** This week, real-model calls use **`gemini-3.1-flash-lite` only** (the development model). `gemini-3.5-flash-lite` (the evaluation model) is used only by the T4 probe, at no more than 10 requests in total. Unit tests use fakes and make no network calls.
7. If a task hits a decision not covered here, stop and write it up in the week report under "Decisions needed". Do not guess on anything that changes scope, cost or methodology.
8. Prefer small commits, one concern each. Every bug fix gets a test that fails first.

## Goal

By the end of the week, answer three go/no-go questions with measured evidence:

- **G1, provider:** both Gemini models pinned; the full multi-turn tool-calling round trip working through *our gateway* (not just curl); rate limiting enforced at the measured limits (15 requests/min, 250,000 tokens/min, 500 requests/day per model).
- **G2, harness:** can we run SWE-rebench tasks in Docker on this machine and grade them correctly?
- **G3, feasibility:** how many eligible tasks exist after the evaluation model's knowledge cutoff (we need at least 65), and what does one agent attempt cost in calls, tokens, time and disk?

Nothing in this week builds the role pipeline or any UI.

---

## Tasks

### T1. Make the repo ready to go public
- Check that `.env` and every other secret file has **never** been committed: `git log --all --full-history -- .env '*.pem' '*.key' credentials.json secrets.json`. Run `gitleaks detect` over the full history. Report the findings. If anything is found, **stop and tell the owner; do not rewrite history yourself**.
- Add `LICENSE` (MIT unless the owner says otherwise).
- Add `ruff` (lint and format) to `pyproject.toml` dev dependencies, plus a `.pre-commit-config.yaml` (ruff, end-of-file fixer, gitleaks). Apply ruff formatting in a **separate commit** that changes formatting only, so the review stays readable.
- Do not rewrite the README yet (that is Week 5). Do add a top-of-file note: "v1 in progress; see docs/plan".

### T2. CI
- `.github/workflows/ci.yml`: on push and PR → Python 3.10 → install the package with dev extras → `ruff check` → `ruff format --check` → `pytest -m "not docker"` → gitleaks. Cache pip.
- Add the CI badge to the README.
- **Accept when:** CI is green on the PR.

### T3. `scripts/doctor.py`
Print a JSON environment report and save it to `experiments/w1/doctor.json`. It should cover:
- Python version
- Docker client and server versions; whether `docker run --rm hello-world` works
- Docker's data-root free disk space
- total and available RAM, CPU count
- WSL detection
- whether `DEVAGENT_PROVIDER_API_KEY` is set (report only true or false, never the value)

Exit non-zero, with a readable message, on any hard failure.

### T4. Gemini tool calling, rate limiting, probe
- **Extend the existing `backend/devagent/llm/providers/gemini.py`.** Do not write a new provider.
  - First check the adapter against the current API surface it uses. If its current path can't carry a multi-turn function-calling conversation with thought signatures, switch the adapter to the surface that can (the `generateContent` REST shape passed the owner's live test) and record why in `docs/DECISIONS.md`.
  - Support `tools`, return `tool_calls`, and accept tool results on the next turn.
  - **Store the model's response parts unchanged, including `thoughtSignature`, and send them back unchanged.** Add a regression test that fails if any part is dropped or reordered.
  - Record `modelVersion` from every response.
- **Gateway:** add optional `tools` / `tool_calls` to the request and response schemas, **backwards compatible**. Existing tests and cache keys for requests without tools stay unchanged. The cache must store the full response parts so a recorded conversation replays exactly. Add tests showing the cache key changes whenever the tool definitions or prior turns change.
- **`backend/devagent/llm/ratelimit.py`:**
  - per-model requests/min, tokens/min and requests/day limits, read from config, with defaults of 15 / 250,000 / 500
  - tokens per request estimated before the call, then corrected from `usageMetadata`
  - a persistent daily ledger per model (a JSON file under `.cache/`) that resets at midnight Pacific time
  - thread-safe; unit tests use a fake clock
  - when the daily limit is reached, raise a typed `QuotaExhausted` error so callers can pause and resume
- **Transient errors:** 429 and 503 go through the existing retry with backoff. If retries run out, raise a typed error that the campaign runner will treat as **infrastructure, not a task failure** (the runner itself is W2; just make the error type available now).
- **`scripts/probe_gemini.py`:**
  1. List the models the key can use and record the IDs for `gemini-3.5-flash-lite` and `gemini-3.1-flash-lite`.
  2. For **each** model, run a two-turn tool round trip *through the gateway*: an `add(a, b)` tool call, the result sent back, and a final answer. Record whether a signature was present, latency, `usageMetadata` and `modelVersion`.
  3. On `gemini-3.1-flash-lite` only, send 20 small sequential requests through the rate limiter and record throughput and any 429s or 503s.

  The 3.5 probe must use at most 10 requests. Write everything to `experiments/w1/provider_probe.json`.
- **Accept when:** both round trips pass through the gateway, or 3.1's failure is clearly a 503 that's still failing after retries (record it). Record the 3.5 result as the deciding one.

### T5. SWE-rebench task loader, pools and manifest
- Add an optional extra `[swe]` with `datasets` and pin it.
- `backend/devagent/swe/tasks.py`: load `nebius/SWE-rebench-leaderboard` and normalise rows into two Pydantic types:
  - `SweTaskPublic`: `instance_id`, `repo`, `base_commit`, `problem_statement`, `created_at`, `docker_image`, `install_config`
  - `SweTaskEval`: `patch`, `test_patch`, `FAIL_TO_PASS`, `PASS_TO_PASS`

  These must be different types, never one model with optional fields. Add a test asserting that no field of `SweTaskEval` can be serialised into a `SweTaskPublic`. Write tests against a small fixture file, with no network.
- **Cutoff:** find `gemini-3.5-flash-lite`'s published knowledge cutoff on its official model card. Record the value and the URL in `docs/DECISIONS.md`. If no cutoff is published, use its release date (21 Jul 2026) and say so.
- `scripts/swe_tasks.py`:
  - `stats --cutoff <date>`: counts by split, by `created_at` month and by repo, plus image names and how many tasks fall after the cutoff. Write `experiments/w1/swe_stats.json`.
  - `pools --cutoff <date> --seed 0`: a seeded, disjoint split of eligible tasks into a **development pool** (at least 15) and an **evaluation candidate list** (50, in a fixed order, labelled batch A = the first 30 and batch B = the next 20). Write a draft manifest with a SHA-256 content hash, marked `status: draft`. Freezing happens in W4, after validation. Reuse `utils/hashing.py` and the existing manifest conventions.
- **Accept when:** `swe_stats.json` reports the eligible count. If it is under 65, say so and list the Harbor monthly splits as the extension. Do not implement that extension this week.

### T6. Docker sandbox
- `backend/devagent/swe/sandbox.py`, driving the Docker CLI with `subprocess` argv lists, never `shell=True`. It should provide:
  - `pull(image)` → digest and size
  - `start(task)`: run with `--network none`, `--cpus` and `--memory` limits, no `--privileged`, and a label `devagent=1` for cleanup
  - `exec(cmd, timeout, max_output_bytes)` → exit code, stdout and stderr (truncated, with a flag set when truncated)
  - `apply_patch(diff)` via `git apply`, reporting the outcome
  - `run_tests(test_ids)` → structured per-test results
  - `stop()`; and `prune(image)`, which is optional and controlled by a flag
- Work out the per-task test command and environment activation from `install_config`. Document what you find in `docs/DECISIONS.md` (for example, a conda env name and whether the repo lives at `/testbed`).
- Use a context manager so containers are always removed, even after an exception. Add a cleanup command that removes leftover containers carrying the `devagent=1` label.
- Unit tests use a fake runner. Integration tests are marked `@pytest.mark.docker`.

### T7. Harness validation on 10 development-pool tasks (gate G2)
- `scripts/validate_harness.py --pool dev --n 10`. **Use development-pool tasks only.** For each task:
  - **(a) gold:** apply `patch` and `test_patch`, then run `FAIL_TO_PASS` and `PASS_TO_PASS`. Everything must pass.
  - **(b) empty:** apply `test_patch` only. `FAIL_TO_PASS` must fail.
- Cross-check with the official grader. Install the SWE-rebench fork of the SWE-bench harness (`github.com/SWE-rebench/SWE-bench-fork`) in an **isolated** environment (a separate venv or `uv tool`), and run it with gold predictions on the same 10 tasks. Our verdicts must agree with the official ones on every task.
- Record per task: image size, pull time, test wall time, and disk use before and after pruning. Write it all to `experiments/w1/harness_validation.json`.
- **Accept when:** 10/10 tasks agree with the official grader. Any task that fails the gold check is listed with its error and excluded, and that rule (validate and exclude before freezing) goes in `docs/DECISIONS.md`.

### T8. One smoke agent attempt (gate G3)
- Install `mini-swe-agent` in an **isolated** environment. Run **one development-pool task** with the **development model**, using the litellm string `gemini/gemini-3.1-flash-lite` and the key from the environment. If `--subset` doesn't accept the HF dataset name directly, convert the selected task into the format the tool expects.
- If 3.1 keeps returning 503 after retries, wait and retry later the same day. **Do not switch to 3.5**; record the outage instead.
- Grade the resulting patch with the official grader.
- Record total calls, input and output tokens, wall-clock time, 429/503 events, and resolved or not, in `experiments/w1/smoke_attempt.json`.
- The point is feasibility numbers, not performance. One task is enough.

---

## Week 1 report: `docs/plan/W1_REPORT.md` (required)

Use exactly this structure:

1. **Go/no-go**
   - G1 provider: GO / NO-GO, with evidence (model IDs and `modelVersion`, round-trip result per model through the gateway, rate-limiter behaviour, 503 observations)
   - G2 harness: GO / NO-GO, with the agreement count out of 10
   - G3 feasibility: eligible tasks after the cutoff (the cutoff value and its source); calls, tokens and time for the smoke attempt; disk per task
2. **Projection:** calls and days of quota for batch A (30 tasks × 3 conditions) at the measured 500 requests/day, with the arithmetic shown. Apply the rule: ≥ 500 requests/day means the plan stands; 250–499 means mini-swe-agent (B0) runs on a 10-task subset; under 250 means stop and escalate
3. **What was done:** links to commits and files
4. **Deviations from this brief,** and why
5. **Decisions needed from the owner**
6. **Risks discovered**

## Out of scope this week
The tool layer for agents (W2), the single-agent loop and campaign runner (W2), LangGraph (W3), the full evaluation and manifest freeze (W4), the README rewrite, the viewer and deployment (W5), the MCP server (v2), and any use of Gemma 4 or providers other than Gemini.

## PR checklist
- [ ] CI green; the existing ~1,100 tests still pass; new modules ≥ 85% coverage
- [ ] No secrets in the diff or history; gitleaks clean
- [ ] No AI attribution trailers in any commit
- [ ] Evaluation-model usage this week ≤ 10 requests (from the ledger)
- [ ] `docs/DECISIONS.md` updated for every decision made
- [ ] `W1_REPORT.md` complete, with every number traceable to a file in `experiments/w1/`
