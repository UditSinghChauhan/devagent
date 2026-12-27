# Development probe: not the evaluation

W3 T1 floor probe: B1 on `gemini-3.5-flash-lite`, the 8 W2 development tasks, one Pacific day (pre-registered in `docs/DECISIONS.md`, 2026-12-17). Development tasks only; nothing here is pooled with the evaluation.

**Resolved: 0 of 8** (official grader). Rule: >= 2 of 8 resolved (official grader) proceeds. **Decision: NO-GO.** W2 on `gemini-3.1-flash-lite`, same tasks: 0 of 8.

| Task | Resolved | Outcome | Calls | Tokens/call | Test runs | W2 3.1 B1: resolved, outcome, calls, tokens/call |
|---|---|---|---|---|---|---|
| `astronomy-commons__lsdb-1349` | no | no_decision (calls) | 60 | 46,129 | 1 | no, no_decision, 54, 28,332 |
| `macbre__sql-metadata-625_interface` | no | no_decision (calls) | 60 | 25,521 | 2 | no, submitted, 37, 35,775 |
| `ultraplot__ultraplot-696` | no | no_decision (calls) | 60 | 31,362 | 0 | no, no_decision, 60, 11,903 |
| `schemathesis__schemathesis-3778` | no | no_decision (calls) | 60 | 27,360 | 0 | no, submitted, 39, 11,978 |
| `pyinfra-dev__pyinfra-1679_interface` | no | no_decision (calls) | 60 | 29,139 | 1 | no, submitted, 45, 18,593 |
| `itsdnns__docsight-437` | no | submitted | 53 | 70,209 | 5 | no, no_decision, 51, 29,876 |
| `celestoai__smolvm-172` | no | no_decision (calls) | 60 | 35,822 | 2 | no, submitted, 40, 33,434 |
| `cs-si__eodag-2176` | no | not completed | | |  | no, submitted, 56, 11,728 |

Test runs: `run` calls that invoked `pytest`, `python -m pytest|unittest`, `tox` or `nox` at command position (the W2 audit's definition).

Not completed (count as not resolved): `cs-si__eodag-2176`

Superseded attempts (infrastructure endings; re-run, never scored):

- `astronomy-commons__lsdb-1349__B1__1`: provider after 38 calls (ProviderOverloadedError: HTTP 503 UNAVAILABLE: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.)
- `schemathesis__schemathesis-3778__B1__1`: provider after 31 calls (ProviderConnectionError: ConnectError: [Errno -3] Temporary failure in name resolution)
- `schemathesis__schemathesis-3778__B1__2`: provider after 31 calls (ProviderConnectionError: ConnectError: [Errno -3] Temporary failure in name resolution)
- `schemathesis__schemathesis-3778__B1__3`: provider after 31 calls (ProviderConnectionError: ConnectError: [Errno -3] Temporary failure in name resolution)
