# Table 5 — Pilot-02 scope-contrast analysis (S1 vs S2)

**Source:** experiments/pilot-02/items.jsonl (retrieved_episode_ids, scope_contrast); experiments/pilot-02/aggregate.json (scope_contrast)

| item_id | task_type | family | S1_vs_S2_retrieval | shared_episodes | S2_episodes_from_code_generator | S2_episodes_from_debugger | S0_outcome | S1_outcome | S2_outcome | S2_prompt_cache_hit |
|---|---|---|---|---|---|---|---|---|---|---|
| cg2-eval-01 | code_generation | fam-inventory | DIFFER | 2 | 2 | 1 | pass | pass | pass | no |
| cg2-eval-02 | code_generation | fam-inventory | DIFFER | 2 | 2 | 1 | pass | pass | pass | no |
| cg2-eval-03 | code_generation | fam-parsing | DIFFER | 2 | 2 | 1 | pass | pass | pass | no |
| cg2-eval-04 | code_generation | fam-parsing | IDENTICAL | 3 | 3 | 0 | fail | fail | fail | yes |
| cg2-eval-05 | code_generation | fam-intervals | DIFFER | 2 | 2 | 1 | fail | fail | fail | no |
| cg2-eval-06 | code_generation | fam-intervals | DIFFER | 2 | 2 | 1 | pass | pass | pass | no |
| cg2-eval-07 | code_generation | fam-graph | DIFFER | 2 | 2 | 1 | fail | fail | fail | no |
| cg2-eval-08 | code_generation | fam-graph | DIFFER | 2 | 2 | 1 | pass | pass | pass | no |
| cg2-eval-09 | code_generation | fam-text | IDENTICAL | 3 | 3 | 0 | pass | pass | pass | yes |
| cg2-eval-10 | code_generation | fam-text | IDENTICAL | 3 | 3 | 0 | fail | fail | fail | yes |
| cg2-eval-11 | code_generation | fam-scheduling | DIFFER | 2 | 2 | 1 | pass | pass | pass | no |
| cg2-eval-12 | code_generation | fam-scheduling | IDENTICAL | 3 | 3 | 0 | fail | fail | fail | yes |
| db2-eval-01 | debugging | fam-inventory | DIFFER | 2 | 1 | 2 | pass | pass | pass | no |
| db2-eval-02 | debugging | fam-inventory | IDENTICAL | 3 | 0 | 3 | pass | pass | pass | yes |
| db2-eval-03 | debugging | fam-parsing | DIFFER | 2 | 1 | 2 | pass | pass | pass | no |
| db2-eval-04 | debugging | fam-parsing | DIFFER | 2 | 1 | 2 | pass | pass | pass | no |
| db2-eval-05 | debugging | fam-intervals | DIFFER | 1 | 2 | 1 | pass | pass | pass | no |
| db2-eval-06 | debugging | fam-intervals | DIFFER | 2 | 1 | 2 | pass | pass | pass | no |
| db2-eval-07 | debugging | fam-graph | DIFFER | 2 | 1 | 2 | pass | pass | pass | no |
| db2-eval-08 | debugging | fam-graph | DIFFER | 2 | 1 | 2 | pass | pass | pass | no |
| db2-eval-09 | debugging | fam-text | IDENTICAL | 3 | 0 | 3 | pass | pass | pass | yes |
| db2-eval-10 | debugging | fam-text | IDENTICAL | 3 | 0 | 3 | pass | pass | pass | yes |
| db2-eval-11 | debugging | fam-scheduling | DIFFER | 2 | 1 | 2 | pass | pass | pass | no |
| db2-eval-12 | debugging | fam-scheduling | DIFFER | 2 | 1 | 2 | pass | pass | fail | no |
| TOTAL |  |  | 17 differ / 7 identical | 2.25 |  |  |  |  |  |  |

> Contrast is measured from the ordered retrieved episode ids actually recorded on each row, never from the condition name. Rate = 17/24 = 0.7083.
> On the 7 IDENTICAL items the two memory conditions delivered the same prompt, so those items carry no S1-vs-S2 treatment contrast and the provider served a cache hit.
> Any S1-vs-S2 statement in the paper must be qualified by this denominator.
> **Code-generation detail (verified from these rows):** of the 5 code-generation items that failed under all three conditions (cg2-eval-04, cg2-eval-05, cg2-eval-07, cg2-eval-10, cg2-eval-12), **3 had identical S1/S2 retrieved episode sets** (cg2-eval-04, cg2-eval-10, cg2-eval-12) and 2 differed. This is a count from this pilot only; it supports no generalisation.
