# Cache origins of the scored W2/W3 attempts

32 scored attempts, 156 calls answered from the cache. By origin: {'chain': 84, 'own': 72}. Provider calls during the audit: 0.

Origins: `own` the same attempt (a repeated identical request); `chain` an attempt it supersedes (an infrastructure re-run); `unrecorded_within_attempt` no record has the request id and the entry was written during this attempt (the lost turn of a resume); `outside` another attempt; `unrecorded` none of these.

| Records | Attempt | Calls | Cached | Resumes | Origins |
|---|---|---|---|---|---|
| `experiments/w2/dev_records.jsonl` | `schemathesis__schemathesis-3778__B0__4` | 59 | 15 | 0 | chain 15 |
| `experiments/w3/probe_records.jsonl` | `astronomy-commons__lsdb-1349__B1__2` | 60 | 38 | 0 | chain 38 |
| `experiments/w3/probe_records.jsonl` | `schemathesis__schemathesis-3778__B1__4` | 60 | 31 | 0 | chain 31 |
| `experiments/w3/p_probe_records.jsonl` | `astronomy-commons__lsdb-1349__P__1` | 56 | 12 | 0 | own 12 |
| `experiments/w3/p_probe_records.jsonl` | `macbre__sql-metadata-625_interface__P__1` | 56 | 12 | 0 | own 12 |
| `experiments/w3/p_probe_records.jsonl` | `ultraplot__ultraplot-696__P__1` | 49 | 12 | 0 | own 12 |
| `experiments/w3/p_probe_records.jsonl` | `schemathesis__schemathesis-3778__P__1` | 56 | 12 | 0 | own 12 |
| `experiments/w3/p_probe_records.jsonl` | `pyinfra-dev__pyinfra-1679_interface__P__1` | 56 | 12 | 0 | own 12 |
| `experiments/w3/p_probe_records.jsonl` | `itsdnns__docsight-437__P__1` | 56 | 12 | 0 | own 12 |

Attempts with no cached call: 23.

**Cached responses from outside the attempt's own re-run chain: 0.**

