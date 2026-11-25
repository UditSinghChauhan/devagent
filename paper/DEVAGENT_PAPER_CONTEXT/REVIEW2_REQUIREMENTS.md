> Generated from the DevAgent repository for Claude Web research context. This package is a derived evidence/context snapshot. The repository experiment artifacts remain the source of truth.

# Review-2 requirements and project strategy

*Source: `paper/evidence/review2_alignment.md`, plus the repository status
tables in `README.md`.*

## Provenance of the requirements in Part A — read first

**Status of the ABES source documents: not available to this repository.**

The correction instruction stated that the official ABES guideline and the
Review-2 template are available in the project context. They are not present in
this repository — a full search for `*abes*`, `*form-1*`, `*form1*`, `*review*2*`
and for any `.pdf` / `.docx` / `.pptx` returned no such file, and no such document
was supplied in a readable form. The only files matching were the evidence-pack
files written by this project itself.

**Consequently, Part A records the requirements exactly as the project team
supplied them in writing, and nothing more.** Each item below is attributed to
that instruction, not to a verified reading of an ABES document. No requirement,
weighting, threshold, deadline or heading has been inferred, expanded or invented
around them.

**Action required before the deck is built:** open the actual ABES guideline and
Review-2 template, confirm each line of Part A against it, and replace the
verification column with a document reference (title, version/date, clause).
Where this file and the ABES document disagree, **the ABES document wins.**

---

# Part A — Official institutional requirements (as supplied)

*Source: project team, correction instruction of 2026-09-08. Verification status
recorded per item. No item here was checked against an ABES document, because
none was available.*

| # | Requirement as supplied | Verification status |
|---|---|---|
| A1 | **40–50% implementation** expected at Review 2 | As supplied — confirm the exact band, and what it is a percentage *of*, against the ABES guideline |
| A2 | **Core module / baseline** demonstrable | As supplied — confirm what counts as "core module" for this project type |
| A3 | **Preliminary results** presented | As supplied |
| A4 | **Paper communication** (a research paper prepared and communicated) | As supplied — confirm whether "communicated" means submitted, accepted, or under review |
| A5 | **Submission proof** | As supplied — confirm the accepted form of proof (acknowledgement email, submission ID, portal screenshot) |
| A6 | **FORM-1** | As supplied — obtain the actual form; its fields, signatures and deadline are not recorded here |
| A7 | **Review-2 presentation** | As supplied — confirm duration, format and submission channel |
| A8 | **Required presentation headings** | As supplied; the twelve headings are listed below — confirm the exact set and ordering against the template |

### A8 — Presentation headings as supplied

1. Problem
2. Objectives
3. Updated Methodology
4. Architecture
5. Dataset
6. Implementation Progress
7. Working Demonstration
8. Preliminary Results
9. Paper Submission
10. Remaining Work
11. Challenges
12. References

### Not recorded anywhere available to this repository

The following are required to act on A4–A7 and are **unknown** here — obtain them
from the institution rather than assuming:

- target venue, submission deadline, page limit and manuscript template (A4);
- the accepted evidence format for submission proof (A5);
- the FORM-1 document itself, its fields and its deadline (A6);
- presentation duration, slide count or format constraints (A7);
- how the 40–50% implementation figure is to be computed and evidenced (A1).

---

## A1 — the implementation percentage, handled honestly

A1 is the one requirement that interacts badly with this evidence pack's rules,
so it is addressed directly rather than left ambiguous.

**No percentage of implementation completeness has been measured for DevAgent,
and inventing one would be a fabricated metric.** What *is* verifiable:

| Verifiable measure | Value |
|---|---|
| Project milestones delivered | **6 of 7** (M1–M6 complete; M7 not started) |
| Implemented components in the README status table | 41 |
| Components marked not implemented | 8 rows, **7 distinct** (see note) |
| Distinct components tracked | 48 |
| Offline tests passing | 1297 |
| Executed pilot experiments with complete artifacts | 2 |

