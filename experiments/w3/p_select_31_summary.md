# Development probe: not the evaluation

W3 P v2 model-selection probe: P on `gemini-3.1-flash-lite`, the 8 W2 development tasks, one Pacific day (pre-registered in `docs/DECISIONS.md`, 2026-12-19, date amended to 2026-12-22). Development tasks only; nothing here is pooled with the evaluation.

**Resolved: 0 of 8** (official grader; 8 completed). Rule: >= 2 of 8 resolved (official grader) selects this model (3.5 first, then 3.1). **Decision: does not select `gemini-3.1-flash-lite`.** B1 on `gemini-3.1-flash-lite`, same tasks (`experiments/w2/dev_records.jsonl`): 0 of 8.

| Task | P resolved | P-pre resolved | Outcome | Calls (Explainer / Test Generator / Code Generator / Debugger / Documentation Writer) | Of which from the cache | Gate runs (passed) | Debugger rounds | B1 on `gemini-3.1-flash-lite`: resolved, outcome, calls |
|---|---|---|---|---|---|---|---|---|
| `astronomy-commons__lsdb-1349` | no | **yes** | abstained | 55 (11 / 7 / 22 / 15 / 0) |  | 4 (0) | 3 | no, no_decision, 54 |
| `macbre__sql-metadata-625_interface` | no | no | submitted | 43 (12 / 8 / 22 / 0 / 1) |  | 1 (1) | 0 | no, submitted, 37 |
| `ultraplot__ultraplot-696` | no | no | submitted | 43 (12 / 8 / 22 / 0 / 1) |  | 1 (1) | 0 | no, no_decision, 60 |
| `schemathesis__schemathesis-3778` | no | no | submitted | 36 (12 / 8 / 15 / 0 / 1) |  | 1 (1) | 0 | no, submitted, 39 |
| `pyinfra-dev__pyinfra-1679_interface` | no | no | abstained | 46 (10 / 8 / 13 / 15 / 0) |  | 4 (0) | 3 | no, submitted, 45 |
| `itsdnns__docsight-437` | no | no | submitted | 56 (12 / 8 / 20 / 15 / 1) | explainer 12, testgen 4 | 4 (1) | 3 | no, no_decision, 51 |
| `celestoai__smolvm-172` | no | no | submitted | 40 (9 / 8 / 22 / 0 / 1) |  | 1 (1) | 0 | no, submitted, 40 |
| `cs-si__eodag-2176` | no | no | submitted | 42 (11 / 8 / 22 / 0 / 1) |  | 1 (1) | 0 | no, submitted, 56 |

Gate failure reasons (tasks): the reproduction test still fails (exit 1) (1); 1 related test(s) that passed before now fail; no reproduction test: only related tests were checked (1); 14 related test(s) that passed before now fail; no reproduction test: only related tests were checked (1); 4 related test(s) that passed before now fail; no reproduction test: only related tests were checked (1)

`edit`/`create` calls by role, all completed tasks: testgen 16, codegen 34, debugger 8

Calls from the cache: a request identical to an earlier one is answered from the response cache, not sampled again.

Superseded attempts (infrastructure endings; re-run, never scored):

- `itsdnns__docsight-437__P__1`: provider after 41 calls (ProviderConnectionError: RemoteProtocolError: Server disconnected without sending a response.)
