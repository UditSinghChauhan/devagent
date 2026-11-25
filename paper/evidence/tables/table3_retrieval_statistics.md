# Table 3 — Pilot-02 retrieval statistics

**Source:** experiments/pilot-02/tables.json (table_3_retrieval)

| condition | scope | items | abstentions | abstention_rate | mean_candidates | mean_retrieved | mean_top_similarity | mean_similarity | mean_family_matches | mean_retrieval_latency_ms | episodes_from_code_generator | episodes_from_debugger |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | NONE | 24 | 24 | 1.0 | 0.0 | 0.0 | — | — | 0.0 | 0.01 | 0 | 0 |
| S1 | OWN_ROLE | 24 | 0 | 0.0 | 6.0 | 3.0 | 0.6099 | 0.5136 | 0.9167 | 66.71 | 36 | 36 |
| S2 | ALL_ROLES | 24 | 0 | 0.0 | 12.0 | 3.0 | 0.6268 | 0.5395 | 1.4583 | 65.07 | 38 | 34 |

> **— indicates that no retrieval was performed under S0; it is not zero.** The underlying artifact records `null` for these fields, and a null is never converted to 0 anywhere in this evidence pack.
> One fixed policy for every condition: cosine similarity, top_k=3, threshold=0.3, no reranking, no adaptive k, no scope-specific tuning.
> mean_candidates is the eligible pool: 6 own-role episodes under S1, all 12 under S2. Both conditions then retrieve the same top_k = 3.
> Role columns count retrieved episodes summed over 24 items (72 per condition).
