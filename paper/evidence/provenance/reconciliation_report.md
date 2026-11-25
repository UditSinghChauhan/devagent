# Pilot-02 reconciliation report

Generated 2026-09-08T15:10:48.566975+00:00 by `paper/evidence/provenance/verify_pilot02.py`.

Every derived number is recomputed from `experiments/pilot-02/items.jsonl` and
compared against what the artifacts recorded. This script imports none of the code
that produced those artifacts.

**Result: 152 checks passed, 0 failed.**

## Row inventory (6 checks)

- PASS row count == 72: got 72
- PASS warmup row count == 12: got 12
- PASS unique (item,scope) pairs == 72
- PASS item ids == manifest ids
- PASS every row is completed: Counter({'completed': 72})
- PASS no unscored row claims success

## Per-cell recomputation vs matrix.json (46 checks)

- PASS S0xcode_generation recorded: 12 vs 12
- PASS S0xcode_generation completed
- PASS S0xcode_generation successes: 7 vs 7
- PASS S0xcode_generation rate
- PASS S0xcode_generation cached: 0 vs 0
- PASS S0xcode_generation planned==12
- PASS S0xdebugging recorded: 12 vs 12
- PASS S0xdebugging completed
- PASS S0xdebugging successes: 12 vs 12
- PASS S0xdebugging rate
- PASS S0xdebugging cached: 0 vs 0
- PASS S0xdebugging planned==12
- PASS S0xdebugging reproduced_failure: 12 vs 12
- PASS S0xdebugging fixed: 12 vs 12
- PASS S0xdebugging success==fixed
- PASS S1xcode_generation recorded: 12 vs 12
- PASS S1xcode_generation completed
- PASS S1xcode_generation successes: 7 vs 7
- PASS S1xcode_generation rate
- PASS S1xcode_generation cached: 0 vs 0
- PASS S1xcode_generation planned==12
- PASS S1xdebugging recorded: 12 vs 12
- PASS S1xdebugging completed
- PASS S1xdebugging successes: 12 vs 12
- PASS S1xdebugging rate
- PASS S1xdebugging cached: 0 vs 0
- PASS S1xdebugging planned==12
- PASS S1xdebugging reproduced_failure: 12 vs 12
- PASS S1xdebugging fixed: 12 vs 12
- PASS S1xdebugging success==fixed
- PASS S2xcode_generation recorded: 12 vs 12
- PASS S2xcode_generation completed
- PASS S2xcode_generation successes: 7 vs 7
- PASS S2xcode_generation rate
- PASS S2xcode_generation cached: 4 vs 4
- PASS S2xcode_generation planned==12
- PASS S2xdebugging recorded: 12 vs 12
- PASS S2xdebugging completed
- PASS S2xdebugging successes: 11 vs 11
- PASS S2xdebugging rate
- PASS S2xdebugging cached: 3 vs 3
- PASS S2xdebugging planned==12
- PASS S2xdebugging reproduced_failure: 12 vs 12
- PASS S2xdebugging fixed: 11 vs 11
- PASS S2xdebugging success==fixed
- PASS matrix totals

## Matrix to aggregate (41 checks)

