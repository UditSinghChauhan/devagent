# Verified references (IEEE style)

Bibliographic metadata verified against authoritative sources on **2026-09-08**.

**Verification sources used, in the stated priority order:**

1. ACL Anthology official landing page and its published BibTeX (for the ACL paper).
2. Official arXiv abstract pages (`arxiv.org/abs/<id>`).
3. The arXiv export API (`export.arxiv.org/api/query`), used as an independent
   cross-check so that titles, author order and dates are read from the
   registered metadata record rather than from a rendered page.

**Sources deliberately not used:** generated paper summaries, HuggingFace paper
pages, blogs, and any secondary aggregator as sole authority.

**DBLP was attempted as a cross-check and was unavailable** — `dblp.org` served
an Anubis anti-bot challenge page rather than results. The arXiv export API was
used as the independent cross-check in its place. This does not affect any field
below, because every field was read from a primary source.

## Rules applied

- Where a field could not be confirmed from an authoritative source it reads
  **"not verified from authoritative source"**. No DOI, page range, volume or
  venue has been inferred, reconstructed or guessed.
- arXiv DOIs (`10.48550/arXiv.*`) are registered DataCite DOIs shown on the
  official abstract page, so they are recorded as verified. They are **not**
  publisher DOIs.
- A venue is recorded only where the arXiv metadata's comment/journal-ref field
  or an official proceedings page states it. Several well-known papers below
  were in fact published at major venues, but their arXiv record does not say
  so; those read "not verified" rather than carrying a venue from memory.
- Titles are reproduced exactly as registered, including unusual capitalisation.

---

# Part A — Primary related work (the twelve audited papers)

## [1] ExpeRepair

> [1] F. Mu, J. Wang, L. Shi, S. Wang, S. Li, and Q. Wang, "EXPEREPAIR:
> Dual-Memory Enhanced LLM-based Repository-Level Program Repair,"
> arXiv:2506.10484, Jun. 2025, rev. May 2026. Accepted by FSE 2026. doi:
> 10.48550/arXiv.2506.10484.

| Field | Value |
|---|---|
| Exact title | EXPEREPAIR: Dual-Memory Enhanced LLM-based Repository-Level Program Repair |
| Authors | Fangwen Mu, Junjie Wang, Lin Shi, Song Wang, Shoubin Li, Qing Wang |
| Year | 2025 (v1 2025-06-12); v2 2026-05-08 |
| Venue/status | Accepted by FSE 2026 (stated in the arXiv comments field) |
| arXiv ID | 2506.10484v2 |
| DOI | 10.48550/arXiv.2506.10484 (arXiv DOI). Publisher DOI: not verified from authoritative source |
| Pages | not verified from authoritative source |
| Primary category | cs.SE |
| URL | https://arxiv.org/abs/2506.10484 |

- **Problem studied.** Automated repository-level issue repair where each issue
  is treated independently, so prior solutions are not reused, and prompting is
  static.
- **Method relevant to us.** A dual-memory design: *episodic* memory holding
  concrete repair demonstrations and *semantic* memory holding abstract
  reflective insights, retrieved at inference to compose context-aware prompts.
- **Dataset/benchmark.** SWE-Bench Lite and SWE-Bench Verified.
- **Finding relevant to us.** Reports pass@1 of 60.3% and 74.6% respectively,
  above the open-source systems it evaluated against.
- **Limitation / implication for us.** Memory type is bundled with prompt
  composition, so the contribution of retrieval itself is not isolated. This is
  precisely the isolation our controlled scope ablation performs.
- **SAFE wording.** "Episodic memory of past repairs has been applied to
  repository-level program repair, with retrieved demonstrations composed into
  the repair prompt [1]."
- **UNSAFE wording.** Do not write that episodic memory for coding agents is
  novel, or that prior work does not store repair experience — this paper is
  direct evidence to the contrary. Do not compare our success rates to its
  pass@1 figures; different tasks, different denominators.

## [2] G-Memory

> [2] G. Zhang, M. Fu, G. Wan, M. Yu, K. Wang, and S. Yan, "G-Memory: Tracing
> Hierarchical Memory for Multi-Agent Systems," arXiv:2506.07398, Jun. 2025.
> doi: 10.48550/arXiv.2506.07398.

| Field | Value |
|---|---|
| Exact title | G-Memory: Tracing Hierarchical Memory for Multi-Agent Systems |
| Authors | Guibin Zhang, Muxin Fu, Guancheng Wan, Miao Yu, Kun Wang, Shuicheng Yan |
| Year | 2025 (v1 2025-06-09, v2 2025-06-16) |
| Venue/status | Preprint. No venue stated in the arXiv record — not verified from authoritative source |
| arXiv ID | 2506.07398v2 |
| DOI | 10.48550/arXiv.2506.07398 (arXiv DOI) |
| Pages | not verified from authoritative source |
| Primary category | cs.MA (also cs.CL, cs.LG) |
| URL | https://arxiv.org/abs/2506.07398 |

- **Problem studied.** Memory for LLM-powered multi-agent systems, where
  cross-trial and cross-agent collaborative experience is otherwise lost.
- **Method relevant to us.** A hierarchical three-tier memory (insight, query,
  interaction graphs) inspired by organizational memory theory; retrieves both
  generalizable insights and condensed interaction trajectories.
- **Dataset/benchmark.** Five benchmarks, three LLM backbones, three MAS
  frameworks.
- **Finding relevant to us.** Reports improvements up to 20.89% (embodied action
  success) and 10.12% (knowledge QA accuracy) without framework modification.
