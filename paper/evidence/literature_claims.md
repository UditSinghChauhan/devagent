# Claim-to-source matrix

Every claim the paper may make, mapped to the source that supports it, with
wording that is safe and wording that overclaims.

**Bibliographic metadata for every source here is verified in
`paper/evidence/references_verified.md`** (audited 2026-09-08 against the ACL
Anthology, official arXiv abstract pages and the arXiv export API). Reference
numbers `[n]` below are that file's numbering. Where a venue could not be
verified, that file says so explicitly rather than asserting one — check it
before any entry enters the bibliography.

This file replaces an earlier draft written from working memory. Several venue
attributions in that draft were wrong or unverifiable and have been withdrawn;
`references_verified.md` Part B lists each correction.

---

## Our research gap — the exact framing to use

Prior work has **already established** all of the following. The paper must
treat each as settled background, never as a gap:

| Established by prior work | Source |
|---|---|
| Episodic memory for coding agents | [1] ExpeRepair, [11] PMCoder |
| Shared memory across a multi-agent system | [2] G-Memory, [5] Smarter Together |
| Experience reuse across tasks in coding agents | [6] SWE-ContextBench, [7] Memory Transfer Learning |
| Cross-domain memory transfer, including negative transfer | [7], [8] |
| **Cross-role transfer as a controlled evaluation setting** | [9] AFTER |
| **Role-aware memory / context routing** | [4] RCR-Router |
| Learned, agent-controlled memory management | [10] AgeMem, [12] SWE-MeM |

**The gap is empirical, not conceptual.** State it in this shape:

> Within the scope of the literature reviewed for this study, we did not identify
> a controlled ablation that varies **retrieval scope — own-role versus
> cross-role — within a fixed multi-agent software-development workflow**, on
> executable SDLC tasks, while holding the retrieval policy, episode store and
> prompts fixed, and jointly recording task outcomes, retrieval characteristics
> and inference cost.

Three properties make that statement defensible: it is bounded by *the
literature we reviewed*, it describes *what our study does* rather than what the
world lacks, and every clause is checkable against our own artifacts.

### Forbidden claims

Each of these is refuted by a source in our own bibliography. A reviewer will
find them.

Each cell below is a sentence that must **not** appear in the paper. The prefix
is part of the entry, so a row stays unambiguous if it is copied on its own.

| Forbidden sentence | Refuted by |
|---|---|
| NEVER WRITE: "Episodic memory for coding agents is novel." | [1], [11] |
| NEVER WRITE: "Shared memory for multi-agent systems is novel." | [2], [5] |
| NEVER WRITE: "Cross-role transfer is unexplored." | **[9] AFTER — cross-role transfer is an explicit controlled setting** |
| NEVER WRITE: "No prior work studies experience reuse." | [6], [7], [8] |
| NEVER WRITE: "Role-aware retrieval is novel." | **[4] RCR-Router — role-aware context routing** |
| NEVER WRITE: "We are the first to …" | Nothing in this bibliography supports a priority claim. |

No source in this bibliography is described as "first" anywhere, and none is
used to support a priority claim of ours.

---

## A. Claims about the problem and its background

| Claim | Source | Evidence | Safe paper wording | Overclaim to avoid |
|---|---|---|---|---|
| Role specialisation among cooperating agents is standard in LLM software-development frameworks. | [19] MetaGPT, [20] ChatDev | MetaGPT encodes standardized operating procedures into role-based prompt sequences; ChatDev assigns roles across software-development phases (ACL 2024). | "Role specialisation among cooperating agents is standard in LLM-based software-development frameworks [19], [20], which makes *whose* experience an agent may read a live design question." | Do not say these systems "lack memory" or "never share context across roles". Describe what they do; derive the question from role specialisation, not from an asserted absence. |
| Episodic memory is already applied to software repair. | [1] ExpeRepair, [11] PMCoder | ExpeRepair keeps episodic repair demonstrations plus semantic insights and retrieves them into the prompt (FSE 2026). PMCoder couples a phase planner with episodic memory bidirectionally. | "Episodic memory of past repair episodes is established in repository-level program repair [1], [11]." | Never present episodic memory for coding agents as our novelty. |
| Memory is shared across agents in existing multi-agent systems. | [2] G-Memory, [5] Smarter Together | G-Memory traces hierarchical insight/query/interaction graphs across a MAS. Spark lets coding agents read from and contribute to a shared experiential memory. | "Shared memory pooled across agents is established prior work [2], [5]." | Never present shared multi-agent memory as our novelty. |
| Retrieval augmentation is an established technique. | [13] Lewis et al. | Dense retrieval over Wikipedia combined with a seq2seq generator improves knowledge-intensive NLP tasks (NeurIPS 2020). | "Retrieval augmentation is a well-established method for supplying a model with external context [13]." | Do not cite it for agents, software engineering, episodic memory or retrieval scope. It studies none of those. |
| Context composition is not a neutral choice. | [25] Lost in the Middle | Performance depends on where relevant information sits in the context window. | "Because retrieved episodes change prompt length and composition, and models are sensitive to both [25], we hold the retrieval policy, ordering rule and entry cap fixed across conditions." | Do not use it to explain our results. We measured no position effects and our contexts are short (3 episodes). |

