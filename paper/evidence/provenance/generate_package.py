"""Regenerate the derived members of paper/DEVAGENT_PAPER_CONTEXT/.

Five files are derived by concatenation from paper/evidence/ and are rebuilt
here so a correction to an evidence source propagates into the package:

    EXPERIMENT_FACTS.md        <- experiment_facts.md
    LITERATURE_AND_CITATIONS.md<- references_verified.md + literature_claims.md
    PAPER_STRUCTURE.md         <- manuscript_skeleton.md
    VERIFIED_TABLES.md         <- tables/*.md (verbatim)
    PROVENANCE.md              <- live hashes + provenance/*

The other five package files are hand-authored and are NOT touched here:
PROJECT_OVERVIEW, PILOT_RESULTS, REVIEW2_REQUIREMENTS,
RESEARCH_METHOD_AND_ARCHITECTURE, LIMITATIONS_AND_CLAIMS.

Run after generate_tables.py:

    .venv/bin/python paper/evidence/provenance/generate_package.py
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

EV = Path("paper/evidence")
PKG = Path("paper/DEVAGENT_PAPER_CONTEXT")
HEADER = ("> Generated from the DevAgent repository for Claude Web research context. "
          "This package is a derived evidence/context snapshot. The repository "
          "experiment artifacts remain the source of truth.\n\n")
digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
strip_title = lambda t: t.split("\n", 1)[1].lstrip("\n")

# ---------------- EXPERIMENT_FACTS.md ------------------------------------
src = (EV / "experiment_facts.md").read_text()
body = strip_title(src)
body = body[body.index("Verified factual statements"):]
(PKG / "EXPERIMENT_FACTS.md").write_text(HEADER + """# Experiment facts

*Carried across verbatim from `paper/evidence/experiment_facts.md`, the verified
fact sheet: every numerical statement carries the artifact path it was read from.
Section numbers (§1–§20) are stable and are referenced by `PAPER_STRUCTURE.md`,
`PILOT_RESULTS.md` and `LIMITATIONS_AND_CLAIMS.md`. Limitation labels L1–L20 in
§18 are the single numbering scheme used across the whole package.*

*Reconciliation: all 152 checks in
`paper/evidence/provenance/reconciliation_report.md` passed, recomputing every
derived number from `experiments/pilot-02/items.jsonl` upward.*

---

""" + body)

# ---------------- LITERATURE_AND_CITATIONS.md ----------------------------
refs = strip_title((EV / "references_verified.md").read_text()).rstrip()
claims = strip_title((EV / "literature_claims.md").read_text()).rstrip()
(PKG / "LITERATURE_AND_CITATIONS.md").write_text(HEADER + """# Literature and citations

*Sources: `paper/evidence/references_verified.md` (bibliographic metadata,
audited 2026-09-08) and `paper/evidence/literature_claims.md` (claim-to-source
matrix). Both are reproduced below in full so this package is self-contained.*

**Two rules govern every citation in this paper:**

1. **Fields marked "not verified from authoritative source" must be confirmed
   from the publisher before an entry enters the bibliography.** Nothing here was
   filled in from memory; unverifiable fields say so instead of guessing.
2. **The paper claims no novelty for episodic memory, shared multi-agent memory,
   experience reuse, cross-role transfer or role-aware retrieval.** Prior work in
   this very bibliography establishes all five. The gap is empirical — see
   "Our research gap" in Part 2.

Verification used, in priority order: the ACL Anthology's own landing page and
published BibTeX; official arXiv abstract pages; the arXiv export API as an
independent cross-check of titles, author order and dates. DBLP was attempted and
was unavailable (anti-bot challenge page); no generated summary, HuggingFace
paper page or blog was used as bibliographic authority.

**Quotation policy.** This package is evidence, not the manuscript. Findings from
cited works are paraphrased with a pointer to the source; long verbatim quotations
are not reproduced here. Consult each paper for its exact wording before quoting
it in the manuscript.

---

# Part 1 — Verified bibliography

""" + refs + """

---

# Part 2 — Claim-to-source matrix

""" + claims + "\n")

# ---------------- PAPER_STRUCTURE.md -------------------------------------
skel = strip_title((EV / "manuscript_skeleton.md").read_text())
skel = skel[skel.index("Section-by-section guidance"):]
(PKG / "PAPER_STRUCTURE.md").write_text(HEADER + """# Paper structure

