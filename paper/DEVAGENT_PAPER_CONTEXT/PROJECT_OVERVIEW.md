> Generated from the DevAgent repository for Claude Web research context. This package is a derived evidence/context snapshot. The repository experiment artifacts remain the source of truth.

# Project overview

*Source: `README.md`, `docs/DECISIONS.md`.*

## 1. Frozen project title

> **DevAgent: An AI-Powered Multi-Agent Platform for Intelligent Software
> Development Assistance**

This is the title as recorded in `README.md` and is treated as frozen for the
Review-2 materials.

**Note for the paper title, which is a separate decision.** The project title
names the platform; the paper reports one controlled study conducted on it. A
paper title should name the study's variable (episodic-memory retrieval scope by
agent role) and its status (controlled / preliminary study), and must not promise
an improvement — the results do not support one. See `PAPER_STRUCTURE.md`.

## 2. Research question and objectives

The platform supports an empirical study of **episodic-memory retrieval scope**.
The question as recorded in `README.md`:

> How does episodic-memory retrieval scope — own-role versus cross-role — affect
> task performance, retrieval quality, and inference cost across code generation,
> debugging, and test-generation tasks?

**Scope actually executed.** The pilots cover **code generation and debugging
only**. The Test Generator agent is not implemented, so the test-generation arm
of that question is unmeasured. The paper must state this rather than implying
three task types were studied.

Objectives, phrased as measurement rather than improvement:

1. Measure whether retrieval scope changes task success on a
   difficulty-controlled task set.
2. Measure whether the scopes deliver genuinely different retrieved context, or
   whether the contrast is nominal.
3. Measure the retrieval and token overhead that memory imposes.

## 3. The independent variable

One variable is manipulated: **episode eligibility by role**.

| Condition | Scope | Eligible episodes |
|---|---|---|
| S0 | `NONE` | None. No embedding is computed, the store is not touched, `memory_context` is `None` |
| S1 | `OWN_ROLE` | Episodes recorded by the requesting agent's own role |
| S2 | `ALL_ROLES` | Episodes from every role |
| S3 | `OTHER_ROLES` | Episodes from roles other than the requesting one — **implemented but not run in either pilot** |

S1 and S3 partition S2 exactly, asserted for every role.

Held constant across all conditions: embedding model and dimension, vector store
and version, corpus snapshot, query text, `k`, similarity metric, threshold,
ordering rule, abstention rule, context formatting, agent, system prompt,
provider, model, temperature, `max_tokens`, task, and task order. The only thing
that varies is the metadata filter on `role`.

## 4. Milestones M1–M6

All six are complete. M7 has not been started.

| Milestone | Delivered | Where |
|---|---|---|
| M1 | Typed configuration, structured JSON logging, run identifiers, shared schemas, test harness | `backend/devagent/{config,logging_setup,schemas}.py`, `backend/devagent/utils/` |
| M2 | Provider-agnostic LLM gateway: retry, backoff, fallback, deterministic cache, redaction, token/cost observability; Gemini primary, Anthropic optional secondary | `backend/devagent/llm/` |
| M3 | Agent abstraction, Code Generator, Debugger, deterministic rule-based router, versioned prompt registry, deterministic code extraction, and the `memory_context` contract (interface only) | `backend/devagent/agents/` |
| M4 | Controlled local execution sandbox, deterministic pytest runner, execution artifacts and resource limits, public/evaluation-only material separation, leakage controls, deterministic mutation operators, evaluation harness | `backend/devagent/execution/`, `backend/devagent/evaluation/` |
| M5 | Deterministic episode model, local `all-MiniLM-L6-v2` embeddings, ChromaDB store, frozen-corpus protocol and snapshots, one fixed retrieval policy, scopes S0–S3, memory-context injection from outside the agent, per-item harmful/rescued records | `backend/devagent/memory/` |
| M6 | Pilot task manifests, hard preconditions, experiment runner with JSONL records, condition matrix, descriptive metrics, paper-evidence outputs, quota preflight, pre-specified outcome-blind difficulty protocol, scope-contrast measurement, and **two executed pilots** | `backend/devagent/experiment/`, `experiments/pilot-01/`, `experiments/pilot-02/` |

