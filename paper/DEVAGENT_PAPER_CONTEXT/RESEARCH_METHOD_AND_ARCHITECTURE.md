> Generated from the DevAgent repository for Claude Web research context. This package is a derived evidence/context snapshot. The repository experiment artifacts remain the source of truth.

# Research method and architecture

*Sources: `README.md`, `docs/DECISIONS.md`, `paper/evidence/figures/`,
`experiments/pilot-02/config.json`. Every module named below was verified to
exist.*

## 1. System architecture

```
TaskItem ──► Router ──► AgentRole ──► BaseAgent ──► LLMGateway ──► provider
             (rules,       │             │           (provider-agnostic)
              no model     │             ├─ versioned prompt + fingerprint
              call)        │             └─ deterministic code extraction
                           └─ code_generator | debugger
                                           ▲
                                           │ memory_context (or None under S0)
                              MemoryPipeline ──► fixed retrieval policy
                                           └──► frozen ChromaDB episode store
                                                (MiniLM embeddings, cosine)
                     candidate ──► sandbox ──► pytest runner ──► scored outcome
```

Diagram source: `paper/evidence/figures/figure1_architecture.mmd`.
Component-to-module map: `paper/evidence/figures/figure1_components.csv`.

| Component | Module | Role in the experiment |
|---|---|---|
| Router | `backend/devagent/agents/router.py` | Dispatches a task to the role that handles it |
| Agent registry | `backend/devagent/agents/registry.py` | Resolves role → agent implementation |
| Code Generator | `backend/devagent/agents/code_generator.py` | Produces a solution module from a specification |
| Debugger | `backend/devagent/agents/debugger.py` | Repairs a program with an observable failing test |
| Agent base / prompts | `backend/devagent/agents/base.py`, `prompts.py` | Fixed system prompts; accepts a `memory_context` it does not build |
| Memory pipeline | `backend/devagent/memory/pipeline.py` | The only path between an agent and the store |
| Retrieval policy | `backend/devagent/memory/retrieval.py` | One fixed policy; scope changes eligibility by role and nothing else |
| Embedder | `backend/devagent/memory/embeddings.py` | Local `all-MiniLM-L6-v2`; no external embedding API |
| Vector store | `backend/devagent/memory/store.py` | ChromaDB persistent collection; cosine; freezable |
| Context builder | `backend/devagent/memory/context.py` | Renders retrieved episodes into prompt text |
| Episode writer | `backend/devagent/memory/episodes.py` | Deterministic summarisation; no LLM summarises an episode |
| Sandbox | `backend/devagent/execution/sandbox.py` | Resource-limited subprocess execution |
| Test runner | `backend/devagent/execution/test_runner.py` | Runs the hidden suite; reports pass/fail counts |
| Leakage guard | `backend/devagent/evaluation/leakage.py` | Keeps hidden cases out of prompts and episodes |
| Mutation operators | `backend/devagent/evaluation/mutation.py` | Deterministic fault injection for debugging items |
| Manifest + difficulty | `backend/devagent/experiment/manifest.py`, `difficulty.py` | Freezes the task set; screens it outcome-blind |
| Preconditions | `backend/devagent/experiment/preconditions.py` | Refuses to start on a wrong embedder / unfrozen store / fake provider |
| Campaign runner | `backend/devagent/experiment/runner.py`, `campaign.py` | Executes the matrix; one row per item |
| Metrics | `backend/devagent/experiment/metrics.py` | Descriptive aggregation only |

## 2. Agents

> **Scope fact (L20).** The pilot evaluates these agents **independently**. Each
> held-out item is handled by a single role in a single attempt, with no memory,
> own-role memory, or all-roles memory. There is **no orchestration loop, no
> handoff between agents and no multi-turn collaboration** — the router
> orchestration loop is explicitly not implemented. The shared episode store is
> the only channel between roles. This must not be described as a fully
> orchestrated multi-agent execution workflow.

Two role-specialised agents, held **constant** across all conditions.

- **Code Generator** — writes a module from a specification; scored against
  evaluator-only tests.
- **Debugger** — repairs a mutated module; scored **before and after**, so a
  genuine failure must be genuinely repaired.
- **Test Generator — not implemented.** The research question names three task
  types; only two were studied.

