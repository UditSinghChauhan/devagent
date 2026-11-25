> Generated from the DevAgent repository for Claude Web research context. This package is a derived evidence/context snapshot. The repository experiment artifacts remain the source of truth.

# Experiment facts

*Carried across verbatim from `paper/evidence/experiment_facts.md`, the verified
fact sheet: every numerical statement carries the artifact path it was read from.
Section numbers (§1–§20) are stable and are referenced by `PAPER_STRUCTURE.md`,
`PILOT_RESULTS.md` and `LIMITATIONS_AND_CLAIMS.md`. Limitation labels L1–L20 in
§18 are the single numbering scheme used across the whole package.*

*Reconciliation: all 152 checks in
`paper/evidence/provenance/reconciliation_report.md` passed, recomputing every
derived number from `experiments/pilot-02/items.jsonl` upward.*

---

Verified factual statements only. Every numerical statement carries the artifact
path it was read from. Nothing here is estimated, rounded for effect, or
inferred from a configuration name.

Sources are written relative to the repository root. `P2 = experiments/pilot-02`,
`P1 = experiments/pilot-01`.

Reconciliation status: all 152 checks in
`paper/evidence/provenance/reconciliation_report.md` passed, recomputing every
derived number from `P2/items.jsonl` upward.

---

## 1. Research question

The study asks a scoping question, not a performance question:

> When an LLM-based multi-agent software-development assistant retrieves past
> episodes, does the **scope** of eligible episodes — none, the agent's own role
> only, or all roles — change task outcomes, and at what retrieval and token
> cost?

The independent variable is episode **eligibility by role**, and nothing else.
One fixed retrieval policy serves all conditions: cosine similarity, `top_k = 3`,
`similarity_threshold = 0.3`, no reranking, no LLM relevance rewriting, no
adaptive `k`, no adaptive threshold, no scope-specific tuning
(`backend/devagent/memory/retrieval.py`; parameters recorded at `P2/config.json`
→ `memory.top_k`, `memory.similarity_threshold`, `memory.similarity_metric`).

Conditions:

| Label | Scope constant | Eligible episodes |
|---|---|---|
| S0 | `NONE` | none; `memory_context` is `None` |
| S1 | `OWN_ROLE` | episodes written by the querying agent's own role |
| S2 | `ALL_ROLES` | episodes written by any role |

`S3 = OTHER_ROLES` exists in the schema but was **not** run in either pilot
(`P2/config.json` → `conditions` lists exactly `none`, `own_role`, `all_roles`).

## 2. Purpose of the pilots

Both runs are **pilots**: small, single-seed, single-model, descriptive. Their
purpose is to establish that the apparatus produces sound, reconcilable
measurements and to indicate whether the task set can discriminate at all. They
are not powered to detect an effect and no effect estimate should be taken from
them.

## 3. Pilot-01 versus pilot-02

The two runs are reported **separately and never pooled**. Full side-by-side:
`paper/evidence/tables/table6_pilot01_vs_pilot02.md`.

**Pilot-01 — ceiling-effect exploratory pilot.** 30 held-out items, 90 scored
rows, **90/90 successes** — every item passed under every condition
(`P1/matrix.json` → all six cells `success_rate: 1.0`; `P1/aggregate.json` →
`rescued: 0, harmful: 0, unchanged: 60`). A run at ceiling measures the
apparatus, not the variable. Its task set was not screened for difficulty
(`P1/config.json` has no `difficulty_protocol` field). It is retained unmodified
and hash-locked at `experiments/pilot-01.lock.json`.

**Pilot-02 — difficulty-controlled preliminary pilot.** 24 held-out items, 72
scored rows, task set screened outcome-blind under an explicit protocol before
any model call.

The two runs happen to share provider, model snapshot, embedding backend, `top_k`
and threshold. They do **not** share the task set, the difficulty screening or
the episode store, which is why their outcome counts are not comparable.

## 4. Task counts, families and warm-up (pilot-02)

*Source: `P2/tables.json` → `table_1_task_distribution`; `P2/summary.json` →
`manifest`, `warmup_manifest`. Table: `tables/table1_task_distribution.md`.*

- Manifest version `pilot-2026-09-08-v2`, hash
  `sha256:f1d04d3f2a8812d439d108aa2c00580f98a30f2caef0f9c65cfcb5fd3c71c5a0`.
- **24** held-out evaluation items: **12** code generation, **12** debugging.
- **6** task families, each contributing exactly **4** evaluation items
  (2 code generation + 2 debugging): `fam-graph`, `fam-intervals`,
  `fam-inventory`, `fam-parsing`, `fam-scheduling`, `fam-text`.
