# Review-2 alignment

Maps the evidence that exists today onto the Review-2 expectations. For each
item: what is available, what is missing, and whether it is suitable for the
deck as-is.

**Provenance of the requirement headings.** The twelve headings below, and the
requirement list in `paper/DEVAGENT_PAPER_CONTEXT/REVIEW2_REQUIREMENTS.md`
Part A, were **supplied in writing by the project team**. The official ABES
guideline and Review-2 template are **not present in this repository** — a search
for `*abes*`, `*form-1*`, `*review*2*` and for any `.pdf`/`.docx`/`.pptx`
returned no such file — so nothing here has been verified against the
institutional document. Confirm every requirement against it before the deck is
built; where they disagree, the ABES document wins.

**No implementation percentage appears in this file.** None has been measured.
Where a completion figure is wanted, use counts with a stated denominator
(milestones delivered: 6 of 7; implemented components: 41 of 50 in the README
status table), which are verifiable.

Ground truth: milestones M1–M6 are complete; M7 has not been started.

---

## 1. Problem

**Available.** The research question and the design decision it targets:
when role-specialised agents share an episodic memory, *whose* episodes should
an agent be allowed to read?
→ `experiment_facts.md` §1; `manuscript_skeleton.md` (Introduction).

**Missing.** Nothing for this item.

**Suitable for the deck.** Yes. One slide: the three scopes S0/S1/S2 with the
statement that the only difference is episode eligibility by role.

---

## 2. Objectives

**Available.** Three research questions the pilot addresses descriptively —
does scope change outcomes, do the scopes deliver genuinely different context,
what does memory cost.
→ `manuscript_skeleton.md` (Research Gap and Research Questions);
`experiment_facts.md` §1, §12, §14.

**Missing.** Nothing, provided the objectives are phrased as *measure/compare*
rather than *improve*.

**Suitable for the deck.** Yes. Phrase every objective as "measure whether",
never "improve".

---

## 3. Updated methodology

**Available.**
- One fixed retrieval policy across all conditions: cosine, `top_k = 3`,
  threshold 0.3, no reranking, no adaptive k, no scope-specific tuning
  (§1, §7).
- Frozen-store protocol: build → index → freeze → evaluate, no writes back
  (§8), with the freeze timestamp and store identity recorded.
- Hard preconditions that refuse to start on a wrong embedder, an unfrozen store
  or a fake provider (§7).
- **The methodology update since Review 1:** the pre-specified, outcome-blind
  difficulty protocol `difficulty-2026-09-08-v1.1`, with six mechanically
  checkable criteria applied before any model call (§5), introduced in response
  to pilot-01's ceiling effect.
- Scope contrast measured from recorded episode ids rather than condition names
  (§12) — a methodological correction worth a slide of its own.

**Missing.** Nothing.

**Suitable for the deck.** Yes, and this is the strongest methodological
content available. Figure 2 (`figures/figure2_workflow.mmd`) shows the
outcome-blind barrier directly.

---

## 4. Architecture

**Available.** Figure 1 (`figures/figure1_architecture.mmd`) plus
`figures/figure1_components.csv`, which maps every box to the source module
that implements it. All 19 mapped modules were verified to exist.

**Missing.** No deployment/serving architecture, because none exists — there is
no API layer, UI or container (M7 material, not started). Do not draw one.

**Suitable for the deck.** Yes. Present it as the *research apparatus*
architecture, not a product architecture. The load-bearing detail is that agents
never touch the store: all access goes through the memory pipeline.

---

## 5. Dataset

**Available.**
- Pilot-02: 24 held-out items (12 code generation + 12 debugging) across 6
  families, plus 12 warm-up items; manifest `pilot-2026-09-08-v2` with its hash
  (Table 1, §4).
- Difficulty criteria and how each item satisfies them (§5).
- Debugging faults produced by deterministic single-operator mutation, screened
  observable / scoreable / partial (§5).