- **Limitation / implication for us.** Memory is *shared across the system* by
  design; the paper does not run a controlled comparison of role-restricted
  versus role-unrestricted eligibility, which is our variable.
- **SAFE wording.** "Shared, hierarchically organised memory across agents in a
  multi-agent system is established prior work [2]."
- **UNSAFE wording.** Do not claim shared memory for multi-agent systems is
  novel. Do not claim its reported gains would replicate in our setting.

## [3] Cogito

> [3] Y. Li, J. Li, Q. Wang, M. Yang, H. Kong, and S. Wang, "Cogito, ergo sum: A
> Neurobiologically-Inspired Cognition-Memory-Growth System for Code
> Generation," arXiv:2501.18653, Jan. 2025. doi: 10.48550/arXiv.2501.18653.

| Field | Value |
|---|---|
| Exact title | Cogito, ergo sum: A Neurobiologically-Inspired Cognition-Memory-Growth System for Code Generation |
| Authors | Yanlong Li, Jindong Li, Qi Wang, Menglin Yang, He Kong, Shengsheng Wang |
| Year | 2025 (v1 2025-01-30, only version) |
| Venue/status | Preprint. No venue stated in the arXiv record — not verified from authoritative source |
| arXiv ID | 2501.18653v1 |
| DOI | 10.48550/arXiv.2501.18653 (arXiv DOI) |
| Pages | not verified from authoritative source |
| Primary category | cs.SE (also cs.AI) |
| URL | https://arxiv.org/abs/2501.18653 |

- **Problem studied.** Multi-agent code generation that follows a fixed
  plan → code → debug sequence, which the authors argue conflicts with how
  competence is acquired.
- **Method relevant to us.** Reverses the order (debug → code → plan) and adds a
  hippocampus-like memory module for task retrieval, accumulating knowledge into
  a consolidated "Super Role" agent.
- **Dataset/benchmark.** not verified from authoritative source (the abstract
  does not name the benchmarks).
- **Finding relevant to us.** Reports improved performance and efficiency over
  its baselines.
- **Limitation / implication for us.** Roles are *merged* into a single
  capable agent, which is the opposite design choice to keeping roles separate
  and asking what each may retrieve. Useful contrast for our motivation.
- **SAFE wording.** "Memory modules that accumulate experience across roles in a
  code-generation pipeline have been proposed [3]."
- **UNSAFE wording.** Do not describe it as evaluating cross-role retrieval
  scope; it consolidates roles rather than comparing retrieval eligibility.

## [4] RCR-Router

> [4] J. Liu et al., "RCR-Router: Efficient Role-Aware Context Routing for
> Multi-Agent LLM Systems with Structured Memory," arXiv:2508.04903, Aug. 2025.
> doi: 10.48550/arXiv.2508.04903.

| Field | Value |
|---|---|
| Exact title | RCR-Router: Efficient Role-Aware Context Routing for Multi-Agent LLM Systems with Structured Memory |
| Authors | Jun Liu, Zhenglun Kong, Changdi Yang, Fan Yang, Tianqi Li, Peiyan Dong, Joannah Nanjekye, Hao Tang, Geng Yuan, Wei Niu, Wenbin Zhang, Pu Zhao, Xue Lin, Dong Huang, Yanzhi Wang |
| Year | 2025 (v1 2025-08-06, v3 2025-08-12) |
| Venue/status | Preprint. No venue stated in the arXiv record — not verified from authoritative source |
| arXiv ID | 2508.04903v3 |
| DOI | 10.48550/arXiv.2508.04903 (arXiv DOI) |
| Pages | not verified from authoritative source |
| Primary category | cs.CL (also cs.AI, cs.MA) |
| URL | https://arxiv.org/abs/2508.04903 |

- **Problem studied.** Static or full-context routing in multi-agent LLM systems
  causing excessive token consumption and redundant memory exposure.
- **Method relevant to us.** Dynamically selects memory subsets **aligned with
  agent roles** and task stage, under a token budget. This is the closest prior
  work to our variable.
- **Dataset/benchmark.** HotPotQA, MuSiQue, 2WikiMultihop (multi-hop QA).
- **Finding relevant to us.** Reports up to 30% token reduction while improving
  or maintaining answer quality.
- **Limitation / implication for us.** Role-aware routing is *adaptive and
  optimised*, evaluated on multi-hop QA rather than executable software tasks;
  role-awareness is bundled with dynamic budget-aware selection, so the effect
  of role eligibility alone is not isolated. Our study fixes the retrieval
  policy and varies only eligibility, on executable SDLC tasks.
- **SAFE wording.** "Role-aware context routing over structured memory has been
  proposed for multi-agent LLM systems and evaluated on multi-hop question
  answering [4]."
- **UNSAFE wording.** **Do not claim role-aware retrieval is novel** — this is
  the single most important overclaim to avoid in this paper. Do not imply its
  token savings carry over to our setting; our memory conditions *increased*
  input tokens by ~56%.

## [5] Smarter Together

> [5] V. Tablan et al., "Smarter Together: Creating Agentic Communities of
> Practice through Shared Experiential Learning," arXiv:2511.08301, Nov. 2025.
> doi: 10.48550/arXiv.2511.08301.