## 5. Architecture summary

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

The load-bearing property: **agents never touch the store.** No module under
`devagent/agents/` imports `devagent.memory`, `chromadb` or
`sentence_transformers`, or calls `retrieve` / `embed_*` / `query` — asserted by
a test that parses each module's AST. Memory reaches an agent only as the
`memory_context` field of an `AgentRequest`. Full detail in
`RESEARCH_METHOD_AND_ARCHITECTURE.md`.

## 6. Implementation status — implemented vs planned

*Reproduced from the status table in `README.md`.*

### Implemented

Typed configuration · structured JSON logging · run identifiers · shared data
schemas · test harness · LLM gateway (provider abstraction) · Gemini provider
adapter (primary) · Anthropic provider adapter (optional secondary) · retry,
backoff, provider fallback · deterministic response cache · token usage and cost
observability · agent abstraction (`BaseAgent`) · Code Generator agent · Debugger
agent · deterministic role router · versioned prompt registry · deterministic
code extraction · controlled local execution sandbox (Python) · deterministic
pytest runner · execution artifacts, hashing, resource limits · public /
evaluation-only material separation · leakage controls for prompts and episodes ·
deterministic mutation operators · evaluation harness · deterministic episode
model and builders · local embedding model (`all-MiniLM-L6-v2`) · ChromaDB
episode store · frozen-corpus protocol and snapshots · fixed retrieval policy ·
retrieval scopes S0/S1/S2/S3 · memory-context injection outside the agent ·
per-item harmful/rescued records · pilot task manifests · hard preconditions ·
experiment runner and JSONL records · condition matrix and descriptive metrics ·
paper-evidence outputs · pre-specified difficulty protocol (outcome-blind) ·
difficulty-controlled task set (pilot-02) · scope-contrast measurement · quota
preflight.

### Not implemented

**Test Generator agent** · statistical analysis / significance testing ·
benchmark-scale experiment pipeline (multiple seeds or models) · multi-language
execution · OS-level sandbox isolation (container / seccomp) · router
orchestration loop · HTTP API / frontend / containerisation.

That is **7 distinct missing components** against 41 implemented, i.e. 48
distinct components tracked. The README status table lists these as 8 rows
because "Benchmark-scale experiment (multiple seeds/models)" and
"Benchmark-scale experiment pipeline" both appear; they describe the same missing
capability and are counted once here.

### Consequences the paper must respect — the three scope facts

*Canonical statements, from `EXPERIMENT_FACTS.md` §19. These must appear,
unmodified in substance, wherever the study's scope is described.*

1. **The Test Generator agent is not implemented and test generation was not
   studied.** The research question names three task types; only two were
   measured (L16, L18).
2. **S3 (`OTHER_ROLES`) is implemented but was not part of either pilot.** The
   conditions run were S0, S1 and S2 only (L19).
3. **The pilot evaluates role-specialised agents independently**, each with no
   memory, own-role memory, or all-roles memory. It is **not** a fully
   orchestrated multi-agent execution workflow: there is no orchestration loop
   (it is listed as not implemented above), no handoff between agents and no
   multi-turn collaboration. The shared episode store is the only channel between
   roles (L20). Do not describe DevAgent's evaluated behaviour as a collaborative
   multi-agent pipeline.

Further consequences:
- No significance testing exists anywhere in the codebase, by design. The
  metrics layer stops at counts, rates over stated denominators, means and
  medians.
- There is no UI, HTTP API or container, so a Review-2 demonstration must be a
  terminal demonstration.

**Do not state an implementation percentage.** No such figure has been measured;
use the component lists above and the milestone table, which are verifiable.

## 7. Network and credential posture

The only code paths that make a network call are `scripts/smoke_llm.py`,
`scripts/smoke_agent.py` and `scripts/run_pilot.py`. None is executed by the test
suite, which blocks socket creation outright. `scripts/smoke_sandbox.py` and
`scripts/smoke_memory.py` need no credential and no network. The repository
ships `.env.example` with variable names and placeholders only; no credential is
stored in the repository or in any experiment artifact.