**Versioned prompts.** Each carries an id, a version, and a SHA-256 fingerprint
of its own text, recorded on every response. The hand-maintained version string
will eventually be forgotten during an edit; the fingerprint cannot be, so an
in-place edit shows up in the data rather than silently invalidating a
comparison. Pilot-02 recorded exactly two fingerprints across all 72 rows:
`code_generator.system` v1 `56bf0fe96a0b0531`, `debugger.system` v1
`24a18aca9edb474a`.

**Deterministic extraction.** The prompt mandates one fenced code block;
extraction handles prose around it, multiple blocks, tilde fences, missing
language tags, and a fence truncated by the token limit, reporting which strategy
it used plus a `contract_violation` flag. The rate at which a model disobeys the
contract is itself an observation, so it is measured rather than cleaned up.
Nothing is invented: a prose-only completion yields no code and an explicit
error.

**Failure vs unusable answer.** A provider failure raises a typed `LLMError` — a
failed call has no response and must not look like one. A model that answered but
produced no extractable code returns `code=None` with a populated `error`. The
study needs to tell these apart.

**Provider independence is enforced, not assumed.** No module under
`devagent/agents/` imports a vendor SDK or names a provider in executable code;
tests assert this by parsing each module's AST.

## 3. Router

**Rule-based, never a model call.** Rules run in priority order, most explicit
first, and every decision records the rule that fired:

| Priority | Rule | Fires when |
|---|---|---|
| 1 | `explicit_task_type` | `task.task_type` is set — always authoritative |
| 2 | `tag_match` | An authored tag maps to a task type |
| 3 | `failure_evidence` | Source code **and** a failing test or failure output |
| 4 | `text_signal_tests` | Task text asks for tests to be written |
| 5 | `text_signal_debug` | Task text describes a failure *and* material was supplied |
| 6 | `default` | Nothing matched → code generation |

Rationale (`docs/DECISIONS.md`): if routing were a model call, a change in
results could not be attributed to retrieval scope rather than to the router
choosing differently that day.

The **router orchestration loop is not implemented** — the router classifies, it
does not drive a multi-turn workflow.

## 4. LLM gateway

Provider-agnostic layer owning retry with backoff, optional provider fallback, a
deterministic response cache, redaction, and token/cost observability. Gemini is
the primary adapter; Anthropic is an optional secondary. Every invocation records
full model identity, token usage and cost — two of the study's three outcome
measures are properties of the model call, which is why this is recorded rather
than derived.

Pilot-02 configuration: `fallback_provider: null`; `used_fallback` false on all
84 rows; attempts summed to 84 over 84 rows, so no retry fired.

**Cost policy.** A USD figure appears only when both pricing rates are
configured. DevAgent ships no price table, so a cost number is either measured or
absent — `cost_usd` is null throughout both pilots. Never substitute an assumed
price.

## 5. Execution and evaluation

A **controlled local execution sandbox**, described in `docs/DECISIONS.md` as
exactly that rather than as a "secure sandbox" — it states its own limits.

- Backend `local_subprocess`, process isolation, Python 3.10.12, pytest 9.1.1.
- Limits: 30 s timeout, 20 s CPU, 2 GiB memory, 256 KB stdout/stderr caps.
- **Not** OS-level isolation: no container, no seccomp. This is stated, not
  implied.

**Test execution is data.** The runner reports collected/passed/failed/error
counts; debugging items record before- and after-repair states.

**The infrastructure-failure boundary is drawn narrowly on purpose.**

| Status | Meaning | Counts toward a success rate? |
|---|---|---|
| `completed` | The item ran and was scored | Yes |
| `provider_failure` | The provider call failed after bounded retries | No |
| `infrastructure_failure` | The sandbox or harness could not evaluate the answer | No |