| Field | Value |
|---|---|
| Exact title | Smarter Together: Creating Agentic Communities of Practice through Shared Experiential Learning |
| Authors | Valentin Tablan, Scott Taylor, Gabriel Hurtado, Kristoffer Bernhem, Anders Uhrenholt, Gabriele Farei, Karo Moilanen |
| Year | 2025 (v1 2025-11-11, only version) |
| Venue/status | Preprint, 24 pages (arXiv comments field). No venue — not verified from authoritative source |
| arXiv ID | 2511.08301v1 |
| DOI | 10.48550/arXiv.2511.08301 (arXiv DOI) |
| Pages | 24 pages per the arXiv comments field; publication pages not verified from authoritative source |
| Primary category | cs.AI (also cs.SE) |
| URL | https://arxiv.org/abs/2511.08301 |

- **Problem studied.** Loss of peer-to-peer knowledge sharing among developers as
  agentic coding systems replace community repositories.
- **Method relevant to us.** *Spark* — an architecture letting coding agents read
  from and contribute to a shared experiential memory, enabling collective
  continual learning across agents working in similar domains.
- **Dataset/benchmark.** not verified from authoritative source.
- **Finding relevant to us.** Reports a 30B open-weights model reaching code
  quality comparable to larger state-of-the-art models when given Spark's
  recommendations, with helpfulness up to 98.2% in the top two of five bands.
- **Limitation / implication for us.** Sharing is the treatment, not a controlled
  variable; there is no own-role versus cross-role contrast.
- **SAFE wording.** "Shared experiential memory pooled across coding agents has
  been proposed as a mechanism for collective continual learning [5]."
- **UNSAFE wording.** Do not claim experience sharing between agents is
  unexplored.

## [6] SWE-ContextBench

> [6] J. Zhu et al., "SWE Context Bench: A Benchmark for Context Learning in
> Coding," arXiv:2602.08316, Feb. 2026, rev. May 2026. doi:
> 10.48550/arXiv.2602.08316.

| Field | Value |
|---|---|
| Exact title (as registered) | SWE Context Bench: A Benchmark for Context Learning in Coding |
| Name used in the abstract/benchmark | SWE-ContextBench |
| Authors | Jiayuan Zhu, Junde Wu, Minhao Hu, Shengda Zhu, Jiazhen Pan, Weixiang Shen, Yijun Yang, Fenglin Liu, Jianye Hao, Yueming Jin, Qirong Ho, Min Xu |
| Year | 2026 (v1 2026-02-09, v2 2026-03-27, v3 2026-05-06) |
| Venue/status | Preprint. No venue stated in the arXiv record — not verified from authoritative source |
| arXiv ID | 2602.08316v3 |
| DOI | 10.48550/arXiv.2602.08316 (arXiv DOI) |
| Pages | not verified from authoritative source |
| Primary category | cs.SE (also cs.AI) |
| URL | https://arxiv.org/abs/2602.08316 |

> **Title discrepancy — cite carefully.** The registered arXiv title is
> "SWE Context Bench" (spaced, unhyphenated), while the abstract and the
> benchmark itself are written "SWE-ContextBench". Both readings were confirmed
> from the same authoritative record. Cite the registered title in the
> bibliography and use "SWE-ContextBench" for the benchmark name in body text.

- **Problem studied.** Existing coding benchmarks treat tasks as independent and
  do not assess whether agents reuse prior experience across related problems.
- **Method relevant to us.** 1,100 base tasks plus 376 related tasks derived from
  real dependency and reference relationships among GitHub issues and pull
  requests, grouped by shared context across 51 repositories and 9 languages;
  evaluates agents under varying context-reuse settings and retrieval strategies.
- **Dataset/benchmark.** The benchmark itself.
- **Finding relevant to us.** *Directly relevant.* The paper reports that
  accurately summarised and retrieved prior experience improved resolution
  accuracy and reduced runtime and token cost, most markedly on harder tasks,
  while unfiltered or incorrectly selected context yielded limited or negative
  benefit. (Paraphrased from the abstract; consult the paper for the exact
  wording and the figures behind it.)
- **Limitation / implication for us.** This is the strongest external support for
  the *mechanism* our pilot touches — retrieval quality determines whether memory
  helps or hurts, and our one harmful outcome is consistent with its
  "incorrectly selected context" finding. It varies retrieval strategy, not role
  eligibility, and does not use a role-specialised multi-agent workflow.
- **SAFE wording.** "Prior work benchmarking context reuse in coding agents finds
  that accurately retrieved prior experience improves resolution while
  incorrectly selected context can provide limited or negative benefit [6]; our
  single harmful outcome is consistent with that direction, though our pilot is
  far too small to test it."
- **UNSAFE wording.** Do not present our 1 harmful item as confirming this
  finding. Do not claim experience reuse in coding is unmeasured.

## [7] Memory Transfer Learning

> [7] K. Kim, M. Kang, T. Kim, Y. Yang, M. Ren, and S. J. Hwang, "Memory Transfer
> Learning: How Memories are Transferred Across Domains in Coding Agents,"
> arXiv:2604.14004, Apr. 2026. doi: 10.48550/arXiv.2604.14004.

| Field | Value |
|---|---|
| Exact title | Memory Transfer Learning: How Memories are Transferred Across Domains in Coding Agents |
| Authors | Kangsan Kim, Minki Kang, Taeil Kim, Yanlai Yang, Mengye Ren, Sung Ju Hwang |
| Year | 2026 (v1 2026-04-15, only version) |
| Venue/status | Preprint (arXiv comments field: "Preprint") |
| arXiv ID | 2604.14004v1 |
| DOI | 10.48550/arXiv.2604.14004 (arXiv DOI) |
| Pages | not verified from authoritative source |
| Primary category | cs.AI (also cs.CL) |
| URL | https://arxiv.org/abs/2604.14004 |

