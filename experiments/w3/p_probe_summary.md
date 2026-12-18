# Development probe: not the evaluation

W3 P probe: P on `gemini-3.5-flash-lite`, the 8 W2 development tasks, one Pacific day (pre-registered in `docs/DECISIONS.md`, 2026-12-18). Development tasks only; nothing here is pooled with the evaluation.

**Resolved: 0 of 8** (official grader; 6 completed). Rule: >= 2 of 8 resolved (official grader) proceeds. **Decision: NO-GO.** B1 on the same model and tasks (W3 T1 probe): 0 of 8.

| Task | P resolved | P-pre resolved | Outcome | Calls (Explainer / Test Generator / Code Generator / Debugger / Documentation Writer) | Of which from the cache | Gate runs (passed) | Debugger rounds | B1 3.5: resolved, outcome, calls |
|---|---|---|---|---|---|---|---|---|
| `astronomy-commons__lsdb-1349` | no | no | abstained | 56 (10 / 10 / 18 / 18 / 0) | debugger 12 | 4 (0) | 3 | no, no_decision, 60 |
| `macbre__sql-metadata-625_interface` | no | no | abstained | 56 (10 / 10 / 18 / 18 / 0) | debugger 12 | 4 (0) | 3 | no, no_decision, 60 |
| `ultraplot__ultraplot-696` | no | no | abstained | 49 (10 / 3 / 18 / 18 / 0) | debugger 12 | 4 (0) | 3 | no, no_decision, 60 |
| `schemathesis__schemathesis-3778` | no | no | abstained | 56 (10 / 10 / 18 / 18 / 0) | debugger 12 | 4 (0) | 3 | no, no_decision, 60 |
| `pyinfra-dev__pyinfra-1679_interface` | no | no | abstained | 56 (10 / 10 / 18 / 18 / 0) | debugger 12 | 4 (0) | 3 | no, no_decision, 60 |
| `itsdnns__docsight-437` | no | no | abstained | 56 (10 / 10 / 18 / 18 / 0) | debugger 12 | 4 (0) | 3 | no, submitted, 53 |
| `celestoai__smolvm-172` | no | | not completed | | | |  | no, no_decision, 60 |
| `cs-si__eodag-2176` | no | | not completed | | | |  | not completed |

Gate failure reasons (tasks): the change edits no source file (6)

`edit`/`create` calls by role, all completed tasks: testgen 1

Calls from the cache: a request identical to an earlier one is answered from the response cache, not sampled again.

Not completed (count as not resolved): `celestoai__smolvm-172`, `cs-si__eodag-2176`

Superseded attempts (infrastructure endings; re-run, never scored):

- `celestoai__smolvm-172__P__1`: provider after 19 calls (ProviderOverloadedError: HTTP 503 UNAVAILABLE: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.)
- `celestoai__smolvm-172__P__2`: provider after 19 calls (ProviderOverloadedError: HTTP 503 UNAVAILABLE: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.)
- `celestoai__smolvm-172__P__3`: provider after 19 calls (ProviderOverloadedError: HTTP 503 UNAVAILABLE: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.)
