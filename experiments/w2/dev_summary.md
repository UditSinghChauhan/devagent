# Development results: not the evaluation

Development-pool tasks only. These numbers inform prompts and the W4 projection;
they are not results and must not be reported as such.

- Records: `experiments/w2/dev_records.jsonl` (19 lines, superseded included)
- Campaign: `w2-dev`, model `gemini-3.1-flash-lite`
- Tasks: 8; held back by seed: ['koxudaxi__datamodel-code-generator-3071']

## Per condition

| | B0 | B1 |
|---|---|---|
| Scored attempts | 8 | 8 |
| Resolved | 0 (0.0%) | 0 (0.0%) |
| Resolved rate, Wilson 95% CI | 0.0%–32.4% | 0.0%–32.4% |
| Submitted | 3 | 5 |
| Abstained | 0 | 0 |
| No decision (caps, format-error exit) | 5 | 3 |
| No decision: resolved | 0 | 0 |
| No decision: by cause | {"calls": 3, "tokens": 2} | {"tokens": 2, "calls": 1} |
| Submission rate | 37.5% | 62.5% |
| Precision (resolved / submitted) | 0.0% | 0.0% |
| False-fix rate | 100.0% | 100.0% |
| Calls per attempt: median | 55.0 | 48.0 |
| Calls per attempt: max | 60 | 60 |
| Calls per attempt: mean | 50.0 | 47.8 |
| Tokens per attempt: median | 993,686.5 | 1,080,180.5 |
| Tokens per attempt: max | 1,524,472 | 1,529,953 |
| Tokens per attempt: mean | 956,755.4 | 1,048,673.8 |
| Active seconds per attempt: median | 181.8 | 104.4 |
| Active seconds per attempt: max | 347.2 | 270.1 |
| Tokens per resolved | n/a | n/a |
| Calls per resolved | n/a | n/a |
| Patch did not apply (our grader) | 0 | 0 |
| Graders agree | 8/8 | 8/8 |

## Reliability

| | B0 | B1 |
|---|---|---|
| http_429 | 0 | 0 |
| http_503 | 1 | 1 |
| infrastructure_endings | 3 | 0 |
| other_provider_errors | 12 | 0 |
| resumes | 0 | 0 |
| slow_turns | 0 | 0 |

## B1 against B0, paired by task

- Tasks with a scored attempt in both: 8
- Resolved by B1 only: 0; by B0 only: 0; exact McNemar p = n/a
- Tokens (B1 − B0), Wilcoxon signed-rank: n = 8, W+ = 21.0, W− = 15.0, p = 0.742

With this few tasks these tests have almost no power; they are here to
exercise the analysis, not to compare the conditions.

## Per task

| Task | B0 | B1 |
|---|---|---|
| `astronomy-commons__lsdb-1349` | no_decision, unresolved, 60 calls, 1,156,806 tokens | no_decision, unresolved, 54 calls, 1,529,953 tokens |
| `macbre__sql-metadata-625_interface` | submitted, unresolved, 29 calls, 376,497 tokens | submitted, unresolved, 37 calls, 1,323,691 tokens |
| `ultraplot__ultraplot-696` | no_decision, unresolved, 60 calls, 1,109,792 tokens | no_decision, unresolved, 60 calls, 714,159 tokens |
| `schemathesis__schemathesis-3778` | no_decision, unresolved, 59 calls, 1,524,472 tokens | submitted, unresolved, 39 calls, 467,141 tokens |
| `pyinfra-dev__pyinfra-1679_interface` | submitted, unresolved, 33 calls, 238,563 tokens | submitted, unresolved, 45 calls, 836,670 tokens |
| `itsdnns__docsight-437` | submitted, unresolved, 48 calls, 877,581 tokens | no_decision, unresolved, 51 calls, 1,523,663 tokens |
| `celestoai__smolvm-172` | no_decision, unresolved, 51 calls, 1,513,686 tokens | submitted, unresolved, 40 calls, 1,337,352 tokens |
| `cs-si__eodag-2176` | no_decision, unresolved, 60 calls, 856,646 tokens | submitted, unresolved, 56 calls, 656,761 tokens |
