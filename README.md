# DevAgent

[![CI](https://github.com/UditSinghChauhan/devagent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/UditSinghChauhan/devagent/actions/workflows/ci.yml)

> **v1 in progress; see [docs/plan](docs/plan/).**

## Status

DevAgent v1 is a harness-engineering study of coding agents. The same model
runs under different harnesses on fresh SWE-rebench issues (created after the
evaluation model's knowledge cutoff), each attempt inside a Docker sandbox with
[no network](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/backend/devagent/swe/sandbox.py#L458-L459).

The study compares three harnesses:

- **B0, reference (merged):** mini-swe-agent 2.4.6. Its agent loop, prompts
  and config run unchanged, with its step and time limits set to the shared
  caps; its model calls go through DevAgent's gateway and its commands through
  DevAgent's sandbox ([`baseline_b0.py`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/backend/devagent/swe/baseline_b0.py)).
- **B1, minimal tool loop (merged):** one model calling a small tool set under
  the same caps ([`baseline.py`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/backend/devagent/swe/baseline.py)).
- **P, engineered pipeline (built):** a pipeline of roles that first writes a
  test reproducing the issue ([`graph.py`](https://github.com/UditSinghChauhan/devagent/blob/6285cda2240adb58db20c5aa2d6187943067a67e/backend/devagent/swe/pipeline/graph.py)).
  It submits a patch only when that test flips from failing to passing and no
  related existing test breaks ([`gate.py`](https://github.com/UditSinghChauhan/devagent/blob/6285cda2240adb58db20c5aa2d6187943067a67e/backend/devagent/swe/pipeline/gate.py)).
  Without a valid test, it abstains.

What is merged into `main`, with the files to check (pinned to commit
[`1431b3f`](https://github.com/UditSinghChauhan/devagent/commit/1431b3ff4debe92a5087fa3105fdef6780800745)):

- **Grader agreement:** with each task's reference fix applied, our grader and
  the official SWE-rebench grader agree on 10 of 10 development tasks
  ([`harness_validation.json`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/experiments/w1/harness_validation.json),
  `summary.official_agree`). They also agree on all 18 graded Week 2 attempts
  ([`dev_summary.json`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/experiments/w2/dev_summary.json): 8 and 8;
  [`smoke_summary.json`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/experiments/w2/smoke_summary.json): 1 and 1).
- **Replay:** replaying the recorded Week 2 attempts from the response cache
  reproduces all 18 records with 0 model calls
  ([`dev_records_replay.json`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/experiments/w2/dev_records_replay.json),
  [`smoke_records_replay.json`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/experiments/w2/smoke_records_replay.json)).
- **Pinned dataset:** `nebius/SWE-rebench-leaderboard` at revision
  [`34d5a58`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/backend/devagent/swe/tasks.py#L58).
- **Separate pools:** 50 evaluation and 14 development tasks, drawn by a fixed
  seed, with no task in both
  ([`swe_pools_draft.json`](https://github.com/UditSinghChauhan/devagent/blob/1431b3ff4debe92a5087fa3105fdef6780800745/experiments/w1/swe_pools_draft.json)).

The evaluation will be pre-registered: the task manifest, conditions, budgets
and analysis plan will be frozen and hashed before any evaluation call. There
are no evaluation results yet. Development-pool numbers are used only to tune
the harness and are not reported as results.

The sections below describe the earlier memory study (pilot-01 and pilot-02).

---

**DevAgent: An AI-Powered Multi-Agent Platform for Intelligent Software Development Assistance**

DevAgent is a research platform for coordinating multiple LLM agents — a code
generator, a debugger and a test generator — over software-development tasks,
with an experiential memory that lets later attempts learn from earlier ones.

---

## Development status

**Pilot-experiment stage (Milestone 6 of the project plan).**

The repository contains the project substrate, a provider-agnostic LLM gateway,
the first two specialised agents behind a deterministic router, a controlled
local execution sandbox with a deterministic test runner, the evaluation core
(scoring, leakage controls, deterministic mutation), and the episodic-memory
subsystem: deterministic episodes, a local embedding model, a ChromaDB store, a
frozen-corpus protocol, one fixed retrieval policy under an explicit
**experimental retrieval scope**, and a controlled pilot experiment that runs
that ablation against a real provider and writes machine-readable evidence.

The pilot's numbers are **preliminary**: one seed, one model, 24 held-out items
(pilot-02), descriptive statistics only. No significance testing has been
performed and none should be inferred.

| Component | Status |
|---|---|
| Typed configuration | Implemented |
| Structured JSON logging | Implemented |
| Run identifiers | Implemented |
| Shared data schemas (contracts) | Implemented |
| Test harness | Implemented |
| LLM gateway (provider abstraction) | Implemented |
| Gemini provider adapter (primary) | Implemented |
| Anthropic provider adapter (optional secondary) | Implemented |
| Retry, backoff, provider fallback | Implemented |
| Deterministic response cache | Implemented |
| Token usage and cost observability | Implemented |
| Agent abstraction (`BaseAgent`) | Implemented |
| Code Generator agent | Implemented |
| Debugger agent | Implemented |
| Deterministic role router | Implemented |
| Versioned prompt registry | Implemented |
| Deterministic code extraction | Implemented |
| Controlled local execution sandbox (Python) | Implemented |
| Deterministic pytest runner | Implemented |
| Execution artifacts, hashing, resource limits | Implemented |
| Public / evaluation-only material separation | Implemented |
| Leakage controls for prompts and episodes | Implemented |
| Deterministic mutation operators | Implemented |
| Evaluation harness (generation + debugging) | Implemented |
| Deterministic episode model + builders | Implemented |
| Local embedding model (`all-MiniLM-L6-v2`) | Implemented |
| ChromaDB episode store (local, persistent) | Implemented |
| Frozen-corpus protocol + snapshots | Implemented |
| Fixed retrieval policy (k, threshold, ordering) | Implemented |
| Retrieval scopes S0 / S1 / S2 / S3 | Implemented |
| Memory-context injection outside the agent | Implemented |
| Per-item outcome records (harmful / rescued) | Implemented |
| Pilot-01 task manifest (30 held-out items) | Implemented |
| Hard preconditions (MiniLM, frozen store, held-out) | Implemented |
| Experiment runner + JSONL result records | Implemented |
| Condition matrix + descriptive metrics | Implemented |
| Paper-evidence outputs (4 tables + chart data) | Implemented |
| Pre-specified difficulty protocol (outcome-blind) | Implemented |
| Difficulty-controlled task set (pilot-02) | Implemented |
| Scope-contrast measurement | Implemented |
| Quota preflight | Implemented |
| Test Generator agent | **Not implemented** |
| Statistical analysis / significance testing | **Not implemented** |
| Benchmark-scale experiment (multiple seeds/models) | **Not implemented** |
| Multi-language execution | **Not implemented** |
| OS-level sandbox isolation (container / seccomp) | **Not implemented** |
| Router orchestration loop | **Not implemented** |
| Benchmark-scale experiment pipeline | **Not implemented** |
| HTTP API / frontend / containerisation | **Not implemented** |

The only code paths that make a network call are `scripts/smoke_llm.py`,
`scripts/smoke_agent.py` and `scripts/run_pilot.py` — the two manual smoke tests
and the pilot experiment itself, none of which is ever executed by the test
suite. The offline suite blocks socket creation outright. The sandbox and
memory smoke tests (`scripts/smoke_sandbox.py`, `scripts/smoke_memory.py`) need
no credential and no network at all.

### Research direction

DevAgent supports an empirical study of **episodic-memory retrieval scope** in a
multi-agent software-development assistant:

> How does episodic-memory retrieval scope — own-role versus cross-role —
> affect task performance, retrieval quality, and inference cost across code
> generation, debugging, and test-generation tasks?

Two of those three measures are properties of the model call, which is why the
gateway records full model identity, token usage and cost on every invocation.

---

## Repository structure

```
DevAgent/
├── pyproject.toml               # Packaging, dependencies, pytest configuration
├── .env.example                 # Variable names + placeholders only
├── .gitignore
├── README.md
├── docs/
│   └── DECISIONS.md             # Dated architectural decision log
├── scripts/
│   ├── smoke_llm.py             # Manual gateway smoke test (not a pytest)
│   ├── smoke_agent.py           # Manual agent+router smoke test (not a pytest)
│   ├── smoke_sandbox.py         # Manual sandbox + evaluation demo (offline)
│   ├── smoke_memory.py          # Manual memory + retrieval-scope demo (offline)
│   └── run_pilot.py             # The pilot experiment (REAL provider calls)
├── backend/
│   ├── devagent/
│   │   ├── __init__.py          # Package exports; no config loaded at import
│   │   ├── config.py            # Typed settings, named configuration errors
│   │   ├── logging_setup.py     # JSON-Lines structured logging
│   │   ├── schemas.py           # Shared data contracts (no behaviour)
│   │   ├── agents/              # Specialised agents + deterministic router
│   │   │   ├── base.py          # BaseAgent: prompt -> gateway -> extraction
│   │   │   ├── code_generator.py
│   │   │   ├── debugger.py
│   │   │   ├── router.py        # Rule-based role selection (no model call)
│   │   │   ├── registry.py      # role -> agent implementation
│   │   │   ├── prompts.py       # Versioned, fingerprinted system prompts
│   │   │   └── extraction.py    # Deterministic fenced-code extraction
│   │   ├── execution/           # Controlled local code execution
│   │   │   ├── base.py          # ExecutionBackend protocol (language-agnostic)
│   │   │   ├── sandbox.py       # LocalPythonSandbox: argv, no shell, timeout
│   │   │   ├── workspace.py     # Disposable workspace + path containment
│   │   │   ├── environment.py   # Child env built from an allow-list
│   │   │   ├── interpreter.py   # Explicit interpreter resolution + versions
│   │   │   ├── limits.py        # Wall-clock, capture bounds, rlimits
│   │   │   ├── test_runner.py   # pytest -> structured TestRunResult
│   │   │   └── errors.py        # Typed sandbox refusals
│   │   ├── evaluation/          # Scoring, leakage control, mutation
│   │   │   ├── harness.py       # Generation + debugging evaluation
│   │   │   ├── leakage.py       # Public vs evaluation-only boundary
│   │   │   └── mutation.py      # Deterministic fault injection
│   │   ├── memory/              # Episodic memory + controlled retrieval scope
│   │   │   ├── episodes.py      # Deterministic episodes from structured results
│   │   │   ├── embeddings.py    # Local embedding models behind one protocol
│   │   │   ├── store.py         # In-memory + ChromaDB stores, one schema
│   │   │   ├── snapshot.py      # Frozen-corpus protocol and fingerprints
│   │   │   ├── corpus.py        # Warm-up indexing, held-out enforcement
│   │   │   ├── retrieval.py     # One policy; scope changes eligibility only
│   │   │   ├── context.py       # RetrievalResult -> memory_context
│   │   │   ├── pipeline.py      # Retrieval orchestration, outside the agent
│   │   │   ├── records.py       # Per-item outcomes, harmful/rescued pairing
│   │   │   └── errors.py        # Typed memory refusals
│   │   ├── experiment/          # The controlled pilot
│   │   │   ├── pilot_tasks.py   # pilot-01 set: 46 problems (retained as-is)
│   │   │   ├── pilot_tasks_v2.py # pilot-02 set: 36 difficulty-screened problems
│   │   │   ├── difficulty.py    # Objective criteria, fixed before any task
│   │   │   ├── quota.py         # Call preflight against a budget
│   │   │   ├── manifest.py      # Typed items; screened debugging mutants
│   │   │   ├── config.py        # Resolved config, written before execution
│   │   │   ├── preconditions.py # Refusals: MiniLM, frozen store, held-out
│   │   │   ├── campaign.py      # Warm up -> index -> freeze -> evaluate
│   │   │   ├── runner.py        # One item, one condition, one row
│   │   │   ├── records.py       # Append-only JSONL
│   │   │   ├── metrics.py       # Descriptive statistics only
│   │   │   └── errors.py        # Typed experiment refusals
│   │   ├── llm/                 # Provider-agnostic LLM gateway
│   │   │   ├── gateway.py       # Retry + fallback + cache + observability
│   │   │   ├── base.py          # LLMProvider protocol, capabilities
│   │   │   ├── errors.py        # Retryable / fallback-eligible taxonomy
│   │   │   ├── retry.py         # Bounded exponential backoff
│   │   │   ├── cache.py         # Deterministic request cache
│   │   │   ├── pricing.py       # Provider-independent cost
│   │   │   ├── redaction.py     # Secret scrubbing
│   │   │   └── providers/       # The ONLY vendor-SDK-aware package
│   │   │       ├── __init__.py  # Provider registry
│   │   │       ├── gemini.py    # Gemini adapter (primary)
│   │   │       └── anthropic.py # Anthropic adapter (optional secondary)
│   │   └── utils/
│   │       ├── __init__.py
│   │       ├── hashing.py       # Content hashes for artifact identity
│   │       └── ids.py           # Sortable, unique run identifiers
│   └── tests/
│       ├── conftest.py          # Env isolation + network blocking
│       ├── fakes.py             # Test doubles (never shipped in devagent/)
│       ├── test_config.py
│       ├── test_logging.py
│       ├── test_ids.py
│       ├── test_schemas.py
│       ├── test_agents_base.py
│       ├── test_agents_code_generator.py
│       ├── test_agents_debugger.py
│       ├── test_agents_extraction.py
│       ├── test_agents_router.py
│       ├── test_llm_gateway.py
│       ├── test_llm_gemini.py
│       ├── test_llm_retry.py
│       ├── test_llm_cache.py
│       ├── test_llm_providers.py
│       ├── test_execution_artifacts.py
│       ├── test_execution_sandbox.py
│       ├── test_execution_security.py
│       ├── test_execution_limits.py
│       ├── test_execution_test_runner.py
│       ├── test_evaluation_leakage.py
│       ├── test_evaluation_mutation.py
│       ├── test_evaluation_harness.py
│       ├── test_memory_episodes.py
│       ├── test_memory_embeddings.py
│       ├── test_memory_store.py
│       ├── test_memory_corpus.py
│       ├── test_memory_retrieval.py
│       ├── test_memory_scopes.py
│       ├── test_memory_controls.py
│       ├── test_memory_leakage.py
│       ├── test_memory_integration.py
│       ├── test_experiment_manifest.py
│       ├── test_experiment_config.py
│       ├── test_experiment_preconditions.py
│       ├── test_experiment_runner.py
│       ├── test_experiment_records.py
│       ├── test_experiment_metrics.py
│       ├── test_experiment_difficulty.py
│       └── test_experiment_pilot02.py
├── experiments/                 # One directory per pilot run
│   ├── pilot-01/                # ceiling-effect exploratory run (preserved)
│   ├── pilot-01.lock.json       # SHA-256 of every pilot-01 artifact
│   └── pilot-02/                # difficulty-controlled preliminary run
├── data/                        # Task datasets; memory/ holds a persistent store
└── runs/                        # Run artifacts: runs/<run_id>/log.jsonl (git-ignored)
```

Packaging and tooling configuration live at the repository root; the importable
`devagent` package and its tests live under `backend/`.

---

## Setup

Requires Python 3.10 or newer.

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# 2. Install the package with its development extras
pip install -e ".[dev]"            # add ".[anthropic]" only if you need it

# 3. Provide configuration
cp .env.example .env               # then edit .env and set a real Gemini key
```

`.env` is git-ignored. Never commit credentials.

Settings can equally be supplied as environment variables — they take the same
names as in `.env.example`:

```bash
export DEVAGENT_PROVIDER_API_KEY="..."
```

The API key is required. Every other setting has a documented default. A
missing or placeholder key raises `MissingConfigurationError` naming the
variable to set; an out-of-range value raises `InvalidConfigurationError`.

---

## Configuring the provider

DevAgent is provider-agnostic. **Gemini is the default primary provider**;
Anthropic ships as an optional secondary adapter. Nothing about normal startup
requires an Anthropic key or the Anthropic package.

### Configuring Gemini locally (the default path)

1. **Get an API key** from [Google AI Studio](https://aistudio.google.com/apikey).

2. **Create your `.env`** at the repository root:

   ```bash
   cp .env.example .env
   ```

3. **Edit `.env`** and set your key. Everything else already defaults to Gemini:

   ```bash
   DEVAGENT_PROVIDER_API_KEY=<paste your Gemini key here>
   DEVAGENT_PROVIDER=gemini
   DEVAGENT_MODEL_NAME=gemini-3.8-flash
   DEVAGENT_MODEL_SNAPSHOT=gemini-3.8-flash
   ```

   `.env` is git-ignored. Never commit it, and never paste a key into a
   conversation, an issue, or source code.

4. **Verify** without spending anything — this reads configuration only:

   ```bash
   python -c "from devagent import get_settings; s=get_settings(); print(s.provider, s.model_name, s.redacted()['provider_api_key'])"
   ```

   A missing or still-placeholder key raises `MissingConfigurationError` naming
   the variable to set.

The key can equally come from the environment. `GEMINI_API_KEY` and
`GOOGLE_API_KEY` are accepted as provider-native aliases, so a shell already set
up for the Google SDK works unchanged; `DEVAGENT_PROVIDER_API_KEY` takes
precedence when both are present.

```bash
export DEVAGENT_PROVIDER_API_KEY="..."   # or GEMINI_API_KEY / GOOGLE_API_KEY
```

### Gemini configuration variables

| Variable | Default | Meaning |
|---|---|---|
| `DEVAGENT_PROVIDER_API_KEY` | *(required)* | Gemini API key. Also read from `GEMINI_API_KEY` / `GOOGLE_API_KEY`. |
| `DEVAGENT_PROVIDER` | `gemini` | Provider name; one of `gemini`, `anthropic`. |
| `DEVAGENT_MODEL_NAME` | `gemini-3.8-flash` | Model to call. |
| `DEVAGENT_MODEL_SNAPSHOT` | `gemini-3.8-flash` | Pinned version recorded with every run. |
| `DEVAGENT_TEMPERATURE` | `1.0` | Sampling temperature (see the note below). |
| `DEVAGENT_MAX_TOKENS` | `16000` | Output-token ceiling per call. |
| `DEVAGENT_REQUEST_TIMEOUT_SECONDS` | `120` | Per-attempt timeout, in seconds. |
| `DEVAGENT_PROVIDER_BASE_URL` | *(unset)* | Optional endpoint override (proxy). |

Gemini 3 stable text models include `gemini-3.8-flash` (newest),
`gemini-3.7-flash`, `gemini-3.6-flash`, `gemini-3.5-flash`,
`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, and `gemini-3.1-pro-preview`.
Keep `DEVAGENT_MODEL_SNAPSHOT` in step with `DEVAGENT_MODEL_NAME` — the snapshot
is what a published result is attributed to.

> ### ⚠️ Temperature on Gemini 3
>
> Google recommends keeping temperature at its default of **1.0 for all Gemini 3
> models**, and warns that lowering it "may lead to unexpected behavior, such as
> looping or degraded performance, particularly in complex mathematical or
> reasoning tasks". `DEVAGENT_TEMPERATURE` therefore defaults to `1.0`.
>
> **DevAgent never rewrites what you ask for.** Set any value and it is sent to
> the model unchanged. When it departs from the provider's recommendation, the
> gateway logs `llm.provider.advisory` and the call record carries a
> `provider_advisory` note — so the run's stored configuration always matches
> what actually ran.

### Retry policy

Bounded exponential backoff with jitter, applied to transient failures only
(rate limits, overload, timeouts, connection errors, 5xx). An authentication
failure or a malformed request is never retried. Gemini's `google.rpc.RetryInfo`
retry delay is honoured when the provider supplies one.

```bash
DEVAGENT_MAX_RETRIES=3                       # retries AFTER the first attempt; 0 disables
DEVAGENT_RETRY_INITIAL_BACKOFF_SECONDS=0.5
DEVAGENT_RETRY_MAX_BACKOFF_SECONDS=8.0
DEVAGENT_RETRY_BACKOFF_MULTIPLIER=2.0
DEVAGENT_RETRY_JITTER=true
```

### Fallback provider — optional

Leave it unset and there is no fallback; startup does not require one. Named
without a key, the gateway logs that fallback is disabled and continues with the
primary alone. The fallback may be another Gemini model or a different provider
entirely.

```bash
DEVAGENT_FALLBACK_PROVIDER=gemini
DEVAGENT_FALLBACK_PROVIDER_API_KEY=...
DEVAGENT_FALLBACK_MODEL_NAME=gemini-3.5-flash
DEVAGENT_FALLBACK_MODEL_SNAPSHOT=gemini-3.5-flash
```

### Using Anthropic instead

Anthropic is a registered secondary adapter. Its SDK is an optional extra:

```bash
pip install -e ".[anthropic]"
```

```bash
DEVAGENT_PROVIDER=anthropic
DEVAGENT_PROVIDER_API_KEY=sk-ant-...      # or ANTHROPIC_API_KEY
DEVAGENT_MODEL_NAME=claude-opus-5
DEVAGENT_MODEL_SNAPSHOT=claude-opus-5
```

Note that several Anthropic models reject sampling parameters outright; for
those the adapter omits `temperature` and records `temperature_applied=false`.

### Cost

There is no built-in price table — a hardcoded one goes stale silently. Cost is
reported only when both rates are supplied, and only from token counts the
provider actually returned. Current rates:
[Gemini](https://ai.google.dev/gemini-api/docs/pricing) ·
[Anthropic](https://docs.anthropic.com/en/docs/about-claude/pricing).

```bash
DEVAGENT_INPUT_TOKEN_COST_PER_MILLION=...
DEVAGENT_OUTPUT_TOKEN_COST_PER_MILLION=...
```

---

## Design of the gateway

**Provider abstraction.** Agents (M3+) will speak `LLMRequest` / `LLMResponse`
and the `LLMProvider` protocol — never a vendor SDK. `devagent/llm/providers/`
is the only package that imports one. Adding a provider is one module plus one
`register_provider` call; switching the primary provider from Anthropic to
Gemini required no change to the gateway, cache, retry, pricing or logging code.

Model identity is *not* hidden by the abstraction: provider, model name and
model snapshot travel on the request, the response, and the call record, so an
experiment can always state which model produced a result.

**Cache.** Keyed on a SHA-256 over every output-affecting parameter — provider,
model name, model snapshot, system prompt, user prompt, temperature, max tokens
and stop sequences. A completion produced under one configuration can never be
served for another. Request ids, run ids and timestamps are excluded, so
re-running an experiment reuses entries instead of re-billing. Storage is a
process-local dict plus JSON files under `DEVAGENT_CACHE_DIR/llm` — no external
service.

**Observability.** Exactly one `LLMCallRecord` per invocation, success or
failure, carrying `run_id`, `request_id`, provider, model name, model snapshot,
timestamp, latency, success, token usage, cost, retry count, cache/fallback
flags and the error type. Records are logged as JSON and offered to an optional
`record_sink`. API keys never reach a log: the record's free-text fields are
scrubbed, and both configured secrets and credential-shaped strings are masked.

**Prompt logging is OFF by default** (`DEVAGENT_LOG_PROMPTS=false`) because
prompts carry the source code under analysis. When enabled, text is truncated
to `DEVAGENT_LOG_PROMPT_MAX_CHARS` and scrubbed.

**Provider advisories.** An adapter may attach a short non-fatal note to
`response.metadata["provider_advisory"]` — for example that a requested
parameter sits outside the vendor's recommended range. The gateway logs it as
`llm.provider.advisory` and stores it on the call record without interpreting
it. It is advice, never a mutation: an adapter must not alter a caller's
parameters to satisfy its own advice.

> **Note on `stop_reason`.** It is recorded verbatim, not normalised across
> providers. Gemini reports interaction statuses (`completed`, `incomplete`,
> `budget_exceeded`); Anthropic reports stop reasons (`end_turn`, `max_tokens`,
> `refusal`). `LLMResponse.is_refusal` therefore only fires for Anthropic today.

> **Note on temperature.** Several current Anthropic models reject sampling
> parameters with a 400. For those the adapter omits `temperature` and records
> `temperature_applied=false`, so a run never claims a temperature the model did
> not use. Gemini accepts temperature on every text model; its Gemini 3 guidance
> is surfaced as an advisory instead (see above).

---

## The agent architecture

The study varies retrieval scope while holding the architecture fixed, so
everything here is designed to be a **constant** — and every part that could
drift between experimental conditions is recorded so drift is detectable.

```
TaskItem ──► Router ──► AgentRole ──► BaseAgent ──► LLMGateway ──► provider
             (rules,      │            │                 (M2, provider-agnostic)
              no model    │            └─ versioned prompt + fingerprint
              call)       │            └─ deterministic code extraction
                          └─ code_generator | debugger | (test_generator: M4+)
```

**Deterministic router.** Rule-based, never a model call. Rules run in priority
order, most explicit first, and every decision records the rule that fired:

| Priority | Rule | Fires when |
|---|---|---|
| 1 | `explicit_task_type` | `task.task_type` is set — always authoritative |
| 2 | `tag_match` | An authored tag maps to a task type (`debug`, `tests`, …) |
| 3 | `failure_evidence` | Source code **and** a failing test or failure output |
| 4 | `text_signal_tests` | Task text asks for tests to be written |
| 5 | `text_signal_debug` | Task text describes a failure *and* material was supplied |
| 6 | `default` | Nothing matched → code generation |

If routing were a model call, a change in results could not be attributed to
retrieval scope rather than to the router choosing differently that day.

**Versioned prompts.** Each carries an id, a version, and a SHA-256 fingerprint
of its own text, all recorded on every response. The version string is
maintained by hand and will eventually be forgotten during an edit; the
fingerprint cannot be, so an in-place edit shows up in the data instead of
silently invalidating a comparison.

**Deterministic extraction.** The prompt mandates exactly one fenced code block;
extraction handles the ways models deviate — surrounding prose, multiple blocks,
tilde fences, missing language tags, and a fence truncated by the token limit —
and reports which strategy it used plus a `contract_violation` flag. The rate at
which a model disobeys the contract is itself an observation, so it is measured
rather than cleaned up. Nothing is invented: a prose-only completion yields no
code and an explicit error.

### The memory-context contract

Milestone 3 defined **only the interface** through which retrieved episodic
memory reaches an agent; Milestone 5 fills it in from the outside. The contract
itself did not change, and nothing under `devagent/agents/` was edited to make
memory work — which is the property the ablation depends on.

```python
request = agent.build_request(task, run_id=run_id, memory_context=None)   # S0
request = agent.build_request(task, run_id=run_id, memory_context=[...])  # S1+
```

`memory_context` and `context` are two names for one field on `AgentRequest`, so
there is exactly one place retrieved material can enter an agent. Four
properties make it a contract rather than a placeholder:

| Property | Why it matters |
|---|---|
| **Optional** — defaults to `None` | S0, the no-retrieval condition, is the plain default, not a special code path |
| **Passive** — the agent never fetches it | An agent has no store, retriever, or embedder attribute; a test asserts this. Context is handed in or absent |
| **Verbatim** — rendered into a delimited block of the *user* turn | Labelled reference material, not instructions. The system prompt stays a fixed constant per version and is never rewritten from memory |
| **Inert when empty** | With no context the prompt is byte-identical to one built before memory existed — asserted by a test |

That last property is what makes the no-memory condition a genuine baseline
rather than a differently-shaped prompt, and it held: retrieval arrived in
Milestone 5 and **nothing in `devagent/agents/` changed**, so no agent-side edit
can be confounded with the retrieval-scope variable under study. See
[Episodic memory and retrieval scope](#episodic-memory-and-retrieval-scope).

**Failure vs. unusable answer.** A provider failure raises the gateway's typed
`LLMError` — a failed call has no response and must not look like one. A model
that answered but produced no extractable code returns an `AgentResponse` with
`code=None` and a populated `error`. The study needs to tell these apart.

**Provider independence is enforced, not assumed.** No module under
`devagent/agents/` imports a vendor SDK or names a provider in executable code;
tests assert this by parsing each module's AST.

```python
from devagent import LLMGateway, Router, build_agent, get_settings, new_run_id
from devagent.schemas import TaskItem

task = TaskItem(task_id="t1", title="Sum a list", description="total(xs) returns the sum.")

decision = Router().route(task, source_code=buggy, failure_output="AssertionError: 0 != 6")
# decision.role == AgentRole.DEBUGGER, decision.rule == "failure_evidence"

agent = build_agent(decision.role, LLMGateway(get_settings()))
response = agent.run(
    agent.build_request(task, run_id=new_run_id(), source_code=buggy,
                        failure_output="AssertionError: 0 != 6")
)

response.code             # extracted candidate solution, or None
response.succeeded        # usable code was produced
response.prompt_fingerprint, response.model_snapshot, response.cost_usd
```

---

## The execution sandbox

Generated code is worthless as evidence until it runs. Milestone 4 adds a
**controlled local execution sandbox** and the evaluation core built on top of
it. The wording is deliberate: this is not a secure sandbox, and the code says
so on every result it produces.

### Architecture

```
ExecutionRequest ──> LocalPythonSandbox ──> ExecutionResult
   files, entrypoint       │                  status, exit code, stdout/stderr,
   limits, collect_files   │                  timing, failure classification,
                           │                  sandbox metadata, limits
                           ├── SandboxWorkspace   disposable directory, path containment
                           ├── build_child_env    allow-list environment
                           ├── resolve_interpreter explicit interpreter + versions
                           └── limits            wall clock, capture bounds, rlimits

TestSpecification ──> PytestRunner ──> TestRunResult
   test artifacts,          │             test status, passed/failed/errors,
   support files            │             per-case outcomes, exit code, timing
                            └── junit-xml report read back from the workspace
```

`devagent/execution/base.py` declares the language-agnostic `ExecutionBackend`
protocol, so a container backend or a second language is an addition rather
than an edit. Agents never execute anything — evaluation code calls a sandbox
explicitly, and a test asserts that no module under `devagent/agents/` imports
`devagent.execution` or `subprocess`.

### Supported language

**Python only.** The interpreter is resolved explicitly and defaults to
`sys.executable` — the virtual environment already running DevAgent, which is
the only interpreter guaranteed to have pytest available. A bare `python` is
never invoked, because which `python` is on `PATH` depends on the shell that
happened to start the process, and a result attributed to "python" is not
attributable at all. A missing or non-executable interpreter raises
`InterpreterNotFoundError` when the sandbox is constructed.

### How a program is launched

```python
subprocess.Popen(
    argv,                      # a list, always: [interpreter, "solution.py", ...]
    shell=False,               # never True, anywhere in the package
    cwd=workspace,             # a fresh temporary directory
    env=allow_listed_env,      # built from {}, not filtered from os.environ
    stdin=subprocess.DEVNULL,
    stdout=PIPE, stderr=PIPE,  # drained by bounded reader threads
    start_new_session=True,    # own process group, so a timeout kills the tree
    preexec_fn=apply_rlimits,  # CPU / address space / file size, where supported
)
```

No string is ever concatenated into a command line, and no argument is ever
sourced from model output. A value like `"; rm -rf ~"` passed as a script
argument is one ordinary argument to one program.

### Timeout and resource policy

| Limit | Enforced by | Default |
|---|---|---|
| Wall-clock timeout | DevAgent, in the parent | 30 s |
| Captured stdout | DevAgent, bounded reader | 256 000 bytes |
| Captured stderr | DevAgent, bounded reader | 256 000 bytes |
| CPU seconds | `RLIMIT_CPU`, where available | 20 s |
| Address space | `RLIMIT_AS`, where available | 2 GiB |
| Output file size | `RLIMIT_FSIZE`, where available | 64 MiB |
| Process count | `RLIMIT_NPROC`, opt-in | off |

On timeout the child's whole **process group** is signalled — `SIGTERM`, a
0.25 s grace period, then `SIGKILL` — so a program that spawned a helper does
not leave it running. Output is drained even after the capture bound is
reached, so a program printing in a loop is truncated rather than deadlocked on
a full pipe; `stdout_truncated` and `stdout_bytes` record what was dropped.

Limits that the platform cannot apply are reported as
`requested_but_unenforced` on the result. DevAgent never claims an isolation
property it did not actually impose. `RLIMIT_NPROC` is off by default because
it caps processes for the whole *user*, not just the child.

### What the sandbox isolates

- **Environment variables** — the child's environment is built from an empty
  mapping and populated from a fixed allow-list. No `.env`, no API key, no
  `DEVAGENT_*` setting can reach it, because nothing is inherited to begin
  with. A caller trying to pass a credential-shaped variable gets
  `UnsafeEnvironmentError` rather than a silent drop.
- **Working directory** — a fresh temporary directory outside the repository,
  deleted after the run. File names are validated, never sanitised: anything
  absolute, upward-traversing or symlinked outside is refused.
- **`HOME` and `TMPDIR`** — redirected into that directory, so a program
  writing to "its" home writes into the directory that is about to be deleted.
- **Process group** — a timeout reaches descendants.
- **Wall-clock time and captured output** — bounded as above.

### What the sandbox does NOT isolate

**This is a controlled execution sandbox, not a security boundary.** It
contains accidents, not adversaries.

- **The filesystem.** The child runs as the same OS user and can read anything
  that user can read — including the repository and the home directory — via an
  absolute path.
- **The network.** Outbound connections are not blocked.
- **System calls.** There is no container, namespace or seccomp filter.
- **Installed packages.** The child shares the interpreter's site-packages.
- **CPU and memory on a platform without `setrlimit`.**

Anything genuinely untrusted belongs behind an OS-level boundary this project
does not yet provide. Running third-party or adversarial code here is not
supported. The limitations travel with the data: every `ExecutionResult`
carries a `SandboxInfo` whose `does_not_isolate` list states them, so a number
cannot be quoted without its caveat.

---

## Evaluation core

### Result schemas

All of these live in `devagent/schemas.py` alongside the Milestone 1 contracts,
so run artifacts stay comparable. `ExecutionResult` is extended, never
duplicated, and it is deliberately unrelated to `LLMResponse`: a model call and
a process run are different events, and merging them would make "the code
failed" indistinguishable from "the provider failed".

| Model | Carries |
|---|---|
| `GeneratedArtifact` | source, language, filename, `source_hash`, task/run/role, mutation lineage |
| `TestArtifact` | one test file plus its `visibility` (public or hidden) and `test_hash` |
| `TestSpecification` | the suite actually executed, hashed over names *and* bodies |
| `ExecutionRequest` | files, entry point, test paths, argv-safe arguments, limits |
| `ExecutionResult` | `run_id`, `execution_id`, `success`, `exit_code`, stdout/stderr (+ truncation), `timed_out`, `duration_ms`, `language`, `test_status`, `failure_kind`, `SandboxInfo`, `ResourceLimits`, hashes |
| `TestRunResult` | `test_status`, passed/failed/errors/skipped/collected, per-case outcomes, the raw execution |
| `MutationRecord` / `Mutant` | stable `mutation_id`, operator, site, line, before/after snippets, hashes |
| `GenerationEvaluation` | `task_success`, `test_passed`, `test_failed`, `execution_failed`, `timed_out`, `duration_ms`, `exit_code` |
| `DebuggingEvaluation` | the above plus `before_fix_passed`, `after_fix_passed`, `fixed_successfully`, `reproduced_failure` |
| `MutationEvaluation` | `mutation_id`, `operator_id`, `detected`, test counts |

Artifact hashes are SHA-256 over the verbatim UTF-8 source. They exist for
**identity and reproducibility**, not security: nothing trusts a hash to prove
that content was not tampered with. A model's `source_hash` is derived on
validation, so a stored hash can never drift from the bytes it names.

### Test execution as data

The runner invokes `<interpreter> -m pytest` and reads pytest's own JUnit XML
report back out of the workspace before it is deleted. Exit codes alone are not
enough — status 1 covers both "an assertion failed" and "a fixture raised", and
an experiment that scores those identically is measuring the wrong thing. The
exit code remains the fallback when no report exists (a collection crash, a
timeout), and `report_parsed` records which of the two was used. Plugin
autoloading is disabled in the child, so a plugin installed on one machine
cannot change a result on another.

### Leakage controls

The study compares what a model produces with and without retrieved memory. If
a reference solution or a hidden test reaches a prompt — directly, or later
through a stored episode that memory retrieves — the comparison measures recall
of the answer key rather than the effect of retrieval scope, and the result is
void.

| Public task material | Evaluation-only material |
|---|---|
| problem statement | reference solution |
| starter code | hidden tests |
| visible tests | expected outputs / labels |
| title, language, entry point | evaluator notes |

Three mechanisms enforce the split, in order of strength:

1. **Types.** `PublicTaskMaterial` and `EvaluationOnlyMaterial` are different
   classes. The public one has no field that could hold an answer, and it
   rejects a test marked `HIDDEN`; the evaluator-only one rejects a test that is
   not.
2. **Choke points.** `build_agent_request()` and `build_episode()` are the only
   M4 functions that produce a prompt-facing or memory-facing object from a
   task, and both read `task.public` alone.
3. **A scan.** Both choke points check what they are about to return against
   every protected fragment of the task — whole values and individually
   distinctive lines — and raise `LeakageError` rather than emit. Boilerplate
   shared with the public material is not flagged, so the guard does not cry
   wolf.

Captured output gets special treatment: a failing hidden test quotes its own
source in the traceback, so `build_episode()` records execution *facts* and
drops stdout and stderr entirely.

The scan is a backstop for the first two mechanisms, not a replacement — it
catches verbatim copies, not paraphrase.

### Mutation strategy

Debugging tasks need bugs that are known, reproducible and small. Four AST
operators inject them:

| Operator | Change |
|---|---|
| `arithmetic_operator_replacement` | `+ - * / // % **` → a different operator (string concatenation is skipped) |
| `comparison_operator_replacement` | `< <= > >= == != is in` → its neighbour, typically an off-by-one boundary |
| `boolean_operator_replacement` | `and` ↔ `or` |
| `constant_perturbation` | a numeric literal shifted by one (booleans and strings are left alone) |

Each mutant changes exactly one site — two faults in one mutant would make a
repair unattributable — and its identifier is derived from the original source
hash, the operator and the site index, never from a clock:
`mut_<operator>_<site>_<hash prefix>`. The same program mutated on two machines
yields byte-identical mutants with identical ids. Mutants are rendered with
`ast.unparse`, so formatting and comments are normalised; the artifact hash
records exactly which bytes ran.

`EvaluationHarness.evaluate_mutant()` screens a mutant before it is used: a
fault no test detects is not a debugging task, and excluding it here is cheaper
than explaining it in the results.

This is deliberately not a mutation-testing framework — no equivalence
detection, no scheduling, no coverage integration.

### Evaluating a candidate

```python
from devagent.evaluation import EvaluationHarness, build_specification, generate_mutants

harness = EvaluationHarness()

# Code generation: does the candidate satisfy the task?
result = harness.evaluate_generation(task, candidate, run_id=run_id)
result.task_success, result.test_passed, result.test_failed, result.duration_ms

# Debugging: was a genuine failure genuinely repaired?
repair = harness.evaluate_debugging(task, buggy, repaired, run_id=run_id)
repair.before_fix_passed, repair.after_fix_passed, repair.fixed_successfully

# Mutation: does the suite detect the injected fault at all?
mutant = generate_mutants(reference, limit=1)[0]
harness.evaluate_mutant(task, mutant, run_id=run_id).detected
```

`fixed_successfully` requires the *before* run to have failed. A repair scored
against a suite that was already green measures nothing, and the precondition
is recorded rather than assumed.

---

## Episodic memory and retrieval scope

Milestone 5 adds the memory subsystem the study runs on. **The memory mechanism
is not claimed as novel** — embedding summaries into a vector store and
retrieving the nearest ones is standard practice. What the milestone builds is
the apparatus for measuring one thing precisely: how the **experimental
retrieval scope** — own-role versus cross-role — changes outcomes, retrieval
behaviour and cost inside an otherwise fixed workflow.

### The episode

An episode is one recorded agent interaction. It is built **deterministically
from structured results**, never by asking a model to summarise: the same
attempt must yield the same episode, or two runs of the "same" experiment index
different corpora.

| Field group | Fields |
|---|---|
| Identity | `episode_id` (derived from content), `episode_hash`, `run_id`, `created_at` |
| Subject | `task_id`, `task_type`, `task_family_id`, `role`, `language`, `split` |
| Summary triple | `input_summary`, `action_summary`, `outcome_summary`, `error_class` |
| Result | `success`, `score`, `execution` (output-redacted), `source_artifact_hash` |
| Reproducibility | `embedding_model`, `embedding_dim`, `embedding_version`, `prompt_id`, `prompt_version`, `prompt_fingerprint`, `provider`, `model_name`, `model_snapshot` |

`episode_hash` covers the summaries and their attribution — not the identifier
and not the timestamp — so two runs that produced the same episode are
recognisable as such. A timestamp alone would not show that.

Three things are recorded *about* an attempt rather than *from* it:

- the action summary records the artifact's shape (filename, line count, hash
  prefix), not its source — a stored solution would be a template for the next
  attempt at the same family, which is a different experiment;
- the outcome summary records counts and statuses, never captured output — a
  traceback from a hidden test quotes that test;
- `error_class` comes from the sandbox's own classification, or from an
  exception name drawn from a fixed allow-list of builtins. Nothing is invented:
  an unrecognised exception name is reported as the generic family.

### Embedding model

`all-MiniLM-L6-v2`, 384 dimensions, computed **locally**. No embedding API is
called, from any module.

| Backend | Used when | Notes |
|---|---|---|
| `sentence-transformers` | Installed | Preferred; same weights |
| ChromaDB's bundled ONNX build | Otherwise | The lighter dependency: `onnxruntime`, no torch |
| `HashingEmbedder` (`devagent-hashing-v1`) | Explicitly pinned, or `auto` with neither above available | Deterministic feature hashing; what the offline test suite uses |

The MiniLM weights are fetched once and then cached on disk, so the *first*
construction on a clean machine needs network access even though inference never
does. That is why the tests pin the hashing embedder instead — no test may
require the network. The hashing embedder is **not** a semantic model; it scores
lexical overlap, it names itself accordingly, and the resolved model name is
written onto every retrieval record so a fallback is visible in the data rather
than assumed away. A pinned backend that is unavailable raises rather than
substituting another model.

### Vector store

ChromaDB, local files only, telemetry off, no server. Chroma is asked for vector
similarity and metadata filtering and nothing else — it never embeds anything,
because the embedding model is a controlled variable that lives in
`devagent/memory/embeddings.py`. Cosine distance is requested explicitly
(`hnsw:space`), so `similarity = 1 - distance` is exact rather than a guess
about a default.

An exact `InMemoryEpisodeStore` implements the same protocol and the same
metadata schema. Both are exercised by the same tests, and one test asserts that
they return the same ranking and the same corpus fingerprint for the same input
— which is what makes the fast store usable as a stand-in for the real one.

Filterable metadata is an explicit list (`role`, `task_id`, `task_family_id`,
`task_type`, `language`, `split`, `success`, `error_class`, `episode_hash`,
embedding identity, `schema_version`). Keeping it explicit is what makes a scope
filter reviewable by eye.

### The frozen-store protocol

Every evaluated item must see the *same* corpus, or the items are not comparable
with each other and the conditions are not comparable at all.

1. build warm-up episodes;
2. index them (`MemoryCorpus.add`);
3. **freeze** the store, taking a `StoreSnapshot`;
4. evaluate held-out items against the frozen store;
5. record the store version and the frozen flag on every retrieval.

After the freeze a write raises `FrozenStoreError` unless writes were explicitly
allowed for a deliberately online experiment. Retrieval *refuses* to run against
an unfrozen store by default. A snapshot fingerprints the sorted episode ids, so
two runs claiming the same store version can be shown to have used the same
corpus rather than merely asserted to.

Evaluation items are held out: `MemoryCorpus` raises `HoldoutViolationError`
rather than indexing an episode about a task that is going to be evaluated, or
an episode marked as evaluation-split. Retrieval additionally excludes the
querying task's own id. Retrieving your own recorded answer measures
memorisation of that answer, not the effect of retrieval scope.

### Retrieval scopes

| Condition | Scope | Eligible episodes |
|---|---|---|
| **S0** | `NONE` | None. No embedding is computed and the store is not touched; `memory_context` is `None` |
| **S1** | `OWN_ROLE` | Only episodes recorded by the requesting agent's own role |
| **S2** | `ALL_ROLES` | Episodes from every role |
| **S3** | `OTHER_ROLES` | Only episodes from roles other than the requesting one |

S1 and S3 partition S2 exactly, which is asserted for every role.

### Why scope is the only experimental variable

There is **one** retrieval implementation. The scope changes which episodes are
eligible and touches nothing else:

| Held constant across S0–S3 | Varies |
|---|---|
| embedding model and dimension, vector store and its version, corpus snapshot, query text, `k`, similarity metric, threshold, ordering rule, abstention rule, context formatting, agent, system prompt, provider, model, temperature, `max_tokens`, task, task order | the metadata filter on `role` |

No reranking, no LLM-based relevance rewriting, no adaptive `k`, no adaptive
threshold, no scope-specific tuning. Each of those would make "scope" a bundle
of changes rather than one, and the secondary research question — which source
roles help which target tasks — would have nothing clean to attribute an effect
to. `MemoryConfig.differs_only_by_scope()` is that claim as an executable check,
and the tests in `test_memory_controls.py` are the evidence: they assert that
the query text, `k`, threshold, metric, embedding model and store identity are
byte-identical between conditions, that the only differing metadata key is the
eligible-role list, and that two prompts built under different scopes are
identical outside the fenced context block.

The eligibility filter is applied **twice**: once as a store-side `where`
clause, and once as an assertion over what came back. The second is not
redundant — it is the check that the manipulated variable actually held, and an
ineligible hit raises `ScopeViolationError` rather than being logged.

### What a retrieval records

`RetrievalResult` carries its own parameters, so a run's retrieval behaviour is
reproducible from its logs alone: `query`, `scope`, `requested_role`, matches
with `score`/`rank`/`distance` and their eligibility attributes,
`candidate_count`, `returned_count`, `abstained`, `latency_ms`,
`embedding_model`, `embedding_dim`, `store_backend`, `store_version`,
`collection`, `store_frozen`, `top_k`, `similarity_threshold`,
`similarity_metric`, and the eligible-role list.

Derived without fabrication: `role_composition` (which roles contributed) and
`family_match_count` (hits from the query's own task family). The latter is the
one relevance signal that exists without hand-labelling, and it is **not** called
precision, because it is not one. No precision is computed anywhere in this
milestone; no relevance labels are invented.

Abstention is a result, not an error. Under a threshold policy an unfamiliar
task is *supposed* to retrieve nothing, and the record still shows how many
candidates were considered — which is what makes an abstention rate measurable
rather than an absence of data.

### Harmful and rescued items

`ScopedOutcome` is one item under one condition, with the **resolved** config
copied onto it (a settings file that has since been edited cannot describe what
ran). `compare_outcomes` pairs a baseline with a memory condition and labels the
pair:

| Baseline (S0) | Memory condition | Label |
|---|---|---|
| pass | fail | `HARMFUL` |
| fail | pass | `RESCUED` |
| pass | pass | `UNCHANGED_PASS` |
| fail | fail | `UNCHANGED_FAIL` |

Pairing only. No rates, no aggregates, no significance — those belong to the
experiment milestone, and computing them here would invite reporting numbers
from a corpus built to test the plumbing.

### Memory reaches an agent only as `memory_context`

```python
bundle = pipeline.context_for(task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.ALL_ROLES)
request = agent.build_request(task.to_task_item(), run_id=run_id, memory_context=bundle.context)
response = agent.run(request)
```

Agents never query ChromaDB, never create embeddings, never select a scope,
never modify memory and never decide what to retrieve. This is asserted
structurally, not just behaviourally: a test parses every module under
`devagent/agents/` and fails if any of them imports `devagent.memory`,
`chromadb` or `sentence_transformers`, or calls `retrieve`/`embed_*`/`query`;
another asserts that nothing under `devagent/memory/` imports an agent.

`MemoryPipeline.build_request` routes retrieved context through the Milestone 4
leakage choke point, so an episode that somehow carried evaluator material is
stopped at the same audited door as a hand-written prompt — a test poisons the
store directly and asserts that the request raises rather than reaching a
provider.

**S0 is the same pipeline with nothing to inject**, not a second agent and not a
second prompt path. A test asserts the S0 prompt is byte-identical to one built
without the memory subsystem at all. `context` is `None` under S0 and an empty
list when retrieval ran and abstained — the same prompt, a different fact about
the run.

### Limitations

- **The corpus is small and synthetic in the tests.** These tests prove the
  mechanism behaves as specified; they say nothing about whether cross-role
  memory helps. That is the experiment's question, and it has not been run.
- **The offline embedder is lexical.** Results computed with
  `devagent-hashing-v1` measure lexical overlap. Any reported experiment must
  pin `embedding_backend="minilm"`; the model name on every record is what makes
  a violation of that visible.
- **`family_match_count` is a proxy, not relevance.** Two episodes in one family
  may be unrelated in the way that matters.
- **The freeze is a session property, not a file property.** A reopened
  persistent store is unfrozen until it is frozen again, deliberately.
- **Episode summaries are structural.** They record what happened, not the
  reasoning that produced it, so retrieval can carry a pattern of outcomes but
  not a worked solution.
- **No experiment orchestration exists.** There is no condition matrix, no run
  loop and no analysis: Milestone 5 builds the apparatus, not the study.

---

## The pilot experiment

Milestone 6 runs the ablation the platform was built for, at pilot scale, and
writes the evidence in a form a paper can be checked against. **These are
preliminary results**: one seed, one model, one fixed item order, 24 held-out
items in pilot-02, descriptive statistics only.

### What the pilot compares

| Condition | Scope | Memory the agent receives |
|---|---|---|
| **S0** | `NONE` | `memory_context = None`; nothing is embedded and the store is never queried |
| **S1** | `OWN_ROLE` | Episodes recorded by the requesting agent's own role |
| **S2** | `ALL_ROLES` | Episodes from every role |

Across two task classes — **code generation** (write the module, score it
against evaluator-only tests) and **debugging** (repair a mutated module, score
it before *and* after) — for a 3 x 2 matrix of six cells.

### The task set

46 small Python problems: 16 warm-up and **30 held out**, split 15/15 between
the two task classes across eight families. Every problem carries a reference
implementation, one public example case and two to three evaluator-only cases;
the test files are *rendered* from those cases, so a visible and a hidden test
cannot drift apart in shape.

A debugging item's buggy source is produced by applying one deterministic
mutation operator (Milestone 4) to a seed implementation, and the mutant is
**screened**: it is used only when the visible suite fails on it — so the
failure evidence handed to the agent is public — *and* the full suite fails on
it, so the repair can be scored. The seed itself is recorded by hash and never
attached to the task as a reference solution: a program one operator away from
the reference cannot be scanned against it, and a guard that fires on every
well-formed item is a guard someone will switch off.

### The protocol

    A. run the 16 warm-up items with no memory, recording an episode from each
    B. index those episodes
    C. freeze the store and take its snapshot
    D. check the preconditions, then run all 30 held-out items under S0, S1, S2
    E. write nothing back to the frozen store

Every held-out item under every condition retrieves from the same frozen
snapshot, whose identity is recorded on every row.

### What stops a run

The pilot **refuses to start** — it does not warn and continue — unless:

- the embedding backend is pinned to `minilm` and the live embedder really is a
  local `all-MiniLM-L6-v2` build of the right dimension;
- the store is frozen and non-empty;
- no held-out task has an episode in the corpus;
- provider, model, model snapshot and every prompt fingerprint are resolved;
- the manifest has a content hash and the recorded item order covers it.

Each of those guards something that, if wrong, still produces a complete
results directory. Every failing check is reported at once, not one per run.

### Failures are recorded as failures

| Status | Meaning | Counts toward a success rate? |
|---|---|---|
| `completed` | The item ran and was scored | Yes |
| `provider_failure` | The provider call failed after bounded retries | No |
| `infrastructure_failure` | The sandbox or harness could not evaluate the answer | No |

The boundary between the last two and a plain task failure is drawn narrowly on
purpose. A module that will not import, a syntax error, a hang, a run that
exhausts its memory: all of those are caused by the candidate, and all are
scored as failures. Only a missing interpreter, a sandbox error or a suite that
collected no tests count as infrastructure — the platform's fault, not the
answer's. Drawing that line the other way would quietly inflate every success
rate in the results, so a test pins it.

Nothing is ever back-filled. A cell with fewer items than planned reports its
true count and appears in `matrix.partial_cells`.

### What a run writes

    experiments/<experiment-id>/
    ├── config.json              resolved configuration, written before execution
    ├── warmup.jsonl             one row per warm-up item
    ├── items.jsonl              one row per (held-out item x condition)
    ├── matrix.json              the 3 x 2 condition matrix with true counts
    ├── aggregate.json           descriptive metrics per condition
    ├── tables.json              Tables 1-4 as data
    ├── chart_success_rate.json  bar-chart series, denominators included
    ├── summary.json             run-level summary and output paths
    └── store/                   the frozen ChromaDB corpus

Each row records the experiment and run ids, the item, its family and task type,
the role, the condition, the outcome (plus before/after states for a repair),
what was retrieved (counts, similarities, ranks, role composition, family
matches, latency, abstention), the provider, model, snapshot and prompt
fingerprint, the embedding model and store version, token usage, LLM and
execution latency, and whether the completion came from the cache.

### What the metrics deliberately are not

Counts, rates over stated denominators, means and medians. No significance
tests, no confidence intervals, no effect sizes — a pilot this size cannot
support them, and computing them here would make reporting them too easy. Two
rules are enforced in code rather than stated:

- **a rate with no denominator is `null`, not zero**, so a cell that never ran
  cannot be read as a cell that always failed;
- **only completed items enter a rate**, in both the numerator and the
  denominator.

Cost is reported in tokens. A USD figure appears only when both pricing rates
are configured; DevAgent ships no price table, so a cost number is measured or
absent.

Harmful and rescued items are identified per item, by pairing an item's S0
outcome with its outcome under a memory condition (`harmful`: passed without
memory, failed with it; `rescued`: the reverse). Pairing only — no aggregate
claim, and no causal reading beyond the controlled comparison.

### Pilot-01: the ceiling-effect exploratory run

`experiments/pilot-01`, run against `gemini-3.1-flash-lite` on 2026-09-08.
**Retained unmodified and never pooled with pilot-02** -- its artifacts are
hash-locked in `experiments/pilot-01.lock.json` and a test fails if any of them
changes.
All six cells completed in full: **15/15 items each, 90 evaluated rows, 0
provider failures, 0 infrastructure failures.**

| Condition | Code generation | Debugging | Mean retrieved | Mean top similarity | Input tokens |
|---|---|---|---|---|---|
| S0 | 15/15 (1.00) | 15/15 (1.00) | 0.0 | — | 19,690 |
| S1 | 15/15 (1.00) | 15/15 (1.00) | 3.0 of 7 candidates | 0.675 | 30,421 |
| S2 | 15/15 (1.00) | 15/15 (1.00) | 3.0 of 14 candidates | 0.692 | 30,419 |

Rescued: 0. Harmful: 0. Unchanged: 60 of 60 pairs.

**The headline result is a ceiling effect, not an effect of memory.** The model
solved every held-out item under every condition, including all 15 repairs
(each of which genuinely failed first: `reproduced_failure` is 15/15). With no
variance in the outcome there is nothing for retrieval scope to move, in either
direction, and these success rates say nothing whatsoever about the research
question. What the run does establish is that the apparatus produces real,
complete, auditable measurements end to end.

Three secondary observations, all descriptive:

- **Retrieval behaved as designed.** S1 drew on 7 own-role candidates and S2 on
  all 14, both returning `k=3` with no abstentions; S2's mean top similarity was
  marginally higher (0.692 vs 0.675) and it pulled more own-role episodes
  (56 vs 45 across 30 queries) — the eligibility rule is visible in the data.
- **Memory costs tokens.** Injecting three episodes raised mean input tokens
  from 656 to 1,014 per call, roughly +55%, for no measured benefit on this
  item set.
- **The S2 latency column is not comparable.** 17 of its 30 calls were served
  from the local cache, because for those items S1 and S2 retrieved identical
  episodes and produced byte-identical prompts. That is itself evidence the two
  conditions differ only where eligibility differs — but it makes S2's mean
  latency (2,025 ms) an artefact of caching, not a speed-up.

The item set had to be made harder before anything could be measured. The
pilot-01 task set was **not** re-tuned after seeing these results, and no item
was kept or dropped on an observed outcome; a second run was built instead, on
a new set screened by criteria written in advance.

### Pilot-02: the difficulty-controlled preliminary run

Pilot-02 exists because pilot-01 could not answer the question, and it is built
so that the fix cannot become a second problem. The task set is new
(`pilot-2026-09-08-v2`, 36 problems: 12 warm-up plus 24 held out, balanced 12/12
across the two task types over six families), and every item was screened
against criteria fixed **before any problem was written and before any model
call**.

**The difficulty criteria** (`devagent.experiment.difficulty`, protocol
`difficulty-2026-09-08-v1.1`). A code-generation candidate qualifies only if all
six hold:

| Criterion | Check |
|---|---|
| Interacting definitions | ≥2 top-level definitions, one calling another (or a class of ≥2 methods) |
| Substantial implementation | ≥12 non-blank lines |
| Branching | ≥4 branch points (`if`, loop, `except`, boolean operator) |
| Data structure | uses a dict, set or class — literal *or* constructor |
| Evaluator cases | ≥4 hidden cases, including ≥1 boundary and ≥1 invalid-input case |
| Validates input | raises or handles exceptions |

plus: the reference implementation passes its own suite. A debugging seed must
meet all of those, and its injected fault must be **observable** (the visible
suite fails), **scoreable** (the full suite fails) and **partial** (at least one
test still passes, so the repair is localisation rather than rewriting).

**Outcome-blind construction, in this order:** write the criteria → write
candidates → validate every reference against its own tests → screen against the
criteria → select and validate the mutants → freeze the manifest and record its
hash → *only then* call a model. Four candidates were rewritten during
construction because the screen rejected them; none was touched after any model
outcome, because no model had run. A test asserts the screening module never
imports a result type, and `build_manifest(screen_difficulty=True)` refuses any
candidate that does not qualify — pilot-01's one-line exercises are rejected by
it, which is the regression test for the bar being real.

**Scope contrast.** S1 and S2 differ in which episodes are *eligible*, not
necessarily in which are *returned*: when own-role episodes already out-rank
everything else, both conditions retrieve the same list and send an identical
prompt (17 of pilot-01's S2 calls were cache hits for exactly this reason).
Every row therefore records `retrieved_episode_ids` in rank order, and
`scope_contrast` says whether that retrieval differed from the earlier memory
condition for the same item — measured from the recorded ids, never inferred
from the condition's name. Ranking counts: the same episodes in a different
order are a different context block. The aggregate reports how many items were
compared, how many differed, the contrast rate and the mean shared-episode
count.

**Quota discipline.** The campaign counts its calls before making any: one per
item per condition, plus one per warm-up item — 12 + 24×3 = 84 for pilot-02 —
and refuses to start if that exceeds `--call-budget`. Caching stays on;
identical requests are reused legitimately and every row records its cache
state.

**Model freezing.** The model is chosen and recorded before execution, on every
row and in `config.json`. Pilot-02 runs on `gemini-3.1-flash-lite`: the
configured default `gemini-3.8-flash` has a 20-requests-per-day free-tier quota
on this account and cannot serve an 84-call campaign. That is a deliberate,
logged choice, not a silent substitution.

### What pilot-02 found

`experiments/pilot-02`, run against `gemini-3.1-flash-lite` on 2026-09-08.
All six cells completed in full: **12/12 items each, 72 evaluated rows, 0
provider failures, 0 infrastructure failures**, 84 model calls against a budget
of 120.

| Condition | Code generation | Debugging | Mean retrieved | Mean top similarity | Input tokens |
|---|---|---|---|---|---|
| S0 | 7/12 (0.58) | 12/12 (1.00) | 0.0 | — | 22,576 |
| S1 | 7/12 (0.58) | 12/12 (1.00) | 3.0 of 6 candidates | 0.610 | 35,231 |
| S2 | 7/12 (0.58) | 11/12 (0.92) | 3.0 of 12 candidates | 0.627 | 35,292 |

Rescued: 0. Harmful: 1 (`db2-eval-12`, which passed under S0 and failed under
S2). Unchanged: 47 of 48 pairs.

**Scope contrast: 17 of 24 items (0.71) retrieved a different episode set under
S2 than under S1**, sharing on average 2.25 of 3 episodes. On the other 7 items
the two conditions were identical — same episodes, same order, same prompt —
and 7 of the S2 calls were served from cache for exactly that reason. Any
S1-versus-S2 reading applies to the 17 contrasting items, not to all 24.

**The code-generation half is no longer at a ceiling.** 7 of 12 succeeded, and
the same five items failed under all three conditions. The debugging half still
is: 12/12 under S0 and S1, and the one S2 failure is the single outcome change
in the whole run. So the harder task set fixed the ceiling for one task type and
not for the other.

**What this does not show.** With 24 items, one seed, one model and one prompt
version, a single harmful item and identical success rates across conditions
are entirely compatible with noise. Nothing here supports a claim that
retrieval scope helps, hurts, or does nothing; the run establishes that the
apparatus produces discriminating measurements on a difficulty-screened set,
which is what a pilot is for. Retrieval did behave as designed — S2 drew on
twice the candidate pool, scored marginally higher similarity (0.627 vs 0.610)
and found more same-family episodes (1.46 vs 0.92 per query) — and memory cost
roughly 56% more input tokens (22.6k → 35.2k) for no measured benefit on this
item set.

### Running it

```bash
python scripts/run_pilot.py --experiment-id pilot-03            # the real thing (v2 set)
python scripts/run_pilot.py --task-set v1 --experiment-id x     # pilot-01's original set
python scripts/run_pilot.py --dry-run                           # 2 items, to rehearse
python scripts/run_pilot.py --conditions S0 S1 --task-types debugging
python scripts/run_pilot.py --pace-seconds 5                    # stay inside a rate limit
```

This script — alone among the scripts — **makes real provider calls** and costs
tokens for both the warm-up and the evaluation phase. It reads the credential
through the gateway, never prints it, and never writes it into an output file.
`--pace-seconds` waits *between* items, so no measured latency includes it and
neither the item order nor what any item sees is affected.

### Limitations of the pilot

- **Pilot-01 hit a ceiling** and is retained only as a record of the apparatus
  working end to end. Its numbers answer nothing about retrieval scope and are
  never pooled with pilot-02's.
- **Pilot-02's debugging half is still at a ceiling.** 12/12 under S0 and S1.
  The single-operator mutants are localisable enough that this model repairs
  them regardless of memory; a harder fault model — several interacting
  mutations, or faults in code the debugger must first understand — is needed
  before debugging can discriminate.
- **S1 and S2 coincided on 7 of 24 items.** Their prompts were identical there,
  so the effective cross-role treatment covered 17 items, not 24. The contrast
  rate must be reported with any comparison between them.
- **Difficulty is structural, not predicted.** The criteria measure what a task
  requires, not what a model would do with it — which is what keeps selection
  outcome-blind, but also means a screened task set can still turn out easy for
  a given model. If that happens the answer is another round of the protocol
  with a higher bar, never a re-selection of these items.
- **Preliminary, and small.** 24 held-out items in pilot-02, one seed, one
  model, one prompt version. Differences between conditions at this scale are
  compatible with noise; the pilot exists to show the apparatus produces real,
  auditable measurements, not to answer the research question.
- **Two roles, not three.** There is no Test Generator agent, so cross-role
  memory means code-generator and debugger episodes only. The episode schema and
  retrieval already distinguish the third role.
- **The model is what the account could actually run.** The configured default
  is `gemini-3.8-flash`; the recorded run used a different Gemini model because
  the free-tier quota for the default is 20 requests per day and the pilot needs
  over a hundred. The model that ran is recorded in `config.json` and on every
  row — a deliberate, logged choice, not a silent substitution.
- **Small problems.** Short library functions with boundary cases, not
  repository-scale work.
- **One mutation per debugging item**, chosen deterministically as the first
  mutant both suites detect.
- **Cache reuse is possible, and it happened.** Identical requests are served
  from the local cache; 17 of the recorded S2 calls were, because S1 and S2 had
  retrieved the same episodes for those items. Every row records its cache
  state, and any latency comparison has to account for it.

---

## Usage at this milestone

```python
from devagent import LLMGateway, configure_logging, get_settings, new_run_id

settings = get_settings()                 # raises a named error if unconfigured
run_id = new_run_id()
configure_logging(run_id=run_id, level=settings.log_level, run_dir=settings.run_dir)

gateway = LLMGateway(settings)
response = gateway.complete(
    "Write a Python function that reverses a linked list.",
    system="You are a code generator. Return only code.",
    run_id=run_id,
)   # -> Gemini by default; the call site names no provider

print(response.text)
print(response.model_snapshot, response.usage.total_tokens, response.cost_usd)
print(gateway.last_record.model_dump_json(indent=2))   # the observability row
```

Structured logging and run identifiers work exactly as in Milestone 1:

```python
from devagent import get_logger
get_logger(__name__).info("run.started", provider=settings.provider)
```

---

## Running the offline tests

From the repository root:

```bash
pytest -q
```

The suite runs entirely offline. A fixture blocks socket creation, so a test
that attempts a network call fails; every provider call goes through a test
double in `backend/tests/fakes.py`. The execution tests really do launch local
subprocesses — that is the point of them — which is not network access.
Security tests use harmless markers (file creation, environment dumps) rather
than destructive payloads. Test doubles are never shipped inside
`devagent/`, and a test asserts the provider registry contains only real
providers.

The memory tests are offline too. They pin the deterministic hashing embedder
rather than MiniLM — the MiniLM weights must be fetched once before they are on
disk — and they exercise the ChromaDB store against temporary directories. The
store tests `importorskip` ChromaDB, so the suite still runs without the
optional `memory` extra installed.

---

## Running the optional real-provider smoke test

This is the only code path that contacts a provider. **It costs a real API
call**, and it is never executed by pytest — the suite collects `backend/tests`
only, and this script lives outside it.

It runs against whichever provider is configured — Gemini by default.

```bash
cp .env.example .env          # then set a real DEVAGENT_PROVIDER_API_KEY
python scripts/smoke_llm.py
```

Useful flags:

```bash
python scripts/smoke_llm.py --prompt "Reverse a linked list in Python."
python scripts/smoke_llm.py --no-cache        # force a real provider round-trip
python scripts/smoke_llm.py --json            # print the call record only
python scripts/smoke_llm.py --log-prompts     # include prompt text in the log
python scripts/smoke_llm.py --model gemini-3.5-flash --temperature 1.0
```

It prints the completion, token usage, latency, cost and the full structured
call record, and writes JSON logs to `runs/<run_id>/log.jsonl`. Exit status is
0 on success and 1 on a configuration or provider failure.

### Agent + router smoke test

`scripts/smoke_agent.py` exercises the whole Milestone 3 path — router, agent,
prompt, gateway, provider, extraction — and prints the structured result an
experiment would record.

```bash
# Code generation
python scripts/smoke_agent.py --title "Reverse a linked list" \
    --description "Write reverse_list(head) returning the new head."

# Debugging: source + failure evidence routes to the debugger
python scripts/smoke_agent.py --title "Sum a list" \
    --description "total(xs) must return the sum of xs." \
    --source-code "def total(xs):
    return 0" \
    --failure-output "AssertionError: assert 0 == 6"

# Show the routing decision and both prompts without calling the API
python scripts/smoke_agent.py --dry-run
```

`--dry-run` makes no API call, so it is free and safe to run while iterating on
prompts. `--context` (repeatable) injects a snippet through the same input that
retrieved memory will use later.


### Sandbox + evaluation smoke test

`scripts/smoke_sandbox.py` is the Milestone 4 manual demonstration. Unlike the
other two it needs **no API key and no network** — it is local execution and
deterministic evaluation only. It is never executed by pytest.

```bash
python scripts/smoke_sandbox.py
python scripts/smoke_sandbox.py --json           # full result payloads
python scripts/smoke_sandbox.py --timeout 5      # tighter wall-clock limit
python scripts/smoke_sandbox.py --keep-workspace # leave the temp dirs for inspection
```

It creates a temporary Python artifact, executes it through the sandbox, shows
how a failing program is classified, runs a pytest suite against the artifact,
then injects a deterministic mutant and scores its repair — printing the
structured `ExecutionResult`, `TestRunResult`, `MutationEvaluation` and
`DebuggingEvaluation` an experiment would record, along with the sandbox's own
list of what it does not isolate. Exit status is 0 when every stage behaves as
expected.

### Memory + retrieval-scope smoke test

`scripts/smoke_memory.py` is the Milestone 5 manual demonstration. Like the
sandbox one it needs **no API key and no network**, and it is never executed by
pytest.

```bash
python scripts/smoke_memory.py
python scripts/smoke_memory.py --chroma          # persist to a temporary ChromaDB store
python scripts/smoke_memory.py --minilm          # use all-MiniLM-L6-v2 (weights cached on first run)
python scripts/smoke_memory.py --json            # the raw record
python scripts/smoke_memory.py --top-k 5 --threshold 0.2
```

It builds a small corpus of warm-up episodes spanning all three roles and two
task families, indexes and freezes it, holds out an evaluation task, then runs
the *same* query under S0, S1, S2 and S3 — printing for each condition the
retrieved episode ids, their roles, similarity scores, ranks, candidate counts,
family matches, latency and abstention, followed by the exact `memory_context`
an agent would receive under S2. Exit status is 0 when the scopes behave as
specified (S0 injects nothing, S1 returns own-role only, S3 excludes the own
role).

### The pilot experiment (real API calls)

`scripts/run_pilot.py` is not a smoke test — it is the experiment. See
[The pilot experiment](#the-pilot-experiment) above for what it runs, what it
refuses to run, and what it writes.

---

## Documentation

- [`docs/DECISIONS.md`](docs/DECISIONS.md) — dated architectural decision log,
  starting with why configuration, logging, run IDs and schemas are established
  before any agent, memory or LLM code, and including the Milestone 4 entries on
  the execution sandbox's honest isolation boundary and the public /
  evaluation-only material split, and the Milestone 5 entries on why retrieval
  scope is the only manipulated variable, why the corpus is frozen, and why the
  episode summary is deterministic rather than model-written, and the Milestone 6
  entries on why the pilot refuses to degrade, where the line between a task
  failure and an infrastructure failure is drawn, and why the metrics stop at
  description.