*Carried across from `paper/evidence/manuscript_skeleton.md`.*

**This file contains no manuscript prose and none should be copied from it as
text.** It gives, for each section: its purpose, the factual points available,
the evidence backing each point, the figures and tables to cite, and the claims
that need cautious wording.

Cross-references used below:

- `facts §N` → section N of `EXPERIMENT_FACTS.md`.
- `L1`–`L20` → the canonical limitations in `EXPERIMENT_FACTS.md` §18, also
  reproduced in `LIMITATIONS_AND_CLAIMS.md` Part 3.
- `[n]` → reference n in `LITERATURE_AND_CITATIONS.md` Part 1.
- Tables 1–6 → `VERIFIED_TABLES.md`. Figures 1–4 →
  `paper/evidence/figures/FIGURES.md`.

""" + skel)

# ---------------- VERIFIED_TABLES.md -------------------------------------
order = [
    ("table1_task_distribution", "Task distribution (pilot-02)"),
    ("table2_outcomes_by_condition", "Outcomes by condition and task type (pilot-02)"),
    ("table3_retrieval_statistics", "Retrieval statistics (pilot-02)"),
    ("table4_inference_usage", "Inference and token usage (pilot-02)"),
    ("table5_scope_contrast", "Scope-contrast analysis, S1 vs S2 (pilot-02)"),
    ("table6_pilot01_vs_pilot02", "Pilot-01 versus Pilot-02 (side by side, never pooled)"),
]
parts = [HEADER.rstrip("\n"), "", "# Verified tables", "",
         "Reproduced verbatim from `paper/evidence/tables/*.md`, which are generated by",
         "`paper/evidence/provenance/generate_tables.py` from the recorded experiment",
         "artifacts. Numbers and denominators are copied, not retyped, and no statistic",
         "here was computed for this package.", "",
         "**Rules that travel with these tables:**", "",
         "- Every rate carries its denominator. A rate with no denominator is null, not zero.",
         "- **`—` means null, never 0.** Under S0 no retrieval was performed, so its",
         "  similarity statistics are undefined rather than zero.",
         "- Pilot-01 and pilot-02 are never pooled, added, averaged or plotted together.",
         "- Pilot-01 is the **ceiling-effect exploratory pilot**; pilot-02 is the",
         "  **difficulty-controlled preliminary pilot**. These are the canonical labels.",
         "- No significance test, p-value, confidence interval or error bar exists for any",
         "  number below, because none was computed.",
         "- Cost is in tokens. `cost_usd` is null everywhere: no price table is shipped.",
         "- Cross-pilot token and wall-clock comparisons are **not interpreted** — see",
         "  `paper/evidence/provenance/PILOT01_TIMING_NOTE.md`.", "",
         "## Contents", ""]
for i, (_, title) in enumerate(order, 1):
    parts.append(f"{i}. Table {i} — {title}")
parts += ["", "---", ""]
for stem, _ in order:
    parts += [(EV / "tables" / f"{stem}.md").read_text().rstrip(), "",
              f"*CSV form: `paper/evidence/tables/{stem}.csv`*", "", "---", ""]
(PKG / "VERIFIED_TABLES.md").write_text("\n".join(parts).rstrip() + "\n")

# ---------------- PROVENANCE.md ------------------------------------------
ARTS = ["config.json", "warmup.jsonl", "items.jsonl", "matrix.json",
        "aggregate.json", "tables.json", "chart_success_rate.json", "summary.json"]
cfg1 = json.loads(Path("experiments/pilot-01/config.json").read_text())
cfg2 = json.loads(Path("experiments/pilot-02/config.json").read_text())
lock = json.loads(Path("experiments/pilot-01.lock.json").read_text())

rows1, rows2, drift = [], [], []
for name in ARTS:
    p1, p2 = Path("experiments/pilot-01") / name, Path("experiments/pilot-02") / name
    h1, h2 = digest(p1), digest(p2)
    want = lock["files"][name]["sha256"]
    if h1 != want:
        drift.append(name)
    rows1.append(f"| `experiments/pilot-01/{name}` | {p1.stat().st_size:,} | `{h1[:16]}…` | "
                 f"{'matches lock' if h1 == want else '**DRIFT**'} |")
    rows2.append(f"| `experiments/pilot-02/{name}` | {p2.stat().st_size:,} | `{h2[:16]}…` | n/a |")

lines = [HEADER.rstrip("\n"), "", "# Provenance", "",
         "How every number in this package maps back to the repository, and what was",
         "checked. Full-length hashes are in",
         "`paper/evidence/provenance/artifact_hashes.json`.",
         "", "## 1. Experiment identifiers", "",
         "| | pilot-01 | pilot-02 |", "|---|---|---|",
         f"| experiment_id | `{cfg1['experiment_id']}` | `{cfg2['experiment_id']}` |",
         f"| run_id | `{cfg1['run_id']}` | `{cfg2['run_id']}` |",
         "| canonical role | **ceiling-effect exploratory pilot** | "
         "**difficulty-controlled preliminary pilot** |",
         f"| manifest_version | `{cfg1['manifest_version']}` | `{cfg2['manifest_version']}` |",
         f"| manifest_hash | `{cfg1['manifest_hash']}` | `{cfg2['manifest_hash']}` |",
         f"| difficulty_protocol | none (unscreened) | `{cfg2['difficulty_protocol']}` |",
         f"| task_selection | not recorded | `{cfg2['task_selection']}` |",
         f"| held-out items | {cfg1['manifest_item_count']} | {cfg2['manifest_item_count']} |",
         f"| warm-up items | {cfg1['warmup_item_count']} | {cfg2['warmup_item_count']} |",
         f"| store_identity | `{cfg1['store_identity']}` | `{cfg2['store_identity']}` |",
         f"| store_episode_count | {cfg1['store_episode_count']} | {cfg2['store_episode_count']} |",
         f"| store_frozen | {cfg1['store_frozen']} | {cfg2['store_frozen']} |",
         "",
         "The free-text `description` field inside pilot-01/config.json predates the",
         "canonical labels and is not used for reporting.",
         "", "## 2. Model and embedding provenance", "",
         "Identical across both runs; the task sets are not, which is why the runs are",
         "never pooled.", "",
         f"- Provider `{cfg2['provider']}`, model `{cfg2['model_name']}`, snapshot "
         f"`{cfg2['model_snapshot']}`, temperature {cfg2['temperature']}, "
         f"max_tokens {cfg2['max_tokens']}, fallback_provider `null`.",
         f"- Embedding pin `{cfg2['embedding_backend']}` → implementation "
         f"`{cfg2['embedding_implementation']}`, model `{cfg2['embedding_model']}`, "
         f"{cfg2['embedding_dim']} dimensions, `{cfg2['embedding_version']}`. Local "
         "inference; no external embedding API.",
         f"- Store `{cfg2['store_backend']}`, collection `{cfg2['store_collection']}`, "
         f"cosine, `top_k={cfg2['memory']['top_k']}`, "
         f"threshold {cfg2['memory']['similarity_threshold']}.",
         "- Prompts: " + "; ".join(
             f"`{p['prompt_id']}` {p['version']} fingerprint `{p['fingerprint']}`"
             for p in cfg2["prompts"]) + ".",
         f"- Seed {cfg2['seed']}, order strategy `{cfg2['order_strategy']}`, "
         f"Python {cfg2['python_version']}, pytest {cfg2['pytest_version']}, "
         f"sandbox `{cfg2['sandbox_backend']}`.",
         f"- Platform `{cfg2['platform']}`.",
         "- `git_revision` is `null` in both configurations (limitation L5), and runtime",
         "  pacing is not persisted (L6), which is why pilot-01's wall clock is not",
         "  interpreted.",
         "", "## 3. Artifact hashes (SHA-256, truncated)", "",
         "### pilot-01 — hash-locked at `experiments/pilot-01.lock.json`", "",
         "| Artifact | Bytes | SHA-256 | Lock check |", "|---|---|---|---|"] + rows1 + [
         "", f"**Lock status: {'all 8 artifacts byte-identical to the lock' if not drift else 'DRIFT in ' + ', '.join(drift)}.**",
         "", "### pilot-02", "", "| Artifact | Bytes | SHA-256 | Lock check |",
         "|---|---|---|---|"] + rows2 + [
         "", "## 4. Reconciliation status", "",
         "`paper/evidence/provenance/verify_pilot02.py` recomputes every derived number",
         "from `experiments/pilot-02/items.jsonl` upward and compares it against each",
         "artifact. It imports none of the code that produced them.", "",
         "**Result: 152 checks passed, 0 failed.** Grouped as: per-cell recomputation vs",
         "`matrix.json` (46), matrix → aggregate (41), tables and chart (26), identity",
         "consistency (11), scope contrast recomputed from recorded episode ids (7),",
         "outcome changes (6), row inventory (6), retrieval internals (4), leakage (4),",
         "pilot-01 lock (1). Full listing:",
         "`paper/evidence/provenance/reconciliation_report.md`.", "",
         "## 5. Investigations recorded", "",
         "- `PILOT01_TIMING_NOTE.md` — pilot-01's wall clock and output tokens. The token",
         "  difference is explained by recorded `code_lines`; **the wall-clock",
         "  discrepancy is NOT interpreted**, because runtime pacing is not persisted in",
         "  any artifact. Cross-pilot cost and timing comparisons are withheld from",
         "  Table 6 as a result.",
         "", "## 6. Test suite", "",
         "`pytest -q` → **1297 passed**, fully offline (the suite blocks socket creation).",
         "No test requires network access or a credential.", "",
         "## 7. Bibliography audit", "",
         "`paper/evidence/references_verified.md`, audited 2026-09-08 against the ACL",
         "Anthology, official arXiv abstract pages and the arXiv export API.",
         "`paper/evidence/provenance/audit_references.py` re-checks it and reports:",
         "12/12 audited papers present, only arXiv DOIs matching their own identifiers",
         "plus one verified ACL DOI, one verified page range, no unguarded novelty or",
         "priority claim. **Zero fabricated DOIs, page numbers or volumes.**", "",
         "## 8. Evidence-generation tooling", "",
         "| Script | Purpose |", "|---|---|",
         "| `provenance/generate_tables.py` | Rebuilds Tables 1–6 and Figure 3/4 data from the artifacts |",
         "| `provenance/generate_package.py` | Rebuilds the derived members of this package |",
         "| `provenance/verify_pilot02.py` | 152-check independent reconciliation |",
         "| `provenance/audit_references.py` | Bibliography audit |",
         "| `provenance/verify_paper_package.py` | Package integrity and secret scan |",
         "",
         "These are evidence tooling. No implementation code under `backend/devagent/`",
         "was modified to produce this package.",
         "", "## 9. How this package maps back to the repository", "",
         "| Package file | Derived from |", "|---|---|",
         "| `PROJECT_OVERVIEW.md` | `README.md`, `docs/DECISIONS.md` (hand-authored) |",
         "| `EXPERIMENT_FACTS.md` | `paper/evidence/experiment_facts.md` (generated) |",
         "| `PILOT_RESULTS.md` | `experiments/pilot-0{1,2}/*` (hand-authored) |",
         "| `VERIFIED_TABLES.md` | `paper/evidence/tables/*.md` (generated, verbatim) |",
         "| `LITERATURE_AND_CITATIONS.md` | `references_verified.md` + `literature_claims.md` (generated) |",
         "| `PAPER_STRUCTURE.md` | `paper/evidence/manuscript_skeleton.md` (generated) |",
         "| `REVIEW2_REQUIREMENTS.md` | `paper/evidence/review2_alignment.md` (hand-authored) |",
         "| `RESEARCH_METHOD_AND_ARCHITECTURE.md` | `README.md`, `docs/DECISIONS.md`, figures (hand-authored) |",
         "| `LIMITATIONS_AND_CLAIMS.md` | `paper/evidence/experiment_facts.md` §17–§20 (hand-authored) |",
         "| `PROVENANCE.md` | live hashes + `paper/evidence/provenance/*` (generated) |",
         "",
         "Nothing in this package is authoritative on its own. Where it disagrees with",
         "`experiments/`, the experiment artifacts win.", "",
         "## 10. What is deliberately absent", "",
         "- No API keys, credentials or `.env` contents. The repository ships only",
         "  `.env.example`, which contains variable names and placeholders.",
         "- No raw chat logs, prompt/response dumps or conversation transcripts.",
         "- No final manuscript prose.",
         "- No long verbatim quotations from cited papers — findings are paraphrased.",
         "- No statistic that was not computed by the recorded pipeline.",
         "- No implementation-completeness percentage; none has been measured.",
         "", f"*Package regenerated {datetime.now(timezone.utc).date().isoformat()}.*", ""]
(PKG / "PROVENANCE.md").write_text("\n".join(lines))

print("regenerated:", sorted(x.name for x in PKG.iterdir()))
print("pilot-01 lock drift:", drift or "none")