- **12** warm-up items (6 + 6, 2 per family), manifest hash
  `sha256:136cd1c4954a92da66979af01b0b0024b96e602a72bd83d08d934bc0f2ee7a3e`.
  Warm-up ids are disjoint from evaluation ids.
- 36 problems authored in total; the manifest is the frozen subset.

## 5. Difficulty protocol (outcome-blind)

*Source: `backend/devagent/experiment/difficulty.py`; recorded at
`P2/config.json` → `difficulty_protocol`, `task_selection`, and
`P2/summary.json` → `difficulty_criteria`.*

Protocol version **`difficulty-2026-09-08-v1.1`**, `task_selection:
"outcome_blind"`.

A code-generation candidate qualifies only if **all six** hold, each checked
mechanically by AST analysis or by executing the suite:

1. ≥ 2 interacting top-level definitions (one calling another, or a class with
   ≥ 2 methods) — `MIN_DEFINITIONS = 2`;
2. ≥ 12 non-blank lines of reference implementation — `MIN_REFERENCE_LINES = 12`;
3. ≥ 4 branch points (`if`, `for`, `while`, `except`, boolean operator,
   conditional expression) — `MIN_BRANCH_POINTS = 4`;
4. a non-trivial data structure: dict, set, class or nested container;
5. ≥ 4 evaluator-only cases including ≥ 1 boundary case and ≥ 1 invalid-input
   case — `MIN_HIDDEN_CASES = 4`;
6. the reference implementation passes its own suite.

A debugging candidate's **seed** must satisfy all six, and the injected fault
must additionally be **observable** (the visible suite fails), **scoreable** (the
full suite fails), **partial** (≥ 1 test still passes, so repair is
localisation rather than rewrite) and **deterministic** (mutation id is
content-derived).

Explicitly excluded as a criterion: model outcomes. `P2/summary.json` →
`difficulty_criteria.explicitly_excluded` records this in the artifact itself:
*"No candidate is selected, rejected or ranked using any observed model result."*

**Construction order** (Figure 2): criteria written → candidates authored →
references validated → structural screen → mutants injected and validated →
families and ids assigned → manifest frozen with its hash → **only then** the
first model call. Four candidates were rewritten during construction because the
screen rejected them; none was changed after any model outcome, because no model
had run. Protocol v1.1 corrected a detector that recognised `{...}` literals but
not `set()` / `dict()` constructor calls — a measurement fix, also made before
any model call.

## 6. Model, provider and prompts

*Source: `P2/config.json` → `provider`, `model_name`, `model_snapshot`,
`temperature`, `max_tokens`, `prompts`; verified present on all 72 rows of
`P2/items.jsonl`.*

- Provider **`gemini`**, model **`gemini-3.1-flash-lite`**, snapshot
  **`gemini-3.1-flash-lite`**, `temperature = 1.0`, `max_tokens = 16000`.
- `fallback_provider: null`; `used_fallback` is false on all 84 rows.
- Every row of `P2/items.jsonl` carries `provider`, `model_name` and
  `model_snapshot`; the recorded sets are single-valued.
- Two frozen system prompts, both version `v1`:
  `code_generator.system` fingerprint `56bf0fe96a0b0531`;
  `debugger.system` fingerprint `24a18aca9edb474a`.
  Exactly two distinct fingerprints appear across all 72 rows.

**Deviation to disclose in the paper.** The project's default model
(`gemini-3.8-flash`) has a free-tier limit of 20 requests/day, which cannot serve
an 84-call campaign. The model was therefore explicitly chosen and **frozen
before execution** to `gemini-3.1-flash-lite` and recorded in the configuration.
No silent substitution occurred at any point during either run.

## 7. Embedding and vector store

*Source: `P2/config.json` → `embedding_*`, `store_*`; `P2/summary.json` →
`embedding`, `store_snapshot`.*

- Embedding pin `minilm`, implementation **`chroma-onnx`**, model
  **`all-MiniLM-L6-v2`**, dimension **384**, runtime `onnxruntime-1.23.2`.
  Local inference; no external embedding API is used.
- The configuration separates the *pin* (`embedding_backend`) from *what
  actually ran* (`embedding_implementation`), and preconditions check both, so a
  silent fall-back to feature hashing cannot pass unnoticed.
