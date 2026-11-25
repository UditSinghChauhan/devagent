> Generated from the DevAgent repository for Claude Web research context. This package is a derived evidence/context snapshot. The repository experiment artifacts remain the source of truth.

# Provenance

How every number in this package maps back to the repository, and what was
checked. Full-length hashes are in
`paper/evidence/provenance/artifact_hashes.json`.

## 1. Experiment identifiers

| | pilot-01 | pilot-02 |
|---|---|---|
| experiment_id | `pilot-01` | `pilot-02` |
| run_id | `pilot_20260908T003603042518Z_c839fda6` | `pilot_20260908T051443479136Z_66e9a029` |
| canonical role | **ceiling-effect exploratory pilot** | **difficulty-controlled preliminary pilot** |
| manifest_version | `pilot-2026-09-08-v1` | `pilot-2026-09-08-v2` |
| manifest_hash | `sha256:33148245736550acbce00924dce8baca40b70126475c37925c975ae89992989d` | `sha256:f1d04d3f2a8812d439d108aa2c00580f98a30f2caef0f9c65cfcb5fd3c71c5a0` |
| difficulty_protocol | none (unscreened) | `difficulty-2026-09-08-v1.1` |
| task_selection | not recorded | `outcome_blind` |
| held-out items | 30 | 24 |
| warm-up items | 16 | 12 |
| store_identity | `pilot-01-v1@fc2f71ca8749` | `pilot-02-v1@41a6c8e52681` |
| store_episode_count | 14 | 12 |
| store_frozen | True | True |

The free-text `description` field inside pilot-01/config.json predates the
canonical labels and is not used for reporting.

## 2. Model and embedding provenance

Identical across both runs; the task sets are not, which is why the runs are
never pooled.

- Provider `gemini`, model `gemini-3.1-flash-lite`, snapshot `gemini-3.1-flash-lite`, temperature 1.0, max_tokens 16000, fallback_provider `null`.
- Embedding pin `minilm` → implementation `chroma-onnx`, model `all-MiniLM-L6-v2`, 384 dimensions, `onnxruntime-1.23.2`. Local inference; no external embedding API.
- Store `chroma`, collection `pilot_episodes`, cosine, `top_k=3`, threshold 0.3.
- Prompts: `code_generator.system` v1 fingerprint `56bf0fe96a0b0531`; `debugger.system` v1 fingerprint `24a18aca9edb474a`.
- Seed 0, order strategy `manifest`, Python 3.10.12, pytest 9.1.1, sandbox `local_subprocess`.
- Platform `Linux-5.15.167.4-microsoft-standard-WSL2-x86_64-with-glibc2.35`.
- `git_revision` is `null` in both configurations (limitation L5), and runtime
  pacing is not persisted (L6), which is why pilot-01's wall clock is not
  interpreted.

## 3. Artifact hashes (SHA-256, truncated)

### pilot-01 — hash-locked at `experiments/pilot-01.lock.json`

| Artifact | Bytes | SHA-256 | Lock check |
|---|---|---|---|
| `experiments/pilot-01/config.json` | 3,642 | `4ff027ef578ef88e…` | matches lock |
| `experiments/pilot-01/warmup.jsonl` | 30,789 | `7d5823f520c08bf3…` | matches lock |
| `experiments/pilot-01/items.jsonl` | 1,121,280 | `685ebbc0cf4faabe…` | matches lock |
| `experiments/pilot-01/matrix.json` | 2,550 | `824dfb9a420707f9…` | matches lock |
| `experiments/pilot-01/aggregate.json` | 32,227 | `9f03fc4eb0c8c435…` | matches lock |
| `experiments/pilot-01/tables.json` | 6,757 | `0cf7dbb3999360bf…` | matches lock |
| `experiments/pilot-01/chart_success_rate.json` | 1,557 | `8e47e0acf68c3442…` | matches lock |
| `experiments/pilot-01/summary.json` | 4,136 | `bccae84a6a61e053…` | matches lock |

**Lock status: all 8 artifacts byte-identical to the lock.**

### pilot-02

