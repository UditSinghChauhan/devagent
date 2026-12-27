# Budget-exhaustion analysis (development tasks; 0 model calls)

Generated 2026-12-18T05:20:06+00:00. Sources: `experiments/w3/probe_records.jsonl`, `experiments/w2/dev_records.jsonl`. The gold patch is used only to locate the files a fix touches; it never reaches a prompt or a tool. Definitions are in `budget_analysis.json`.

| | B0 gemini-3.1-flash-lite | B1 gemini-3.1-flash-lite | B1 gemini-3.5-flash-lite |
|---|---|---|---|
| Attempts | 8 | 8 | 7 |
| Resolved | 0 | 0 | 0 |
| Ended at the call cap | 3 | 1 | 6 |
| Median calls before first edit (any file; editors only) | 8.5 | 5.5 | 39.0 |
| Attempts that never edited | 0 | 0 | 3 |
| Median calls before first view of a gold file (viewers only) | 2.5 | 1.0 | 5 |
| Attempts that never viewed a gold file | 2 | 2 | 2 |
| Attempts that edited a gold file | 5 | 5 | 2 |
| Median calls before first gold-file edit (editors only) | 30 | 38 | 45.0 |
| Median repeated views (per attempt) | 13.0 | 9.0 | 12 |
| Median view window (lines) | 34.5 | 46 | 66.0 |
| Attempts with a test run | 2 | 0 | 5 |
| Median input tokens, first call | 1627.0 | 2090.0 | 2078 |
| Median input tokens, call 30 | 20176 | 25024.5 | 30939 |
| Median input tokens, last call | 30288.5 | 32882.5 | 55108 |
| Median growth per call (tokens) | 562.0 | 624.5 | 899 |

Share of calls, by the call's main action:

| | B0 gemini-3.1-flash-lite | B1 gemini-3.1-flash-lite | B1 gemini-3.5-flash-lite |
|---|---|---|---|
| edit | 26% | 19% | 4% |
| test | 0% | 0% | 3% |
| view | 38% | 30% | 43% |
| search | 26% | 34% | 31% |
| script | 8% | 15% | 19% |
| other | 2% | 1% | 0% |
| submit | 1% | 1% | 0% |
| no_tool | 0% | 0% | 0% |

## Per attempt

| Attempt | Model | Outcome | Calls | Before 1st edit | Before 1st gold view | Before 1st gold edit | Repeated views | Tests | Tokens first → last |
|---|---|---|---|---|---|---|---|---|---|
| `astronomy-commons__lsdb-1349` B1 | 3.5-flash-lite | no_decision (calls) | 60 | 54 | 5 | 54 | 8 | 1 | 1,927 → 94,114 |
| `macbre__sql-metadata-625_interface` B1 | 3.5-flash-lite | no_decision (calls) | 60 | 42 | never | never | 7 | 2 | 1,662 → 42,205 |
| `ultraplot__ultraplot-696` B1 | 3.5-flash-lite | no_decision (calls) | 60 | 3 | 17 | never | 12 | 0 | 2,078 → 55,108 |
| `schemathesis__schemathesis-3778` B1 | 3.5-flash-lite | no_decision (calls) | 60 | never | never | never | 19 | 0 | 2,102 → 42,859 |
| `pyinfra-dev__pyinfra-1679_interface` B1 | 3.5-flash-lite | no_decision (calls) | 60 | never | 1 | never | 34 | 1 | 2,544 → 46,324 |
| `itsdnns__docsight-437` B1 | 3.5-flash-lite | submitted | 53 | 36 | 5 | 36 | 11 | 5 | 2,073 → 116,052 |
| `celestoai__smolvm-172` B1 | 3.5-flash-lite | no_decision (calls) | 60 | never | 2 | never | 38 | 2 | 3,694 → 61,481 |
| `astronomy-commons__lsdb-1349` B1 | 3.1-flash-lite | no_decision (tokens) | 54 | 3 | 1 | 34 | 16 | 0 | 1,927 → 39,438 |
| `astronomy-commons__lsdb-1349` B0 | 3.1-flash-lite | no_decision (calls) | 60 | 13 | 9 | 19 | 36 | 0 | 1,464 → 31,916 |
| `macbre__sql-metadata-625_interface` B1 | 3.1-flash-lite | submitted | 37 | 2 | 10 | never | 9 | 0 | 1,662 → 65,430 |
| `macbre__sql-metadata-625_interface` B0 | 3.1-flash-lite | submitted | 29 | 1 | never | never | 3 | 1 | 1,199 → 19,319 |
| `ultraplot__ultraplot-696` B1 | 3.1-flash-lite | no_decision (calls) | 60 | 1 | never | never | 5 | 0 | 2,078 → 14,132 |
| `ultraplot__ultraplot-696` B0 | 3.1-flash-lite | no_decision (calls) | 60 | 1 | 18 | never | 24 | 0 | 1,615 → 30,374 |
| `schemathesis__schemathesis-3778` B0 | 3.1-flash-lite | no_decision (tokens) | 59 | 1 | never | never | 11 | 0 | 1,639 → 49,935 |
| `schemathesis__schemathesis-3778` B1 | 3.1-flash-lite | submitted | 39 | 8 | never | never | 8 | 0 | 2,102 → 18,089 |
| `pyinfra-dev__pyinfra-1679_interface` B0 | 3.1-flash-lite | submitted | 33 | 14 | 2 | 30 | 10 | 1 | 2,081 → 12,343 |
| `pyinfra-dev__pyinfra-1679_interface` B1 | 3.1-flash-lite | submitted | 45 | 2 | 1 | 38 | 11 | 0 | 2,544 → 26,327 |
| `itsdnns__docsight-437` B1 | 3.1-flash-lite | no_decision (tokens) | 51 | 41 | 1 | 41 | 9 | 0 | 2,073 → 44,789 |
| `itsdnns__docsight-437` B0 | 3.1-flash-lite | submitted | 48 | 31 | 3 | 37 | 10 | 0 | 1,610 → 30,203 |
| `celestoai__smolvm-172` B1 | 3.1-flash-lite | submitted | 40 | 8 | 1 | 8 | 14 | 0 | 3,694 → 50,810 |
| `celestoai__smolvm-172` B0 | 3.1-flash-lite | no_decision (tokens) | 51 | 10 | 1 | 10 | 20 | 0 | 3,231 → 45,121 |
| `cs-si__eodag-2176` B0 | 3.1-flash-lite | no_decision (calls) | 60 | 7 | 2 | 42 | 15 | 0 | 2,947 → 22,725 |
| `cs-si__eodag-2176` B1 | 3.1-flash-lite | submitted | 56 | 21 | 1 | 46 | 6 | 0 | 3,410 → 20,835 |
