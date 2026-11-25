# Table 2 — Pilot-02 outcomes by condition and task type

**Source:** experiments/pilot-02/matrix.json; experiments/pilot-02/aggregate.json

| condition | scope | task_type | planned | completed | successes | success_rate | provider_failures | infrastructure_failures | cached_items |
|---|---|---|---|---|---|---|---|---|---|
| S0 | NONE | code_generation | 12 | 12 | 7 | 0.5833 | 0 | 0 | 0 |
| S0 | NONE | debugging | 12 | 12 | 12 | 1.0 | 0 | 0 | 0 |
| S1 | OWN_ROLE | code_generation | 12 | 12 | 7 | 0.5833 | 0 | 0 | 0 |
| S1 | OWN_ROLE | debugging | 12 | 12 | 12 | 1.0 | 0 | 0 | 0 |
| S2 | ALL_ROLES | code_generation | 12 | 12 | 7 | 0.5833 | 0 | 0 | 4 |
| S2 | ALL_ROLES | debugging | 12 | 12 | 11 | 0.9167 | 0 | 0 | 3 |
| S0 | NONE | BOTH | 24 | 24 | 19 | 0.7917 | 0 | 0 | 0 |
| S1 | OWN_ROLE | BOTH | 24 | 24 | 19 | 0.7917 | 0 | 0 | 0 |
| S2 | ALL_ROLES | BOTH | 24 | 24 | 18 | 0.75 | 0 | 0 | 7 |

> success_rate = successes / completed. Denominator is 12 per cell, 24 per condition.
> Code-generation rates are identical across S0/S1/S2 (7/12 each); the same five items fail under every condition. Debugging differs by one item only.
> No significance test was performed and none may be inferred.