A module that will not import, a syntax error, a hang, a run that exhausts its
memory — all are caused by the candidate and are scored as **failures**. Only a
missing interpreter, a sandbox error, or a suite that collected no tests count as
infrastructure. Drawing the line the other way would quietly inflate every
reported success rate; a test pins it. (This was a real defect found and fixed
during M6 — see `docs/DECISIONS.md`, "A candidate that will not run is a task
failure, not an infrastructure failure".)

Nothing is ever back-filled. A cell with fewer items than planned reports its
true count and appears in `matrix.partial_cells`.

## 6. Episodic memory

**Episodes are written deterministically** from structured results — input,
action and outcome summaries derived from the recorded execution — never
summarised by a model. An episode records what happened, not the reasoning that
produced it, so retrieval can carry a pattern of outcomes but not a worked
solution.

**Embedding.** `all-MiniLM-L6-v2`, 384 dimensions, local ONNX inference
(`onnxruntime-1.23.2`). The configuration separates the *pin*
(`embedding_backend: minilm`) from *what actually ran*
(`embedding_implementation: chroma-onnx`), and preconditions check both, so a
silent fall-back to the offline feature-hashing embedder cannot pass unnoticed.

**Store.** ChromaDB persistent collection `pilot_episodes`, schema
`episodes-v1`, cosine similarity.

**Agents never touch it.** Agents never query ChromaDB, never create embeddings,
never select a scope, never modify memory and never decide what to retrieve.
Asserted structurally: a test parses every module under `devagent/agents/` and
fails if any imports `devagent.memory`, `chromadb` or `sentence_transformers`, or
calls `retrieve` / `embed_*` / `query`; another asserts nothing under
`devagent/memory/` imports an agent.

**The `memory_context` contract.** Defined in M3 as an interface and filled in
from outside in M5 — **nothing under `devagent/agents/` was edited to make memory
work**, which is the property the ablation depends on.

| Property | Why it matters |
|---|---|
| Optional, defaults to `None` | S0 is the plain default, not a special code path |
| Passive — the agent never fetches it | An agent has no store, retriever or embedder attribute; a test asserts this |
| Verbatim, in a delimited block of the *user* turn | Labelled reference material, not instructions; the system prompt is a fixed constant per version and is never rewritten from memory |
| Inert when empty | With no context the prompt is byte-identical to one built before memory existed — asserted by a test |

That last property is what makes S0 a genuine baseline rather than a
differently-shaped prompt. **S0 is the same pipeline with nothing to inject**,
not a second agent and not a second prompt path.

## 7. Retrieval scopes and the fixed policy

| Condition | Scope | Eligible episodes |
|---|---|---|
| S0 | `NONE` | None; no embedding computed, store untouched, `memory_context` is `None` |
| S1 | `OWN_ROLE` | Only episodes recorded by the requesting agent's own role |
| S2 | `ALL_ROLES` | Episodes from every role |
| S3 | `OTHER_ROLES` | Only episodes from other roles — **implemented, never run** |

S1 and S3 partition S2 exactly, asserted for every role.

**There is one retrieval implementation.** The scope changes which episodes are
eligible and touches nothing else:

| Held constant across S0–S3 | Varies |
|---|---|
| embedding model and dimension, vector store and version, corpus snapshot, query text, `k`, similarity metric, threshold, ordering rule, abstention rule, context formatting, agent, system prompt, provider, model, temperature, `max_tokens`, task, task order | the metadata filter on `role` |

No reranking, no LLM-based relevance rewriting, no adaptive `k`, no adaptive
threshold, no scope-specific tuning. Each would make "scope" a bundle of changes
rather than one variable.

`MemoryConfig.differs_only_by_scope()` is that claim as an executable check.
`test_memory_controls.py` asserts that query text, `k`, threshold, metric,
embedding model and store identity are byte-identical between conditions, that
the only differing metadata key is the eligible-role list, and that two prompts
built under different scopes are identical outside the fenced context block.

**The eligibility filter is applied twice** — once as a store-side `where`
clause, once as an assertion over what came back. The second is not redundant: it
is the check that the manipulated variable actually held, and an ineligible hit
raises `ScopeViolationError` rather than being logged.

**What a retrieval records.** Query, scope, requested role, matches with
score/rank/distance and eligibility attributes, candidate count, returned count,
abstention, latency, embedding model and dimension, store backend/version,
collection, frozen flag, `top_k`, threshold, metric, and the eligible-role list —
so retrieval behaviour is reproducible from the logs alone.

Derived without fabrication: `role_composition` and `family_match_count`. The
latter is the one relevance signal available without hand-labelling and is
**deliberately not called precision**. No precision is computed anywhere; no
relevance labels are invented.

**Abstention is a result, not an error.** Under a threshold policy an unfamiliar
task is supposed to retrieve nothing, and the record still shows how many
candidates were considered.

## 8. Experimental controls

**The frozen-store protocol** (phases A–E):

```
A. run the warm-up items with no memory, recording an episode from each
B. index those episodes
C. freeze the store and take its snapshot
D. check preconditions, then run all held-out items under S0, S1, S2
E. write nothing back to the frozen store
```

Every held-out item under every condition retrieves from the same frozen
snapshot, whose identity is recorded on every row. Pilot-02:
`pilot-02-v1@41a6c8e52681`, 12 episodes, frozen at `2026-09-08T05:17:22Z`,
`require_frozen_store: true`, `allow_writes_when_frozen: false`.

**The run refuses to start** — it does not warn and continue — unless:

- the embedding backend is pinned to `minilm` **and** the live embedder really is
  a local `all-MiniLM-L6-v2` build of the right dimension;
- the store is frozen and non-empty;
- no held-out task has an episode in the corpus;
- provider, model, model snapshot and every prompt fingerprint are resolved;
- the manifest has a content hash and the recorded item order covers it.

Each guards something that, if wrong, would still produce a complete-looking
results directory. Every failing check is reported at once.

**The outcome-blind difficulty protocol** (`difficulty-2026-09-08-v1.1`). A
code-generation candidate qualifies only if all six hold, each checked
mechanically by AST analysis or by executing the suite:

1. ≥ 2 interacting top-level definitions (`MIN_DEFINITIONS = 2`);
2. ≥ 12 non-blank lines (`MIN_REFERENCE_LINES = 12`);
3. ≥ 4 branch points (`MIN_BRANCH_POINTS = 4`);
4. a dict, set, class or nested container;
5. ≥ 4 evaluator-only cases including ≥ 1 boundary and ≥ 1 invalid-input case
   (`MIN_HIDDEN_CASES = 4`);
6. the reference implementation passes its own suite.

A debugging seed must satisfy all six, and the injected fault must be
**observable** (visible suite fails), **scoreable** (full suite fails),
**partial** (≥ 1 test still passes, so repair is localisation not rewrite) and
**deterministic** (content-derived mutation id).

`experiments/pilot-02/summary.json` records, in the artifact itself, that model
outcomes are explicitly excluded: *"No candidate is selected, rejected or ranked
using any observed model result."*

**Scope contrast is measured, not assumed.** Whether S1 and S2 actually differed
on an item is computed from the ordered `retrieved_episode_ids` recorded on each
row — never inferred from the condition's name.

## 9. Leakage protection

- Public task material and evaluation-only material are **different types**, not
  a naming convention (`docs/DECISIONS.md`).
- `MemoryPipeline.build_request` routes retrieved context through the M4 leakage
  choke point, so an episode carrying evaluator material is stopped at the same
  audited door as a hand-written prompt. A test poisons the store directly and
  asserts the request raises rather than reaching a provider.
- Debugging items ship **no reference solution**: the buggy source is public and
  one operator away from a seed that is recorded by hash only. A program one
  operator from the reference cannot be scanned against it, and a guard that
  fires on every well-formed item is a guard someone will switch off.
- Verified in pilot-02: every retrieved episode carries `split: "warmup"`;
  warm-up and evaluation ids are disjoint; no evaluation item id appears in any
  retrieved episode payload; no hidden case appears in any prompt or stored
  episode.

## 10. Evaluation methodology

**Scoring.** Code generation: does the candidate satisfy the evaluator-only
suite? Debugging: was a genuine failure genuinely repaired — scored before *and*
after, so an item that never failed cannot be counted as fixed.

**Metrics deliberately stop at description.** Counts, rates over stated
denominators, means and medians. No significance tests, no confidence intervals,
no effect sizes. Two rules are enforced in code rather than stated:

- **a rate with no denominator is `null`, not zero**, so a cell that never ran
  cannot be read as a cell that always failed;
- **only completed items enter a rate**, in both numerator and denominator.

**Harmful and rescued** are identified per item by pairing an item's S0 outcome
with its outcome under a memory condition:

| Baseline (S0) | Memory condition | Label |
|---|---|---|
| pass | fail | `HARMFUL` |
| fail | pass | `RESCUED` |
| pass | pass | `UNCHANGED_PASS` |
| fail | fail | `UNCHANGED_FAIL` |

Pairing only — no aggregate causal claim beyond the controlled comparison.

**Reproducibility.** Seed 0, `order_strategy: "manifest"`, explicit item order,
recorded interpreter and pytest versions, sandbox limits, platform, and
`devagent_version`. `git_revision` is `null` in both pilots — the runs predate
any commit, so source state is pinned by artifact hashes instead. Recorded as a
known limitation.

**Independent reconciliation.** `paper/evidence/provenance/verify_pilot02.py`
recomputes every derived number from the raw per-item rows and compares it
against each artifact, importing none of the code that produced them: **152
checks passed, 0 failed.**