## B. Claims about role-aware and cross-role retrieval — handle with care

| Claim | Source | Evidence | Safe paper wording | Overclaim to avoid |
|---|---|---|---|---|
| Role-aware routing of memory already exists. | **[4] RCR-Router** | Dynamically selects memory subsets aligned with agent roles and task stage under a token budget; up to 30% token reduction on HotPotQA, MuSiQue, 2WikiMultihop. | "Role-aware context routing over structured memory has been proposed for multi-agent LLM systems and evaluated on multi-hop question answering [4]. It optimises role-conditioned selection adaptively; we instead hold the retrieval policy fixed so that role eligibility alone varies." | **"Role-aware retrieval is novel"** — the single most dangerous overclaim available to this paper. Also do not imply its token savings carry to us: our memory conditions *increased* input tokens by ~56%. |
| Cross-role transfer has been evaluated before. | **[9] AFTER** | 382 enterprise tasks over six professional roles and 22 procedural skills, with controlled settings for local improvement, cross-task, **cross-role**, and cross-model transfer. | "Cross-role transfer of procedural memory is an explicitly controlled evaluation setting in prior work [9]. Our study differs in what is transferred (episodic task outcomes rather than procedural skills), in the roles (two software-engineering agent roles rather than six professional roles), and in the task type (executable SDLC tasks scored by hidden test suites)." | **"Cross-role transfer is unexplored / unstudied / has no benchmark."** Directly refuted by [9]. |
| Our contribution is the controlled isolation, not the concept. | [4], [9] + our artifacts | [4] bundles role-awareness with adaptive budget-aware selection; [9] varies procedural skills across professional roles. Neither isolates episode eligibility with a fixed policy on executable SDLC tasks. | Use the gap paragraph above verbatim in shape: "Within the scope of the literature reviewed for this study, we did not identify …" | Do not upgrade "we did not identify" into "there is no". The first is a statement about our review; the second is unprovable. |

## C. Claims about whether memory helps

| Claim | Source | Evidence | Safe paper wording | Overclaim to avoid |
|---|---|---|---|---|
| Retrieval quality, not retrieval presence, determines benefit. | **[6] SWE-ContextBench** | Reports that accurately summarised and retrieved prior experience improved resolution accuracy and reduced runtime and token cost, most markedly on harder tasks, while unfiltered or incorrectly selected context gave limited or negative benefit. (Paraphrase; see [6] for exact wording.) | "Benchmark evidence indicates that accurately retrieved prior experience improves resolution while incorrectly selected context can provide limited or negative benefit [6]." | Do not present our single harmful outcome as confirming this. One item at n = 24 confirms nothing. |
| Memory does not help monotonically; negative transfer is real. | **[8]**, **[7]** | [8]: abstract procedural memories generalize better than detailed task records; negative transfer particularly affects harder tasks; external memory "restructures rather than solves" continual learning. [7]: cross-domain memory improves average performance by 3.7%, but concrete implementation details often cause negative transfer. | "Prior work reports that externalised experience does not uniformly help, and that negative transfer concentrates on harder tasks [7], [8]. Our pilot observed no rescued outcomes and one harmful outcome, consistent in direction with that literature but far too small to test it." | Do not claim our results replicate these findings. Do not claim memory is harmful in general. Do not attach our numbers to their percentages. |
| What is stored determines what transfers. | [7], [8] | Both find abstract/meta-knowledge transfers while concrete detail transfers poorly or negatively. | "Our episodes are concrete, deterministically generated task summaries rather than abstracted insights, which places them on the less transferable side of a distinction prior work draws [7], [8]. This is a design property of our study worth stating as a limitation." | Do not claim this *explains* our null result. It is a plausible reading we did not test. |

## D. Claims about method and measurement

