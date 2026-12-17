# Development results: not the evaluation

Development-pool tasks only. These numbers inform prompts and the W4 projection;
they are not results and must not be reported as such.

- Records: `experiments/w2/smoke_records.jsonl` (2 lines, superseded included)
- Campaign: `w2-smoke`, model `gemini-3.1-flash-lite`
- Tasks: 1; held back by seed: []

## Per condition

| | B0 | B1 |
|---|---|---|
| Scored attempts | 1 | 1 |
| Resolved | 0 (0.0%) | 0 (0.0%) |
| Resolved rate, Wilson 95% CI | 0.0%–79.3% | 0.0%–79.3% |
| Submitted | 1 | 1 |
| Abstained | 0 | 0 |
| No decision (caps, format-error exit) | 0 | 0 |
| No decision: resolved | 0 | 0 |
| No decision: by cause | {} | {} |
| Submission rate | 100.0% | 100.0% |
| Precision (resolved / submitted) | 0.0% | 0.0% |
| False-fix rate | 100.0% | 100.0% |
| Calls per attempt: median | 25 | 13 |
| Calls per attempt: max | 25 | 13 |
| Calls per attempt: mean | 25.0 | 13.0 |
| Tokens per attempt: median | 191,763 | 116,363 |
| Tokens per attempt: max | 191,763 | 116,363 |
| Tokens per attempt: mean | 191,763.0 | 116,363.0 |
| Active seconds per attempt: median | 55.9 | 26.6 |
| Active seconds per attempt: max | 55.9 | 26.6 |
| Tokens per resolved | n/a | n/a |
| Calls per resolved | n/a | n/a |
| Patch did not apply (our grader) | 0 | 0 |
| Graders agree | 1/1 | 1/1 |

## Reliability

| | B0 | B1 |
|---|---|---|
| http_429 | 0 | 0 |
| http_503 | 0 | 0 |
| other_provider_errors | 0 | 0 |
| resumes | 0 | 0 |
| slow_turns | 0 | 0 |

## B1 against B0, paired by task

- Tasks with a scored attempt in both: 1
- Resolved by B1 only: 0; by B0 only: 0; exact McNemar p = n/a
- Tokens (B1 − B0), Wilcoxon signed-rank: n = 1, W+ = 0, W− = 1.0, p = 1.000

With this few tasks these tests have almost no power; they are here to
exercise the analysis, not to compare the conditions.

## Per task

| Task | B0 | B1 |
|---|---|---|
| `huggingface__huggingface_hub-4056` | submitted, unresolved, 25 calls, 191,763 tokens | submitted, unresolved, 13 calls, 116,363 tokens |