- **Problem studied.** Whether memories collected in one problem domain help
  coding agents in another, rather than being confined to their source domain.
- **Method relevant to us.** Compares four memory representations across six
  benchmarks, varying abstraction level and memory-pool size.
- **Dataset/benchmark.** Six benchmarks (names not verified from authoritative
  source).
- **Finding relevant to us.** *Directly relevant.* Cross-domain memory improves
  average performance by 3.7%, primarily by transferring meta-knowledge such as
  validation routines; abstract insights transfer while concrete implementation
  details often cause **negative transfer**. Transferability depends on
  abstraction level and memory-pool size.
- **Limitation / implication for us.** Establishes that transfer across
  *boundaries* is real, bidirectional in sign, and depends on what is stored.
  The boundary is domain, not agent role; our episodes are concrete outcome
  summaries, which this paper predicts are the harder kind to transfer.
- **SAFE wording.** "Cross-domain memory transfer in coding agents has been
  measured directly, with abstract meta-knowledge transferring positively and
  concrete implementation detail sometimes transferring negatively [7]. Our
  episodes are concrete task summaries, which places them on the less
  transferable side of that distinction."
- **UNSAFE wording.** Do not claim cross-boundary transfer is unexplored. Do not
  claim our results confirm or contradict its 3.7% figure — different boundary,
  different design, and our pilot has no such estimate.

## [8] When Continual Learning Moves to Memory

> [8] Q. Hu, Q. Long, and W. Wang, "When Continual Learning Moves to Memory: A
> Study of Experience Reuse in LLM Agents," arXiv:2604.27003, Apr. 2026. doi:
> 10.48550/arXiv.2604.27003.

| Field | Value |
|---|---|
| Exact title | When Continual Learning Moves to Memory: A Study of Experience Reuse in LLM Agents |
| Authors | Qisheng Hu, Quanyu Long, Wenya Wang |
| Year | 2026 (v1 2026-04-29, only version) |
| Venue/status | Preprint (arXiv comments field: "Working in progress") |
| arXiv ID | 2604.27003v1 |
| DOI | 10.48550/arXiv.2604.27003 (arXiv DOI) |
| Pages | not verified from authoritative source |
| Primary category | cs.LG (also cs.AI) |
| URL | https://arxiv.org/abs/2604.27003 |

- **Problem studied.** Whether externalising experience into memory actually
  escapes continual-learning problems, or merely relocates them to the retrieval
  layer.
- **Method relevant to us.** A (k, v) framework separating memory representation
  from retrieval organisation, examined under a constrained context window where
  old and new experiences compete for retrieval.
- **Dataset/benchmark.** ALFWorld and BabyAI.
- **Finding relevant to us.** *Directly relevant.* Abstract procedural memories
  generalize better than detailed task records; **negative transfer particularly
  affects harder tasks**; finer memory organisation does not uniformly help, and
  designs with strong forward transfer can simultaneously cause significant
  forgetting. External memory "restructures rather than solves" the problem.
- **Limitation / implication for us.** Strong support for reporting a null or
  negative pilot result without embarrassment: the literature already documents
  that memory does not monotonically help. Evaluated on embodied/instruction
  tasks, not software tasks.
- **SAFE wording.** "Prior work reports that externalised experience does not
  uniformly help and that negative transfer is concentrated on harder tasks [8].
  Our pilot observed no rescued outcomes and one harmful outcome, which is
  consistent in direction with that literature but far too small to test it."
- **UNSAFE wording.** Do not claim our results replicate its findings, and do not
  claim memory is harmful in general.

## [9] AFTER

> [9] J. Belikova et al., "Managing Procedural Memory in LLM Agents: Control,
> Adaptation, and Evaluation," arXiv:2606.23127, Jun. 2026. doi:
> 10.48550/arXiv.2606.23127.

| Field | Value |
|---|---|
| Exact title | Managing Procedural Memory in LLM Agents: Control, Adaptation, and Evaluation |
| Named artifact | AFTER (the benchmark introduced) |
| Authors | Julia Belikova, Rauf Parchiev, Evgeny Egorov, Grigorii Davydenko, Gleb Gusev, Andrey Savchenko, Maksim Makarenko |
| Year | 2026 (v1 2026-06-22, only version) |
| Venue/status | Preprint. No venue stated in the arXiv record — not verified from authoritative source |
| arXiv ID | 2606.23127v1 |
| DOI | 10.48550/arXiv.2606.23127 (arXiv DOI) |
| Pages | not verified from authoritative source |
| Primary category | cs.AI (also cs.CL, cs.SE) |
| URL | https://arxiv.org/abs/2606.23127 |

- **Problem studied.** Whether procedural memory produces genuinely reusable
  skills for recurring workplace tasks.
- **Method relevant to us.** AFTER: 382 realistic enterprise tasks spanning **six
  professional roles** and 22 procedural skills, with **controlled evaluation
  settings for local improvement, cross-task transfer, cross-role transfer, and
  cross-model generalization**.
- **Dataset/benchmark.** AFTER itself.
- **Finding relevant to us.** A single refinement round improves aggregate
  performance by 3.7–6.7 points; skills evolved from diverse multi-model
  execution traces reach 73.1% cross-model test accuracy, above any single-model
  trace source.