- Store backend **ChromaDB**, collection `pilot_episodes`, schema
  `episodes-v1`, store version `pilot-02-v1`, identity
  **`pilot-02-v1@41a6c8e52681`**, episode-id hash
  `sha256:41a6c8e52681c91b6d7a3478da317f46ad19aeb1f30f0a156bf9a548e90beff7`.
- Similarity metric cosine; `top_k = 3`; `similarity_threshold = 0.3`;
  `max_context_entries = 3`; `max_episode_chars = 8000`.
- Agents never query the store; all access goes through
  `backend/devagent/memory/pipeline.py`.

## 8. Frozen-store protocol

*Source: `P2/summary.json` → `store_snapshot`; `P2/config.json` →
`store_frozen`, `memory.require_frozen_store`, `memory.allow_writes_when_frozen`.*

Build → index → **freeze** → evaluate, with no writes back during evaluation.

- **12** warm-up items executed, **12** episodes indexed
  (`warmup_completed: 12`, `warmup_episodes_indexed: 12`).
- Store frozen at `2026-09-08T05:17:22.336205Z`, `frozen: true`,
  `require_frozen_store: true`, `allow_writes_when_frozen: false`.
- Episode count is 12 before and after evaluation; the episode-id hash in
  `config.json` and `summary.json` agree.
- All 72 evaluation rows record `retrieval.store_frozen: true`.

## 9. Leakage protection

*Verified in `paper/evidence/provenance/reconciliation_report.md`.*

- Every retrieved episode carries `split: "warmup"`; no evaluation episode is
  retrievable.
- Warm-up and evaluation item ids are disjoint.
- No evaluation item id appears anywhere in any retrieved episode payload.
- No hidden (evaluator-only) test case appears in any prompt or stored episode.
- Debugging items ship no reference solution: the buggy source is public and one
  operator away from a seed that is recorded by hash only.

## 10. Outcome counts and rates (pilot-02)

*Source: `P2/matrix.json`; `P2/aggregate.json`; `P2/chart_success_rate.json`.
Table: `tables/table2_outcomes_by_condition.md`.*

| Condition | Task type | Completed | Successes | Rate |
|---|---|---|---|---|
| S0 (NONE) | code generation | 12 | 7 | 0.5833 |
| S0 (NONE) | debugging | 12 | 12 | 1.0000 |
| S1 (OWN_ROLE) | code generation | 12 | 7 | 0.5833 |
| S1 (OWN_ROLE) | debugging | 12 | 12 | 1.0000 |
| S2 (ALL_ROLES) | code generation | 12 | 7 | 0.5833 |
| S2 (ALL_ROLES) | debugging | 12 | 11 | 0.9167 |

Per condition overall: S0 19/24 (0.7917), S1 19/24 (0.7917), S2 18/24 (0.7500).

All 72 planned rows were recorded and completed (`planned_total = recorded_total
= completed_total = 72`). Debugging successes equal `fixed` in every cell, and
`reproduced_failure = 12` in every debugging cell — each fault was observable
before repair, as the protocol requires.

**The same five code-generation items fail under all three conditions**:
`cg2-eval-04`, `cg2-eval-05`, `cg2-eval-07`, `cg2-eval-10`, `cg2-eval-12`
(`P2/items.jsonl`). The identical 7/12 is not a coincidence of counts; it is the
same set of items.

## 11. Outcome changes

*Source: `P2/aggregate.json` → `rescued`, `harmful`, `unchanged`, `comparisons`;
`P2/tables.json` → `outcome_changes`.*

Over the 48 baseline-versus-memory pairs (24 items × {S1, S2} against S0):

- **rescued (S0 fail → memory pass): 0**
- **harmful (S0 pass → memory fail): 1**
- **unchanged: 47**

The single harmful case is `db2-eval-12` under S2 (debugging, S0 pass, S1 pass,
S2 fail; the repaired program left 1 of 8 tests failing; not a cache hit; its S2
retrieval set differs from its S1 set). One item is one item: it is an
observation to report, not an effect.

## 12. Scope contrast (S1 vs S2)

*Source: `P2/items.jsonl` → `retrieved_episode_ids`, `scope_contrast`;
`P2/aggregate.json` → `scope_contrast`. Table:
`tables/table5_scope_contrast.md`.*

Contrast is computed by comparing the **ordered retrieved episode ids actually
recorded on each row**, never from the condition's name.

- items compared: **24**
- retrieval sets **differing**: **17**
- retrieval sets **identical**: **7** — `cg2-eval-04`, `cg2-eval-09`,
  `cg2-eval-10`, `cg2-eval-12`, `db2-eval-02`, `db2-eval-09`, `db2-eval-10`
