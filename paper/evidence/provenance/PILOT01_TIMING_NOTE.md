# Pilot-01 wall-clock and token investigation

**Status: partially resolved. The wall-clock discrepancy is NOT INTERPRETED.**

Investigated from the recorded artifacts only. No experiment record was
modified. Where the artifacts do not establish a cause, none is offered.

## 1. What was observed

Recomputed from `experiments/pilot-0{1,2}/items.jsonl` and `warmup.jsonl`:

| Measure | pilot-01 | pilot-02 |
|---|---|---|
| Model calls (eval + warm-up) | 106 (90 + 16) | 84 (72 + 12) |
| Wall clock (`summary.json` → `duration_s`) | **14,602.6 s** | 895.3 s |
| Σ recorded LLM latency | 608.0 s | 399.9 s |
| Σ recorded execution latency | 39.1 s | 34.5 s |
| Σ recorded total latency | 958.0 s | 438.2 s |
| **Wall clock not accounted for by any recorded latency** | **13,644.7 s (93.4%)** | 457.1 s (51.1%) |
| Unaccounted per call | **128.7 s** | 5.4 s |
| Output tokens, total | 5,817 | 23,347 |
| Output tokens, mean per call | **54.9** | 277.9 |
| Output tokens, median per call | 49.0 | 248.0 |
| `code_lines`, mean | **6.5** | 33.1 |
| `code_lines`, median | 6.0 | 32.0 |
| Attempts recorded (rows) | 111 (over 106 rows) | 84 (over 84 rows) |

## 2. The output-token difference IS explained by the artifacts

Every row records `code_lines`, the length of the extracted candidate. Pilot-01's
solutions average **6.5 lines**; pilot-02's average **33.1**. Pilot-01's task set
(`pilot-2026-09-08-v1`) was unscreened and consisted largely of one-function
exercises; pilot-02's was screened to require ≥ 2 interacting definitions, ≥ 12
non-blank reference lines and ≥ 4 branch points.

Shorter programs require fewer output tokens. Both quantities are recorded
per row, and they move together across the two runs.

**Supported statement:** pilot-01's lower output-token count is consistent with
its substantially shorter solutions, both of which are recorded per item.

**Not supported:** any inference that the *model* behaved differently. The task
sets differ, so this is a property of the task set, not of the model or of
retrieval scope.

## 3. The wall-clock discrepancy is NOT explained by the artifacts

93.4% of pilot-01's wall clock — 13,644.7 s, or 128.7 s per call — is not
attributable to any latency the run recorded.

**What was checked and found absent:**

- `config.json` and `summary.json` for pilot-01 contain **no** pacing, sleep,
  delay or throttle field. `metadata` holds only `{"warmup_episodes": 14}`.
- The runner does support inter-item pacing
  (`backend/devagent/experiment/runner.py` → `pace_seconds`, exposed as
  `scripts/run_pilot.py --pace-seconds`), **but the value used at run time is a
  CLI argument that is not persisted into any artifact.**
- Per-row timestamps (`created_at`) exist, but they record when each row was
  written, not what occupied the gaps between calls.

A plausible cause exists — the run was executed under a free-tier request-rate
constraint, and the runner has a pacing facility for exactly that — **but the
artifacts do not record whether pacing was enabled or at what value.** A
plausible cause is not an established one.

**Decision: these fields are marked "not interpreted" and no cause is stated.**

## 4. Consequences applied to the evidence pack

1. **Table 6 no longer presents cross-pilot token or wall-clock comparisons.**
   Both rows now read `not interpreted (see PILOT01_TIMING_NOTE.md)`. Presenting
   an unexplained 16× timing difference beside a 4× token difference would invite
   a reader to infer an efficiency finding that no artifact supports.
2. **Table 4 (inference and token usage) is pilot-02 only** and carries a note
   that its figures are not comparable with pilot-01's.
3. No cost or efficiency claim involving pilot-01 appears anywhere in the pack.
4. Pilot-01's outcome counts (90/90) are unaffected and are still reported —
   they are what makes it the ceiling-effect run. Only its cost and timing
   figures are withheld from interpretation.

## 5. Remediation for future runs

`pace_seconds`, and any other runtime argument that affects wall clock, should be
persisted into `config.json` so that duration is interpretable from the artifacts
alone. This is recorded as a limitation, alongside the null `git_revision`.

**This is a note about future tooling. No change was made to
`backend/devagent/experiment/` as part of this correction, and no experiment was
re-run.**