- **Limitation / implication for us.** **This is the decisive citation for our
  gap statement.** Cross-role transfer is explicitly a controlled setting in
  prior work, so our paper must not claim it is unexplored. AFTER studies
  *procedural skills* across enterprise professional roles; our study varies
  *episodic retrieval eligibility* between two software-engineering agent roles
  on executable tasks, recording outcomes, retrieval characteristics and
  inference cost jointly.
- **SAFE wording.** "Cross-role transfer of procedural memory is an explicitly
  controlled evaluation setting in prior work [9]."
- **UNSAFE wording.** **Never write that cross-role transfer is unexplored,
  unstudied, or that no benchmark evaluates it.** This paper refutes that
  directly and a reviewer will find it.

## [10] AgeMem

> [10] Y. Yu et al., "Agentic Memory: Learning Unified Long-Term and Short-Term
> Memory Management for Large Language Model Agents," in *Proc. 64th Annu.
> Meeting Assoc. Comput. Linguistics (Volume 1: Long Papers)*, San Diego, CA,
> USA, Jul. 2026, pp. 21457–21483, doi: 10.18653/v1/2026.acl-long.981.

| Field | Value |
|---|---|
| Exact title | Agentic Memory: Learning Unified Long-Term and Short-Term Memory Management for Large Language Model Agents |
| Named system | AgeMem |
| Authors | Yi Yu, Liuyi Yao, Yuexiang Xie, Qingquan Tan, Jiaqi Feng, Yaliang Li, Libing Wu |
| Year | 2026 |
| Venue/status | **Published.** Proceedings of the 64th Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers); ACL'26 SAC Highlight |
| Publisher / address | Association for Computational Linguistics; San Diego, California, United States |
| Anthology ID | 2026.acl-long.981 |
| Pages | **21457–21483** (verified) |
| DOI | **10.18653/v1/2026.acl-long.981** (verified publisher DOI) |
| ISBN | 979-8-89176-390-6 |
| arXiv preprint | arXiv:2601.01885v3 (v1 2026-01-05, v3 2026-07-23) |
| URL | https://aclanthology.org/2026.acl-long.981/ |

*This is the only entry in this bibliography with a verified publisher DOI and a
verified page range, both taken from the ACL Anthology's own BibTeX.*

- **Problem studied.** LLM agents operating under a finite context window, where
  long-term and short-term memory are managed by separate heuristics.
- **Method relevant to us.** Exposes memory operations as tool-based actions so
  the agent itself decides what and when to store, retrieve, update, summarize or
  discard; trained with three-stage progressive reinforcement learning and a
  step-wise GRPO addressing sparse, discontinuous memory rewards.
- **Dataset/benchmark.** Five benchmarks (names not verified from authoritative
  source).
- **Finding relevant to us.** Reports improved task performance, memory quality
  and context efficiency over memory-augmented baselines.
- **Limitation / implication for us.** The direct methodological opposite of our
  design: AgeMem makes retrieval **agent-controlled and learned**, whereas we
  hold retrieval fixed and non-adaptive precisely so that scope is the only
  variable. Worth stating explicitly — an adaptive policy would confound the
  comparison we are making.
- **SAFE wording.** "Recent work makes memory management an agent-controlled,
  learned policy [10]. We deliberately take the opposite approach, fixing the
  retrieval policy so that episode eligibility by role is the only variable."
- **UNSAFE wording.** Do not describe our fixed policy as an improvement over
  learned memory management. It is a control, chosen for experimental isolation,
  not for performance.

## [11] PMCoder — **metadata corrected**

> [11] J. Zhang, Y. Zhang, and Y. Huang, "Coupling Planning with Episodic Memory
> in LLM Agents for Software Issue Resolution," arXiv:2608.06811, Aug. 2026.
> doi: 10.48550/arXiv.2608.06811.

| Field | Value |
|---|---|
| Exact title | Coupling Planning with Episodic Memory in LLM Agents for Software Issue Resolution |
| Named system | PMCoder |
| Authors | Jiahao Zhang, Yifan Zhang, Yu Huang |
| Year | **2026** (v1 2026-08-07, only version) |
| Venue/status | Preprint, 12 pages, 5 figures. No venue stated — not verified from authoritative source |
| arXiv ID | 2608.06811v1 |
| DOI | 10.48550/arXiv.2608.06811 (arXiv DOI) |
| Pages | 12 pages per the arXiv comments field; publication pages not verified from authoritative source |
| ACM classes | I.2.2; I.2.5; D.2.3 |
| Primary category | cs.SE (also cs.AI) |
| URL | https://arxiv.org/abs/2608.06811 |

> **Correction applied.** Any earlier title or year for "PMCoder" carried over
> from Review-1 materials must be replaced by the verified 2026 title and
> identifier above. "PMCoder" is the *system name*, not the paper title, and
> must not be used as the title in the bibliography.

- **Problem studied.** Long repair episodes (tens to hundreds of steps) where
  existing repository-level agents strengthen planning or memory in isolation,
  leaving trajectories vulnerable to stale evidence, repeated failed edits, and
  verification inferred from the agent's own claims.
- **Method relevant to us.** Couples a hierarchical phase planner with episodic
  memory **bidirectionally**: the current plan phase conditions memory retrieval,
  while memory-derived trajectory statistics inform stuck detection and
  replanning. Reproduction verdicts ground verification in execution evidence.
- **Dataset/benchmark.** SWE-bench Verified; Verified-500; TerminalWorld sample.
- **Finding relevant to us.** Resolves on average 25 more cases (+5.0 pp) than a
  harness-matched baseline; direction holds across Claude Haiku 4.5,
  DeepSeek-V4-Flash and an OpenHands port (≥14 additional cases, +2.8 pp).
  Ablations show coupling beats either component alone.
