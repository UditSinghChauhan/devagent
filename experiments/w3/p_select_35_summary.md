# Development probe: not the evaluation

W3 P v2 model-selection probe: P on `gemini-3.5-flash-lite`, the 8 W2 development tasks, one Pacific day (pre-registered in `docs/DECISIONS.md`, 2026-12-19, date amended to 2026-12-22). Development tasks only; nothing here is pooled with the evaluation.

**Resolved: 0 of 8** (official grader; 8 completed). Rule: >= 2 of 8 resolved (official grader) selects this model (3.5 first, then 3.1). **Decision: does not select `gemini-3.5-flash-lite`.** B1 on `gemini-3.5-flash-lite`, same tasks (`experiments/w3/probe_records.jsonl`): 0 of 8.

| Task | P resolved | P-pre resolved | Outcome | Calls (Explainer / Test Generator / Code Generator / Debugger / Documentation Writer) | Of which from the cache | Gate runs (passed) | Debugger rounds | B1 on `gemini-3.5-flash-lite`: resolved, outcome, calls |
|---|---|---|---|---|---|---|---|---|
| `astronomy-commons__lsdb-1349` | no | no | abstained | 54 (9 / 8 / 22 / 15 / 0) | explainer 8 | 4 (0) | 3 | no, no_decision, 60 |
| `macbre__sql-metadata-625_interface` | no | no | submitted | 43 (12 / 8 / 22 / 0 / 1) |  | 1 (1) | 0 | no, no_decision, 60 |
| `ultraplot__ultraplot-696` | no | no | abstained | 51 (12 / 2 / 22 / 15 / 0) |  | 4 (0) | 3 | no, no_decision, 60 |
| `schemathesis__schemathesis-3778` | no | no | abstained | 57 (12 / 8 / 22 / 15 / 0) |  | 4 (0) | 3 | no, no_decision, 60 |
| `pyinfra-dev__pyinfra-1679_interface` | no | no | submitted | 43 (12 / 8 / 22 / 0 / 1) |  | 1 (1) | 0 | no, no_decision, 60 |
| `itsdnns__docsight-437` | no | no | abstained | 57 (12 / 8 / 22 / 15 / 0) |  | 4 (0) | 3 | no, submitted, 53 |
| `celestoai__smolvm-172` | no | no | abstained | 52 (12 / 3 / 22 / 15 / 0) |  | 4 (0) | 3 | no, no_decision, 60 |
| `cs-si__eodag-2176` | no | no | abstained | 55 (11 / 7 / 22 / 15 / 0) |  | 4 (0) | 3 | not completed |

Gate failure reasons (tasks): the change edits no source file (3); 9 related test(s) that passed before now fail; no reproduction test: only related tests were checked (1); the reproduction test still fails (exit 1) (1); the reproduction test still fails (exit 2); 4 related test(s) that passed before now fail (1)

`edit`/`create` calls by role, all completed tasks: testgen 6, codegen 14, debugger 2

Calls from the cache: a request identical to an earlier one is answered from the response cache, not sampled again.

Superseded attempts (infrastructure endings; re-run, never scored):

- `astronomy-commons__lsdb-1349__P__1`: provider after 33 calls (ProviderOverloadedError: HTTP 503 UNAVAILABLE: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.)
- `astronomy-commons__lsdb-1349__P__2`: provider after 13 calls (ProviderOverloadedError: HTTP 503 UNAVAILABLE: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.)