- contrast rate: **0.7083**
- mean shared episodes between S1 and S2: **2.25** of 3

On the 7 identical items S1 and S2 produced the same prompt and therefore carry
no S1-vs-S2 treatment contrast at all. Any S1-vs-S2 claim in the paper must
carry the denominator 17/24, not 24/24.

## 13. Retrieval statistics

*Source: `P2/tables.json` → `table_3_retrieval`. Table:
`tables/table3_retrieval_statistics.md`.*

| | S0 | S1 | S2 |
|---|---|---|---|
| items | 24 | 24 | 24 |
| abstentions | 24 | 0 | 0 |
| abstention rate | 1.0 | 0.0 | 0.0 |
| mean eligible candidates | 0.0 | 6.0 | 12.0 |
| mean episodes retrieved | 0.0 | 3.0 | 3.0 |
| mean top similarity | null | 0.6099 | 0.6268 |
| mean similarity | null | 0.5136 | 0.5395 |
| mean same-family matches | 0.0 | 0.9167 | 1.4583 |
| mean retrieval latency (ms) | 0.0088 | 66.71 | 65.07 |
| episodes from code_generator | – | 36 | 38 |
| episodes from debugger | – | 36 | 34 |

S0's similarity means are **null**, not zero: no retrieval was performed. S0
retrieves nothing on every row, `memory_context` is `None`, and no separate
"no-memory agent" exists — it is the same agent under a scope that yields no
eligible episodes.

Both memory conditions retrieved exactly 3 episodes on every item (72 each), so
S2 does not supply *more* context than S1; it supplies context drawn from a
larger eligible pool. The threshold never bound in either condition.

## 14. Token usage, calls, cache and latency

*Source: `P2/tables.json` → `table_4_cost_latency`; `P2/items.jsonl`;
`P2/warmup.jsonl`. Table: `tables/table4_inference_usage.md`.*

| Condition | Input tokens | Output tokens | Cache hits |
|---|---|---|---|
| S0 | 22,576 | 6,750 | 0 |
| S1 | 35,231 | 6,753 | 0 |
| S2 | 35,292 | 6,794 | 7 |

- Evaluation totals: **93,099** input, **20,297** output over 72 calls.
- Warm-up totals: **11,335** input, **3,050** output over 12 calls.
- Run totals: **104,434** input, **23,347** output, **84** model calls
  (estimate `84`, budget `120`, recorded at `P2/config.json` →
  `estimated_calls`, `call_budget`).
- Attempts sum to 84 over 84 rows: no retry fired.
- **7 cache hits, all under S2**, on exactly the items where S1 and S2 retrieved
  an identical episode set and thus produced an identical prompt. Caching was
  left at its normal setting; it was neither disabled to manufacture differences
  nor treated as an error.
- Mean LLM latency: S0 5,357 ms, S1 5,480 ms, S2 3,387 ms. S2's lower figure
  reflects its cache hits, not faster inference.
- Retrieval latency is ~66 ms per memory-condition query versus ~0.009 ms for
  S0's no-op.
- **Cost in USD is `null` in every artifact.** No price table for this model is
  shipped and no price was assumed. Report token counts; do not report a dollar
  figure.
- Wall-clock duration: **895.32 s** (`P2/summary.json` → `duration_s`).

Memory therefore costs roughly **56% more input tokens** than S0
(35,231 / 22,576 = 1.56) plus ~66 ms of retrieval per call.

## 15. Failures

*Source: `P2/matrix.json`; `P2/items.jsonl` → `status`, `error_class`.*

Pilot-02 recorded **zero provider failures** and **zero infrastructure
failures**. All 72 evaluation rows and all 12 warm-up rows have `status:
"completed"`; `error_class` is null on all 72 evaluation rows. No task was
substituted, replaced or re-run.

For contrast, pilot-01 lost 2 of its 16 warm-up items to provider failures, so
its store holds 14 episodes rather than 16 (`P1/warmup.jsonl`). Those were
recorded as infrastructure failures, not model failures.

## 16. Reproducibility

*Source: `P2/config.json`.*

Seed `0`, `order_strategy: "manifest"`, explicit 24-item `item_order`.
Interpreter Python `3.10.12`, pytest `9.1.1`, sandbox `local_subprocess` with
process isolation, 30 s timeout, 20 s CPU, 2 GiB memory cap.
`devagent_version 0.1.0`. Platform `Linux-5.15.167.4-microsoft-standard-WSL2`.
`git_revision` and `git_dirty` are `null` — the run predates any commit, which is
a known gap (§18).