- **Limitation / implication for us.** Retrieval is *conditioned on plan phase* —
  another form of context-dependent eligibility, and further evidence that
  conditioning retrieval is established practice. Also a model of good practice
  we do not match: a harness-matched baseline and multiple backbones.
- **SAFE wording.** "Episodic memory has been coupled with hierarchical planning
  for software issue resolution, with plan phase conditioning retrieval [11]."
- **UNSAFE wording.** Do not claim conditioning retrieval on context is novel. Do
  not compare our success rates to its SWE-bench Verified figures.

## [12] SWE-MeM

> [12] S. Gao et al., "SWE-MeM: Learning Adaptive Memory Management for
> Long-Horizon Coding Agents," arXiv:2606.28434, Jun. 2026. doi:
> 10.48550/arXiv.2606.28434.

| Field | Value |
|---|---|
| Exact title | SWE-MeM: Learning Adaptive Memory Management for Long-Horizon Coding Agents |
| Authors | Shuzheng Gao, Wenhao Zeng, Zhaojian Yu, Jianqiao Wangni, Chaozheng Wang, Kai Cai, Shilin He, Michael R. Lyu |
| Year | 2026 (v1 2026-06-26, only version) |
| Venue/status | Preprint. No venue stated in the arXiv record — not verified from authoritative source |
| arXiv ID | 2606.28434v1 |
| DOI | 10.48550/arXiv.2606.28434 (arXiv DOI) |
| Pages | not verified from authoritative source |
| Primary category | cs.SE (also cs.AI) |
| URL | https://arxiv.org/abs/2606.28434 |

- **Problem studied.** Long-horizon SE agents managing lengthy, noisy interaction
  histories under limited context budgets, where existing methods use static
  compression or rigid constraints on compression timing and granularity.
- **Method relevant to us.** A memory tool letting the agent decide when, what and
  how to compress based on trajectory state, task progress and remaining budget;
  trained with synthesized proactive memory-management trajectories and
  Memory-aware GRPO.
- **Dataset/benchmark.** SWE-Bench Verified.
- **Finding relevant to us.** 43.4% and 60.2% resolve rate with 4B and 30B models,
  above memory-management baselines in both performance and efficiency.
- **Limitation / implication for us.** Concerns *within-episode* context
  compression, not *cross-episode* retrieval eligibility. Useful for
  distinguishing the two senses of "agent memory" in Related Work — a
  distinction our paper should draw explicitly to avoid being misread.
- **SAFE wording.** "Adaptive within-trajectory memory management for
  long-horizon coding agents is an active area [12]; our study concerns a
  different sense of memory — retrieval of episodes from previously completed
  tasks."
- **UNSAFE wording.** Do not present it as a baseline we compare against; we run
  no system comparison at all.

---

# Part B — Foundational and methodological references

Re-verified in this audit. **Several venue attributions in the earlier draft of
`literature_claims.md` were wrong or unverifiable and have been corrected
below.** Where the arXiv record does not state a venue, the field reads "not
verified from authoritative source" even for papers widely known to have been
published — the venue must be confirmed from the publisher before it enters the
bibliography.

## [13] Retrieval-augmented generation

> [13] P. Lewis et al., "Retrieval-Augmented Generation for Knowledge-Intensive
> NLP Tasks," arXiv:2005.11401, May 2020. Accepted at NeurIPS 2020.

Authors: Patrick Lewis, Ethan Perez, Aleksandra Piktus, Fabio Petroni, Vladimir
Karpukhin, Naman Goyal, Heinrich Küttler, Mike Lewis, Wen-tau Yih, Tim
Rocktäschel, Sebastian Riedel, Douwe Kiela. arXiv:2005.11401v4 (v1 2020-05-22,
v4 2021-04-12), cs.CL. **Venue verified** from the arXiv comments field
("Accepted at NeurIPS 2020"). Proceedings pages/DOI: not verified from
authoritative source.

- **Use for.** Retrieval augmentation as established method. **Not** for agents,
  software engineering, episodic memory or retrieval scope.

## [14] ReAct

> [14] S. Yao, J. Zhao, D. Yu, N. Du, I. Shafran, K. Narasimhan, and Y. Cao,
> "ReAct: Synergizing Reasoning and Acting in Language Models," arXiv:2210.03629,
> Oct. 2022. ICLR camera-ready (v3).

arXiv:2210.03629v3 (v1 2022-10-06, v3 2023-03-10), cs.CL. The comments field
states v3 is the **ICLR camera-ready** version; the exact ICLR year is not stated
in the record — not verified from authoritative source. Pages/DOI: not verified.

- **Use for.** Interleaved reasoning and acting as agent background. Cite only if
  the paper actually discusses the agent loop.

## [15] Reflexion

> [15] N. Shinn, F. Cassano, E. Berman, A. Gopinath, K. Narasimhan, and S. Yao,
> "Reflexion: Language Agents with Verbal Reinforcement Learning,"
> arXiv:2303.11366, Mar. 2023.

arXiv:2303.11366v4 (v1 2023-03-20, v4 2023-10-10), cs.AI. **Venue: not verified
from authoritative source** — the arXiv record states no venue. *The earlier
draft asserted "NeurIPS 2023"; that attribution was not verifiable here and has
been withdrawn pending confirmation from the proceedings.*