If the ABES rubric requires a percentage, **derive it from a stated denominator
and show that denominator on the slide** — for example "6 of 7 milestones
delivered", or "41 of 48 distinct components implemented (README status table)".
Do not present a bare percentage with no denominator, and do not report a figure
that no artifact supports.

**Note on the component count.** The README status table lists 8 not-implemented
rows, but two of them — "Benchmark-scale experiment (multiple seeds/models)" and
"Benchmark-scale experiment pipeline" — are redundant descriptions of the same
missing capability. De-duplicated, there are **7 distinct** missing components and
**48** distinct components tracked. The evidence pack uses the de-duplicated
figures; the README itself still carries both rows and should be tidied by the
team (no repository documentation was edited as part of this evidence
correction).

Note that 6-of-7 milestones (≈86%) and 41-of-48 components (≈85%) both sit *above*
the 40–50% band in A1, so the project is not at risk on this requirement — which
is a further reason not to invent a number.

# Part B — Project strategy: evidence available, evidence missing, deck suitability

## 1. Problem

- **Available.** The research question and the design decision behind it: when
  role-specialised agents share an episodic memory, *whose* episodes should an
  agent be allowed to read? → `EXPERIMENT_FACTS.md` §1.
- **Missing.** Nothing.
- **Deck.** Yes. One slide: the three scopes S0/S1/S2, with the statement that
  the only difference is episode eligibility by role.

## 2. Objectives

- **Available.** Three research questions the pilot addresses descriptively —
  does scope change outcomes; do the scopes deliver genuinely different context;
  what does memory cost. → `PAPER_STRUCTURE.md` (Research Gap and Research
  Questions); `EXPERIMENT_FACTS.md` §1, §12, §14.
- **Missing.** Nothing, provided objectives are phrased as *measure / compare*
  rather than *improve*.
- **Deck.** Yes. Phrase every objective as "measure whether", never "improve".

## 3. Updated methodology

- **Available.**
  - One fixed retrieval policy across all conditions: cosine, `top_k = 3`,
    threshold 0.3, no reranking, no adaptive k, no scope-specific tuning (§1, §7).
  - Frozen-store protocol: build → index → freeze → evaluate, no writes back
    (§8), with freeze timestamp and store identity recorded.
  - Hard preconditions that refuse to start on a wrong embedder, an unfrozen
    store or a fake provider (§7).
  - **The methodology update since Review 1:** the pre-specified, outcome-blind
    difficulty protocol `difficulty-2026-09-08-v1.1`, introduced in response to
    pilot-01's ceiling effect (§5).
  - Scope contrast measured from recorded episode ids rather than condition
    names (§12) — a methodological correction worth its own slide.
- **Missing.** Nothing.
- **Deck.** Yes — the strongest methodological content available.
  `paper/evidence/figures/figure2_workflow.mmd` shows the outcome-blind barrier
  directly.

## 4. Architecture

- **Available.** `RESEARCH_METHOD_AND_ARCHITECTURE.md` §1;
  `paper/evidence/figures/figure1_architecture.mmd` and
  `figure1_components.csv`, mapping every box to a source module. All 19 mapped
  modules were verified to exist.
- **Missing.** No deployment or serving architecture, because none exists — no
  API layer, UI or container (M7, not started). **Do not draw one.**
- **Deck.** Yes, presented as the *research apparatus* architecture, not a
  product architecture. The load-bearing detail: agents never touch the store.

## 5. Dataset

- **Available.** Pilot-02: 24 held-out items (12+12) across 6 families, plus 12
  warm-up items; manifest `pilot-2026-09-08-v2` with its hash (Table 1, §4).
  Difficulty criteria and how each item satisfies them (§5). Debugging faults
  from deterministic single-operator mutation, screened observable / scoreable /
  partial (§5). Leakage protections (§9). Pilot-01's superseded set: 30 items,
  8 families, unscreened (Table 6).
- **Missing.** The tasks are **authored for this study**, not drawn from a public
  benchmark. No repository-scale or real-world-issue dataset (§18.9).