---

## 17. Supported interpretations

### SUPPORTED by the recorded pilot-02 evidence

1. **The code-generation task set no longer exhibits a complete ceiling.**
   7/12 under each condition versus 15/15 in pilot-01
   (`P2/matrix.json`; `P1/matrix.json`).
2. **Debugging remains at or near ceiling.** 12/12 under S0 and S1, 11/12 under
   S2. Single-operator faults with an observable failing test appear repairable
   by this model largely without retrieved context (`P2/matrix.json`).
3. **One harmful outcome occurred.** `db2-eval-12`, S0 pass → S2 fail
   (`P2/aggregate.json` → `harmful: 1`).
4. **No rescued outcomes were observed.** `rescued: 0` over 48 pairs.
5. **Memory adds measurable retrieval and input-token overhead.** ~56% more
   input tokens and ~66 ms retrieval latency per call, for no measured outcome
   benefit on this task set (`P2/tables.json` → `table_4_cost_latency`,
   `table_3_retrieval`).
6. **The two memory scopes genuinely differed on 17 of 24 items** and were
   identical on 7, measured from recorded episode ids
   (`P2/aggregate.json` → `scope_contrast`).
7. **The apparatus is internally consistent and reconciles end to end.** 152
   independent checks recomputed from the per-item rows; the frozen store, the
   embedding identity, the model identity and the leakage boundaries all hold.
8. **The difficulty screen is decidable and was applied before execution**, and
   it rejects pilot-01's task set (`backend/devagent/experiment/difficulty.py`;
   `P2/config.json` → `task_selection: "outcome_blind"`).

### NOT SUPPORTED — do not claim

1. **That memory improves performance.** S0 and S1 are identical, 19/24 each;
   S2 is one item lower. Nothing here is evidence of improvement.
2. **That memory degrades performance generally.** A single harmful item over 48
   pairs is fully compatible with noise.
3. **That cross-role retrieval (S2) is superior.** It is not higher on any cell.
4. **That cross-role retrieval is inferior.** One item's difference at n = 24,
   with an effective contrast denominator of 17, supports no such conclusion.
5. **Any statistical significance.** No hypothesis test was run, no p-value
   exists, no confidence interval was computed, and none may be reported.
6. **Any generalization** beyond one model snapshot, one seed, one prompt
   version, one 24-item task set and two task types.
7. **Any causal claim** about memory, beyond the descriptive statement that
   these recorded conditions produced these recorded outcomes.
8. **That the harmful item demonstrates a mechanism of harm.** It is one
   observation; the cause was not isolated.

### Required wording

Say *"preliminary"*, *"descriptive"*, *"pilot"*, *"on this task set"*,
*"we observed"*. Do not say *"significant"*, *"improves"*, *"outperforms"*,
*"demonstrates that"*, *"proves"*, or *"in general"*.

---

## 18. Limitations

Canonical list. **L1–L20 is the single numbering scheme used across the whole
evidence pack** — `LIMITATIONS_AND_CLAIMS.md`, `PAPER_STRUCTURE.md` and
`REVIEW2_REQUIREMENTS.md` cite these labels rather than maintaining their own.

### Statistical conclusion validity

- **L1 — Small pilot.** 24 held-out items, 72 scored rows, 48 comparison pairs.
  No power analysis was performed; the pilot is not powered to detect a plausible
  effect.

### Internal validity

- **L2 — One seed, one order, no repetition.** Seed 0, manifest order. Run-to-run
  variance at `temperature = 1.0` is entirely unmeasured — the same condition was
  never repeated, so the pilot cannot distinguish a one-item difference from
  noise. With L1, this is why no inferential claim appears anywhere.
- **L3 — Limited effective scope contrast.** S1 and S2 retrieved identical episode
  sets on 7 of 24 items, so those items carry no S1-vs-S2 treatment contrast and
  the effective denominator for any S1-vs-S2 statement is **17, not 24**. Among the
  5 code-generation items that failed under every condition, 3 were in that
  identical set (§20).
- **L4 — Prompt-cache hits** occurred on exactly those 7 items. They do not affect
  correctness measurement but make S2's latency non-comparable.
- **L5 — `git_revision` is null** in both configurations: the runs predate any
  commit, so source state is pinned only by artifact hashes and the working tree.
