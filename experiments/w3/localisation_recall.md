# Localisation recall (development tasks; 0 model calls)

Generated 2026-12-18T05:59:55+00:00. Tool `bm25-ident-v1`, top 10 spans per task, the problem statement as the query. The gold patch is used only to score, on the host. Protocol: docs/DECISIONS.md, 2026-12-18, "P's localisation tool".

| Measure | @5 | @10 |
|---|---|---|
| File recall (mean) | 0.513 (n=13) | 0.667 (n=13) |
| Symbol recall (mean) | 0.246 (n=12) | 0.315 (n=12) |
| Tasks with a gold file ranked | 9/13 | 10/13 |
| Tasks with a gold symbol ranked | 6/12 | 6/12 |

| Task | Gold files | Gold symbols | File R@5 | Symbol R@5 | Symbol R@10 | First gold rank |
|---|---|---|---|---|---|---|
| `koxudaxi__datamodel-code-generator-3071` | 1 | 0 | 0.00 | - | - | - |
| `astronomy-commons__lsdb-1349` | 1 | 3 | 1.00 | 0.33 | 0.33 | 1 |
| `macbre__sql-metadata-625_interface` | 1 | 1 | 0.00 | 0.00 | 0.00 | 9 |
| `huggingface__huggingface_hub-4056` | 2 | 2 | 0.50 | 0.50 | 0.50 | 1 |
| `ultraplot__ultraplot-696` | 1 | 1 | 1.00 | 0.00 | 0.00 | 2 |
| `schemathesis__schemathesis-3778` | 1 | 2 | 0.00 | 0.00 | 0.00 | - |
| `pyinfra-dev__pyinfra-1679_interface` | 1 | 3 | 1.00 | 0.00 | 0.00 | 1 |
| `itsdnns__docsight-437` | 2 | 3 | 0.50 | 0.33 | 0.67 | 3 |
| `celestoai__smolvm-172` | 3 | 7 | 0.67 | 0.29 | 0.29 | 1 |
| `cs-si__eodag-2176` | 1 | 1 | 1.00 | 1.00 | 1.00 | 1 |
| `tobymao__sqlglot-7479` | 2 | 1 | 0.00 | 0.00 | 0.00 | - |
| `pyinfra-dev__pyinfra-1665` | 2 | 2 | 0.50 | 0.50 | 1.00 | 1 |
| `pipecat-ai__pipecat-4283` | 2 | 10 | 0.50 | 0.00 | 0.00 | 3 |