| Artifact | Bytes | SHA-256 | Lock check |
|---|---|---|---|
| `experiments/pilot-02/config.json` | 3,960 | `a6aaac3542c5f129…` | n/a |
| `experiments/pilot-02/warmup.jsonl` | 24,226 | `5f9c8f14657177bd…` | n/a |
| `experiments/pilot-02/items.jsonl` | 999,026 | `da8f803e74dba272…` | n/a |
| `experiments/pilot-02/matrix.json` | 2,621 | `cb1230491ab8f30d…` | n/a |
| `experiments/pilot-02/aggregate.json` | 28,313 | `897e4a18ae514c11…` | n/a |
| `experiments/pilot-02/tables.json` | 7,114 | `e5a06e8c5b9969fc…` | n/a |
| `experiments/pilot-02/chart_success_rate.json` | 1,645 | `4a4c53cdd7701e97…` | n/a |
| `experiments/pilot-02/summary.json` | 5,487 | `3d4606b324885b74…` | n/a |

## 4. Reconciliation status

`paper/evidence/provenance/verify_pilot02.py` recomputes every derived number
from `experiments/pilot-02/items.jsonl` upward and compares it against each
artifact. It imports none of the code that produced them.

**Result: 152 checks passed, 0 failed.** Grouped as: per-cell recomputation vs
`matrix.json` (46), matrix → aggregate (41), tables and chart (26), identity
consistency (11), scope contrast recomputed from recorded episode ids (7),
outcome changes (6), row inventory (6), retrieval internals (4), leakage (4),
pilot-01 lock (1). Full listing:
`paper/evidence/provenance/reconciliation_report.md`.

## 5. Investigations recorded

- `PILOT01_TIMING_NOTE.md` — pilot-01's wall clock and output tokens. The token
  difference is explained by recorded `code_lines`; **the wall-clock
  discrepancy is NOT interpreted**, because runtime pacing is not persisted in
  any artifact. Cross-pilot cost and timing comparisons are withheld from
  Table 6 as a result.

## 6. Test suite

`pytest -q` → **1297 passed**, fully offline (the suite blocks socket creation).
No test requires network access or a credential.

## 7. Bibliography audit

`paper/evidence/references_verified.md`, audited 2026-09-08 against the ACL
Anthology, official arXiv abstract pages and the arXiv export API.
`paper/evidence/provenance/audit_references.py` re-checks it and reports:
12/12 audited papers present, only arXiv DOIs matching their own identifiers
plus one verified ACL DOI, one verified page range, no unguarded novelty or
priority claim. **Zero fabricated DOIs, page numbers or volumes.**

## 8. Evidence-generation tooling

| Script | Purpose |
|---|---|
| `provenance/generate_tables.py` | Rebuilds Tables 1–6 and Figure 3/4 data from the artifacts |
| `provenance/generate_package.py` | Rebuilds the derived members of this package |
| `provenance/verify_pilot02.py` | 152-check independent reconciliation |
| `provenance/audit_references.py` | Bibliography audit |
| `provenance/verify_paper_package.py` | Package integrity and secret scan |

These are evidence tooling. No implementation code under `backend/devagent/`
was modified to produce this package.

## 9. How this package maps back to the repository

| Package file | Derived from |
|---|---|
| `PROJECT_OVERVIEW.md` | `README.md`, `docs/DECISIONS.md` (hand-authored) |
| `EXPERIMENT_FACTS.md` | `paper/evidence/experiment_facts.md` (generated) |
| `PILOT_RESULTS.md` | `experiments/pilot-0{1,2}/*` (hand-authored) |
| `VERIFIED_TABLES.md` | `paper/evidence/tables/*.md` (generated, verbatim) |
| `LITERATURE_AND_CITATIONS.md` | `references_verified.md` + `literature_claims.md` (generated) |
| `PAPER_STRUCTURE.md` | `paper/evidence/manuscript_skeleton.md` (generated) |
| `REVIEW2_REQUIREMENTS.md` | `paper/evidence/review2_alignment.md` (hand-authored) |
| `RESEARCH_METHOD_AND_ARCHITECTURE.md` | `README.md`, `docs/DECISIONS.md`, figures (hand-authored) |
| `LIMITATIONS_AND_CLAIMS.md` | `paper/evidence/experiment_facts.md` §17–§20 (hand-authored) |
| `PROVENANCE.md` | live hashes + `paper/evidence/provenance/*` (generated) |

Nothing in this package is authoritative on its own. Where it disagrees with
`experiments/`, the experiment artifacts win.

## 10. What is deliberately absent

- No API keys, credentials or `.env` contents. The repository ships only
  `.env.example`, which contains variable names and placeholders.
- No raw chat logs, prompt/response dumps or conversation transcripts.
- No final manuscript prose.
- No long verbatim quotations from cited papers — findings are paraphrased.
- No statistic that was not computed by the recorded pipeline.
- No implementation-completeness percentage; none has been measured.

*Package regenerated 2026-09-08.*