- PASS agg S0 completed
- PASS agg S0 successes: 19 vs 19
- PASS agg S0 rate
- PASS agg S0 == sum(cells)
- PASS agg S0 input tokens: 22576 vs 22576
- PASS agg S0 output tokens
- PASS agg S0 cached
- PASS agg S0 cost is null (no price table)
- PASS agg S0 abstentions
- PASS agg S0 mean_retrieved: 0.0
- PASS agg S0 mean_candidates
- PASS agg S0 mean_family_matches
- PASS agg S0 role_composition: {} vs {}
- PASS agg S1 completed
- PASS agg S1 successes: 19 vs 19
- PASS agg S1 rate
- PASS agg S1 == sum(cells)
- PASS agg S1 input tokens: 35231 vs 35231
- PASS agg S1 output tokens
- PASS agg S1 cached
- PASS agg S1 cost is null (no price table)
- PASS agg S1 abstentions
- PASS agg S1 mean_retrieved: 3.0
- PASS agg S1 mean_candidates
- PASS agg S1 mean_family_matches
- PASS agg S1 role_composition: {'code_generator': 36, 'debugger': 36} vs {'code_generator': 36, 'debugger': 36}
- PASS agg S1 mean_top_similarity
- PASS agg S2 completed
- PASS agg S2 successes: 18 vs 18
- PASS agg S2 rate
- PASS agg S2 == sum(cells)
- PASS agg S2 input tokens: 35292 vs 35292
- PASS agg S2 output tokens
- PASS agg S2 cached
- PASS agg S2 cost is null (no price table)
- PASS agg S2 abstentions
- PASS agg S2 mean_retrieved: 3.0
- PASS agg S2 mean_candidates
- PASS agg S2 mean_family_matches
- PASS agg S2 role_composition: {'code_generator': 38, 'debugger': 34} vs {'code_generator': 38, 'debugger': 34}
- PASS agg S2 mean_top_similarity

## Outcome changes (6 checks)

- PASS rescued recomputed: 0 vs 0
- PASS harmful recomputed: 1 vs 1
- PASS unchanged recomputed: 47 vs 47
- PASS changes sum to 48
- PASS comparisons list length 48
- PASS comparisons classification tally

## Scope contrast from recorded episode ids (7 checks)

- PASS scope_contrast differing: 17 vs 17
- PASS scope_contrast identical: 7 vs 7
- PASS scope_contrast identical ids
- PASS scope_contrast rate
- PASS scope_contrast mean shared
- PASS per-row scope_contrast flags match recorded ids: []
- PASS S0 rows carry no contrast flag

## Retrieval internals (4 checks)

- PASS retrieval internals consistent across all 72 rows
- PASS every retrieved episode traces to a warm-up task: stray: []
- PASS no held-out task id appears as a retrieved episode's task
- PASS distinct episodes retrieved == store episode count: 12 of 12

## Identity consistency (11 checks)

- PASS single provider
- PASS single model name
- PASS single model snapshot
- PASS two prompt fingerprints: {'56bf0fe96a0b0531', '24a18aca9edb474a'}
- PASS prompt fingerprints match config
- PASS store version consistent on every row
- PASS store frozen on every row
- PASS embedding model on memory rows: {'all-MiniLM-L6-v2'}
- PASS embedding is MiniLM not a hash fallback
- PASS store snapshot matches config
- PASS memory config identical on every row except scope

## Leakage (4 checks)

- PASS all stored episodes are warm-up split
- PASS warm-up rows are the 12 warm-up manifest items
- PASS no warm-up id collides with an evaluation id
- PASS no episode text mentions an evaluation item id

## Tables and chart (26 checks)

- PASS table_2 has 6 cells
- PASS table2 S0xcode_generation successes: 7 vs 7
- PASS table2 S0xcode_generation completed
- PASS table2 S0xdebugging successes: 12 vs 12
- PASS table2 S0xdebugging completed
- PASS table2 S1xcode_generation successes: 7 vs 7
- PASS table2 S1xcode_generation completed
- PASS table2 S1xdebugging successes: 12 vs 12
- PASS table2 S1xdebugging completed
- PASS table2 S2xcode_generation successes: 7 vs 7
- PASS table2 S2xcode_generation completed
- PASS table2 S2xdebugging successes: 11 vs 11
- PASS table2 S2xdebugging completed
- PASS chart S0
- PASS chart S0 carries denominator
- PASS chart S0/code_generation
- PASS chart S0/debugging
- PASS chart S1
- PASS chart S1 carries denominator
- PASS chart S1/code_generation
- PASS chart S1/debugging
- PASS chart S2
- PASS chart S2 carries denominator
- PASS chart S2/code_generation
- PASS chart S2/debugging
- PASS tables scope_contrast matches aggregate

## Pilot-01 integrity (1 checks)

- PASS pilot-01 byte-identical (8 artifacts)

## Failures

None. No discrepancy was found in any artifact.
