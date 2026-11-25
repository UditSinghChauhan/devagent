> Generated from the DevAgent repository for Claude Web research context. This package is a derived evidence/context snapshot. The repository experiment artifacts remain the source of truth.

# Paper structure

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

Section-by-section guidance for the authors. **This file contains no manuscript
prose and none should be copied from it.** Each section lists its purpose, the
factual points available, the artifact backing each point, which figures and
tables to cite, and the claims that need careful wording.

Every fact referenced below is stated with its source in
`paper/evidence/experiment_facts.md`; section numbers in the form (facts §N)
point there. Reference numbers in the form [n] are those of
`paper/evidence/references_verified.md`, whose metadata was audited against the
ACL Anthology, official arXiv abstract pages and the arXiv export API on
2026-09-08. Claim-level guidance — what each source actually demonstrates, safe
wording, and the overclaim to avoid — is in
`paper/evidence/literature_claims.md`. Where `references_verified.md` marks a
field "not verified from authoritative source", confirm it from the publisher
before that entry enters the bibliography.

**Global constraint:** pilot-01 and pilot-02 are reported separately and never
pooled. Any sentence that adds, averages or plots their outcomes together is
wrong.

---

## Title

**Purpose.** Name the variable and the study type.

**Must convey:** episodic memory; retrieval *scope* by agent role; multi-agent
software-development assistant; that it is a controlled preliminary/pilot study.