- Leakage protections (§9).
- Pilot-01's superseded task set: 30 items, 8 families, unscreened (Table 6).

**Missing.**
- The tasks are **authored for this study**, not drawn from a public benchmark.
  This must be stated on the slide, not omitted.
- No repository-scale or real-world-issue dataset (L10).

**Suitable for the deck.** Yes, with the "synthetic, authored" caveat visible on
the slide itself.

---

## 6. Implementation progress

**Available.** M1–M6 delivered, evidenced by working code and tests rather than
by a percentage:

| Delivered | Evidence |
|---|---|
| LLM gateway with retry, caching, redaction; Gemini provider | `backend/devagent/llm/` |
| Role-specialised agents + router + registry | `backend/devagent/agents/` |
| Sandboxed execution and test running | `backend/devagent/execution/` |
| Evaluation harness, leakage guard, mutation operators | `backend/devagent/evaluation/` |
| Episodic memory: embeddings, ChromaDB store, fixed retrieval, context, freeze | `backend/devagent/memory/` |
| Experiment layer: manifest, difficulty screen, preconditions, runner, metrics, quota | `backend/devagent/experiment/` |
| Two executed pilots with complete artifacts | `experiments/pilot-01/`, `experiments/pilot-02/` |
| Offline test suite | `backend/tests/` — result recorded in §12 of the final report |

**Missing.** M7 in its entirety: no FastAPI service, no UI, no Docker, no CI/CD.
Not started, by instruction.

**Suitable for the deck.** Yes — as a component checklist with the test count
and the two completed pilot runs. **Do not state a percentage.**

---

## 7. Working demonstration

**Available.**
- A reproducible end-to-end pilot: `scripts/run_pilot.py` runs the full
  campaign, including a `--dry-run` mode that exercises the pipeline without
  provider calls.
- Complete recorded artifacts for two real runs against a real provider.
- The reconciliation script `provenance/verify_pilot02.py`, which re-derives
  every reported number live (152 checks).
- The offline test suite.

**Missing.** No interactive UI and no live web demo (M7). A demo must therefore
be a **terminal demonstration**: a dry-run campaign, or the reconciliation script
executing in front of the reviewers.

**Suitable for the deck.** Yes, with that framing. Do not promise a UI.
Re-running the real pilot live is not advisable: it takes ~15 minutes and
consumes free-tier quota.

---

## 8. Preliminary results

**Available.** Tables 2–6 and Figures 3–4, all reconciled:
- pilot-02 outcomes with denominators (Table 2);
- retrieval statistics (Table 3);
- token and call usage (Table 4);
- scope contrast, 17 differ / 7 identical (Table 5);
- pilot-01 versus pilot-02, side by side and unpooled (Table 6).

**Missing.** Any inferential result — no significance test, no confidence
interval, no effect size, no multi-seed variance. None was computed and none may
be shown.

**Suitable for the deck.** Yes, **provided** the slide:
- prints denominators on every bar;
- draws the three identical code-generation bars as identical;
- states "0 rescued, 1 harmful, 47 unchanged" without calling it an effect;
- carries the words "preliminary — no significance testing".

A slide that implies memory helped, or that S2 is worse, is not supportable and
will not survive questioning.

---

## 9. Paper submission

**Available.** `manuscript_skeleton.md` (all sections with evidence pointers),
`literature_claims.md` (claim-to-source matrix with safe wording and the
overclaim to avoid), `references_verified.md` (audited IEEE-style bibliography),
`experiment_facts.md` (every number with its artifact path), six tables and four
figures.