| Claim | Source | Evidence | Safe paper wording | Overclaim to avoid |
|---|---|---|---|---|
| A fixed, non-adaptive retrieval policy is a deliberate control. | [10] AgeMem, [12] SWE-MeM | Both make memory management learned and agent-controlled — [10] as tool-based actions trained with step-wise GRPO, [12] as adaptive within-trajectory compression. | "Recent work makes memory management a learned, agent-controlled policy [10], [12]. We deliberately take the opposite approach: the retrieval policy is fixed and non-adaptive so that episode eligibility by role is the only variable." | Do not present our fixed policy as an improvement over learned memory management. It is an experimental control, chosen for isolation, not performance. |
| "Agent memory" has two distinct senses that must not be conflated. | [12] SWE-MeM vs [1], [11] | [12] concerns within-trajectory context compression under a budget; [1] and [11] concern retrieval of episodes from previously completed tasks. | "We distinguish within-trajectory context management [12] from cross-episode retrieval of previously completed tasks [1], [11]; this study concerns the latter." | Do not cite [12] as a baseline. We run no system comparison at all. |
| Execution-based scoring is standard. | [21] HumanEval, [22] MBPP | Functional-correctness evaluation by executing unit tests. | "We score functional correctness by executing a held-out test suite, following standard practice [21], [22]." | Do not claim our tasks are drawn from, comparable to, or as hard as HumanEval or MBPP. Do not report our numbers as pass@1 on any benchmark. |
| Weak suites overstate correctness. | [23] EvalPlus | Augmenting HumanEval/MBPP suites reduces pass@k substantially, showing the originals were insufficient. | "Because insufficient tests inflate measured correctness [23], our difficulty protocol requires at least four evaluator-only cases per task, including a boundary case and an invalid-input case." | Do not claim our suites are as rigorous as EvalPlus's. They are small authored suites. |
| Repository-scale realism is the harder end of the spectrum. | [24] SWE-bench | Real GitHub issues with repository context (ICLR 2024). | "Our synthetic single-module tasks sit well below repository-scale benchmarks such as [24] in realism, which we state as a threat to external validity." | **Never compare our success rates to SWE-bench numbers**, or to the SWE-bench figures reported in [1], [11] or [12]. Different tasks, different denominators. |
| Our embedding model has a known lineage. | [26] SBERT, [27] MiniLM | Siamese sentence embeddings; task-agnostic distillation. | "Episodes are embedded locally with all-MiniLM-L6-v2 (384 dimensions), a distilled sentence-embedding model in the Sentence-Transformers lineage [26], [27], so no text leaves the machine and the embedding is identical across conditions." | Neither paper introduces the `all-MiniLM-L6-v2` checkpoint — it is a community model. Describe the lineage and cite the model card for the checkpoint; do not attribute it to either paper. |
| The design space of agent memory has been surveyed. | [28] Zhang et al. survey | Taxonomy of memory sources, forms, operations and evaluation. | "Surveys of agent memory organise the design space along storage, retrieval and utilisation axes [28]; our study varies one point in that space." | **Never cite a survey to assert a gap.** Cite it to locate our variable. |

## E. Claims we cannot source at all

| Claim | Status |
|---|---|
| Mutation testing background (single-operator mutants as controlled faults). | The earlier draft cited Jia & Harman and Papadakis et al.; **neither was verified in this audit**. Either verify from IEEE Xplore / ScienceDirect, or describe single-operator mutation without attribution. See `references_verified.md` [30]–[31]. |
| Pilot-study and empirical-SE reporting method. | The earlier draft cited Wohlin et al. and Kitchenham et al.; **neither was verified**. Verify from the publisher or drop — the pilot framing stands without them. See [32]–[33]. |
| "Memory improves multi-agent coding performance." | Unsupported by our data and by no cited work in this configuration. Delete. |
| "Cross-role memory transfer is beneficial / harmful." | Unmeasured by us; [9] measures a different construct. Delete. |
| "Our approach outperforms X." | There is no baseline system comparison in this study. Delete. |
| "Results are statistically significant." | No test was run. Delete. |
| "This generalises to real-world software projects." | Contradicted by `experiment_facts.md` §18. Delete. |

---

## Final checks applied to this file

- Every source cited above appears in `references_verified.md` with metadata read
  from an authoritative primary source.
- Every claim was checked against what its source actually demonstrates, not
  against its title.
- No source is described as "first", and no priority claim is made for our work.
- No DOI, page number, volume or venue is asserted anywhere without verification;
  unverifiable fields are marked as such.
- PMCoder is cited by its verified 2026 title, "Coupling Planning with Episodic
  Memory in LLM Agents for Software Issue Resolution" [11], not by the system
  name and not by any earlier title from Review-1 materials.
- The gap is stated empirically and bounded by "the literature reviewed for this
  study".