- **Deck.** Yes, **with the "synthetic, authored" caveat on the slide itself**,
  not only in the notes.

## 6. Implementation progress

- **Available.** M1–M6 delivered, evidenced by working code, tests and two
  executed pilots. Component-level status: `PROJECT_OVERVIEW.md` §6.

  | Delivered | Evidence |
  |---|---|
  | LLM gateway with retry, caching, redaction; Gemini provider | `backend/devagent/llm/` |
  | Role-specialised agents + router + registry | `backend/devagent/agents/` |
  | Sandboxed execution and test running | `backend/devagent/execution/` |
  | Evaluation harness, leakage guard, mutation operators | `backend/devagent/evaluation/` |
  | Episodic memory: embeddings, store, fixed retrieval, context, freeze | `backend/devagent/memory/` |
  | Experiment layer: manifest, difficulty screen, preconditions, runner, metrics, quota | `backend/devagent/experiment/` |
  | Two executed pilots with complete artifacts | `experiments/pilot-01/`, `experiments/pilot-02/` |
  | Offline test suite | `backend/tests/` — **1297 passed** |

- **Missing.** M7 entirely: no FastAPI service, no UI, no Docker, no CI/CD. Also
  not implemented: Test Generator agent, significance testing, multi-seed or
  multi-model runs, multi-language execution, OS-level sandbox isolation, router
  orchestration loop.
- **Deck.** Yes — as a component checklist plus the test count and the two
  completed pilot runs.

> **Project-strategy decision, not an institutional requirement:**
> **do not state a percentage of implementation completeness.** No such figure
> has been measured, and inventing one ("80% complete") would be a fabricated
> metric in a package whose whole premise is that every number traces to
> evidence. Report the milestone table and the component lists instead — both
> are verifiable. If the institution's rubric explicitly demands a percentage,
> derive it from a stated denominator (e.g. milestones delivered: 6 of 7) and
> show that denominator on the slide.

## 7. Working demonstration

- **Available.** A reproducible end-to-end pilot via `scripts/run_pilot.py`,
  including a `--dry-run` mode that exercises the pipeline without provider
  calls. Complete recorded artifacts for two real runs. The reconciliation script
  `paper/evidence/provenance/verify_pilot02.py`, which re-derives every reported
  number live (152 checks). The offline test suite. Offline smoke scripts
  (`scripts/smoke_sandbox.py`, `scripts/smoke_memory.py`) needing no credential
  and no network.
- **Missing.** No interactive UI and no live web demo (M7).
- **Deck.** Yes, as a **terminal demonstration**: a dry-run campaign, the memory
  and sandbox smoke scripts, or the reconciliation script executing live. **Do
  not promise a UI.** Re-running the real pilot live is not advisable — ~15
  minutes and it consumes free-tier quota.

## 8. Preliminary results

- **Available.** Tables 2–6 and Figures 3–4, all reconciled — see
  `VERIFIED_TABLES.md` and `PILOT_RESULTS.md`.
- **Missing.** Any inferential result: no significance test, confidence interval,
  effect size or multi-seed variance. None was computed and none may be shown.
- **Deck.** Yes, **provided** the slide:
  - prints denominators on every bar;
  - draws the three identical code-generation bars as identical;
  - states "0 rescued, 1 harmful, 47 unchanged" without calling it an effect;
  - carries the words "preliminary — no significance testing";
  - keeps pilot-01 and pilot-02 visually separate.

  A slide implying memory helped, or that S2 is worse, is not supportable and
  will not survive questioning.

## 9. Paper submission

- **Available.** `PAPER_STRUCTURE.md` (all sections with evidence pointers),
  `LITERATURE_AND_CITATIONS.md` (audited bibliography + claim matrix),
  `EXPERIMENT_FACTS.md` (every number with its artifact path), six tables, four
  figures.