- **Use for.** Reuse of episodic reflections on past attempts.
- **Critical distinction to state in Related Work.** Reflexion re-attempts *the
  same* task using feedback from its own failure; we retrieve episodes from
  *different* tasks in a single attempt with no retry.

## [16] Generative Agents

> [16] J. S. Park, J. C. O'Brien, C. J. Cai, M. R. Morris, P. Liang, and M. S.
> Bernstein, "Generative Agents: Interactive Simulacra of Human Behavior,"
> arXiv:2304.03442, Apr. 2023.

arXiv:2304.03442v2 (v1 2023-04-07, v2 2023-08-06), cs.HC. **Venue: not verified
from authoritative source.** *The earlier draft asserted "UIST 2023"; withdrawn
pending confirmation.*

- **Use for.** Memory streams with scored retrieval as an agent architecture.
  Its evaluation is human believability, not task correctness — do not cite it as
  evidence that memory improves software outcomes.

## [17] Voyager

> [17] G. Wang, Y. Xie, Y. Jiang, A. Mandlekar, C. Xiao, Y. Zhu, L. Fan, and A.
> Anandkumar, "Voyager: An Open-Ended Embodied Agent with Large Language Models,"
> arXiv:2305.16291, May 2023.

arXiv:2305.16291v2 (v1 2023-05-25, v2 2023-10-19), cs.AI. **Venue: not verified
from authoritative source.** *The earlier draft suggested "TMLR 2024"; withdrawn
pending confirmation.*

- **Use for.** Cross-task reuse of a growing skill library. Its skills are
  executable; our episodes are read-only summaries, never executed.

## [18] MemGPT

> [18] C. Packer, S. Wooders, K. Lin, V. Fang, S. G. Patil, I. Stoica, and J. E.
> Gonzalez, "MemGPT: Towards LLMs as Operating Systems," arXiv:2310.08560, Oct.
> 2023.

arXiv:2310.08560v2 (v1 2023-10-12, v2 2024-02-12), cs.AI. Venue: not verified
from authoritative source.

- **Use for.** Context management framed as paging. We use a fixed `top_k = 3`
  with a fixed entry cap and no paging.

## [19] MetaGPT

> [19] S. Hong et al., "MetaGPT: Meta Programming for A Multi-Agent Collaborative
> Framework," arXiv:2308.00352, Aug. 2023.

Authors: Sirui Hong, Mingchen Zhuge, Jiaqi Chen, Xiawu Zheng, Yuheng Cheng,
Ceyao Zhang, Jinlin Wang, Zili Wang, Steven Ka Shing Yau, Zijuan Lin, Liyang
Zhou, Chenyu Ran, Lingfeng Xiao, Chenglin Wu, Jürgen Schmidhuber.
arXiv:2308.00352v7 (v1 2023-08-01, v7 2024-11-01), cs.AI. **Venue: not verified
from authoritative source.** *The earlier draft asserted "ICLR 2024"; withdrawn
pending confirmation.* Note the registered title capitalises "A" in "for A
Multi-Agent Collaborative Framework".

- **Use for.** Role specialisation among cooperating agents in software
  development.

## [20] ChatDev

> [20] C. Qian et al., "ChatDev: Communicative Agents for Software Development,"
> arXiv:2307.07924, Jul. 2023. Accepted to ACL 2024.

Authors: Chen Qian, Wei Liu, Hongzhang Liu, Nuo Chen, Yufan Dang, Jiahao Li,
Cheng Yang, Weize Chen, Yusheng Su, Xin Cong, Juyuan Xu, Dahai Li, Zhiyuan Liu,
Maosong Sun. arXiv:2307.07924v5 (v1 2023-07-16, v5 2024-06-05), cs.SE. **Venue
verified** from the arXiv comments field ("Accepted to ACL 2024"). Anthology ID,
pages and publisher DOI: not verified from authoritative source — fetch them from
the ACL Anthology before submission.

- **Use for.** Role specialisation across software-development phases.

## [21] HumanEval / Codex

> [21] M. Chen et al., "Evaluating Large Language Models Trained on Code,"
> arXiv:2107.03374, Jul. 2021.

arXiv:2107.03374v2 (v1 2021-07-07, v2 2021-07-14), cs.LG. 58 authors, first
author Mark Chen; full list in the arXiv record. Venue: technical report, no
venue stated — not verified from authoritative source.

- **Use for.** Execution-based functional-correctness evaluation and pass@k.
  **Do not** report our numbers as pass@1 on any benchmark.

## [22] MBPP

> [22] J. Austin et al., "Program Synthesis with Large Language Models,"
> arXiv:2108.07732, Aug. 2021.

Authors: Jacob Austin, Augustus Odena, Maxwell Nye, Maarten Bosma, Henryk
Michalewski, David Dohan, Ellen Jiang, Carrie Cai, Michael Terry, Quoc Le,
Charles Sutton. arXiv:2108.07732v1, cs.PL. Venue: not verified from
authoritative source.

- **Use for.** Execution-based program-synthesis evaluation.

## [23] EvalPlus

> [23] J. Liu, C. S. Xia, Y. Wang, and L. Zhang, "Is Your Code Generated by
> ChatGPT Really Correct? Rigorous Evaluation of Large Language Models for Code
> Generation," arXiv:2305.01210, May 2023.

arXiv:2305.01210v3 (v1 2023-05-02, v3 2023-10-30), cs.SE. **Venue: not verified
from authoritative source.** *The earlier draft asserted "NeurIPS 2023";
withdrawn pending confirmation.*