**Missing.**
- The manuscript prose. By instruction, the student authors write it.
- Bibliographic metadata is now audited in `references_verified.md`. What
  remains: the venue for most preprint entries (marked "not verified from
  authoritative source"), and the mutation-testing and empirical-SE citations
  ([30]–[33]), which were not verified at all and must be confirmed or dropped.
- A target venue and its template.

**Suitable for the deck.** Yes, as status: "evidence pack complete, prose and
verified references outstanding". Do not present a draft paper that does not
exist.

---

## 10. Remaining work

**Available** (all derived from recorded limitations, §18):

1. Harder fault model for debugging — single-operator mutants leave the
   debugging condition at ceiling (L7, L8).
2. Multiple seeds and repeated runs, so a one-item difference can be separated
   from run-to-run variance at `temperature = 1.0` (L2).
3. More held-out items; a power analysis before any inferential claim (L1).
4. A second model and a second prompt version (L13, L14).
5. The S3 (`OTHER_ROLES`) condition, currently unrun (L19).
6. Repository-scale tasks for external validity (L10).
7. Record `git_revision` in future run configurations (L5).
8. Implement the Test Generator agent — the third task type named in the
   research question (L16, L17, L18).
9. M7: service layer, UI, containerisation, CI/CD — not started.

**Missing.** Nothing; this list is complete and grounded.

**Suitable for the deck.** Yes. Each item traces to a measured limitation rather
than to a wish list, which is a strength worth pointing out.

---

## 11. Challenges

**Available**, all documented and all resolved honestly:

| Challenge | What happened | Where recorded |
|---|---|---|
| Ceiling effect | Pilot-01 returned 90/90; the run measured the apparatus, not the variable | §3; Table 6; `experiments/pilot-01.lock.json` |
| Correcting it without cherry-picking | Difficulty defined structurally and screened before any model call; pilot-01 preserved unmodified | §5; §17.8 |
| Free-tier quota | The default model allows 20 requests/day against an 84-call campaign; a different model was explicitly chosen and frozen *before* execution, and disclosed | §6 |
| Nominal vs real contrast | S1 and S2 coincided on 7 of 24 items; contrast is measured from recorded episode ids, not condition names | §12 |
| Equivalent/undetectable mutants | Screened out by requiring the fault to be observable, scoreable and partial | §5 |
| Metric-inflation bug | A candidate failing to import was classified as an infrastructure failure and dropped from both halves of the success rate, which would have inflated every reported rate; fixed with a narrow infrastructure-failure set | `docs/DECISIONS.md` |

**Missing.** Nothing.

**Suitable for the deck.** Yes — and this is the most credible slide in the
deck. Presenting the ceiling effect and its outcome-blind correction
demonstrates method. Hiding it would be the failure mode.

---

## 12. References

**Available.** `references_verified.md`: audited IEEE-style entries, including
twelve directly related recent works on agent memory, role-aware routing,
cross-role transfer and experience reuse in coding agents. `literature_claims.md`
maps each to the claim it supports. Entries across retrieval-augmented
generation, agent memory, multi-agent software development, code-generation
evaluation, mutation testing, sentence embeddings, and empirical-SE method, each
with what the source actually shows and wording that must not be used.

**Missing.** Publisher-side details for most preprints — venue, DOI, pages —
recorded as "not verified from authoritative source" rather than guessed. Only
AgeMem [10] has a verified publisher DOI and page range. Four entries
([30]–[33]) were not verified at all.

**Suitable for the deck.** Yes. Note for the deck: the related-work slide must
present cross-role transfer [9] and role-aware retrieval [4] as *established*,
with our contribution framed as the controlled isolation — not as novelty.

---

## Cross-cutting rules for the Review-2 deck

1. Never pool pilot-01 and pilot-02. Label them the ceiling-effect exploratory
   pilot and the difficulty-controlled preliminary pilot.
2. Every rate carries its denominator on the slide.
3. No percentage of implementation completeness.
4. No significance claim, no p-value, no error bar, no confidence interval.
5. No monetary cost figure — token counts only.
6. Disclose the model deviation on the setup slide.
7. Say "preliminary" on the results slide.
8. Claim nothing outside the SUPPORTED list in `experiment_facts.md` §17.