**Cautious wording.** No "improving", "enhancing", "boosting" or "novel" — the
results do not support an improvement claim, and a title that promises one will
be contradicted by Section VI. A neutral construction ("A Controlled Study of
…", "Measuring the Effect of …") survives the results; a promissory one does not.

---

## Abstract

**Purpose.** State the question, the method, what was measured, and the honest
outcome, in that order.

**Points to include**

| Point | Evidence |
|---|---|
| Question: does episode eligibility by role change outcomes? | facts §1 |
| Apparatus: two role-specialised agents, frozen episode store, one fixed retrieval policy | facts §1, §7, §8 |
| Design: S0/S1/S2 × {code generation, debugging}, 24 held-out items, 72 scored rows | facts §4, §10 |
| Difficulty controlled outcome-blind before execution | facts §5 |
| Result: 19/24, 19/24, 18/24; 0 rescued, 1 harmful, 47 unchanged | facts §10, §11 |
| Scope conditions genuinely differed on 17/24 items | facts §12 |
| Memory cost ~56% more input tokens for no measured benefit | facts §14 |
| Explicitly a pilot; no significance testing | facts §17; limitations L1-L20 |

**Cautious wording.** The abstract must contain the words *preliminary* or
*pilot* and must state that no significance testing was performed. Do not end on
a forward-looking promise phrased as a finding.

---

## Keywords

Draw from: LLM agents; multi-agent systems; episodic memory; retrieval-augmented
generation; automated program repair; code generation; empirical software
engineering; controlled ablation; pilot study.

---

## I. Introduction

**Purpose.** Motivate role-scoped memory and state the contribution precisely.

**Points to include**

| Point | Evidence |
|---|---|
| Role specialisation is standard in LLM software-development frameworks | [19] MetaGPT, [20] ChatDev — literature_claims §A |
| Episodic memory for coding agents and shared memory across agents are both established | [1] ExpeRepair, [11] PMCoder, [2] G-Memory, [5] Smarter Together — literature_claims §A |
| Role-aware routing and cross-role transfer already exist in the literature | [4] RCR-Router, [9] AFTER — literature_claims §B |
| The gap is empirical: retrieval scope is not isolated with a fixed policy on executable SDLC tasks | literature_claims, "Our research gap" — use its wording, bounded by "the literature reviewed for this study" |
| Contribution 1: an apparatus that varies eligibility by role and nothing else | facts §1; Figure 1 |
| Contribution 2: a pre-specified, mechanically checkable difficulty protocol applied outcome-blind | facts §5; Figure 2 |
| Contribution 3: descriptive pilot results, reported including a ceiling effect and its correction | facts §3, §10 |
| Contribution 4: full artifact-level reconciliation | `paper/evidence/provenance/reconciliation_report.md`; `artifact_hashes.json` |

**Figures/tables to cite.** Figure 1.

**Cautious wording.** Do **not** write that no one has studied cross-role
transfer. Use the "we are not aware of a controlled ablation that isolates …"
construction given in literature_claims. In particular, do **not** claim that
episodic memory for coding agents, shared multi-agent memory, cross-role
transfer, experience reuse, or role-aware retrieval is novel — each is refuted by
a source in our own bibliography ([1], [2], [4], [5], [6], [9], [11]). Do not
promise an improvement the
results do not deliver.

---

## II. Related Work

**Purpose.** Position the study; do not claim a vacuum.

**Structure and sources**

| Subsection | Sources |
|---|---|
| Episodic memory in software repair | [1] ExpeRepair, [11] PMCoder |
| Shared and hierarchical multi-agent memory | [2] G-Memory, [5] Smarter Together |
| Role-aware context routing | [4] RCR-Router |
| Cross-role and cross-domain transfer | [9] AFTER, [7] Memory Transfer Learning |
| Experience reuse and its failure modes | [6] SWE-ContextBench, [8] Continual Learning to Memory |
| Learned vs fixed memory management | [10] AgeMem, [12] SWE-MeM |
| Multi-agent software development | [19] MetaGPT, [20] ChatDev |
| Retrieval-augmented generation and context sensitivity | [13] Lewis et al., [25] Lost in the Middle |
| Code-generation evaluation | [21] HumanEval, [22] MBPP, [23] EvalPlus, [24] SWE-bench |

**Cautious wording.** Three distinctions must be drawn explicitly, because each
is a likely reviewer objection:

1. **Versus Reflexion [15]** — we retrieve episodes from *different* tasks in a
   single attempt with no retry, rather than re-attempting the same task on
   self-generated feedback.
2. **Versus RCR-Router [4] and AFTER [9]** — role-aware routing and cross-role
   transfer already exist. Our difference is the *isolation*: a fixed retrieval
   policy, a frozen store, and executable SDLC tasks, with outcomes, retrieval
   characteristics and inference cost recorded jointly. Say what we hold fixed,
   not what others failed to do.
3. **Versus SWE-MeM [12]** — within-trajectory context compression is a
   different sense of "memory" from cross-episode retrieval. Conflating them
   invites a reviewer to ask why we did not compare against it.

---

## III. Research Gap and Research Questions

**Purpose.** Convert the positioning into answerable questions.

**Framing.** Empirical-study framing: what has not been *isolated* in a
controlled ablation, phrased as the authors' awareness, never as a fact about
the world.

**Research questions the pilot can actually address**

- **RQ1.** Does retrieval scope change task success on a difficulty-controlled
  task set? → answered descriptively (facts §10, §11).
- **RQ2.** Do the scopes actually deliver different retrieved context, or is the
  contrast nominal? → answered from recorded episode ids (facts §12).
- **RQ3.** What retrieval and token overhead does memory impose? → answered
  (facts §13, §14).

**Cautious wording.** Phrase each RQ as "does X change", never "does X improve".
State in this section that the pilot answers them descriptively and cannot
answer them inferentially.

---

## IV. Methodology

**Purpose.** Describe the apparatus precisely enough to reproduce.

**Points to include**

| Point | Evidence |
|---|---|
| Two role-specialised agents, fixed prompts (2 fingerprints, v1) | facts §6 |
| Agents never query the store; the pipeline is the only path | facts §7; Figure 1 |
| Deterministic episode construction — no LLM summarises an episode | facts §7; `backend/devagent/memory/episodes.py` |
| Local embedding: all-MiniLM-L6-v2, 384d, ONNX, no external API | facts §7; [26] SBERT, [27] MiniLM (lineage only — neither introduces this checkpoint) |
| ChromaDB vector store, cosine, schema `episodes-v1` | facts §7 |
| ONE fixed retrieval policy: `top_k=3`, threshold 0.3, no reranking, no adaptive k, no scope-specific tuning | facts §1, §7 |
| Scope definitions S0/S1/S2; S0 yields `memory_context = None` with no separate agent | facts §1, §13 |
| Frozen-store protocol: build → index → freeze → evaluate, no writes back | facts §8; Figure 2 |
| Hard preconditions refuse to start on a wrong embedder, unfrozen store or fake provider | `backend/devagent/experiment/preconditions.py` |
| Difficulty protocol and its six criteria | facts §5 |
| Outcome-blind construction order | facts §5; Figure 2 |
| Debugging faults: deterministic single-operator mutation, screened observable/scoreable/partial | facts §5; mutation-testing citations are UNVERIFIED — see literature_claims §E before citing |
| Leakage protection | facts §9 |
| Execution-based scoring in a resource-limited sandbox | facts §16; [21] HumanEval, [22] MBPP, [23] EvalPlus |
| **Scope fact:** two task classes only; the Test Generator agent is not implemented | facts §19; L16, L18 |
| **Scope fact:** S3 (`OTHER_ROLES`) is implemented but was not run | facts §19; L19 |
| **Scope fact:** agents are evaluated independently — no orchestration loop, no handoff, no multi-turn collaboration; the shared store is the only channel between roles | facts §19; L20 |

**Figures/tables to cite.** Figure 1 (architecture), Figure 2 (workflow).

**Cautious wording.** Say plainly that the *only* difference between conditions
is episode eligibility by role. This is the paper's central methodological
claim, and it is the one a reviewer will test hardest — support it with the
fixed-policy parameters and the identical `memory_config` recorded on all 72
rows.

---

## V. Experimental Setup

**Purpose.** Report exactly what ran.

**Points to include**

| Point | Evidence |
|---|---|
| Provider, model, snapshot, temperature, max tokens | facts §6 |
| Quota-driven model choice, frozen before execution, disclosed as a deviation | facts §6 |
| Task set: 24 held-out (12+12), 6 families, 12 warm-up | facts §4; Table 1 |
| Manifest version and hash; difficulty protocol version | facts §4, §5 |
| Store identity, freeze timestamp, 12 episodes | facts §8 |
| Seed 0, manifest order, Python 3.10.12, pytest 9.1.1, sandbox limits | facts §16 |
| Call budget 120, estimate 84, actual 84 | facts §14 |

**Figures/tables to cite.** Table 1; Figure 2.

**Cautious wording.** Disclose the model deviation in the body text, not only in
a footnote. State that `git_revision` is null and that the source state is
pinned by artifact hashes instead (L5). Note also that runtime pacing is not
recorded, so pilot-01's wall clock is not interpreted (L6).

---

## VI. Preliminary Results

**Purpose.** Report the numbers. Descriptive only.

**Points to include, in order**

| Point | Evidence |
|---|---|
| Pilot-01 was a complete ceiling: 90/90 | facts §3; Table 6 |
| Pilot-02 outcomes per cell with denominators | facts §10; Table 2; Figure 3 |
| The same five code-generation items fail under every condition | facts §10 |
| Debugging: 12/12, 12/12, 11/12 | facts §10; Table 2 |
| Outcome changes: 0 rescued, 1 harmful, 47 unchanged, over 48 pairs | facts §11 |
| The harmful case identified (`db2-eval-12`, S0 pass → S2 fail) | facts §11; Table 5 |
| Scope contrast: 17 differ, 7 identical, rate 0.708, mean 2.25 shared | facts §12; Table 5 |
| Of the 5 code-generation items failing under every condition, 3 had identical S1/S2 retrieval | facts §20; Table 5 note |
| Retrieval statistics per condition | facts §13; Table 3; Figure 4 |
| Token/call/cache/latency | facts §14; Table 4 |
| Zero provider and zero infrastructure failures | facts §15 |

**Figures/tables to cite.** Tables 2, 3, 4, 5, 6; Figures 3, 4.

**Cautious wording.** This is the highest-risk section.

- Every rate needs its denominator in the text, not only in the table.
- The three code-generation bars are equal. Say so. Do not describe 19 versus 18
  as a "slight decrease", a "trend", or "a small negative effect" — describe it
  as one item.
- No p-values, no confidence intervals, no error bars, no significance stars.
- Report the 7 identical-retrieval items whenever S1 and S2 are compared.
- Report cost as tokens; never convert to money.

---

## VII. Discussion

**Purpose.** Interpret within the pilot's limits.

**Points to include**

| Point | Evidence |
|---|---|
| The difficulty protocol worked for code generation and not for debugging | facts §17.1, §17.2 |
| Single-operator mutants are too localisable for this model; a harder fault model is needed | facts §18 (L7, L8) |
| Memory imposed real overhead with no measured benefit on this set | facts §17.5 |
| Nominal conditions are not automatically distinct treatments — 7/24 coincided; measuring contrast from recorded ids is a methodological point worth making | facts §12; §17.6 |
| The ceiling effect and its correction are themselves a reportable methodological finding | facts §3, §17.1 |

**Cautious wording.** Consult the SUPPORTED / NOT SUPPORTED lists in facts §17
and do not cross the line. In particular: no claim that memory improves or
degrades performance, no claim that either scope is superior, no causal claim,
no generalization. Frame every interpretation as "on this task set, with this
model, in this pilot".

---

## VIII. Threats to Validity and Limitations

**Purpose.** State the limits before a reviewer does.

**Structure.** Use the canonical limitation list `L1`–`L20` from
`paper/evidence/experiment_facts.md` §18. Cite those labels; do not renumber.

- **Statistical conclusion validity** — small pilot, no power analysis (L1).
- **Internal validity** — one seed and one order with no repetition, so a
  one-item difference cannot be separated from run-to-run variance at
  `temperature = 1.0` (L2); limited effective scope contrast, 17 items not 24
  (L3); prompt-cache hits on the 7 identical items (L4); null `git_revision`
  (L5); unrecorded runtime pacing, which is why pilot-01's timing is not
  interpreted (L6).
- **Construct validity** — debugging still at ceiling (L7); single-operator
  mutants (L8); failures concentrated in five items (L9); synthetic authored
  tasks (L10); uniformly successful warm-up corpus (L11); binary hidden-suite
  success measure (L12).
- **External validity** — one model snapshot, not the project default (L13); one
  prompt version (L14); local process-isolated, Python-only sandbox (L15).
- **Scope of the study as executed** — two task classes (L16); two implemented
  roles, so "cross-role" means one foreign role (L17); **Test Generator not
  implemented** (L18); S3 implemented but not run (L19); agents evaluated
  independently rather than as an orchestrated workflow (L20).

**Cautious wording.** Do not soften these into a single dismissive paragraph.
L1 and L2 together are the reason no inferential claim appears anywhere in the
paper — say that explicitly. L16–L20 are scope facts, not apologies: state them
plainly in the methodology as well, so a reader never infers three task types,
four conditions, or an orchestrated workflow.

---

## IX. Conclusion

**Purpose.** Restate what was measured and what remains open.

**Points to include**

| Point | Evidence |
|---|---|
| A controlled apparatus that isolates retrieval scope was built and verified | facts §1, §7, §8, reconciliation |
| An outcome-blind difficulty protocol removed the code-generation ceiling; debugging remains at ceiling | facts §17.1, §17.2 |
| On this task set, retrieval scope produced no measured outcome benefit and one harmful case | facts §10, §11 |
| Memory's cost is measurable (~56% input tokens, ~66 ms/query) | facts §14 |
| Future work: multiple seeds; harder fault model; more items; a second model; the S3 condition; the Test Generator; repository-scale tasks | facts §18 (L1-L20) |

**Cautious wording.** No forward claim that a larger study "will show" anything.
Future work is what will be *measured*, not what will be found.

---

## References

Build from `paper/evidence/references_verified.md`, which carries IEEE-style
entries audited on 2026-09-08 against the ACL Anthology, official arXiv abstract
pages and the arXiv export API.

Two rules still apply:

1. **Fields marked "not verified from authoritative source" must be confirmed
   from the publisher before use** — this covers the venue for most preprint
   entries, and every field of the mutation-testing and empirical-SE citations
   ([30]–[33]), which were not verified at all.
2. **Do not cite any work no co-author has read.** The audit fixes metadata; it
   does not substitute for reading the paper.

Only one entry, AgeMem [10], has a verified publisher DOI and page range. No DOI,
volume or page number anywhere in that file was filled in from memory.

---

## Reporting rules that apply to the whole manuscript

1. Pilot-01 and pilot-02 are never pooled, added, averaged or plotted together.
2. Pilot-01 is labelled the ceiling-effect exploratory pilot; pilot-02 is the
   difficulty-controlled preliminary pilot.
3. Every rate carries its denominator.
4. No significance test, p-value, confidence interval or error bar appears
   anywhere, because none was computed.
5. Cost is reported in tokens; no monetary figure exists.
6. The model deviation (§6) is disclosed in the body.
7. Identical values are drawn and described as identical.
8. No claim outside facts §17's SUPPORTED list.
