# Paper evidence pack

Verified evidence for the DevAgent retrieval-scope study, generated from the
recorded pilot artifacts under `experiments/pilot-01/` and
`experiments/pilot-02/`. Everything here is factual material for mentor review
and for the authors to write from.

**This pack contains no manuscript prose, and none of it should be pasted into
the paper as text.** The tables and numbers are for citation; the prose is the
authors' to write.

## What is in here

| File | What it is |
|---|---|
| `experiment_facts.md` | The fact sheet. Every number with the artifact path it came from, plus the SUPPORTED / NOT SUPPORTED interpretation lists and the limitations. **Start here.** |
| `literature_claims.md` | Claim → source matrix: claim, source, evidence, safe paper wording, overclaim to avoid. Also carries the research-gap framing and the list of forbidden novelty claims. |
| `references_verified.md` | IEEE-style bibliography with metadata audited against authoritative sources. Unverifiable fields are marked, never guessed. |
| `manuscript_skeleton.md` | Section-by-section guidance: purpose, factual points, evidence for each, figures/tables to cite, wording cautions. |
| `review2_alignment.md` | Evidence mapped onto the Review-2 expectations: available now, still missing, suitable for the deck or not. |
| `tables/` | Tables 1–6 as both `.csv` and `.md`, generated from the artifacts. |
| `figures/` | Figure data and diagram sources for Figures 1–4, with the annotations each figure must carry. |
| `provenance/` | Artifact hashes, environment record, the reconciliation script, and its report. |

## The two pilots

They are **never pooled**. Different task sets, different difficulty screening,
different stores.

- **pilot-01 — ceiling-effect exploratory pilot.** 30 held-out items, 90 scored
  rows, 90/90 successes. A run at ceiling measures the apparatus, not the
  variable. Retained unmodified and hash-locked at
  `experiments/pilot-01.lock.json`.
- **pilot-02 — difficulty-controlled preliminary pilot.** 24 held-out items, 72
  scored rows, task set screened outcome-blind under
  `difficulty-2026-09-08-v1.1` before any model call. This is the run the paper's
  results section is built on.

## Headline numbers (pilot-02)

Read with their denominators; see `experiment_facts.md` §10–§14 for sources.

- Code generation: **7/12** under S0, S1 and S2 alike — the *same five items*
  fail under every condition.
- Debugging: **12/12**, **12/12**, **11/12**.
- Outcome changes over 48 pairs: **0 rescued, 1 harmful, 47 unchanged**.
- Scope contrast S1 vs S2, measured from recorded episode ids: **17 of 24
  differ**, 7 identical.
- Cost of memory: **~56% more input tokens** and ~66 ms retrieval per call, for
  no measured outcome benefit on this task set.
- Failures: **zero** provider failures, **zero** infrastructure failures.

## Rules that govern everything in this pack

1. Every number traces to a recorded artifact. Nothing is estimated or inferred
   from a configuration name.
2. Pilot-01 and pilot-02 are reported separately and never pooled.
3. No significance test, p-value, confidence interval or error bar exists —
   none was computed, so none may be reported.
4. No monetary cost is reported; no price table is shipped. Token counts only.
5. Identical values are described and drawn as identical.
6. Claims are restricted to the SUPPORTED list in `experiment_facts.md` §17.
7. Bibliographic metadata is verified in `references_verified.md` (audited
   2026-09-08 against the ACL Anthology, official arXiv pages and the arXiv
   export API). Fields marked "not verified from authoritative source" must be
   confirmed from the publisher before use; nothing is guessed.
8. The paper claims no novelty for episodic memory, shared multi-agent memory,
   experience reuse, cross-role transfer or role-aware retrieval — prior work in
   our own bibliography establishes all five. The gap is empirical; see the
   framing in `literature_claims.md`.

## Verifying this pack

The reconciliation script re-derives every reported number from the raw
per-item rows and compares it against each derived artifact. It imports none of
the code that produced them:

```
.venv/bin/python paper/evidence/provenance/verify_pilot02.py
```

Current result: **152 checks passed, 0 failed**, including the check that
pilot-01 remains byte-identical to its lock file. The full listing is in
`provenance/reconciliation_report.md`.

To regenerate the tables and figure data from the artifacts, see the header of
`provenance/reconciliation_report.md` for the artifact set, and note that
`provenance/artifact_hashes.json` records the SHA-256 of every input and every
file in this pack.

## Rendering the figures

- **Figures 1 and 2** are Mermaid sources (`.mmd`). Render with the Mermaid CLI
  or any Mermaid-aware editor; export to PDF/SVG for the paper.
- **Figures 3 and 4** are data files (`.csv` + `.json`), not images. The JSON
  carries a `annotation_required` and a `forbidden` field for each figure —
  read them before plotting. Figure 3 in particular must show denominators and
  must not imply an ordering among three identical bars.
