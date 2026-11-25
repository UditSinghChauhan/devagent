# Table 6 — Pilot-01 versus Pilot-02 (side-by-side, NOT pooled)

**Source:** experiments/pilot-01/* and experiments/pilot-02/* (config, summary, matrix, aggregate, items.jsonl, warmup.jsonl)

| field | pilot-01 | pilot-02 |
|---|---|---|
| experiment_id | pilot-01 | pilot-02 |
| role of the run | ceiling-effect exploratory pilot | difficulty-controlled preliminary pilot |
| manifest_version | pilot-2026-09-08-v1 | pilot-2026-09-08-v2 |
| manifest_hash | sha256:331482457365... | sha256:f1d04d3f2a88... |
| difficulty_protocol | none (unscreened) | difficulty-2026-09-08-v1.1 |
| task_selection | not recorded | outcome_blind |
| held_out_items | 30 | 24 |
| warmup_items | 16 | 12 |
| episodes_indexed | 14 | 12 |
| task_families | 8 | 6 |
| provider/model_snapshot | gemini/gemini-3.1-flash-lite | gemini/gemini-3.1-flash-lite |
| embedding pin->impl/model/dim | minilm->chroma-onnx/all-MiniLM-L6-v2/384d | minilm->chroma-onnx/all-MiniLM-L6-v2/384d |
| store_identity | pilot-01-v1@fc2f71ca8749 | pilot-02-v1@41a6c8e52681 |
| store_frozen | True | True |
| top_k/threshold | 3/0.3 | 3/0.3 |
| scored_rows | 90 | 72 |
| S0 code_generation | 15/15 | 7/12 |
| S0 debugging | 15/15 | 12/12 |
| S1 code_generation | 15/15 | 7/12 |
| S1 debugging | 15/15 | 12/12 |
| S2 code_generation | 15/15 | 7/12 |
| S2 debugging | 15/15 | 11/12 |
| rescued | 0 | 0 |
| harmful | 0 | 1 |
| unchanged | 60 | 47 |
| scope_contrast (S1 vs S2) | not recorded (field added after pilot-01) | 17/24 differ, 7/24 identical |
| evaluation rows not completed | 0 | 0 |
| warm-up rows not completed | 2 | 0 |
| model calls | 106 | 84 |
| token usage | not interpreted (see PILOT01_TIMING_NOTE.md) | not interpreted (see PILOT01_TIMING_NOTE.md) |
| wall-clock duration | not interpreted (see PILOT01_TIMING_NOTE.md) | not interpreted (see PILOT01_TIMING_NOTE.md) |

> The two runs use DIFFERENT task sets and are reported separately. Their success counts must never be added, averaged or plotted on a shared success axis.
> **pilot-01 is the ceiling-effect exploratory pilot**: 90/90 successes, so it measures the apparatus, not the effect of retrieval scope. **pilot-02 is the difficulty-controlled preliminary pilot.** These are the canonical labels; the free-text `description` field inside pilot-01/config.json predates them and is not used for reporting.
> **Token usage and wall-clock duration are deliberately not compared.** Pilot-01's recorded latencies account for only 6.6% of its wall clock and the artifacts do not record what consumed the remainder, so no cross-pilot cost or timing comparison is presented. See PILOT01_TIMING_NOTE.md for the full investigation.
> Provider, model snapshot, embedding backend, top_k and threshold happen to be identical across the two runs; the task set, difficulty screening and store are not.
> Pilot-01 lost 2 of 16 warm-up items to provider failures, so its store holds 14 episodes; pilot-02 indexed all 12.