- **L6 — Runtime pacing is not recorded.** `pace_seconds` is a CLI argument that is
  not persisted into any artifact, so 93.4% of pilot-01's wall clock is
  unattributable and its timing and token figures are marked *not interpreted*.
  See `paper/evidence/provenance/PILOT01_TIMING_NOTE.md`.

### Construct validity

- **L7 — Debugging is still at ceiling** (12/12, 12/12, 11/12), so half the task
  set carries almost no discriminating power.
- **L8 — Single-mutation debugging.** Faults are single deterministic operator
  mutations, too localisable for this model — the direct cause of L7. A harder
  fault model is needed.
- **L9 — Code-generation failures are concentrated in the same five items** across
  all conditions, so the number of items that *could* have shown a difference is
  small.
- **L10 — Synthetic authored tasks.** Small single-module Python exercises, not
  repository-scale or real-world issues. External validity to real software work is
  not established.
- **L11 — The warm-up corpus is small and uniformly successful** (12 episodes, all
  passes), so the store holds no failure episodes for the debugger to draw on — a
  property of this pilot, not of the design.
- **L12 — Success is a binary hidden-suite pass.** Partial correctness, code
  quality and maintainability are not measured.

### External validity

- **L13 — One model, one snapshot.** `gemini-3.1-flash-lite` only, and it is not
  the project's default model; it was selected under a free-tier quota constraint
  and frozen before execution.
- **L14 — One prompt version** per role; prompt sensitivity is unmeasured.
- **L15 — Local sandbox limitations.** Execution is a resource-limited local
  subprocess (30 s wall, 20 s CPU, 2 GiB, output caps) with **process isolation
  only** — no container, no seccomp, no OS-level isolation — and Python only. It is
  a controlled execution environment, not a secure sandbox, and it is
  single-language.

### Scope of the study as executed

- **L16 — Two task classes only.** Code generation and debugging. The research
  question names three; the third was not studied.
- **L17 — Two implemented agent roles only.** Code Generator and Debugger.
  "Cross-role" therefore means exactly one foreign role in this pilot.
- **L18 — The Test Generator agent is not implemented**, which is why L16 and L17
  hold. It remains planned work.
- **L19 — S3 (`OTHER_ROLES`) was implemented but not run.** The pure cross-role
  condition, which would isolate foreign-role episodes, is unmeasured.
- **L20 — Agents are evaluated independently, not as an orchestrated workflow.**
  Each item is handled by a single role in a single attempt. There is no
  multi-agent orchestration loop, no inter-agent handoff and no multi-turn
  collaboration; the shared episode store is the only channel between roles. The
  paper must not describe this as a fully orchestrated multi-agent execution
  workflow.

### Reporting consequences

- **No cost figures.** No price table is shipped; token counts are reported instead
  (`cost_usd` is null in every artifact).
- **No cross-pilot cost or timing comparison** is presented, per L6.

---

## 19. Three scope facts that must appear consistently

These three statements are load-bearing for honest framing and must appear,
unmodified in substance, wherever the study's scope is described:

1. **The Test Generator agent is not implemented and test generation was not
   studied.** The research question names three task types; two were measured
   (L16, L18).
2. **S3 (`OTHER_ROLES`) is implemented but was not part of either pilot.** The
   conditions run were S0, S1 and S2 only (L19).
3. **The pilot evaluates role-specialised agents independently, each with
   no memory, own-role memory, or all-roles memory.** It is *not* a fully
   orchestrated multi-agent execution workflow: there is no orchestration loop, no
   handoff between agents and no multi-turn collaboration. The shared episode store
   is the only channel between roles (L20).

---

## 20. Code-generation scope-contrast detail

*Source: `experiments/pilot-02/items.jsonl` → `retrieved_episode_ids`. Verified
by `paper/evidence/provenance/generate_tables.py`, which recomputes it.*

Five code-generation items failed under all three conditions: `cg2-eval-04`,
`cg2-eval-05`, `cg2-eval-07`, `cg2-eval-10`, `cg2-eval-12`.

**Of those five, exactly 3 had identical S1 and S2 retrieved episode sets**
(`cg2-eval-04`, `cg2-eval-10`, `cg2-eval-12`); the remaining 2 (`cg2-eval-05`,
`cg2-eval-07`) differed, sharing 2 of 3 episodes each.

So for 3 of the 5 persistent code-generation failures, S1 and S2 were not
distinct treatments at all — the two conditions delivered the same prompt.

**This is a count from this pilot. It supports no generalisation**, and in
particular it is not evidence about why those items failed.