- **Missing.** The manuscript prose — by instruction, the student authors write
  it. Publisher-side bibliographic details for most preprint entries (marked
  "not verified from authoritative source"); four entries not verified at all.
  Target venue, template and deadline — not recorded in this repository.
- **Deck.** Yes, as status: "evidence pack complete; prose and remaining
  reference verification outstanding". **Do not present a draft paper that does
  not exist.**

## 10. Remaining work

All derived from measured limitations (§18):

1. Harder fault model for debugging — single-operator mutants leave that
   condition at ceiling (§18.4).
2. Multiple seeds and repeated runs, so a one-item difference can be separated
   from run-to-run variance at `temperature = 1.0` (§18.2).
3. More held-out items; a power analysis before any inferential claim (§18.1).
4. A second model and a second prompt version (§18.3, §18.8).
5. The S3 (`OTHER_ROLES`) condition, currently unrun (§18.13).
6. Repository-scale tasks for external validity (§18.9).
7. Record `git_revision` in future run configurations (§18.11).
8. Test Generator agent — the third task type in the research question.
9. M7: service layer, UI, containerisation, CI/CD.

- **Deck.** Yes. Each item traces to a measured limitation rather than a wish
  list — worth pointing out as a strength.

## 11. Challenges

All documented and resolved honestly:

| Challenge | What happened | Recorded in |
|---|---|---|
| Ceiling effect | Pilot-01 returned 90/90; the run measured the apparatus, not the variable | §3; Table 6; `experiments/pilot-01.lock.json` |
| Correcting it without cherry-picking | Difficulty defined structurally and screened before any model call; pilot-01 preserved unmodified | §5; §17.8 |
| Free-tier quota | The default model allows 20 requests/day against an 84-call campaign; a different model was explicitly chosen and **frozen before execution**, and disclosed | §6 |
| Nominal vs real contrast | S1 and S2 coincided on 7 of 24 items; contrast measured from recorded episode ids, not condition names | §12 |
| Equivalent / undetectable mutants | Screened out by requiring the fault to be observable, scoreable and partial | §5 |
| Metric-inflation defect | A candidate failing to import was classified as infrastructure failure and dropped from both halves of the success rate, which would have inflated every reported rate; fixed with a narrow infrastructure-failure set | `docs/DECISIONS.md` |

- **Deck.** Yes — likely the most credible slide in the deck. Presenting the
  ceiling effect and its outcome-blind correction demonstrates method. Hiding it
  would be the failure mode.

## 12. References

- **Available.** `LITERATURE_AND_CITATIONS.md`: audited IEEE-style entries
  covering twelve directly related recent works on agent memory, role-aware
  routing, cross-role transfer and experience reuse in coding agents, plus
  foundational works on RAG, agent memory, multi-agent software development and
  code-generation evaluation — each mapped to the claim it supports.
- **Missing.** Publisher-side details for most preprints (venue, DOI, pages),
  explicitly marked rather than guessed. Only one entry has a verified publisher
  DOI and page range. Four entries were not verified at all and must be confirmed
  or dropped.
- **Deck.** Yes for a reference slide. **Framing note:** the related-work slide
  must present cross-role transfer and role-aware retrieval as **established**
  prior work, with our contribution framed as the controlled isolation — never as
  novelty. See the forbidden-claims table in `LITERATURE_AND_CITATIONS.md`.

---

# Part C — Cross-cutting rules for the deck (project strategy)

1. Never pool pilot-01 and pilot-02. Label them the ceiling-effect exploratory
   pilot and the difficulty-controlled preliminary pilot.
2. Every rate carries its denominator on the slide.
3. No percentage of implementation completeness unless the rubric demands one and
   a denominator is shown.
4. No significance claim, p-value, error bar or confidence interval.
5. No monetary cost figure — token counts only.
6. Disclose the model deviation on the setup slide.
7. Say "preliminary" on the results slide.
8. Claim nothing outside the SUPPORTED list in `LIMITATIONS_AND_CLAIMS.md`.
9. Present cross-role transfer and role-aware retrieval as prior work, not as our
   novelty.
