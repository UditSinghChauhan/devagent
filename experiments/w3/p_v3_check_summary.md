# P v3's development check: not the evaluation

`w3-p-v3-check` on `gemini-3.1-flash-lite`. Five development tasks, one attempt each: too few to compare the conditions.

**Rule:** go on to the freeze steps (the resolved count plays no part)

| Task | Condition | Ending | Resolved | P-pre resolved | Test | Review | Calls | Requests | Active min | Thought tokens | Cap hit |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `PennyLaneAI__pennylane-7671` | B1 | submitted | yes | – | – | – | 17 | 18 | 2.0 | 3,851 | none |
| `PennyLaneAI__pennylane-7671` | P | submitted | yes | yes | right | kept | 29 | 36 | 11.9 | 7,896 | none |
| `stfc__PSyclone-3000` | B1 | budget_exhausted | no | – | – | – | 60 | 61 | 9.5 | 8,873 | calls |
| `stfc__PSyclone-3000` | P | abstained | no | no | none | none | 43 | 52 | 1.5 | 8,505 | none |
| `openai__openai-agents-python-2144` | B1 | submitted | no | – | – | – | 27 | 27 | 3.8 | 8,837 | none |
| `openai__openai-agents-python-2144` | P | abstained | no | no | none | none | 42 | 42 | 3.4 | 13,899 | none |
| `django-guardian__django-guardian-904` | B1 | submitted | yes | – | – | – | 29 | 34 | 4.5 | 3,722 | none |
| `django-guardian__django-guardian-904` | P | submitted | yes | yes | right | kept | 31 | 32 | 11.7 | 6,198 | none |
| `tobymao__sqlglot-6389` | B1 | submitted | no | – | – | – | 32 | 33 | 6.4 | 6,397 | none |
| `tobymao__sqlglot-6389` | P | submitted | no | no | right | kept | 35 | 35 | 5.3 | 9,448 | none |

Test: the one P ended with. *right* fails on base and passes with the gold patch; *wrong* also fails with the gold patch; *none* means P had no valid test.

## B1

- Scored: 5; not scored: 0
- Resolved: 2; submitted: 4, of which wrong: 2; abstained: 0
- Ended on a cap: calls 1, time 0, tokens 0
- Calls per attempt: mean 33.0, median 29, max 60; requests: 173

## P

- Scored: 5; not scored: 0
- Resolved: 2; submitted: 3, of which wrong: 1; abstained: 2
- Ended on a cap: calls 0, time 0, tokens 0
- Calls per attempt: mean 36.0, median 35, max 43; requests: 197
- P-pre resolved: 2; correct but not submitted: 0; wrong and held back: 2
- P-pre empty: 0; Code Generator abstained: 0 (an attempt can be in both; neither counts as wrong and held back)
- Submitted with a test that fails with the gold patch: 0

## P attempts that ended on a cap

These are not submissions.

None.

## P in detail

- `PennyLaneAI__pennylane-7671`: tests: original right; calls: codegen 15, docwriter 1, explainer 8, test_review 1, testgen 4
- `stfc__PSyclone-3000`: tests: none; calls: codegen 20, explainer 9, testgen 14; abstained: no_valid_reproduction_test
- `openai__openai-agents-python-2144`: tests: none; calls: codegen 20, explainer 8, testgen 14; abstained: no_valid_reproduction_test
- `django-guardian__django-guardian-904`: tests: original right; calls: codegen 10, docwriter 1, explainer 9, test_review 1, testgen 10
- `tobymao__sqlglot-6389`: tests: original right; calls: codegen 19, docwriter 1, explainer 10, test_review 1, testgen 4

## Main-run projection

101.9 requests per task for B0, B1 and P; 3,057 for batch A (30 tasks), 7 days at 450 a day. B0 is from the control, on other tasks. Attempts re-run after an outage are not included (3 here).