- **Use for.** Insufficient test suites inflate measured correctness — the
  justification for our ≥4 evaluator-only cases including boundary and
  invalid-input cases. Do not claim our suites are as rigorous as EvalPlus's.

## [24] SWE-bench

> [24] C. E. Jimenez, J. Yang, A. Wettig, S. Yao, K. Pei, O. Press, and K.
> Narasimhan, "SWE-bench: Can Language Models Resolve Real-World GitHub Issues?,"
> arXiv:2310.06770, Oct. 2023. ICLR 2024.

arXiv:2310.06770v3 (v1 2023-10-10, v3 2024-11-11), cs.CL. **Venue verified** from
the arXiv comments field ("ICLR 2024"). Pages/DOI: not applicable / not verified.

- **Use for.** Repository-scale realism as a threat to our external validity.
  **Never** compare our success rates to SWE-bench numbers.

## [25] Lost in the Middle

> [25] N. F. Liu, K. Lin, J. Hewitt, A. Paranjape, M. Bevilacqua, F. Petroni, and
> P. Liang, "Lost in the Middle: How Language Models Use Long Contexts,"
> arXiv:2307.03172, Jul. 2023. Accepted for publication in Transactions of the
> Association for Computational Linguistics (TACL).

arXiv:2307.03172v3 (v1 2023-07-06, v3 2023-11-20), cs.CL. **Venue verified** from
the arXiv comments field, which states acceptance in TACL and is dated 2023.
*The earlier draft said "TACL 2024"; the publication year must be taken from the
TACL issue itself* — not verified from authoritative source.

- **Use for.** Justifying that retrieved-context composition is held fixed across
  conditions. Do not use it to explain our results; we measured no position
  effects.

## [26] Sentence-BERT

> [26] N. Reimers and I. Gurevych, "Sentence-BERT: Sentence Embeddings using
> Siamese BERT-Networks," arXiv:1908.10084, Aug. 2019. Published at EMNLP 2019.

arXiv:1908.10084v1, cs.CL. **Venue verified** from the arXiv comments field
("Published at EMNLP 2019"). Anthology ID/pages/DOI: not verified from
authoritative source.

## [27] MiniLM

> [27] W. Wang, F. Wei, L. Dong, H. Bao, N. Yang, and M. Zhou, "MiniLM: Deep
> Self-Attention Distillation for Task-Agnostic Compression of Pre-Trained
> Transformers," arXiv:2002.10957, Feb. 2020.

arXiv:2002.10957v2 (v1 2020-02-25, v2 2020-04-06), cs.CL. **Venue: not verified
from authoritative source.** *The earlier draft asserted "NeurIPS 2020";
withdrawn pending confirmation.*

- **Use for.** The distillation lineage behind our embedding model. **Important:**
  neither [26] nor [27] introduces the specific `all-MiniLM-L6-v2` checkpoint —
  that is a community Sentence-Transformers model. Describe the lineage; cite the
  model card for the checkpoint itself.

## [28] Memory-mechanism survey

> [28] Z. Zhang, X. Bo, C. Ma, R. Li, X. Chen, Q. Dai, J. Zhu, Z. Dong, and J.-R.
> Wen, "A Survey on the Memory Mechanism of Large Language Model based Agents,"
> arXiv:2404.13501, Apr. 2024.

arXiv:2404.13501v1, cs.AI, 39 pages. Venue: not verified from authoritative
source.

- **Use for.** Locating our variable within the agent-memory design space. **Never
  cite a survey to assert a gap.**

## [29] MemoryBank

> [29] W. Zhong, L. Guo, Q. Gao, H. Ye, and Y. Wang, "MemoryBank: Enhancing Large
> Language Models with Long-Term Memory," arXiv:2305.10250, May 2023.

arXiv:2305.10250v3 (v1 2023-05-17, v3 2023-05-21), cs.CL, 10 pages. **Venue: not
verified from authoritative source.** *The earlier draft asserted "AAAI 2024";
withdrawn pending confirmation.*

## [30]–[31] Mutation testing — **not verified**

The earlier draft cited Jia and Harman (IEEE TSE, 2011) and Papadakis et al.
(Advances in Computers, 2019) for mutation testing. **Neither was verified in this
audit**: both are non-arXiv publisher-hosted works and no authoritative page was
consulted.

- Title, authors, year, venue, volume, pages, DOI: **not verified from
  authoritative source** for both.
- **Action required before submission:** verify from IEEE Xplore and
  ScienceDirect respectively, or remove the citations and describe single-operator
  mutation without attribution.

## [32]–[33] Empirical-SE method — **not verified**

The earlier draft cited Wohlin et al., *Experimentation in Software Engineering*
(Springer, 2012) and Kitchenham et al., *Preliminary Guidelines for Empirical
Research in Software Engineering* (IEEE TSE, 2002).

- All fields: **not verified from authoritative source.**
- **Action required before submission:** verify from the publisher, or drop the
  citations — the pilot framing stands on its own without them.

---

## Audit summary

| Category | Count |
|---|---|
| Papers with fully verified core metadata (title, authors, date, identifier) | 26 |
| Papers with a verified publisher DOI and page range | 1 (AgeMem [10]) |
| Papers with a venue verified from an authoritative field | 6 ([1], [13], [20], [24], [25], [26]) |
| Papers where venue is recorded as not verified | 20 |
| Entries listed but not verified at all | 4 ([30]–[33]) |
| Fabricated DOIs, page numbers or volumes | **0** |
