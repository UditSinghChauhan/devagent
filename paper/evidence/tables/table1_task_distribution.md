# Table 1 — Pilot-02 task distribution

**Source:** experiments/pilot-02/tables.json (table_1_task_distribution); experiments/pilot-02/summary.json (warmup_manifest)

| task_family | eval_code_generation | eval_debugging | eval_total | warmup_total |
|---|---|---|---|---|
| fam-graph | 2 | 2 | 4 | 2 |
| fam-intervals | 2 | 2 | 4 | 2 |
| fam-inventory | 2 | 2 | 4 | 2 |
| fam-parsing | 2 | 2 | 4 | 2 |
| fam-scheduling | 2 | 2 | 4 | 2 |
| fam-text | 2 | 2 | 4 | 2 |
| TOTAL | 12 | 12 | 24 | 12 |

> Manifest pilot-2026-09-08-v2, hash sha256:f1d04d3f2a8812d439d108aa2c00580f98a30f2caef0f9c65cfcb5fd3c71c5a0.
> Screened outcome-blind under difficulty-2026-09-08-v1.1 before any model call.
> Warm-up items build the frozen episode store; they are disjoint from the evaluation items.
> Two task classes only — code generation and debugging. The Test Generator agent is not implemented, so the third task type named in the research question was not studied.
