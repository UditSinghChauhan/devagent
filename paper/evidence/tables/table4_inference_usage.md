# Table 4 — Pilot-02 inference and token usage

**Source:** experiments/pilot-02/tables.json (table_4_cost_latency); experiments/pilot-02/items.jsonl; experiments/pilot-02/warmup.jsonl

| condition | scope | model_calls | input_tokens | output_tokens | total_tokens | mean_input_tokens | mean_output_tokens | mean_llm_latency_ms | median_llm_latency_ms | mean_execution_latency_ms | cached_calls | cost_usd |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | NONE | 24 | 22576 | 6750 | 29326 | 940.67 | 281.25 | 5356.58 | 5168.02 | 378.76 | 0 | — |
| S1 | OWN_ROLE | 24 | 35231 | 6753 | 41984 | 1467.96 | 281.38 | 5480.35 | 5225.26 | 385.82 | 0 | — |
| S2 | ALL_ROLES | 24 | 35292 | 6794 | 42086 | 1470.5 | 283.08 | 3386.99 | 4285.1 | 432.97 | 7 | — |
| EVAL | all three | 72 | 93099 | 20297 | 113396 |  |  |  |  |  | 7 | — |
| WARMUP | store construction | 12 | 11335 | 3050 | 14385 |  |  |  |  |  | 0 | — |
| RUN TOTAL |  | 84 | 104434 | 23347 | 127781 |  |  |  |  |  | 7 | — |

> Token counts are reported by the provider on each call and recorded per item.
> cost_usd is — (null in the artifact): no price table for this model is shipped, and no price was assumed. Report tokens, never a monetary figure.
> S2's lower mean LLM latency reflects 7 cache hits, not faster inference. Cache hits occur where S1 and S2 retrieved an identical episode set, producing an identical prompt.
> One model call per item; attempts summed to 84 over 84 items, i.e. no retries.
> These figures are pilot-02 only. They are NOT comparable with pilot-01's — see PILOT01_TIMING_NOTE.md.
