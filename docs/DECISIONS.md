# Design Decisions

A living record of the architectural decisions taken on DevAgent. Each entry is
dated, states the decision, the reasoning behind it, and the consequences that
later work has to live with. Entries are append-only: if a decision is
reversed, add a new entry that supersedes the old one rather than editing it.

---

## 2026-09-07 — Establish configuration, logging, run IDs and shared schemas before any LLM, agent or memory code

**Status:** Accepted
**Milestone:** M1 — Repository Foundation, Configuration, Test Harness

### Context

DevAgent is a multi-agent platform whose value depends on claims about agent
behaviour: that memory improves results, that a debugger agent recovers from
failures, that one configuration outperforms another. Those are empirical
claims, and an empirical claim is only as good as the evidence trail behind it.

The tempting order of work is to build an agent first, because an agent is the
visible part of the system. That order has a predictable failure mode. Agent
code written before there is a settings object reads `os.environ` inline and
hardcodes a model name. Agent code written before there is structured logging
prints prose that cannot be aggregated. Agent code written before there is a
shared `Episode` type defines its own, and the memory module later defines a
second, incompatible one. By the time the platform is large enough to evaluate,
the results cannot be reproduced or even compared across runs, and the fix is a
rewrite rather than an addition.

### Decision

Milestone 1 implements only the substrate, and implements it completely:

1. **Typed configuration** (`devagent/config.py`) — a single `Settings` object
   is the one place that reads the environment. Every tunable that affects
   results (model snapshot, temperature, `top_k`, similarity threshold, memory
   budgets) is declared here with a type and a validated range.
2. **Structured JSON logging** (`devagent/logging_setup.py`) — every record is
   one JSON object carrying `run_id`, `timestamp`, `module` and `event`, plus
   arbitrary caller-supplied fields. Logs are machine-analysable from the first
   line of application code written, not retrofitted.
3. **Run identifiers** (`devagent/utils/ids.py`) — a sortable, unique,
   filesystem-safe id that names `runs/<run_id>/` and stamps every log record,
   giving one correlation key across artifacts.
4. **Shared schemas** (`devagent/schemas.py`) — `TaskItem`, `AgentRequest`,
   `AgentResponse`, `ExecutionResult`, `Episode`, `RetrievalResult` and
   `RunConfig` are declared as contracts, with no behaviour attached.

No LLM client, agent, vector store, API or UI is implemented at this milestone.

### Reasoning

- **Reproducibility is a property of the substrate, not of the agent.** A run
  can only be reproduced if the exact configuration that produced it was
  captured. `RunConfig` exists so that `runs/<run_id>/` is self-describing, and
  `model_snapshot` is separate from `model_name` because providers rotate what
  an alias points at — a result attributed to a moving alias is not attributable
  at all.
- **Contracts first prevents the duplicate-type problem.** Declaring `Episode`
  and `ExecutionResult` once, before any consumer exists, means the memory
  module and the execution module are written against the same shape. This is
  cheap now and expensive later; JSON already written to disk under a divergent
  shape cannot be retroactively harmonised.
- **All three agent roles are defined now, though only two will ship first.**
  `AgentRole` includes `test_generator` alongside `code_generator` and
  `debugger`. The enum is serialised into every stored episode, so widening it
  later would split the corpus into pre- and post-change halves.
- **Configuration failures must be loud and named.** A missing credential
  surfaces as `MissingConfigurationError` naming the field and the environment
  variable to set, not as a `KeyError` at the first provider call, and not as an
  authentication failure minutes into a run. Placeholder values copied verbatim
  from `.env.example` are rejected for the same reason: an unfilled template is
  an unconfigured system, and it should say so.
- **Configuration is resolved lazily.** Importing `devagent` must not require
  credentials, so tooling, linters and the test suite work on a clean checkout.
- **Tests are written alongside, not after.** The suite is offline by
  construction: a fixture blocks socket creation, so a test that reaches the
  network fails rather than passing slowly and flakily.

### Consequences

- Later milestones extend `schemas.py` rather than declaring their own types.
  A second definition of `Episode` or `ExecutionResult` is a defect.
- Every new tunable is added to `Settings` and to `.env.example`; a test asserts
  the two stay in sync.
- Application code logs through `get_logger(__name__)` with an event name and
  structured fields, never with formatted prose.
- Secrets live only in the environment. `.env` is git-ignored, `RunConfig`
  carries no credential, and `Settings.redacted()` is the only supported way to
  serialise settings.
- The cost is that Milestone 1 produces no user-visible behaviour. This is
  accepted deliberately: the milestone's deliverable is that the next one can be
  built and measured.

---

## 2026-09-07 — A provider-agnostic LLM gateway owns retry, fallback, caching and observability

**Status:** Accepted
**Milestone:** M2 — LLM Gateway, Observability, Cache

### Context

The research question is empirical:

> How does episodic-memory retrieval scope — own-role versus cross-role — in a
> multi-agent software-development assistant affect task performance, retrieval
> quality, and inference cost across code generation, debugging, and
> test-generation tasks?

Two of the three dependent variables are properties of the model call, not of
the agents: **inference cost** is measured in tokens and dollars, and
**performance** is only comparable across conditions if the model, its version,
and its sampling parameters were identical. That makes the layer between the
agents and the provider a measurement instrument, not plumbing.

Written the obvious way — each agent instantiating a provider client — that
instrument does not exist. Token accounting is scattered across three agents
and normalised three ways. A retry inside one agent inflates its cost against
another. Nothing records which model version ran. Swapping providers to check
that a finding is not an artefact of one vendor means editing agent code.

### Decision

All model access goes through a single `LLMGateway`, and no module outside
`devagent/llm/providers/` imports a vendor SDK.

1. **Abstraction.** Agents speak `LLMRequest` / `LLMResponse` (in `schemas.py`,
   with the other shared contracts) and the `LLMProvider` protocol. Provider
   identity — provider, model name, model snapshot — travels *on* both, rather
   than being hidden behind the abstraction.
2. **Adapter.** `AnthropicProvider` is the only vendor-aware module. It uses
   the official SDK, translates SDK exceptions into DevAgent's error taxonomy,
   and disables the SDK's own retry loop.
3. **Retry.** Bounded exponential backoff with jitter, for transient failures
   only, with an absolute attempt ceiling.
4. **Fallback.** An optional secondary provider, attempted only for failures a
   different provider could survive. Absent by default.
5. **Cache.** A deterministic local cache keyed on every output-affecting
   parameter.
6. **Observability.** Exactly one `LLMCallRecord` per invocation, success or
   failure, with secrets scrubbed and prompt text off by default.

### Reasoning

- **Two flags, not one, decide control flow.** Each error declares `retryable`
  *and* `allows_fallback`. Collapsing them would be wrong in both directions: an
  expired credential must not be retried against the same provider but is
  exactly what fallback is for, while a malformed request would be rejected
  identically by every provider, so failing it over only burns a second call.
- **The gateway owns retry, so the SDK must not.** `max_retries=0` is passed to
  the vendor client. A second, invisible retry loop would silently multiply the
  attempt count, the latency figure, and the token bill that the cost
  comparison depends on.
- **The cache key is a correctness mechanism, not an optimisation.** It is a
  SHA-256 over provider, model name, model snapshot, system prompt, user
  prompt, temperature, max tokens and stop sequences. The property it enforces
  is that a completion produced under one configuration can never be served for
  another — the failure mode that would quietly invalidate a whole experimental
  condition. Request ids, run ids and timestamps are deliberately *excluded*, so
  that re-running an experiment reuses entries instead of re-billing. A schema
  version is folded into the key so a change to the derivation ignores old
  entries rather than mis-serving them.
- **Cost is configured, never assumed.** There is no built-in price table.
  Prices change; a hardcoded one goes stale silently, and a stale figure in a
  published cost comparison is worse than no figure. Cost is reported only when
  both per-million rates are configured, and only from token counts the provider
  actually returned. Unreported usage yields `None`, never an estimate.
- **Model identity is recorded, not abstracted away.** `model_snapshot` is
  distinct from `model_name`, and `reported_model` captures what the provider
  echoed back. An experiment must be able to state which model produced a
  result even after the provider rotates an alias.
- **Temperature may not survive the wire, and that is recorded.** Several
  current Anthropic models reject sampling parameters with a 400. The adapter
  omits `temperature` for those models and reports `temperature_applied=false`,
  so a run cannot claim a temperature the model never used. The alternative —
  sending it and failing — would make the primary model unusable; silently
  dropping it would corrupt the record.
- **Prompt logging is off by default.** Prompts carry the source code under
  analysis. Enabling it is a deliberate act, and even then text is truncated and
  scrubbed.
- **Fake providers live in the test suite only.** No code path in the shipped
  package can return a fabricated completion; a test asserts the registry
  contains exactly the real providers.

### Consequences

- Adding a provider is one module plus one `register_provider` call. Agents do
  not change, and neither does the gateway.
- Adding a request parameter that can change model output means adding it to
  `CACHE_KEY_FIELDS` and bumping `CACHE_SCHEMA_VERSION`. Forgetting the first is
  a correctness bug, not a performance one.
- `LLMCallRecord` is the row later experiments aggregate for the cost axis of
  the study. Its shape is a contract; extend it rather than logging alongside it.
- The gateway is measured but unopinionated: it has no notion of an agent, a
  role, or a task. Those arrive in M3 and build on this interface.
- One real API call is reachable only through `scripts/smoke_llm.py`, outside
  the pytest suite.

### Not decided here

Streaming, tool use, prompt caching (the provider-side feature), batching, and
concurrency. None are needed to answer the research question, and each would add
surface to an instrument whose value is that it is simple enough to trust.

---

## 2026-09-07 — Gemini becomes the primary provider; Anthropic becomes an optional secondary

**Status:** Accepted
**Milestone:** M2 correction (supersedes the primary-provider choice in the M2 entry above, not its architecture)

### Context

The M2 entry chose Anthropic as the primary provider. We do not have an
Anthropic API key; we have Gemini API access. The study cannot run against a
provider we cannot call.

This is the first real test of the M2 claim that "adding a provider is one
module plus one `register_provider` call, and agents do not change, and neither
does the gateway." If switching the primary provider required touching the
gateway, the cache, the retry policy or the observability record, the
abstraction was decorative.

### Decision

Gemini (`GeminiProvider`, using the official `google-genai` SDK) is the primary
provider. Anthropic is retained as a registered secondary adapter, with its SDK
moved to an optional extra.

The switch touched: a new adapter module, one line in the registry, four
configuration defaults, one alias list, and documentation. `gateway.py`,
`cache.py`, `retry.py`, `pricing.py`, `redaction.py`, `errors.py` and
`schemas.py` were unchanged apart from two *generic* additions described below.

### Reasoning

- **The Interactions API, not `models.generate_content`.** Google's current
  text-generation documentation targets `client.interactions.create` for the
  Gemini 3 family. The adapter uses the documented current surface rather than
  the older generate-content path.
- **`gemini-3.8-flash` as the default model.** It is the newest stable Gemini 3
  model and Google describes it as "engineered for long-horizon software
  engineering, autonomous agents, and complex enterprise workflows" — the
  workload DevAgent's agents will run.
- **The default temperature changed from 0.2 to 1.0.** Google states that for
  *all* Gemini 3 models the temperature should stay at its default of 1.0, and
  that lowering it "may lead to unexpected behavior, such as looping or degraded
  performance, particularly in complex mathematical or reasoning tasks". Keeping
  0.2 would have silently degraded every future experiment. The default follows
  the primary provider's guidance.
- **A requested temperature is never clamped.** The standing rule is that an
  experiment parameter the caller set is sent as given. The adapter therefore
  sends any temperature unchanged and instead attaches an *advisory* when the
  value departs from the vendor's recommendation. Silently rewriting a
  parameter would make a run's recorded configuration a lie; refusing the call
  would make the recommended model unusable below 1.0. Reporting is the only
  option that keeps the record true.
- **`provider_advisory` is a generic channel, not a Gemini hook.** Any adapter
  may attach a short non-fatal note to `response.metadata`; the gateway logs it
  as `llm.provider.advisory` and stores it on the call record, without
  interpreting it. This is the one piece of generic code the switch added, and
  it is provider-neutral by construction.
- **Provider metadata now flows onto the call record.** The second generic
  addition: extras an adapter reports that have no typed field (interaction
  ids, Gemini's thought-token count, advisories) are carried in the record's
  `metadata` instead of being dropped. A new provider therefore never forces a
  schema change.
- **Gemini-only token counts do not colonise the shared fields.** Gemini reports
  a thought-token count and its own `total_tokens`. `TokenUsage.total_tokens`
  is defined as input + output, so the provider's total is recorded separately
  as `provider_total_tokens` rather than overwriting a field that means
  something else. Unreported counts stay `None`; nothing is estimated.
- **Two SDKs, two lazy imports.** Both adapters import their vendor package
  inside the call, so `import devagent` and the offline suite work with neither
  installed. `anthropic` moved to an optional extra so normal DevAgent startup
  requires no Anthropic package and no Anthropic key; the SDK-specific tests
  skip when it is absent, which is verified rather than assumed.
- **Provider-native key names.** `GEMINI_API_KEY` and `GOOGLE_API_KEY` join
  `ANTHROPIC_API_KEY` as accepted aliases, so a shell already configured for a
  vendor SDK works unchanged. `DEVAGENT_PROVIDER_API_KEY` still wins. The test
  suite strips all of them, so a developer's real key cannot leak into a test.

### Consequences

- `DEVAGENT_TEMPERATURE` now defaults to 1.0. A run that wants a lower value
  gets it, plus a logged advisory and a `provider_advisory` entry on its record.
- Anthropic users must install the optional extra: `pip install -e ".[anthropic]"`.
- The gateway test suite now mirrors production topology — Gemini primary,
  Anthropic as the cross-provider fallback — so fallback across *different*
  vendors is exercised rather than assumed.
- `LLMResponse.stop_reason` is not a normalised vocabulary. Gemini reports
  interaction statuses (`completed`, `incomplete`, `budget_exceeded`); Anthropic
  reports stop reasons (`end_turn`, `max_tokens`, `refusal`). Each is recorded
  verbatim. A normalised enum would need real traffic from both providers to
  define honestly, so it is deferred rather than guessed.

### Not decided here

Thinking-level configuration (`thinking_level`), which Gemini 3 exposes and
which materially affects both cost and quality, and `seed`, which Gemini
supports and which would give the study a determinism lever that temperature no
longer provides. Both are worth adding before the retrieval-scope experiments
run; neither is needed to make the gateway work.

---

## 2026-09-07 — A fixed multi-agent architecture: two agents behind a deterministic router

**Status:** Accepted
**Milestone:** M3 — Agent Abstraction, Code Generator, Debugger

### Context

The research question varies one thing:

> How does episodic-memory retrieval scope — own-role versus cross-role —
> affect task performance, retrieval quality, and inference cost?

The memory mechanism is **not** the claimed novelty. The contribution is a
controlled comparison of retrieval scope under an architecture that is held
constant. That framing puts an unusual demand on this milestone: everything
built here must be a *constant*, and every part of it that could drift between
experimental conditions must be recorded so that drift is detectable.

An architecture assembled without that constraint fails quietly. If prompts are
edited between runs, two conditions are not comparable and nothing says so. If
routing is a model call, a shift in results cannot be attributed to retrieval
scope rather than to the router choosing differently. If code extraction is
best-effort regex, a condition can look worse because parsing failed more often,
not because retrieval was worse.

### Decision

Three specialised roles were fixed in Milestone 1; two are implemented now,
behind a deterministic router, all reaching the model through the M2 gateway.

1. **`BaseAgent`** owns the whole pipeline — prompt assembly, the gateway call,
   extraction, result assembly, logging. A specialised agent supplies a role, a
   prompt id, and a way to render the user turn. Nothing else.
2. **`CodeGeneratorAgent`** and **`DebuggerAgent`**. Neither evaluates, scores,
   or executes anything.
3. **`Router`** — rule-based, no model call, priority-ordered, and every
   decision records the rule that produced it.
4. **Versioned prompts** with a content fingerprint, recorded on every response.
5. **Deterministic extraction** that reports *how* it found the code.

### Reasoning

- **The router is rule-based because it is a control, not a feature.** An
  LLM-based router would be a second varying component sitting between the
  independent variable and the measurement. Rules are auditable after the fact:
  `RoutingDecision` carries `rule` and `reason`, so a routing distribution can
  be checked against the data rather than re-derived by re-running the router.
- **Explicit declarations outrank inference.** `task.task_type` wins over tags,
  which win over failure evidence, which wins over prose. A benchmark that
  labels its tasks is never second-guessed by a keyword heuristic.
- **Failure evidence outranks prose, but only with material to repair.** Code
  plus a recorded failure is a repair job whatever the title says. Prose about a
  bug with *nothing supplied* is a fresh build — there is nothing to debug — and
  that branch records itself as `debug_text_without_material` rather than
  silently routing to a debugger that would receive an empty source section.
- **Prompts carry a fingerprint, not just a version.** The version string is
  maintained by hand and will eventually be forgotten during an edit. The hash
  cannot be. If the text changes and the version does not, the recorded
  fingerprints diverge and the mistake shows up in the data instead of
  invalidating a comparison invisibly.
- **Extraction is deterministic and self-reporting.** Every result names its
  `ExtractionStrategy` and flags `contract_violation`. The rate at which a model
  disobeys the output contract is itself an observation — possibly one that
  differs by retrieval scope — so it is measured rather than cleaned up. Nothing
  is ever invented: a prose-only completion yields no code and an explicit
  error, never a guessed fragment.
- **The memory-context contract is defined now; memory itself is not built.**
  `AgentRequest.context` (also readable and settable as `memory_context`) is the
  single point at which retrieved episodes will later enter an agent. It is
  *optional* — defaulting to `None`, so S0 is the plain default rather than a
  special path; *passive* — an agent has no store, retriever or embedder and
  never queries for context, it is handed in or absent; and *verbatim* —
  rendered into a delimited block of the user turn, with the system prompt left
  a fixed constant per version, never rewritten from memory. With empty context
  the prompt is byte-identical to one built before memory existed, which is what
  makes the no-memory condition a valid baseline rather than a differently-shaped
  prompt. A test asserts that equality.

  Deferring the store to a later milestone is the point, not an omission. The
  contribution is a controlled comparison of retrieval scope under a *fixed*
  architecture; building the architecture first and demonstrating that it runs
  identically with and without context is what fixes it. Had the store been
  written in the same milestone as the agents, there would be no moment at which
  the architecture was demonstrably constant, and any later agent-side edit made
  to accommodate retrieval would be confounded with the variable under study.
  When retrieval arrives, nothing under `devagent/agents/` needs to change.
- **Retrieved context is labelled as reference material, not instructions.**
  Episodes are prior model output; injecting them unlabelled invites the model
  to treat a past mistake as a directive.
- **An unroutable task type raises rather than defaulting.** `role_for_task_type`
  raises `UnknownTaskTypeError` for anything it cannot map. A silent fallback
  would file a result under a role that never produced it, and role is the label
  the entire study is organised by — a mislabelled row is worse than a failed
  run. The router validates its own default at construction, so a
  misconfiguration fails before a run starts rather than at the first
  unclassifiable task.
- **Every invocation logs its applied generation configuration.** An agent builds
  the `LLMRequest` explicitly instead of calling `gateway.complete`, so it can
  record the temperature and `max_tokens` that were actually sent, including
  values inherited from settings — the applied value, not the requested one, is
  what reproduces a result. A failed invocation logs the same attribution under
  `agent.request.failed` before the error propagates: a failure is still an
  observation. Token counts are logged only when the provider reported them;
  absent usage is `null`, never zero.
- **A provider failure raises; an unusable answer returns.** These are different
  events and the study needs to tell them apart: "the provider was down" is not
  "the model answered and the answer was unusable". The first propagates the
  gateway's typed `LLMError`; the second returns an `AgentResponse` with
  `code=None` and a populated `error`.
- **Agents are provider-independent by construction, and it is tested.** No
  module under `devagent/agents/` imports a vendor SDK or contains a provider
  name in executable code — asserted by parsing each module's AST rather than
  grepping, so documentation may explain the property while code may not violate
  it. Switching providers in the M2 correction required no agent change; this
  keeps it that way.

### Consequences

- Adding the test generator is one prompt, one subclass, one registry entry.
  Requesting it today raises `AgentNotAvailableError` naming the role — it is
  never silently substituted, which would corrupt an experiment's role labels.
- `AgentResponse` is the row an experiment aggregates. It pins role, task type,
  provider, model name, model snapshot, reported model, prompt id, prompt
  version, prompt fingerprint, tokens, cost, latency, and the extraction
  strategy. Extend it rather than recording alongside it.
- Changing a prompt means adding a new version, not editing text in place. The
  fingerprint makes an in-place edit detectable but not retroactively fixable.
- Agents make exactly one model call each. Multi-turn repair loops, self-
  critique, and retry-on-unusable-output are deliberately absent: each would add
  a variable that competes with retrieval scope for credit.

### Not decided here

Provider-side structured output (Gemini's response schema, Anthropic's
`output_config.format`) would make extraction exact rather than deterministic-
but-heuristic. It is the right long-term answer and needs a gateway capability
the M2 abstraction does not yet expose. Until then the prompt states the output
contract and extraction measures compliance with it.

---

## 2026-09-08 — A controlled local execution sandbox that states its own limits, not a "secure sandbox"

**Status:** Accepted
**Milestone:** M4 — Sandbox, Code Execution and Evaluation Core

### Context

Every claim the study will make is a claim about generated code that *worked*.
"The debugger fixed the bug" is a statement about a test suite that failed and
then passed; "cross-role retrieval helps code generation" is a statement about
pass rates. None of it can be measured without running the code, and running
code an LLM wrote is the point in the project where a research tool acquires a
security surface.

There are two tempting failure modes, and they are opposites.

The first is to run generated code the easy way: `subprocess.run(command,
shell=True)` with the parent's environment inherited, in the repository working
directory. That path passes `.env`, every API key in the shell, SSH agent
sockets and git credentials to a program a language model wrote, and lets any
string that reaches the command become a second command. It is three lines of
code and it is indefensible.

The second is to *call* something a "secure sandbox" because it uses a
temporary directory. A temporary directory is not a security boundary — the
child still runs as the same user, still reads any file that user can read,
still opens sockets. Documenting it as secure would be worse than the first
mistake, because the next person to extend the project would trust it.

### Decision

Implement the safest execution path that is actually achievable in a local
development environment, and describe it precisely.

1. **Provider-independent abstraction.** `ExecutionBackend` (a protocol,
   mirroring `LLMProvider`) turns an `ExecutionRequest` into an
   `ExecutionResult`. `LocalPythonSandbox` is the only implementation.
2. **No shell, ever.** `subprocess.Popen` with an argv *list*, `shell=False`
   passed explicitly, and no string concatenation anywhere in the package. A
   test parses every module's AST and fails on `shell=True`, on `os.system`,
   and on the `exec*`/`spawn*` family.
3. **Environment built from nothing.** The child's environment starts as `{}`
   and is populated from a fixed allow-list. Not filtered down from
   `os.environ` — a deny-list leaks every variable nobody thought to name.
4. **Disposable workspace.** A fresh temporary directory outside the
   repository, `HOME` and `TMPDIR` redirected into it, deleted afterwards. File
   names are validated, never sanitised: an escaping name is refused.
5. **Explicit interpreter.** Defaults to `sys.executable`; never a bare
   `python`. Missing or non-executable raises `InterpreterNotFoundError` at
   construction.
6. **Bounded everything.** Wall-clock timeout enforced by the parent; stdout and
   stderr drained by reader threads that stop *storing* at a byte bound but keep
   *reading*, so a chatty program is truncated rather than deadlocked; CPU,
   address space and file size capped with `setrlimit` where the platform has
   it.
7. **Process groups.** `start_new_session=True`, and a timeout signals the whole
   group — `SIGTERM`, a grace period, `SIGKILL` — so a spawned helper cannot
   outlive the run that started it.
8. **Honest metadata.** Every result carries a `SandboxInfo` with an
   `isolation_level` of `"process"`, the enforced rlimits, the limits that were
   requested but *could not* be enforced, and a `does_not_isolate` list naming
   the filesystem, the network, system calls and shared site-packages.

Python only. The abstraction is language-agnostic; the implementation is not,
and pretending otherwise would mean a generic framework with one real user.

### Reasoning

- **Failures inside a child are data; refusals are exceptions.** A non-zero
  exit, a timeout or a crash comes back as a structured `ExecutionResult` —
  those are the outcomes the study measures, and forcing a caller to catch them
  would turn ordinary results into error handling. An unsupported language, an
  escaping path, or a credential-shaped environment variable raises, because
  each is a caller bug that should never reach production data.
- **Classification happens once, where the evidence is.** `failure_kind`
  distinguishes a timeout from a non-zero exit from a collection error from a
  missing interpreter. Deriving those later by pattern-matching stderr is how
  aggregate numbers quietly become wrong.
- **Exit codes are not enough for tests.** pytest returns 1 for both a failed
  assertion and a raised fixture. The runner reads pytest's own JUnit XML report
  out of the workspace before it is deleted, falls back to the exit code when no
  report exists, and records which of the two it used in `report_parsed`.
- **Determinism is configuration, not luck.** Fixed `PYTHONHASHSEED`, plugin
  autoloading disabled in the child, a pinned interpreter, and the interpreter
  and pytest versions recorded on every result.
- **The isolation caveat travels with the data.** A `does_not_isolate` list in
  a README can be skipped; one attached to every `ExecutionResult` cannot be
  quoted away from the number it qualifies. A test asserts the list stays
  non-empty.

### Consequences

- Third-party or adversarial code must not be run here. The sandbox contains
  accidents — a runaway loop, a stray write, an inherited credential — not
  adversaries. Anything untrusted needs an OS-level boundary (container, VM,
  seccomp) that a later milestone would have to add behind the same
  `ExecutionBackend` protocol.
- The execution tests really do launch processes. They stay offline, and the
  security tests use harmless markers — file creation, environment dumps —
  rather than destructive payloads: a test that proves containment by running
  `rm -rf` has simply run `rm -rf`.
- `ExecutionResult` gained a `success` field mirroring `status`, derived on
  validation so the two can never disagree in a stored artifact, and now
  inherits a base that does *not* strip whitespace — captured output has to
  round-trip byte-for-byte to be evidence.
- Agents cannot execute anything. Evaluation code calls a sandbox explicitly,
  and a test asserts no module under `devagent/agents/` imports
  `devagent.execution` or `subprocess`.

### Not decided here

Container-based isolation, network egress blocking, and multi-language
execution. All three fit behind `ExecutionBackend` without disturbing the
callers, which is why the protocol exists now rather than when the second
backend arrives.

---

## 2026-09-08 — Public task material and evaluation-only material are different types

**Status:** Accepted
**Milestone:** M4 — Sandbox, Code Execution and Evaluation Core

### Context

The research question compares agent behaviour across retrieval scopes. Its
validity rests on one precondition: the model never sees the answer. Reference
solutions, hidden tests and expected labels exist to *score* a response, and a
model that has seen them is being measured on recall rather than on
generalisation.

This is not a hypothetical risk, and it is not primarily a discipline problem.
The natural shape for a task record is one dictionary holding the statement,
the tests and the solution, and the natural shape for a prompt builder is
"render the task". Between those two, leakage is a default rather than a
mistake. Episodic memory makes it worse: an episode recorded today is
retrieved into a prompt in a later milestone, so a hidden test captured in a
stored traceback becomes a prompt injection with a six-week delay — and the
resulting numbers would look *better*, not broken.

### Decision

Split the material by type, and route it through choke points that scan.

1. **Two classes.** `PublicTaskMaterial` holds the statement, starter code and
   visible tests. `EvaluationOnlyMaterial` holds the reference solution, hidden
   tests, expected outputs and labels. `EvaluationTask` holds both and merges
   neither. Every `TestArtifact` declares a `visibility`; the public container
   rejects a hidden test and the evaluator container rejects a visible one.
2. **Public-only exits.** `EvaluationTask.to_task_item()` and
   `public_payload()` are built from `self.public` alone.
3. **Two choke points.** `build_agent_request()` and `build_episode()` are the
   only M4 functions that produce a prompt-facing or memory-facing object from a
   task.
4. **A scan at each.** Both check the object they are about to return against
   every protected fragment — whole values, plus individually distinctive lines
   — and raise `LeakageError` rather than emit. `context`, the retrieved-memory
   injection point, is scanned too.
5. **Output redaction.** `build_episode()` keeps execution *facts* and drops
   stdout and stderr, because a failing hidden test prints its own source in the
   traceback.
6. **A redacted `repr`.** `EvaluationOnlyMaterial.__repr__` shows counts, not
   content — a logged exception rendering a task object is an ordinary way for
   an answer key to escape.

### Reasoning

- **A type is a stronger guarantee than a convention.** "Do not put the
  reference solution in the prompt" is a rule someone breaks at 2am. "There is
  no field on `PublicTaskMaterial` that could hold it" is a rule the compiler
  keeps. The choke points then make the remaining risk reviewable: the question
  "can the answer key reach a prompt?" is answered by reading two function
  signatures.
- **The scan is a backstop, and is scoped to stay useful.** It catches verbatim
  and reindented copies, not paraphrase. Fragments shorter than 12 characters
  are ignored, and anything that also appears in the public material — the
  import line a visible and a hidden test necessarily share — is not flagged. A
  guard that fires on every well-formed task gets switched off, and then guards
  nothing.
- **Hidden tests belong in the sandbox, not in the prompt.** Scoring is exactly
  the context in which evaluator material may be used, so
  `build_specification()` includes hidden tests by default. They enter a
  subprocess; they never enter a string that a model will read.
- **Write the guard before the thing it guards.** No episode is stored in this
  milestone. `build_episode()` exists now so that when memory arrives, the only
  constructor available already refuses to record an answer key — retrofitting
  it would mean auditing a store that already contains contaminated rows.

### Consequences

- A dataset loader in a later milestone must produce `EvaluationTask` objects.
  A flat dictionary of "task fields" is not an acceptable intermediate, because
  it re-creates exactly the shape this decision removes.
- Retrieval must populate `AgentRequest.context` through
  `build_agent_request()`. Constructing an `AgentRequest` directly bypasses the
  scan — the type system cannot prevent that, so it is stated here and tested
  at the choke point.
- A task whose visible and hidden tests share a file name is rejected rather
  than silently overwritten, and `TestSpecification` enforces it: a suite that
  scores fewer assertions than it claims to is a data-integrity failure.

### Not decided here

Semantic leakage detection (embedding similarity between a prompt and a
reference solution) and near-duplicate task detection across a benchmark.
Both need the retrieval stack that a later milestone introduces.

---

## 2026-09-08 — Deterministic AST mutation for debugging stimuli, not a mutation-testing framework

**Status:** Accepted
**Milestone:** M4 — Sandbox, Code Execution and Evaluation Core

### Context

Debugging and test-generation conditions need buggy programs. Three sources
were available: ask a model to introduce a bug, write bugs by hand, or generate
them mechanically. A model-written bug is not reproducible and not comparable
across conditions — and it makes the stimulus depend on the same component
under study. Hand-written bugs are reproducible but do not scale past a pilot,
and they encode the author's expectations about what a debugger finds easy.

### Decision

Four AST operators — arithmetic operator replacement, comparison operator
replacement, boolean operator replacement, and numeric constant perturbation —
each mutating exactly one syntactic site, enumerated in a fixed pre-order
traversal. The mutation identifier is derived from the original source hash,
the operator id and the site index: `mut_<operator>_<site>_<hash prefix>`.
`EvaluationHarness.evaluate_mutant()` screens a mutant against the task's suite
before it is used as a stimulus.

### Reasoning

- **An id derived from content is comparable; an id derived from a clock is
  not.** The same program mutated on two machines yields byte-identical mutants
  with identical ids, which is what lets a debugging result be pooled across
  runs and conditions.
- **One fault per mutant.** Two faults would make a repair unattributable —
  "fixed" would no longer be a binary property of the response.
- **The operators produce wrong answers, not crashes.** String concatenation is
  skipped for arithmetic mutation because `"a" - "b"` is a `TypeError` at the
  first call — a much weaker debugging stimulus than a total that silently comes
  out wrong. Booleans are excluded from constant perturbation for the same
  reason.
- **An undetected mutant is not a task.** If the suite passes either way, the
  repair cannot be scored. Screening costs one sandbox run and removes a class
  of results that would otherwise need explaining after the fact.
- **Scope discipline.** No equivalence detection, no mutant scheduling, no
  coverage integration. The operators exist to produce controlled stimuli, not
  to measure suite adequacy.

### Consequences

- Mutants are rendered with `ast.unparse`, so comments and original formatting
  are normalised away. The behaviour is what varies; the artifact hash records
  exactly which bytes ran. A task that depends on comments as part of its
  statement is not a good mutation target.
- Adding a fifth operator appends to `OPERATORS` and does not renumber existing
  mutants: site indices are assigned within an operator, so previously recorded
  mutation ids stay valid.
- `GeneratedArtifact` carries `parent_artifact_id` and `mutation_id`, so a
  mutant, its origin and the repair attempted against it form a chain that
  survives serialisation.

---

## 2026-09-08 — Retrieval scope is the only manipulated variable; one retrieval implementation serves every condition

**Status:** Accepted
**Milestone:** M5 — Episodic memory and controlled retrieval scope

### Context

The primary research question compares own-role retrieval (S1) against
cross-role retrieval (S2) inside a fixed multi-agent workflow. That comparison
is only worth reporting if the two conditions were identical in every respect
but one. The failure mode is not exotic: a retriever that reranks with a model,
adapts `k` to the candidate pool, or lowers its threshold when a scope returns
too little has bundled three changes into a variable called "scope", and any
difference in the results has three candidate explanations.

The tempting implementation is one retriever per scope, or a scope argument that
branches early. Both make it easy to introduce a second difference — a
different query construction here, a different context format there — and hard
to notice.

### Decision

One `MemoryRetriever`, one policy, one query builder, one context formatter. The
scope is a metadata filter on `role` and nothing else, produced by a single
total function, `eligible_roles(scope, role)`.

Everything else is fixed across conditions and recorded on the result:
embedding model and dimension, store backend, collection, store version, corpus
snapshot, query text, `k`, similarity metric, threshold, ordering rule,
abstention rule, and the injected-entry format. There is no reranking, no
LLM-based relevance rewriting, no adaptive `k` and no adaptive threshold.

`MemoryConfig.CONTROLLED_FIELDS` names the held-constant half explicitly, and
`differs_only_by_scope()` turns the design claim into an executable check. The
eligibility filter is applied twice — as a store-side `where` clause and as an
assertion over what came back — and an ineligible hit raises
`ScopeViolationError` rather than being logged.

S0 is the same pipeline with nothing to inject: no embedding is computed, the
store is not touched, and `memory_context` is `None`. It is not a separate
"no-memory agent".

### Reasoning

- **A second difference is invisible in a results table.** It shows up as an
  effect. The only place it can be caught is at the point it is introduced, so
  the check belongs in the code and in the tests rather than in a protocol
  document.
- **The secondary question needs clean attribution.** Asking which source roles
  contribute to which target tasks presupposes that role eligibility is the only
  thing that changed between the runs being compared.
- **Double-filtering is not redundant.** The store-side clause is what makes the
  query cheap; the post-check is what makes the manipulated variable verifiable.
  A store that silently ignored a filter would otherwise destroy the experiment
  without failing anything.
- **S0 must not share the query path's failure modes.** A baseline implemented
  as "a filtered query that happens to return nothing" would inherit embedding
  latency, store errors and threshold behaviour from the very mechanism it is
  supposed to be a control for.

### Consequences

- Adding a retrieval feature that varies by scope is now a test failure, not a
  design discussion. `test_memory_controls.py` asserts the query text, `k`,
  threshold, metric, embedding model and store identity are identical between
  conditions, and that two prompts built under different scopes differ only
  inside the fenced context block.
- Improving retrieval quality (better queries, a stronger model, reranking) is
  possible but must be applied to *every* condition, and must land as a new
  store version so old and new records cannot be pooled by accident.
- S3 (`OTHER_ROLES`) came for free once eligibility was a single function, and
  it partitions S2 exactly with S1 — which is asserted, and which gives the
  secondary question a cleaner contrast than S2 alone.

---

## 2026-09-08 — The retrieval corpus is frozen before evaluation, and evaluation items are held out of it

**Status:** Accepted
**Milestone:** M5 — Episodic memory and controlled retrieval scope

### Context

Two contamination modes destroy a memory experiment quietly.

The first is *online growth*: episodes are written while evaluation runs, so
item 90 retrieves from a corpus that items 1–89 did not have. Every item is
then evaluated under a slightly different treatment, and the per-item results
are not comparable with each other.

The second is *self-retrieval*: an item's own recorded attempt is in the store
when that item is evaluated. Retrieval then returns the answer, and the measured
effect of "memory" is the effect of having already been told what to do.

Neither leaves a trace in the results. Both produce a plausible number.

### Decision

An explicit five-step protocol, enforced by types rather than described in a
runbook:

1. build warm-up episodes;
2. index them through `MemoryCorpus.add`;
3. freeze the store, taking a `StoreSnapshot`;
4. evaluate held-out items against the frozen store;
5. record the store version and the frozen flag on every retrieval record.

After the freeze, a write raises `FrozenStoreError` unless
`allow_writes_when_frozen` was set for a deliberately online experiment.
Retrieval refuses to run against an unfrozen store unless
`require_frozen_store` is turned off. `MemoryCorpus` raises
`HoldoutViolationError` rather than indexing an episode about a held-out task or
an episode marked `EpisodeSplit.EVALUATION`, and retrieval separately excludes
the querying task's own id.

`StoreSnapshot` fingerprints the sorted episode ids, so two runs claiming the
same store version can be shown to have used the same corpus.

### Reasoning

- **Refusals raise; results return.** Abstention is a legitimate outcome and is
  returned as data. Contamination is not an outcome, so it stops the run.
- **A fingerprint beats a version string.** A version is a promise; a hash over
  the corpus is evidence. Two runs that disagree can be told apart afterwards.
- **Belt and braces on holdout.** The corpus refuses to index the item, *and*
  retrieval excludes it. The two guards fail independently — a store handed in
  already populated defeats the first but not the second.
- **The freeze is a session property, not a file property.** A reopened
  persistent store comes back unfrozen deliberately: whether this session
  intends to write is not something the previous session can decide.

### Consequences

- Warm-up and evaluation sets must be declared before indexing, which is a
  planning cost paid up front rather than a contamination discovered afterwards.
- An experiment that wants online learning is still possible, but has to say so
  explicitly in its config, and the resulting records say so too.
- Every retrieval record carries the store version and frozen flag, so a
  contaminated run is identifiable in the data long after the fact.

---

## 2026-09-08 — Episodes are written deterministically from structured results, not summarised by a model

**Status:** Accepted
**Milestone:** M5 — Episodic memory and controlled retrieval scope

### Context

An episode needs a short textual form: it is what gets embedded, and it is what
a later prompt shows the model. The obvious way to produce it is to ask an LLM
to summarise the attempt. That is one extra model call per stored episode, and
it makes the corpus a function of a sampled generation.

There is also a question of *what* the episode should contain. The richest
option — the prompt, the response and the produced code — is also the one that
turns retrieval into "here is a solution to a very similar problem", which is a
different experiment from the one being run.

### Decision

Summaries are derived from structured results by fixed code:
`summarise_input` from public task material, `summarise_action` from the
artifact's shape, `summarise_outcome` from test counts and statuses, and
`classify_error` from the sandbox's own failure classification plus an
allow-list of builtin exception names.

`Episode.episode_hash` is derived on validation from the summaries and their
attribution — not from the identifier and not from the timestamp — and the
episode id is derived from that hash, so re-recording the same attempt is
idempotent.

The action summary records the artifact's filename, line count and hash prefix,
never its source. The outcome summary records counts and statuses, never
captured output. Episodes are built only through
`devagent.evaluation.leakage.build_episode`, which scans every free-text field
and refuses.

### Reasoning

- **Reproducibility.** The same attempt must yield the same episode, or two runs
  of the "same" experiment index different corpora and the comparison is not
  controlled. A sampled summary cannot promise that.
- **Cost and confounds.** A summarising call would add an uncontrolled variable
  and a bill to every stored episode — and inference cost is one of the measured
  outcomes.
- **Storing outcomes, not solutions.** What the study asks is whether a record
  of *what happened before* helps. Storing the code would answer a different and
  much less interesting question.
- **Captured output is unsafe.** A failing hidden test prints its own source in
  the traceback, so the facts are kept and the transcript is dropped —
  the same rule Milestone 4 already applied to execution results.
- **An allow-list, not a regex over free text.** `error_class` may lift an
  exception name out of a failure message only when it is one of a fixed set of
  builtins. An unrecognised name yields the generic family rather than being
  copied through.

### Consequences

- Episode text is structural and a little flat. It carries a pattern of
  outcomes, not the reasoning that produced them; a study that wants the latter
  needs a different episode design and a new store version.
- Changing a summary function changes every stored vector's meaning. That is why
  the document layout is part of the frozen policy and the store records a
  schema version.
- `model_copy(update=...)` does not re-derive `episode_hash` — pydantic does not
  re-validate on copy. Re-validating an episode recomputes it, so a stale hash
  surfaces on the next round trip rather than silently persisting.

---

## 2026-09-08 — The pilot refuses to start rather than degrade

**Status:** Accepted
**Milestone:** M6 — Controlled pilot experiment

### Context

Every failure mode that matters for a published number is silent. An
experiment that falls back from `all-MiniLM-L6-v2` to a hashing embedder still
produces a full results directory. So does one that retrieves from a store
still open for writes, one whose held-out items have episodes in the corpus,
and one that cannot say which model snapshot produced a result. Nothing in the
numbers says any of it happened.

The convenient design is a warning and a fallback: keep the run alive, note the
degradation in a log, sort it out later. "Later" is after the results have been
read.

### Decision

`devagent.experiment.preconditions` is checked before the first held-out item
runs, and it raises. There is no override flag. A run stops unless:

* the embedding backend is pinned to `minilm` **and** the live embedder reports
  `all-MiniLM-L6-v2` at 384 dimensions from a local build;
* the store is frozen and holds episodes;
* no held-out task has an episode in the corpus;
* provider, model, snapshot and every prompt fingerprint are resolved;
* the manifest has a content hash and the recorded item order covers it.

`resolve_embedder("minilm")` raises rather than substituting, and every failing
check is reported together rather than one per attempt.

The resolved configuration is written before execution and never edited
afterwards; `write_config` refuses to overwrite an existing one, and
`ResultWriter` refuses to append to an existing results file.

### Reasoning

- **A degraded run is worse than no run.** No run leaves an obvious gap; a
  degraded one leaves a plausible table.
- **The checks are cheap and the failure is expensive.** All of them are local
  and take milliseconds, against a run that costs tokens and hours.
- **Reporting every failure at once** means a misconfigured environment is
  fixed in one pass rather than one error at a time.
- **An override flag would be used.** Under time pressure, by the person who
  most wants the run to finish. Leaving it out is the decision.

### Consequences

- Running the pilot on a machine that has never downloaded the MiniLM weights
  fails until they are fetched. That is the intended cost.
- An S0-only campaign needs no store, and the memory checks do not apply to it
  — a check that fires on a run it cannot say anything about teaches nobody
  anything.
- A pilot cannot be resumed into the same directory. A re-run is a new
  experiment id, which is also how two result sets stay distinguishable.
- The record of the *pin* (`embedding_backend`) and the record of the
  *implementation* (`embedding_implementation`) are separate fields, so
  "MiniLM was required" and "the ONNX build provided it" are both recoverable.

---

## 2026-09-08 — A candidate that will not run is a task failure, not an infrastructure failure

**Status:** Accepted
**Milestone:** M6 — Controlled pilot experiment

### Context

Scoring needs a boundary: which unscoreable items are excluded from the
denominator, and which count as failures. Milestone 4 already had a notion of
"the suite could not be evaluated" (`execution_failed`), covering every process
failure — non-zero exits aside — including a collection error.

Reusing it for the pilot looked natural and was wrong. A model that returns a
module defining the wrong function name produces a collection error: pytest
cannot import it. Treating that as infrastructure removes the item from both
halves of the success rate — and the items removed are exactly the ones the
model got wrong. The measured success rate rises, and nothing in the output
looks unusual.

### Decision

The experiment layer draws its own boundary, narrowly:

```python
INFRASTRUCTURE_FAILURE_KINDS = {
    ExecutionFailureKind.INTERPRETER_MISSING,
    ExecutionFailureKind.SANDBOX_ERROR,
    ExecutionFailureKind.NO_TESTS_COLLECTED,
}
```

Everything else — a module that will not import, a syntax error, a hang, a run
that exhausts its memory limit — is caused by the candidate and is scored as a
failure, with the failure kind recorded in `error_type` so the reason stays
visible.

A provider failure after the gateway's bounded retries is its own status,
`provider_failure`, and is excluded from success rates as neither the model's
answer nor the harness's fault. A model that answered but produced no
extractable code is `completed` with `success=False`: the item ran, and the
answer was unusable.

`ItemResult` refuses at the schema level to record a non-completed item as a
success.

### Reasoning

- **The lenient direction is the dangerous one.** Every item wrongly excluded
  is an item the model failed, so the bias is always upward.
- **A timeout is usually the candidate's.** An infinite loop is a wrong answer,
  not a broken sandbox. The three kinds left in the lenient set cannot be
  caused by the candidate's source at all.
- **The reason survives either way.** `error_type` carries the failure kind on
  every row, so a reader can re-partition the data if they disagree with where
  the line was drawn.

### Consequences

- Success rates are lower than a naive implementation would report, and are the
  honest ones.
- `execution_failed` keeps its Milestone 4 meaning for the harness; the
  experiment does not reuse it for scoring. Two similar-sounding predicates
  exist on purpose, and the difference is documented at both.
- Partial cells are reported rather than back-filled: `matrix.partial_cells`
  lists any cell whose completed count is below its planned count.

---

## 2026-09-08 — Pilot metrics stop at description

**Status:** Accepted
**Milestone:** M6 — Controlled pilot experiment

### Context

The pilot produces six cells of thirty items each at most, from one seed, one
model and one prompt version. That is enough to show the apparatus measures
something real. It is nowhere near enough to support "S2 improves over S1".

The risk is not that someone deliberately overclaims. It is that a
`p_value` field exists, gets populated, and ends up in a draft because it was
there.

### Decision

`devagent.experiment.metrics` computes counts, rates over stated denominators,
means and medians. Nothing else. No significance testing, no confidence
intervals, no effect sizes. `AggregateMetrics.note` carries the disclaimer into
every serialised output, including the paper tables, and a test asserts that no
significance machinery exists in the module.

Two integrity rules are enforced in code rather than stated:

* a rate over an empty denominator is `None`, never `0.0`;
* only `completed` items enter a rate, in numerator and denominator alike.

Harmful and rescued items are identified by pairing one item's S0 outcome with
its outcome under a memory condition. Pairing only: no rates, and no causal
language.

### Reasoning

- **Absent machinery cannot be misused.** A disclaimer in prose is weaker than
  a field that does not exist.
- **`None` is a different claim from `0.0`.** An empty cell that reports a zero
  success rate says the model failed everything it was asked; it was asked
  nothing.
- **The chart carries its denominators.** A bar chart of three rates with no
  counts underneath is the easiest way for a pilot result to be over-read, so
  the series data includes `successes` and `completed` per bar.

### Consequences

- The pilot's outputs cannot be turned into a significance claim without
  writing new code, which is a deliberate speed bump.
- Scaling up later means adding an analysis module, not editing this one: these
  functions stay the descriptive layer.
- The four paper tables are emitted as data, not prose. Whatever is written
  around them is written by a person who has seen the counts.

---

## 2026-09-08 — Pilot-01 is retained as a ceiling-effect run; pilot-02 uses a pre-specified difficulty protocol

**Status:** Accepted
**Milestone:** M6 (revision) — Difficulty-controlled preliminary pilot

### Context

Pilot-01 completed cleanly: every cell full, no infrastructure failures, no
leakage, a frozen corpus, 90 recorded rows. It also produced 60 successes out
of 60 outcome pairs. With no variance in the outcome there is nothing for
retrieval scope to move, so the run says nothing about the research question.

The obvious repair is the dangerous one. Keeping the items the model got wrong,
or dropping the ones it found easy, selects tasks on observed outcomes; the
resulting "difference between conditions" is then partly a property of the
selection. It is the single easiest way to manufacture a result, and it leaves
no trace in the data.

### Decision

Two runs, kept apart.

**pilot-01 is preserved unmodified** and labelled the ceiling-effect
exploratory pilot. Its directory is byte-locked by
`experiments/pilot-01.lock.json`, which records a SHA-256 of every artifact; a
test fails if any of them changes. The campaign additionally refuses to start
in a directory that already holds a resolved configuration, so a completed run
cannot be re-entered.

**pilot-02 uses a new task set screened by criteria fixed in advance.**
`devagent.experiment.difficulty` defines them structurally -- interacting
definitions, a substantial implementation, real branching, a non-trivial data
structure, evaluator-only cases including boundaries and invalid input, and
explicit validation -- and `assess_code_generation` checks them mechanically.
For debugging items the seed must meet the same criteria and the injected fault
must be observable (the visible suite fails), scoreable (the full suite fails)
and *partial* (at least one test still passes), so the repair is a localisation
problem rather than a rewrite.

The order is fixed: write the criteria, write candidates, validate references
and tests, screen, freeze the manifest, and only then call a model. Four
candidate tasks were rewritten during construction because the screen rejected
them; none was rewritten after any model outcome, and none could have been --
no model had run.

The two pilots are never pooled. They have different manifest versions,
different manifest hashes, and separate directories, and every reported number
names the run it came from.

### Reasoning

- **Outcome-blind selection is the whole point.** A difficulty criterion that
  consults a model result is not a difficulty criterion; it is a filter for the
  answer you want. The screen is a pure function of the task's source and
  tests, and a test asserts the module never imports a result type.
- **Structural difficulty is measurable; predicted difficulty is not.** "Would
  the model get this wrong?" can only be answered by running the model. "Does
  this require several interacting functions, validation and edge cases?" can
  be answered from the AST.
- **A ceiling-effect run is still evidence** -- of the apparatus working end to
  end -- and deleting it would remove the record of why pilot-02 exists.
- **The v1.1 correction was to the detector, not the bar.** The first version
  recognised `{...}` literals but not `set()` calls, so a program using a set
  read as having no data structure. Fixing that measures the criterion more
  accurately; it does not lower it. Made before any model call, like everything
  else in the protocol.

### Consequences

- pilot-01's numbers can never be combined with pilot-02's, and the lock file
  plus the separate directories make an accidental merge visible.
- The task set is harder to author: 36 problems, each with a reference
  implementation, a public example and four to eight evaluator-only cases
  including exceptions. Four needed rewriting to pass the screen.
- If pilot-02 also hits a ceiling, the answer is another round of the same
  protocol with harder criteria -- not a re-selection of these items.

---

## 2026-09-08 — Scope contrast is measured from retrieved episode ids, not from the condition's name

**Status:** Accepted
**Milestone:** M6 (revision) — Difficulty-controlled preliminary pilot

### Context

S1 and S2 differ in which episodes are *eligible*. They do not necessarily
differ in which episodes are *returned*: when the own-role episodes already
out-rank everything else, the two conditions retrieve the same list, build the
same context block and send a byte-identical prompt. Pilot-01 showed this
concretely -- 17 of its 30 S2 calls were served from the response cache,
because the S1 call for that item had produced exactly the same request.

An analysis that treats every S2 row as "the cross-role treatment" therefore
over-counts the treatment, and any difference it reports is diluted by items
that were never actually treated differently.

### Decision

Every row records `retrieved_episode_ids` in rank order. A per-row
`scope_contrast` flag says whether that retrieval differed from the earlier
memory condition for the same item, and `scope_contrast_against` names which.
`scope_contrast_summary` aggregates it: how many items were compared, how many
differed, the contrast rate, the mean number of shared episodes, and the ids of
the items where the two conditions were identical.

Ranking counts: the same episodes in a different order render a different
context block, so the comparison is over the ordered list rather than the set.

Caching is left on. A cache hit on an identical request is legitimate reuse and
is recorded; disabling the cache to force the two conditions apart would change
what the model saw in order to make the conditions look different, which is the
opposite of a control.

### Reasoning

- **The manipulated variable is eligibility; the delivered treatment is the
  retrieved set.** Both are worth recording, and only the second can be
  compared against the outcome.
- **Identical prompts are informative.** An item where S1 and S2 retrieved the
  same episodes is evidence that, for that item, the scopes coincide -- not a
  measurement failure.
- **Measuring from ids cannot be fooled by naming.** A configuration mislabelled
  as S2 would still be caught, because the check reads what came back.

### Consequences

- Reporting must state the contrast rate alongside any S1-versus-S2 comparison;
  a difference over items that never contrasted is not a difference between
  scopes.
- The first memory condition in a run has no earlier condition to compare with,
  so its `scope_contrast` is `None` rather than `False` -- absent, not negative.
- The number of *effectively treated* items may be smaller than the cell size,
  and the aggregate says so explicitly instead of leaving it to be inferred.

---

## 2026-12-11 — Lint and format with a pinned, conservative ruff, never touching research artifacts

**Status:** Accepted
**Milestone:** v1 W1 — T1/T2 (repository ready to go public, CI)

### Context

The brief adds ruff (lint and format), pre-commit and CI. Ruff 0.17's default
rule set reported 766 findings on the existing code, 503 of them `UP045`
(`Optional[X]` to `X | None`): a style migration, not a defect. Ruff 0.17 also
formats Python blocks inside Markdown, and it collapsed the hand-aligned
comments in the README's examples. Finally, `paper/evidence/provenance/`
records SHA-256 hashes of its own scripts and of `experiments/pilot-*`, so any
tool that rewrites those files silently breaks the paper's provenance.

### Decision

- Pin `ruff==0.17.7` in the dev extra and the same tag in pre-commit.
- Select an explicit rule set: `E4, E7, E9, F, I, B`. Ignore `B905`
  (`zip(strict=)`), because adding `strict=` changes runtime behaviour.
- Line length 100; target Python 3.10.
- Exclude `paper/`, `experiments/`, `runs/`, `data/` and `*.md`, with
  `force-exclude` so pre-commit's explicit paths honour the excludes;
  pre-commit itself excludes `^(paper|experiments)/`.
- Land the change as reviewable commits: config, then a formatting-only commit
  (verified AST-identical for all 82 changed files), then a lint-fix commit.

### Reasoning

- An explicit rule list means a ruff upgrade cannot widen the gate silently.
- `F` and `B` catch real bugs; `I` keeps diffs stable. `UP` would rewrite 500
  annotations for no behavioural gain and can be adopted later in its own PR.
- Hashed artifacts are evidence. Excluding them is cheaper than re-hashing and
  safer than trusting every hook to be a no-op on them.

### Consequences

- Eight tests that asserted a blind `Exception` now assert pydantic's
  `ValidationError`, the type actually raised; they are stricter, not looser.
- CI's gitleaks job scans the full git history only. A directory scan of a
  working tree reports false positives in git-ignored `runs/*/log.jsonl`: the
  `generic-api-key` rule matches the LLM cache's `cache_key` hash field. No
  allowlist was added, because nothing in history matches.

---

## 2026-12-11 — The doctor measures Docker Desktop's data-root from inside a container

**Status:** Accepted
**Milestone:** v1 W1 — T3 (`scripts/doctor.py`)

### Context

This machine runs Docker Desktop with WSL integration. `docker info` reports
`DockerRootDir=/var/lib/docker`, but that path is inside Desktop's own VM and
does not exist in the WSL distro, so `shutil.disk_usage` cannot read it.

### Decision

When the data-root is a local path, measure it directly. Otherwise run
`docker run --rm --network none busybox:1.37 df -Pk /`: the container's overlay
root sits on the data-root filesystem, so its free space is the data-root's.
The report records which method was used. Daemon memory (`MemTotal` from
`docker info`) is reported beside the host's `/proc/meminfo`.

### Reasoning

- No privileged container and no `nsenter`: the probe has no network and no
  extra capabilities.
- Under WSL2 the daemon VM's memory, not the Windows host's, is the ceiling
  for task containers, so it is the figure W1 sizing needs.

### Consequences

- The first doctor run pulls `busybox:1.37` (a few MB).
- Hard failures are only: Python < 3.10, Docker client missing or daemon
  unreachable, `hello-world` failing. Low disk (< 30 GiB) and a missing
  provider key are warnings.

---

## 2026-12-11 — Gemini adapter moves from the SDK's Interactions API to generateContent REST

**Status:** Accepted (supersedes the "Interactions API" choice inside the M2 provider decision)
**Milestone:** v1 W1 — T4

### Context

v1 agents call tools over many turns. Gemini 3 attaches opaque
`thoughtSignature` values to response parts and validates them when the parts
come back on the next turn; dropping or altering one breaks the conversation.
The brief requires response parts to be stored and resent *unchanged*, and the
cache to replay a recorded conversation exactly.

The adapter used `client.interactions.create` from `google-genai` 2.22. On that
surface a `function_call` step has no signature field (signatures sit on
separate `thought` steps), multi-turn state is normally held server-side via
`previous_interaction_id` + `store`, and the SDK parses every step into typed
models that re-serialise and drop fields they do not declare. Server-held state
cannot be replayed from DevAgent's cache, and a typed round trip cannot
guarantee byte-identical parts. The owner's live two-turn test passed on the
`generateContent` REST shape.

### Decision

- Call `POST /v1beta/models/{model}:generateContent` directly with `httpx`.
  Response `candidates[0].content.parts` are kept verbatim on
  `LLMResponse.parts` and sent back verbatim as a `ConversationTurn` with
  `raw_parts`. The conversation is fully described by the request, so no
  server state is used.
- The key travels in the `x-goog-api-key` header, never in the URL.
- `modelVersion` is recorded as `reported_model` on every response.
- `google-genai` is dropped from the dependencies; `httpx` (already present
  transitively) becomes explicit.
- `test_llm_gemini.py` was ported to `httpx.MockTransport`: every behavioural
  assertion of the Interactions version kept (request fields, temperature
  policy, usage normalisation, error taxonomy, retry-after, redaction,
  registry); Interactions-only cases (`status="failed"`, interaction id) were
  replaced by their REST equivalents (empty candidates, blocked prompt,
  response id). 80 tests became 109.

### Consequences

- `stop_reason` now carries the lower-cased `finishReason` (`stop`,
  `max_tokens`, ...); safety finishes and blocked prompts map to `refusal`. No
  code depended on the old Interactions status values.
- Usage maps `promptTokenCount` / `candidatesTokenCount` /
  `cachedContentTokenCount`; thought, tool-prompt and total counts go to
  metadata as before.
- A regression test fails if any part is dropped, reordered or altered, and a
  cache test replays a two-turn conversation from disk with every signature
  byte-identical (both mutation-checked).

---

## 2026-12-11 — Tools and history extend the LLM contracts without moving existing cache keys

**Status:** Accepted
**Milestone:** v1 W1 — T4

### Decision

- New provider-neutral types: `ToolSpec`, `ToolCall`, `ToolResult`,
  `ConversationTurn`. `LLMRequest` gains `tools` and `history` (the prompt stays
  the opening user turn; `history` is everything after it); `LLMResponse`
  gains `tool_calls` and `parts`, and `as_turn()` turns a response into the
  next request's model turn. All default to empty.
- `tools` and `history` enter the cache key **only when non-empty**. A plain
  request's key is byte-identical to `main`'s (pinned by a golden test whose
  value was computed with `main`'s code), so the existing cache stays valid.
  The model identity (`provider`, `model_name`, `model_snapshot`) was already in
  every key; tests now pin that evaluation- and development-model results can
  never be served for each other.
- An adapter that does not implement tools (Anthropic) refuses such a request
  with `InvalidRequestError` instead of silently sending only the prompt.

---

## 2026-12-11 — Client-side rate limiting with a Pacific-day ledger and enforced budgets

**Status:** Accepted
**Milestone:** v1 W1 — T4

### Decision

- `devagent/llm/ratelimit.py` enforces per-model requests/min and tokens/min
  over a sliding 60 s window, and requests/day plus fixed request budgets
  through a JSON ledger at `.cache/devagent/ratelimit/ledger.json` (moved
  to `state/devagent/ratelimit/ledger.json` on 2026-12-14; see "The
  rate-limit ledger lives outside the cache").
- Limits live in the tracked `config/rate_limits.json` (overridable by
  `DEVAGENT_RATE_LIMITS_FILE`); defaults are the measured 15 / 250,000 / 500.
- The quota day is the calendar date in `America/Los_Angeles` (via
  `zoneinfo`), because Google resets daily quotas at Pacific midnight. Tests
  cross that midnight, check that UTC midnight does *not* reset, and cover DST.
- A request is counted when it is **sent**, whether or not it succeeds, so a
  crash cannot under-count. Each retry is a request and is metered. Tokens are
  estimated before the call (~4 characters per token over prompt, system,
  tools and history) and corrected to the provider's `totalTokenCount`, which
  over-states the input-token TPM figure: the conservative side.
- **Budgets** sum the ledger's daily counts over an inclusive Pacific-date
  window, so they survive daily resets and restarts. `gemini-3.5-flash-lite`
  carries `w1-evaluation-model-probe`: at most 10 requests, 2026-12-11 to
  2026-12-18. The 11th request raises before anything is sent.
- Exhausting a daily limit or budget raises `QuotaExhausted`; nothing waits.
- The gateway builds the limiter itself whenever it builds a real provider; an
  injected test double is unmetered unless a limiter is passed, so the offline
  suite never sleeps.
- Ledger writes are atomic (temp file + rename) and guarded by an `fcntl` file
  lock as well as a thread lock, so parallel workers cannot over-spend. An
  unreadable or unknown-version ledger raises rather than restarting from zero.

### Consequences

- Deleting `.cache/` deletes the ledger, and with it the record of today's
  spend; do not clear it mid-campaign.
- The RPM/TPM windows are per process; only the daily counts and budgets are
  shared through the ledger.

---

## 2026-12-11 — `InfrastructureError` separates provider and quota failures from task failures

**Status:** Accepted
**Milestone:** v1 W1 — T4 (used by the W2 campaign runner)

### Decision

`InfrastructureError(LLMError)` is the new base of `ProviderError` (and so of
every transient class: rate limit, overload, timeout, connection) and of the
new `QuotaExhausted`. The gateway sets `retries_exhausted = True` when it stops
because the attempt limit was reached. Existing classes keep their names,
`retryable` / `allows_fallback` flags and behaviour, so no caller changes.

### Consequences

The W2 runner catches `InfrastructureError` to pause and resume from a
checkpoint, and reports those events as reliability, never as task outcomes.

---

## 2026-12-11 — Running `verify_pilot02.py` rewrites a hashed artifact; restore it after every run

**Status:** Accepted (procedure; no code change)
**Milestone:** v1 W1 — provenance check before Stage 2

### Context

`paper/evidence/provenance/verify_pilot02.py` (line 330) regenerates
`paper/evidence/provenance/reconciliation_report.md` each time it runs. The
only change is the `Generated <timestamp>` line, but that is enough to break
the file's SHA-256 in `paper/evidence/provenance/artifact_hashes.json`
(`b2f782ac…`). Observed on 2026-12-11: the verifier passed (152 passed, 0
failed), and the recomputed hash then showed one mismatch until the file was
restored.

### Decision

Code under `paper/` is not changed: it is part of the hashed evidence package.
Instead, after **every** run of `verify_pilot02.py`:

```bash
git checkout -- paper/evidence/provenance/reconciliation_report.md
sha256sum paper/evidence/provenance/reconciliation_report.md   # expect b2f782ac…
```

and never commit the regenerated report.

### Consequences

A hash check must be run on a clean tree (or after the restore), otherwise it
reports a false mismatch. All 52 recorded hashes matched after the restore.

---

## 2026-12-11 — The evaluation model's knowledge cutoff is March 2026; 64 tasks are eligible

**Status:** Accepted (cutoff and rule); the shortfall is an open owner decision
**Milestone:** v1 W1 — T5

### Context

Tasks are eligible only if created after the evaluation model's published
knowledge cutoff. The brief says to use the release date (21 Jul 2026) only if
no cutoff is published.

### Decision

**Cutoff: March 2026.** Sources, read 2026-12-11:

- Model card, <https://deepmind.google/models/model-cards/gemini-3-5-flash-lite/>
  ("Published 21 July 2026"): "The knowledge cutoff date for Gemini 3.5
  Flash-Lite is March 2026 – users can expect updated information for some
  domains while in others they may experience the model's knowledge is
  limited to January 2025 (in line with the Gemini 3 Model Family)."
- Vertex AI model guide,
  <https://docs.cloud.google.com/gemini/platform/models/guides/gemini-3-5-flash-lite.md.txt>:
  "Released on July 21, 2026, the model has a March 2026 knowledge cutoff …"
- The AI Studio model page
  (<https://aistudio.google.com/docs/models/gemini-3.5-flash-lite>) lists no
  cutoff, only "Latest update: July 2026".

**Rule:** a month cutoff counts the whole month as known, so a task is
eligible when `created_at >= 2026-04-01T00:00:00Z`. `created_at` is the PR
creation time from the dataset; naive timestamps are read as UTC (the GitHub
API's zone). Only 2 tasks sit within 14 hours of the boundary, so the
timezone reading cannot move the count by more than 2.

**Data:** `nebius/SWE-rebench-leaderboard` pinned at revision
`34d5a58864acf91613740a09ec5d205228dcfa39` (the dataset is continuously
updated; `main` would drift under a frozen manifest).

### Result (`experiments/w1/swe_stats.json`)

860 tasks; **64 eligible, 1 short of the 65 needed** (50 evaluation + 15
development). By monthly split, every split from `2025_01` to `2026_02` has 0
eligible, and `2026_03` has all 64. That split spans 2026-03-01 to
2026-05-12: 43 tasks created in April 2026 and 21 in May 2026. No split newer
than `2026_03` has been published (the dataset was last changed 28 Jul 2026).

The extension the plan names, "Harbor monthly splits", was checked and is
not implemented, as instructed. Options, with their counts:

| Option | Eligible | Notes |
|---|---|---|
| As specified (cutoff March 2026) | 64 | 1 short; before gold validation |
| Harbor registry (`harbor-framework/harbor` `registry.json`) | 0 | It lists no SWE-rebench dataset; `harborframework/harbor-datasets` has none either |
| `nebius/SWE-rebench-V2` | 0 | Newest `created_at` is 2025-10-31 |
| A newer leaderboard revision | unknown | None published since 28 Jul 2026 |
| Use 64: evaluation 50 + development 14 | 64 | Changes the ≥15 development minimum |
| Use 64: evaluation 49 + development 15 | 64 | Batch B becomes 19; batch A unchanged |
| An earlier cutoff (for reference only) | Feb 2026 → 110; Jan 2026 → 167; Dec 2025 → 215 | Contradicts the published cutoff; would weaken decontamination |

The draft pools (`experiments/w1/swe_pools_draft.json`, `status: draft`,
`sha256:96beb5d3…`) were written with `--allow-shortfall`: evaluation 50
(A 30, B 20) and development 14. The evaluation list is drawn first, so
either of the "use 64" options moves at most the last batch-B task and
leaves batch A unchanged. Without the flag, `pools` refuses (exit 2).

### Consequences

G3 is short by one task before gold validation, so any T7 exclusion widens
the gap. The decision is listed in the W1 report. W4 freezes the manifest
against this pinned revision unless the owner chooses otherwise.

---

## 2026-12-11 — The SWE-rebench test command is evaluation-only

**Status:** Accepted
**Milestone:** v1 W1 — T5

### Context

The brief lists `install_config` as a public field. In the pinned revision,
`install_config.test_cmd` names files that the **test patch** adds or changes
in 330 of 860 rows, and in 1 row it names a `FAIL_TO_PASS` test id. Passing
it to an agent would tell the agent where the hidden tests live.

### Decision

- `test_cmd` and `old_test_cmd` move from `install_config` to `SweTaskEval`.
  `SweTaskPublic` refuses an `install_config` that still carries them. After
  the move, the audit in `swe_stats.json` finds 0 rows whose public
  `install_config` names a test-patch file or a `FAIL_TO_PASS` id. The audit
  skips test ids shorter than 4 characters, because two pre-cutoff rows list
  `"["` as a `FAIL_TO_PASS` id.
- `SweTaskEval` also carries `instance_id`, so the two halves can be joined
  and checked to describe the same task.
### Consequences

This deviates from the brief's field lists, in the conservative direction.

---

## 2026-12-12 — Open question: the SWE-rebench `interface` field

**Status:** Open. These are facts only; no decision has been made.
**Milestone:** v1 W1 — T5

### Facts

- **Field name:** `interface` (a top-level string column of
  `nebius/SWE-rebench-leaderboard` at revision
  `34d5a58864acf91613740a09ec5d205228dcfa39`). It describes the classes,
  functions or behaviour the hidden tests exercise. For example, the 14th
  evaluation candidate in draw order gives a class name and one method
  signature.
- **Count:** 49 of 860 rows have a non-empty `interface`. Of the 64 eligible
  tasks, 20 do (`experiments/w1/swe_stats.json`, `eligible.with_interface_spec`).
  14 of those 20 have an `_interface` suffix on their instance id. Six of the
  20 are in the development pool: `koxudaxi__datamodel-code-generator-3071`,
  `macbre__sql-metadata-625_interface`, `pyinfra-dev__pyinfra-1679_interface`,
  `celestoai__smolvm-172`, `reframe-hpc__reframe-3660_interface` and
  `pipecat-ai__pipecat-4283`.
- **Overlap with `problem_statement`:** in 16 of the 20 eligible tasks, the
  whole `interface` text appears word for word in `problem_statement`. In 3
  (`reframe-hpc__reframe-3660_interface`, the 10th evaluation candidate in
  draw order, and `macbre__sql-metadata-625_interface`), `problem_statement`
  ends with an empty `## Interface` heading and the spec text is missing. In 1
  (the 33rd evaluation candidate in draw order), `problem_statement` has no
  `## Interface` heading and does not contain the spec text.
- **What the official leaderboard shows the agent:** not stated.
  https://swe-rebench.com/about publishes the full system prompts (the
  text-based and the tool-based one). They say only "Your goal is to resolve
  the issue given to you", followed by the issue, and neither mentions
  `interface`. Neither the official grader (SWE-bench-fork commit
  `e4907b7a90eafaa1f0a6428fd04fe31cdd8b4284`) nor mini-swe-agent 2.4.6 reads
  the field: a search of both source trees finds no reference to it. So an
  agent there sees the spec only where `problem_statement` already contains
  it. The arXiv paper (2505.20411) and the dataset card body have not been
  checked.
- **Current DevAgent behaviour:** `SweTaskPublic` has no `interface` field;
  `normalise_row` keeps it out of both public and evaluation types. Agents
  receive `problem_statement`, so they see the spec in the 16 tasks above
  and not in the other 4.

---

## 2026-12-11 — The SWE sandbox follows the official SWE-rebench harness, with no network

**Status:** Accepted (T7 confirms it against the official grader)
**Milestone:** v1 W1 — T6

### Context

The brief asks for the per-task test command and environment to be worked out
from `install_config`. Our verdicts must match the official grader
(`github.com/SWE-rebench/SWE-bench-fork`, `swebench/harness`), so its
conventions were read from source rather than guessed.

### Decision

`backend/devagent/swe/sandbox.py` mirrors the fork:

| Concern | Official harness | Ours |
|---|---|---|
| Repository | `/testbed` (`env_name = "testbed"`, `repo_directory = "/testbed"`) | Same; `--workdir /testbed` |
| Environment | `source /opt/miniconda3/bin/activate && conda activate testbed`, which **fails silently** on SWE-rebench images (they use `/opt/conda`), so the image `ENV` decides | Grading: the image `ENV`, unchanged (same effective behaviour). Agent `exec`: `source /opt/conda/bin/activate testbed`, failing fast (exit 97) if it cannot. See the correction below |
| Candidate patch | `git apply --verbose`, then `--reject`, then `patch --batch --fuzz=5 -p1 -i` | Same order; the method that worked is recorded |
| Test patch | `git checkout <base> <files it modifies>`, then `git apply -v` | Same |
| Test command | `install_config.test_cmd` + the test patch's changed files, minus `NON_TEST_EXTS` | Same |
| Parsing | output between `>>>>> Start/End Test Output`, `install_config.log_parser` | Same markers (printed with `echo`); `parse_log_pytest` reimplemented line for line |
| Grading | PASSED/XFAIL = success; FAILED/ERROR/absent = failure; SKIPPED = neither | Same (`grade()`), including "all F2P skipped" counting as resolved |

In the pinned revision, all 64 eligible tasks use `parse_log_pytest`, a
`pytest --no-header -rA …` command, Python 3.13 and `no_use_env = false`,
so one parser covers them. An unknown parser is refused rather than guessed.

Isolation: `--network none`, `--cpus 2`, `--memory 4g` with no extra swap,
`--pids-limit 4096`, `--security-opt no-new-privileges`, never
`--privileged`, and the label `devagent=1`. Each `exec` runs under the
container's coreutils `timeout` (exit 124), so a runaway process really
stops, with a 30-second host-side backstop. Output is capped per stream; a
test run keeps the *tail*, where pytest's `-rA` summary is.
`scripts/swe_sandbox.py cleanup` removes leftover `devagent=1` containers.

One difference: the official eval script re-runs `install_config.install`
before testing. With no network a reinstall can fail on build dependencies,
and the repositories are installed in editable mode, so it is **off by
default** (`TestPlan.run_install`).

### Consequences

T7 compares our gold/empty verdicts with the official grader on 10
development tasks. If skipping the reinstall changes any verdict, the
reinstall becomes the default, and the network question goes to the owner.

**Correction (2026-12-12, found in T7):** the first T7 run reported
`markers_found = false`. Inside a real image, `/opt/miniconda3/bin/activate`
does not exist, and the original `exec` built `ACTIVATE && echo START; tests;
echo END`. `&&` guarded only the first command, so the tests still ran,
outside any activated env. The image `ENV` sets `CONDA_DEFAULT_ENV=testbed`
and puts `envs/testbed/bin` on `PATH`, but behind `/opt/conda/bin`, so
`pytest` is the repo's while a bare `python` is base conda and cannot import
the repository. Fixed with a regression test that failed first:

- activation is `source /opt/conda/bin/activate testbed` and guards the
  *whole* command (`ACTIVATE || exit 97`, then the command);
- `run_tests` uses the image `ENV` unchanged, which is what the official
  harness effectively does, so verdicts stay comparable;
- `@pytest.mark.docker` tests check that the activated `python` is
  `/opt/conda/envs/testbed/bin/python` and the image-env one is base conda.

For W2, agents must get the activated environment, or `python` will not see
the repository's dependencies.
The `@pytest.mark.docker` tests run against a locally present
development-pool image and never pull.

---

## 2026-12-12 — Every task is validated before the manifest freezes; failures are excluded

**Status:** Accepted
**Milestone:** v1 W1 — T7 (applies to the W4 freeze)

### Context

A task whose gold patch does not resolve it, or whose `FAIL_TO_PASS` tests
already pass without a fix, cannot be scored. Left in the evaluation set, it
turns into a guaranteed failure or a guaranteed success for every condition,
whatever the agent does.

### Decision

Before the manifest is frozen in W4, every candidate is run through
`scripts/validate_harness.py`:

- **gold:** apply `patch` and `test_patch`; every `FAIL_TO_PASS` and
  `PASS_TO_PASS` test must pass under the official grading rules;
- **empty:** apply `test_patch` only; every `FAIL_TO_PASS` test must fail
  (FAILED, ERROR or absent).

A task that fails either check, or whose image cannot be pulled or started,
is **excluded** and listed with its error. It is not repaired or replaced by
hand. The rule is applied to every pool the same way, before any model sees
a task, so it cannot depend on agent results. Replacement tasks come only
from the next positions of the seeded draw order.

### Consequences

The eligible count can only go down at validation. With 64 eligible before
validation (one short of 65), every exclusion widens the shortfall recorded
in the W1 report.

---

## 2026-12-12 — The W1 smoke attempt runs mini-swe-agent as shipped, outside the gateway

**Status:** Accepted for the W1 smoke attempt (T8). The W2 setup of B0 is open (see the W1 report, "Decisions needed").
**Milestone:** v1 W1 — T8

### Context

T8 asks for one mini-swe-agent attempt with the development model, to
measure calls, tokens and time on a real task. mini-swe-agent calls the model
through litellm, not through DevAgent's gateway. It also runs its own Docker
container.

### Decision

- mini-swe-agent 2.4.6 runs from its own venv
  (`~/.cache/devagent/tools/mini-swe-agent/venv`, Python 3.11) with its
  default `swebench.yaml`. `scripts/smoke_attempt.py` drives it through
  `scripts/_mini_bootstrap.py`.
- The bootstrap refuses any model except `gemini/gemini-3.1-flash-lite`.
  There is no fallback to 3.5.
- The bootstrap wraps mini-swe-agent's model query so that every attempt is
  logged to `attempts.jsonl`, including retried 429s and 503s. The log holds
  status, latency, token counts and the reported model, with the key
  scrubbed. Every 503 and every turn over 60 s is a reliability event
  (`devagent/swe/smoke.py`).
- The key reaches the child process as `GEMINI_API_KEY`, read from
  `DEVAGENT_PROVIDER_API_KEY`. The child gets no `DEVAGENT_*` variables.
- A global call limit of 150 applies, and cost tracking is off (free tier).
- The image is pulled before the agent starts, because mini-swe-agent's own
  pull timeout is 120 s and pulls in T7 took 125–176 s.
- The agent container uses mini-swe-agent's default (Docker default network).
  The resulting patch is graded by the official grader and by our sandbox
  (no network).

### Consequences

- These calls bypass DevAgent's rate limiter and are not in the ledger. The
  attempt log is their only record. In T8, the agent hit the 15
  requests/minute free-tier limit 5 times. mini-swe-agent's retries absorbed
  every one.
- How B0 runs in W4 (network, rate limiting and ledger accounting) is not
  decided here.

---

## 2026-12-12 — Patch extraction: one harness-side rule for every condition, test files left out

**Status:** Accepted
**Milestone:** v1 W2 — T2

### What the official protocols do (read 2026-12-12)

- **SWE-rebench leaderboard** (<https://swe-rebench.com/about>, system
  prompts): the agent ends with a `submit` command, which "only submits
  currently unstaged changes because it uses git diff". No filter on the
  submission is described. The agent is told instead: "UNDER NO
  CIRCUMSTANCES should you modify existing tests or add new tests to the
  repository. This will lead to an error in the system that evaluates your
  performance", and to remove temporary scripts before submitting. Because
  `git diff` of unstaged changes does not list untracked files, new files
  appear only if the agent stages them; the page does not discuss this.
- **mini-swe-agent 2.4.6**, `config/benchmarks/swebench.yaml` (the config
  W1 ran): the agent writes the patch itself, `git diff -- path/to/file1 ...
  > patch.txt`, then submits it with `echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT
  && cat patch.txt`. It is told not to include "test and reproduction files",
  helper scripts, or build and configuration files. The environment
  (`environments/docker.py`) takes the output after the sentinel verbatim;
  nothing filters it.
- **Official grader** (SWE-bench-fork `e4907b7a`): `harness/eval.py` writes
  `model_patch` to the container unchanged and applies it with the three
  `GIT_APPLY_CMDS`. The eval script then runs
  `git checkout <base> <files the test patch modifies>` and applies the test
  patch (`harness/test_spec/python.py`). So agent edits to those files are
  overwritten, edits to any other test file (a `conftest.py`, say) stay, and
  an agent-created file at a path the test patch *adds* makes the test patch
  fail to apply.

No official harness-side exclusion rule exists. Both official scaffolds rely
on instructions to the agent.

### Decision

The brief's fallback, applied by the harness after the attempt, identically
to B0, B1 and P (`devagent/swe/patch.py`, rule version `w2-v1`):

- the patch is `git diff --binary --no-renames` of the working tree against
  `base_commit`, **new files included**, built in a throwaway index so the
  repository's own index is untouched; `.gitignore`d files are not collected;
- left out: any path with a directory component named `tests`, and files
  named `test_*.py`, `*_test.py` or `conftest.py`. The rule names `tests`,
  not `test`, as the brief does;
- the changed files the rule left out are listed on the record, and patches
  that fail to apply at grading are counted (W2 T6).

### Consequences

- B0 is graded on the T2 patch, not on the `patch.txt` its agent cats. Its
  own submission is recorded beside it, so the difference can be measured.
- New files count, unlike SWE-rebench's unstaged `git diff`: a fix that adds
  a module is graded whole. A reproduction script left at the repository
  root is collected too; it is inert unless it collides with the test patch,
  and that shows up as a patch that does not apply.
- A non-UTF-8 text file in a patch would be decoded lossily by the sandbox.
  None is expected in these Python repositories; if one appears, the patch
  fails to apply and is counted.

---

## 2026-12-12 — Interface rule: no condition is shown `interface` (resolves the open question)

**Status:** Accepted (supersedes the 2026-12-12 "Open question" entry)
**Milestone:** v1 W2 — T3

### Context

Plan revision 3, §6: if the official SWE-rebench protocol shows a task's
`interface` specification to agents, every condition sees it; otherwise none
does.

### Facts (read 2026-12-12)

- <https://swe-rebench.com/about>: the agent receives "an issue description"
  under the heading `# ISSUE DESCRIPTION`. Neither published system prompt
  mentions an interface or a function specification.
- mini-swe-agent 2.4.6 `run/benchmarks/swebench.py`:
  `task = instance["problem_statement"]`; no other field reaches the agent.
- Neither the official grader nor mini-swe-agent reads `interface` (W1).
- arXiv 2505.20411, sections 1–3.2 (read verbatim): the task is the issue;
  no `interface` field is described. Its appendices and the dataset card's
  body could not be read in full, so they are not cited.

### Decision

`interface` is **not shown** to any condition. Agents see `problem_statement`,
which already contains the spec in 16 of the 20 eligible tasks that have
one. `devagent/swe/prompting.py` records `interface_shown = false` and the
rule's name on every attempt.

### Consequences

The 4 eligible tasks whose `problem_statement` lacks the spec
(`reframe-hpc__reframe-3660_interface`, `macbre__sql-metadata-625_interface`,
and the 10th and 33rd evaluation candidates in draw order) are harder for every condition
alike. If the dataset card turns out to say otherwise, this is revisited
before the W4 freeze, not after.

---

## 2026-12-12 — Tool output limits and path containment

**Status:** Accepted
**Milestone:** v1 W2 — T1

### Decision

`devagent/swe/tools.py`:

| Limit | Value | Notes |
|---|---|---|
| Model-facing output per call | 16,000 characters | first 8,000 and last 8,000, with `[... N characters truncated by the harness ...]` between |
| `view` | 400 lines per call | the header says when a range was cut |
| `search` | 100 matching lines | then `[N matching lines; showing the first 100 ...]` |
| `run` timeout | default 120 s, maximum 600 s | enforced in the container (coreutils `timeout`) |
| Captured bytes per stream | 1,000,000 | before the character cap; a cut is noted in the output |
| `edit` file size | 2,000,000 bytes | the file is read whole; non-UTF-8 files are refused |

16,000 characters is about 4,000 tokens, under 1% of a 1.5M-token attempt
budget per call, and keeps both a command's start and its end (pytest's
summary). mini-swe-agent shows the first and last 5,000 characters of an
output over 10,000. The limits differ by design: B0 runs unchanged.

Paths are refused twice: lexically before anything runs (`..`, absolute
paths outside `/testbed`), and inside the container with `realpath -m`,
so a symlink cannot lead out (exit 98). `edit` changes nothing unless `old`
occurs exactly once; `create` never overwrites. A bad call is returned to
the model as an error, recorded, and never raised. `run` uses the activated
`testbed` environment (W1 T7 correction); the file tools do not need it.

### Consequences

Every call produces one record: tool, arguments, ok, error, exit code,
result size, truncated flag and duration.

---

## 2026-12-12 — Patch rule `w2-v2`: files untracked at container start and test-run artifacts are ignored

**Status:** Accepted (owner review of Stage 1; amends the `w2-v1` rule above)
**Milestone:** v1 W2 — T2

### Context

`w2-v1` collected every untracked, non-ignored file. On a real SWE-rebench
image that would credit the agent with files the image already had
untracked, and with `__pycache__/`, `*.pyc` and `.pytest_cache/` from any
test run, in a repository whose `.gitignore` does not cover them.

### Decision

`devagent/swe/patch.py`, rule version `w2-v2`:

- `git ls-files --others --exclude-standard` is recorded when the container
  starts, before the agent's first step; those paths are **ignored** by the
  extraction;
- paths with a `__pycache__` or `.pytest_cache` component, and `*.pyc`
  files, are **ignored**;
- the diff is built with `git diff --cached --binary --no-renames` over the
  kept paths only, in a throwaway index;
- ignored paths are counted on the record (with a sample of 20), apart from
  the test files the rule *excludes*, which are listed in full.

A `@pytest.mark.docker` test (`tests/test_swe_patch_docker.py`) starts each
of the 10 W1-validated development images, runs pytest on the task's
existing test files, extracts, and requires an empty patch.

### Consequences

A file present but untracked at start that the agent then edits is not
collected. No W1-validated image has one in the code under change (see the
docker test's report); if a task needs it, it shows up as a missing change
at grading, not as a silent extra.

---

## 2026-12-12 — Owner decisions on the patch rule, B0's grading and `interface`

**Status:** Accepted (owner, Stage 1 review)
**Milestone:** v1 W2 — T2, T3, T9

1. **New files are included.** This is a recorded **deviation** from
   SWE-rebench's own `submit`, which sends only unstaged `git diff` output
   and so leaves untracked files out unless the agent stages them
   (<https://swe-rebench.com/about>). A fix that adds a module is graded
   whole under our rule; under SWE-rebench's submit it would not be.
2. **B0 is graded on the uniform (T2) patch**, like every condition. In T9,
   B0's native submission (the `patch.txt` its agent cats after
   `COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`) is **also graded**, and every
   task where the two verdicts disagree is reported with both patches'
   file lists. B0's `patch.txt` sits at the repository root, so the uniform
   patch collects it as a new file; it is inert unless the test patch adds
   the same path.
3. **`interface` is not shown** to any condition (confirms the T3 entry).
   Additional source: the Hugging Face dataset card for `nebius/SWE-rebench-leaderboard`
   at the pinned revision `34d5a58`. Its "Dataset Structure" table ("The
   complete schema is detailed in the table below", `README.md` lines
   203–221) describes 16 fields and **does not describe `interface`**; the
   field appears only in the YAML `dataset_info.features` header (line 74).
   Nothing in the card says an agent is shown it.

---

## 2026-12-12 — Gold patches under the patch rule; the same check is part of W4 validation

**Status:** Accepted
**Milestone:** v1 W2 — T2; W4 validation plan

### Decision

`scripts/check_gold_patch_rule.py` applies the patch rule's path filters
(`is_test_path`, `is_artifact_path`) to every file a gold `patch` touches
(both sides of renames). A gold file the rule would drop means the rule, not
the agent, would make the task unsolvable.

### Result (`experiments/w2/gold_patch_rule.json`)

Development pool, 14 tasks, 37 gold files: **0 dropped.**

### W4 validation plan (addition)

Before the evaluation manifest freezes, run
`scripts/check_gold_patch_rule.py --pool evaluation --w4-validation` on the
50 candidates. Any task with a dropped gold file is either excluded (with
the reason recorded, as for validation failures) or the rule is revised and
re-run on every pool before any graded run. The script refuses the
evaluation pool without `--w4-validation`, so nothing in W2 or W3 loads it.

---

## 2026-12-12 — W2 quota configuration

**Status:** Accepted
**Milestone:** v1 W2

### Decision

`config/rate_limits.json`:

- `gemini-3.5-flash-lite` (evaluation model): budget
  `w2-to-w4-no-evaluation-model`, `max_requests: 0`, 2026-12-12 to
  2027-12-31. Every request is refused before it is sent. W4 replaces this
  budget with the evaluation allowance by an explicit, recorded change.
- `gemini-3.1-flash-lite` (development model): `requests_per_day: 450`
  (Pacific day), below the 500 free-tier limit, leaving room for manual
  checks.

`LLMGateway` gains `attempt_sink`, called with the error of every failed
provider attempt, so B0 and B1 count 429s and 503s the same way, including
those a retry absorbed.

---

## 2026-12-12 — B0 runs mini-swe-agent in-process, through our gateway and sandbox

**Status:** Accepted
**Milestone:** v1 W2 — T5

### Context

The owner allowed a Python 3.11 subprocess only if mini-swe-agent could not
join our environment.

### Facts

`mini-swe-agent==2.4.6` declares `Requires-Python >=3.10`. Installed into
the project's Python 3.10.12 environment as the `baseline` extra, it adds
litellm 1.113.3, openai, textual, tiktoken, boto3 and their dependencies;
the only existing package it changes is `certifi` (2026.7.22 → 2026.11.20).
`pip check` is clean.

### Decision

- mini-swe-agent is the `[baseline]` extra, pinned at 2.4.6, in the same
  3.10 environment. No 3.11 subprocess.
- `devagent/swe/baseline_b0.py` is the only module that imports
  `minisweagent`. Before importing it sets `MSWEA_SILENT_STARTUP=1` and
  `MSWEA_GLOBAL_CONFIG_DIR` to an empty DevAgent-controlled directory, so
  mini-swe-agent loads no `.env` of its own.
- The model calls go through `LLMGateway` (cache, rate limiter, ledger,
  records) via a model adapter; commands run through `DockerSandbox` with
  the `testbed` environment activated. litellm is installed but never
  called.
- `swebench.yaml` is used unchanged except the brief's caps:
  `step_limit: 60`, `cost_limit: 0` (cost is not the cap; tokens are), and
  `wall_time_limit_seconds: 1800`.
- mini-swe-agent's `DefaultAgent` loop, templates, `bash` tool,
  `parse_toolcall_actions` and submission check run as shipped. Our model
  class maps the provider's stop reason to the OpenAI-style `finish_reason`
  its format-error template reads (`max_tokens` → `length`); it enforces the
  1.5M-token cap by raising mini-swe-agent's own `LimitsExceeded`.
- Our environment class runs each command as mini-swe-agent's docker
  environment does (the config's `env` exported, `cwd /testbed`, stderr
  merged into stdout, 60 s timeout), through `DockerSandbox` with `testbed`
  activated. A timeout is reported as mini-swe-agent reports one
  (`returncode -1` and an `exception_info` line).
- Resume after a quota pause starts a fresh container, applies the
  working-tree snapshot, and gives `DefaultAgent` the stored conversation
  (its opening messages must render identically) and the number of calls
  already made, so the step cap counts across the pause.

### Consequences

- B0's statuses: `submitted`, `budget_exhausted` (cap recorded: calls,
  tokens or wall time), `quota_paused`, `infrastructure`, `error`, and
  `format_error_exit` (mini-swe-agent's own `RepeatedFormatError` exit after
  three responses without a valid tool call). For `format_error_exit` the
  uniform patch is extracted and recorded; whether it is graded is listed
  under "Decisions needed" in the Stage 2 report.
- Two docker-marked tests run B0 and B1 with a scripted model in the T8
  smoke task's real image: both see `/opt/conda/envs/testbed` and
  `/testbed`, and both patches come out as expected.

---

## 2026-12-12 — B1's loop: caps, resume and the no-tool reply

**Status:** Accepted
**Milestone:** v1 W2 — T4

### Decision

`devagent/swe/baseline.py`:

- caps are checked before every model call: 60 calls, 1.5M tokens (input +
  output as reported, cached calls included), 1,800 s of active time (time
  paused on quota is not counted). At a cap the T2 patch is extracted.
  Amended 2026-12-14: tokens are now a 4M safety ceiling, not a budget
  (see "Calls are the only budget");
- temperature is omitted on the wire (`temperature=None`), so the provider's
  default applies; every call records `temperature_applied`;
- the gateway must have no fallback provider (a fallback would change the
  model under test);
- several tool calls in one response run in order; a `submit` or `abstain`
  ends the attempt, and calls after it in the same response do not run;
- a response with no tool call gets a fixed, versioned reply
  (`swe_b1.no_tool@v1`, fingerprinted and recorded), the counterpart of
  mini-swe-agent's format-error message;
- after every turn the attempt is checkpointed: the conversation, call and
  tool records, provider failures (via `attempt_sink`), and a working-tree
  snapshot (`snapshot_tree`: every change, test files included). Resume
  applies the snapshot to a fresh container and continues the conversation;
  commands are not re-run.

### Consequences

A resumed attempt has the same files as before the pause, not necessarily the
same process state (a background process or a file outside `/testbed` is not
restored). Pauses are rare at 450 calls a day and are recorded per attempt
(`resumes`).

---

## 2026-12-12 — B1's prompt v2: mini-swe-agent's guidance plus tool mechanics only

**Status:** Accepted (owner instruction after Stage 2)
**Milestone:** v1 W2 — before T9

### Context

`swe.task@v1` told B1 two things B0 is not told (item 1: the repository's
name; item 2: that the `testbed` environment is activated) and stated the
test-file exclusion of the patch rule (item 5). It also lacked most of
mini-swe-agent's guidance. The owner's rule: **B1 = B0's guidance + tool
mechanics only.**

### Decision

- `swe_b1.system@v2` (`f7a93a747fb95c5a`) is mini-swe-agent's
  `system_template` with "a computer shell" → "a computer through tools".
- `swe.task@v2` (`064d04b105714ad3`) is mini-swe-agent's `swebench.yaml`
  `instance_template`, section by section, with only the tool mechanics
  changed: the `<pr_description>` framing, the THOUGHT requirement, the
  boundaries (`{workdir}` = `/testbed`), the recommended workflow (steps
  1–5), the command/tool-call rules, the critical requirements, the
  example, the environment details (kept verbatim, including "If a tool
  isn't available, you can also install it", although the sandbox has no
  network; the agent finds that out as B0's does), and the submission
  rules. Repository name and "environment activated" are removed. Item 5
  is mini-swe-agent's general wording: "Before submitting, remove any file
  creations or changes to the following files" (test and reproduction
  files, helper scripts, installation and build files); the patch rule's
  exclusion list is not shown.
- v1 templates are kept for the W1/T4 records; v2 is the default.
- The complete line-level difference is pinned by
  `test_b1_v2_is_mini_swe_agents_prompt_plus_tool_mechanics_only`
  (rendered `swebench.yaml` vs. `swe.task@v2`; a change to either fails the
  test). Lines only in mini-swe-agent's template, and what replaces them:

| mini-swe-agent (B0) | B1 v2 | Why |
|---|---|---|
| "…interacting continuously with a computer by submitting commands." | "…by calling tools." | mechanics |
| "…think and issue AT LEAST ONE command, see the result, then think and issue your next command(s)." | "…make AT LEAST ONE tool call… make your next tool call(s)." | mechanics |
| "2. Provide one or more bash tool calls to execute" | "2. Provide one or more tool calls" | mechanics |
| "## Command Execution Rules"; "1. You issue at least one command"; "2. The system executes the command(s) in a subshell"; "4. You write your next command(s)" | "## Tool Call Rules"; "1. You make at least one tool call"; "2. The system executes the tool call(s); `run` executes its command in a subshell"; "4. You make your next tool call(s)" | mechanics |
| "2. At least one tool call with your command" | "2. At least one tool call" | mechanics |
| "MUST include AT LEAST ONE bash tool call…" | "MUST include AT LEAST ONE tool call…" | mechanics |
| "Every action is executed in a new subshell."; "you can prefix any action with…" | "Every `run` command is executed in a new subshell."; "you can prefix any command with…" | mechanics |
| example: three `bash` calls (`ls`, `find … \| grep`, `cat README.md \| head`) | example: `run` `ls -la`, `search` `Builder`, `view` `README.md` to line 50 | mechanics |
| "you MUST submit your changes as a git patch." + Steps 1–3 (`git diff > patch.txt`, inspect it, `echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt`, "If the command fails… it will not submit", "MUST be separate commands", "verify again") | "call `submit`. Your changes are collected from the repository automatically." | mechanics: B1 submits with a tool; the patch is extracted by T2 for both |
| "The patch must only contain changes to the specific source files…"; "Do not submit file creations or changes to any of the following files:" | "The submission must only contain changes…"; "Before submitting, remove any file creations or changes to the following files:" | same guidance, no patch file |
| step 2's check of `patch.txt` | "Before submitting, check your changes (for example with `git status` and `git diff`) to confirm they only contain your intended changes." | the same check without a patch file |
| — | "If you cannot resolve the issue, call `abstain` and give the reason." | mechanics: B1's abstain tool |
| "…after submitting." | "…after submitting or abstaining." | mechanics |

  "Do NOT commit your changes." is carried verbatim. Every other line of
  mini-swe-agent's template is in B1's prompt verbatim.
- The reply to a response with no tool call is `swe_b1.no_tool@v2`
  (`18c32989b8f49ce8`): mini-swe-agent's `format_error_template`, no-tool
  branch, with "Every response needs to use at least one tool. … to
  execute commands" → "Every response needs to use at least one tool." and
  the bash example → "Call a tool with its arguments, for example: - Tool:
  run - Arguments: {"command": …}". When the response was cut off at the
  output-token limit, the reply is `swe_b1.truncated@v1`
  (`7173e1f9997742aa`), mini-swe-agent's length branch with "exactly one
  bash tool call" → "exactly one tool call".

### Consequences

T4 records made with v1 are not comparable to v2 records; no v1 record is
scored. The `{workdir}` and the environment's facts are the same for both
conditions.

---

## 2026-12-12 — Outcome classes, and B1's behaviour on a response with no tool call

**Status:** Accepted (owner instruction after Stage 2)
**Milestone:** v1 W2 — T8

### Decision

Every scored attempt has exactly one outcome class (`devagent/swe/metrics.py`,
`outcome_class`):

| Class | Statuses |
|---|---|
| `submitted` | B1's `submit` tool; B0's completion signal (`COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`) |
| `abstained` | B1's `abstain` tool (B0 has no abstain) |
| `no_decision` | `budget_exhausted` (any cap: calls, tokens, active time) and `format_error_exit` (B0's three consecutive format errors) |

- Every scored attempt's uniform patch is graded, `no_decision` included,
  and the resolved rate is resolved / all scored attempts.
- Precision (resolved / submitted) and the false-fix rate (submitted and
  unresolved / submitted) use `submitted` only. `no_decision` attempts are
  reported in their own column: count, resolved, and which caps were hit.
- `quota_paused` and `running` are not outcomes (the attempt is resumed);
  `infrastructure` endings are re-run and never scored (below); `error`
  stops the campaign for review and is never scored.

**B1's behaviour on a response with no tool call:** it sends
`swe_b1.no_tool@v2` (or `swe_b1.truncated@v1` after an output-token cut-off)
and the loop continues; the response still counts towards the call and
token caps. B1 has no three-strike exit: an agent that never calls a tool
ends at a cap, as `no_decision`. B0 exits after three consecutive format
errors (mini-swe-agent as shipped), also `no_decision`. Both land in the
same class, so the difference cannot move a resolved or precision number;
the number of no-tool replies is in each record.

---

## 2026-12-12 — One time cap for both conditions: active time; temperature is the provider default

**Status:** Accepted (owner instruction after Stage 2)
**Milestone:** v1 W2 — T4, T5

### Decision

- The 1,800 s time cap measures **active time: wall time minus
  rate-limiter waits and quota pauses**, in both conditions. B1 subtracts
  the limiter's waits (`RateLimiter.waited`) around every model call. B0
  measures each call's limiter wait and moves mini-swe-agent's
  `_start_time` forward by it, so its own wall-time check measures active
  time. Each record has `limiter_wait_s`. Tests: three 600 s limiter waits
  do not end a B1 attempt with a 1,000 s cap, and a B0 attempt with a 1 s
  cap survives 3.6 s of limiter waits and submits.
- Temperature: neither condition sends one (`temperature` is omitted from
  the request); the provider's default applies. Both record
  `temperature: "provider default"`. Confirmed for B0 by a test on the
  request it sends.

---

## 2026-12-12 — Campaign quota rules: the 60-call floor, server quota, infrastructure endings

**Status:** Accepted (owner instruction after Stage 2)
**Milestone:** v1 W2 — T7

### Decision

- An attempt does not start unless at least **60 calls** (one attempt's
  call cap) remain on today's ledger for the model
  (`RateLimiter.remaining_today`). Otherwise the campaign stops and is
  resumed after the Pacific-day reset.
- A **server-side daily quota 429** (Gemini's `QuotaFailure` with a
  per-day quota id → `ServerQuotaExhausted`: not retried, no fallback) ends
  the attempt as `infrastructure` (`infrastructure_reason: server_quota`).
  A per-minute 429 stays a retryable `RateLimitError`. The local ledger's
  `QuotaExhausted` still pauses and resumes the attempt (`quota_paused`).
- One rule for every condition: an `infrastructure` ending (server quota,
  provider failure after retries, harness failure) is **re-run from
  scratch with the gateway cache on**. The interrupted record is kept and
  marked `superseded`, it is never scored, and it counts as a reliability
  event in the summary. After a server-quota ending the campaign stops
  until the next day.
- An `error` ending (a bug in our code) stops the campaign for review.
- Grading: an empty patch is unresolved for both graders and runs neither
  (the official harness has no defined behaviour for an empty patch).
  A disagreement between our grader and the official grader stops the
  campaign. B0's native `patch.txt` is graded beside the uniform patch
  when they differ.

---

## 2026-12-12 — The campaign runner: files, resume, modes and the replay check

**Status:** Accepted
**Milestone:** v1 W2 — T7

### Decision

`devagent/swe/campaign.py` and `scripts/run_campaign.py`:

- **Order.** Task by task: pull the image, run the conditions in the order
  `sorted(conditions, key=sha256("<seed>:<task>:<condition>"))` (the pools'
  draw-order rule), grade each attempt while the image is present, prune
  the image once the task's attempts are all recorded. A stop leaves the
  image in place for the resume.
- **Files.** Run records go to one JSONL file (`experiments/w2/…`), one
  line per finished attempt, written with a single `write` and an `fsync`;
  a torn last line is cut off on load. The campaign's configuration goes
  next to it (`<stem>_campaign.json`) and a resume that changes the mode,
  seed, model, conditions, tasks, caps, prompts or patch rule is refused.
  Checkpoints and exec logs are working files under
  `.cache/devagent/campaigns/<name>/` (git-ignored). Copies of the official
  grader's reports go to `<stem>_official_reports/`.
- **Resume.** A checkpoint is rewritten atomically after every turn, so a
  kill loses at most the current turn. B0's checkpoint is skipped when
  mini-swe-agent's `finally: save()` runs mid-step (an interrupt between
  the model's reply and its observations); without this, a resume after
  Ctrl-C would have sent two model turns in a row. A container that fails
  to start or stop stops the campaign; the checkpoint is kept and the next
  run resumes the attempt.
- **Modes.** `--mode dev` checks every ID against the pools before any
  settings, dataset row or model is touched and refuses evaluation-pool IDs.
  `--mode eval` rebuilds the manifest's hash from the tasks
  (`pools_from_manifest`), requires `status: frozen`, a matching hash and a
  clean tree, and records the git revision. It is unit-tested, not run. The
  CLI also refuses any `gemini-3.5` model and refuses to start without a
  configured daily request limit or with the response cache off.
- **T9's tasks** (`--select w2-dev`): the 10 tasks validated in W1, minus
  the smoke task `huggingface__huggingface_hub-4056`, minus the first task
  of the seed-0 draw order (held back); the 8 others run in draw order.
- **Record.** Task, condition, mode, seed, condition order; model ID, the
  `modelVersion`s reported, temperature; prompt fingerprints and
  `interface_shown: false`; calls, tokens and every call (latency, provider
  latency, limiter wait); the tool-call log; the patch, its hash and the
  patch rule; cap hit, status and outcome class; both graders' verdicts
  (and B0's native submission's); reliability (429s, 503s, other provider
  failures, turns whose provider latency is over 60 s, limiter waits);
  resumes; `superseded`/`supersedes`; git revision and timestamps.
- **Replay.** Every `sandbox.exec` of an attempt is logged with its result.
  A replay re-runs the attempt with a gateway whose provider fails on any
  call (so every answer comes from the response cache) and a sandbox that
  answers from the log, checking each command. Commands a straight-through
  replay cannot ask for (the snapshot at a pause and the restore after it)
  are skipped across the log's `resume` line. The recorded grading is
  reused when the replayed patch is identical. The records must then be
  equal apart from `campaign_id`, `started_at`, `finished_at`,
  `timestamp`, `request_id`, `latency_ms`, `seconds`, `elapsed_s`,
  `cached`, `attempts` (retries), `limiter_wait_s`, `resumes`,
  `provider_events`, the 429/503/other counts and `git_revision`: the
  timings, IDs and the provider-side events a replay cannot see. An
  attempt that ended on the time cap is reported as not replayable (active
  time is not reproduced).

### Consequences

The replay check needs the persistent response cache and the exec logs on
the machine that ran the campaign; neither is committed. Its result is
written to `<stem>_replay.json`.

---

## 2026-12-14 — Scratch files in the graded patch: the rule stays uniform, W4 reports them; patch rule `w2-v3`

**Status:** Accepted (owner, PR #4 review)
**Milestone:** v1 W2 — review; W4 reporting

### Context

Under `w2-v2` the uniform patch keeps every non-test file the agent left:
reproduction scripts, `fix_*.py` helpers, generated data, `.orig` and
`.rej` files (W2 report, decision needed 1). None changed a W2 verdict, but
an untracked script can break test collection for any condition.

### Decision

- **Option (a):** the rule stays uniform and needs no per-repository
  knowledge. W4's summary reports, per condition, how many graded patches
  add files that were not tracked at the base commit (test files already
  excluded), and how many such files there are in all. Option (b),
  narrowing the rule to source directories, is rejected: it needs a
  per-repository source rule that the gold-patch check would have to
  validate on every task.
- **Rule `w2-v3`** also leaves out `*.orig`, `*.rej` and `*.bak` (matched on
  the lower-cased file name), the leftovers of `patch` and of editors. Every
  attempt records the rule it was extracted under, and the extraction and
  the B1 prompt record take that version, so the W2 records (`w2-v2`)
  replay under `w2-v2`. Working-tree snapshots (resume) keep these files.
- The 14-task gold check, re-run under `w2-v3`: 37 gold files, **0
  dropped**, and no gold file has one of the three suffixes
  (`experiments/w2/gold_patch_rule.json`).

---

## 2026-12-14 — Calls are the only budget; tokens are a reported metric with a safety ceiling

**Status:** Accepted (owner, PR #4 review); amends plan §3.2 decision 6
**Milestone:** v1 W2 — review

### Context

In W2 the 1.5M token cap bound first: 4 of the 8 cap endings were on tokens,
at 51–59 calls, because the whole conversation is resent each turn. A token
budget therefore depends on each repository's context size, and the call
budget the README states would not be the one that binds.

### Decision

- The budget per attempt is **60 model calls** and 1,800 s of active time,
  identical for B0, B1 and P.
- Tokens are a reported metric (input and output, per call and per
  attempt), not a budget.
- A **safety ceiling of 4,000,000 tokens** (`TOKEN_SAFETY_CEILING`) stays,
  so that a runaway context cannot exhaust the per-minute token limit for a
  whole campaign. It is 60 calls at the largest single call measured in W2
  (65,438 tokens: 3,926,280, rounded up). A test recomputes that maximum
  from the committed W2 records. The ceiling cannot bind before the call cap
  unless the average call exceeds 66,666 tokens; W2's largest single call
  was 65,438. That can change on 3.5, so ceiling hits are reported.
- A ceiling hit is still recorded as `budget_exhausted` with
  `cap_hit: "tokens"`, and the report lists every such attempt.
- Records keep the caps they ran under: W2's records carry 1.5M and replay
  under 1.5M. A resumed W2 campaign is refused, because its caps changed.

---

## 2026-12-14 — The dataset revision is pinned and graded from a verified local copy

**Status:** Accepted (owner, PR #4 review)
**Milestone:** v1 W2 — review

### Context

Our loader passed the pinned revision (`34d5a58864acf91613740a09ec5d205228dcfa39`),
but the official grader was given the dataset's Hub name and read its main
branch. In offline mode `datasets.load_dataset` falls back to the newest
cached snapshot whatever revision is asked for, so the cache alone does not
enforce the pin.

### Decision

- `tasks.require_pinned` refuses any revision that is not a full 40-character
  commit SHA (for example `main` or a short SHA). The loader, the manifest's
  pools, `OfficialGrader` and the W4 validation grader all call it. Tests
  check that grading refuses an unpinned revision.
- `scripts/snapshot_dataset.py` writes the pinned revision once to
  `state/devagent/datasets/<revision>.jsonl` (rows sorted by split, keys
  sorted) with a sidecar recording dataset, revision, row count and sha256.
  `open_dataset_copy` refuses a missing copy, a copy of another dataset or
  revision, or one whose bytes changed.
- Campaigns and the W4 validation load tasks from that copy. The official
  SWE-rebench fork is given the task's one row of it as a local `.jsonl`
  (its `--dataset_name` accepts one), with `HF_HUB_OFFLINE=1` and
  `HF_DATASETS_OFFLINE=1`, so grading needs no network. One row, because
  the dataset lists every task twice (its month and `test`: 1,720 rows,
  860 instances) and the fork ignores the split for a local file: given the
  whole copy, it would evaluate the instance twice under one run ID.
  `write_instance_dataset` refuses an unknown instance or rows that differ.
  The fork's own loader, run with the network namespace removed, reads
  exactly that row. The run header, every run record and each official verdict
  carry the revision and the copy's sha256. The run's fixed configuration
  includes them, so a resume on another copy is refused. An eval manifest
  pinned to another revision is refused.
- The preflight's Hub check (`hub_main_sha`) is removed: it needed the
  network and checked the wrong thing (main, not the pin).
- Copy made on 2026-12-14 from the cached snapshot of that revision: 1,720
  rows, sha256 `66eef490d24761523b804de04af773cfec6c26e2c70057bf5a047db9a44bce3d`.
- `scripts/smoke_attempt.py` (W1 T8) still reads the Hub by name. It is
  superseded by `run_campaign.py` and is not used for graded runs.

---

## 2026-12-14 — The rate-limit ledger lives outside the cache

**Status:** Accepted (owner, PR #4 review)
**Milestone:** v1 W2 — review

### Decision

- A new setting, `state_dir` (`DEVAGENT_STATE_DIR`, default
  `state/devagent`, git-ignored), holds state that must outlive the cache.
  The ledger is `state/devagent/ratelimit/ledger.json`. Settings refuse a
  `state_dir` equal to or inside `cache_dir`, so deleting the cache cannot
  delete the ledger; a test deletes the cache and checks the ledger.
- On first use, a ledger at the old path is adopted under the ledger's file
  lock. It is copied only when the new file is absent, a malformed legacy
  file is refused, and the old file is renamed `ledger.json.adopted`. The
  real ledger was adopted with identical per-day counts.
- The response cache and the exec logs stay under `.cache/`: the replay
  check still needs them (W2 report, risks).

---

## 2026-12-17 — Pre-registration: the W3 floor probe on `gemini-3.5-flash-lite`

**Status:** Accepted (owner, 17 Dec 2026). Registered and pushed before any
W3 request to `gemini-3.5-flash-lite`.
**Milestone:** v1 W3 — T1

### Purpose

W2 resolved 0 of 16 development attempts on `gemini-3.1-flash-lite`. The
probe asks whether the evaluation model clears a floor on the same tasks
before Stage 2 builds P. It is a development probe, not the evaluation: its
tasks are development-pool tasks, and none of its numbers is pooled with
any evaluation result.

### Probe date

**2026-12-17 (Pacific).** Owner rule: if the pre-registration and the
allowance commit are pushed by 2026-12-18 00:00 UTC, the probe runs on
2026-12-17 (Pacific); otherwise on 2026-12-18 (Pacific). The push time is
reported in the Stage 1 report. Every probe request is sent on the probe
date; none on any other date.

### What runs (fixed; nothing changes between the first and the last probe request)

| Item | Value |
|---|---|
| Condition | B1 only (`devagent/swe/baseline.py`) |
| Model | `gemini-3.5-flash-lite`; every `modelVersion` recorded |
| Temperature | provider default (not sent) |
| Prompts | `swe_b1.system@v2` (`f7a93a747fb95c5a`), `swe.task@v2` (`064d04b105714ad3`), `swe_b1.no_tool@v2` (`18c32989b8f49ce8`), `swe_b1.truncated@v1` (`7173e1f9997742aa`) |
| Tools | the W2 tool layer as merged in `1431b3f` (tools v1: the `view` header defect of the W2 audit is not fixed) |
| Patch rule | `w2-v3` |
| Caps | 60 model calls (the only budget), 1,800 s active time, 4,000,000-token safety ceiling |
| Tasks | the 8 W2 development tasks, in W2's order: `astronomy-commons__lsdb-1349`, `macbre__sql-metadata-625_interface`, `ultraplot__ultraplot-696`, `schemathesis__schemathesis-3778`, `pyinfra-dev__pyinfra-1679_interface`, `itsdnns__docsight-437`, `celestoai__smolvm-172`, `cs-si__eodag-2176` |
| Mode, seed | `--mode dev`, seed 0, `scripts/run_campaign.py --select w3-probe` |
| Dataset | the verified local copy of revision `34d5a58864acf91613740a09ec5d205228dcfa39` |
| Grading | ours and the official SWE-rebench grader (`e4907b7a`), on the uniform patch; a disagreement stops the campaign (W2 rule) |
| Interface | not shown (`interface_shown: false`) |

No prompt, tool, cap or B1 code change is made during the probe. If one
becomes necessary, the probe stops and the change goes to the owner.

### Allowance (amends the brief's 450; owner decision)

- `gemini-3.5-flash-lite` may make at most **480 requests** (8 attempts ×
  60 calls) on 2026-12-17 (Pacific), and **0 on every other date** from
  2026-12-12 to 2027-12-31. The allowance lapses at the next Pacific
  midnight by its date window, with no further change. Under the
  free-tier limit of 500/day.
- `config/rate_limits.json`: the W1 probe budget and the W2 zero budget
  end on 2026-12-16 (neither has a request after 2026-12-11), the probe
  budget covers 2026-12-17 only, and a zero budget covers 2026-12-18 to
  2027-12-31. W4 replaces that one with the evaluation allowance by its own
  reviewed change. A test checks every date in the range.
- With 480 and the 60-call floor, all 8 attempts can start, provided no
  request is spent on retries: a retried 429 or 503 is a request on the
  ledger. If the remaining allowance falls under 60 before an attempt, or an
  attempt pauses on the allowance, or an `infrastructure` ending cannot be
  re-run within the allowance, that task is reported as **not completed**
  and counts as **not resolved** for the decision rule. It is not run on
  another date.

### Outputs

`experiments/w3/probe_records.jsonl` (with its `_campaign.json` header and
official reports) and `experiments/w3/probe_summary.md`, headed
"Development probe: not the evaluation". Per task: resolved (official
grader), outcome class, calls, tokens per call, whether the agent ran any
test command (the W2 audit's definition: `pytest`, `python -m
pytest|unittest`, `tox` or `nox` at command position), and the paired W2
`gemini-3.1-flash-lite` B1 result from `experiments/w2/dev_records.jsonl`.

### Decision rule (a planning heuristic, not a statistical test)

- **≥ 2 of 8 resolved → GO:** proceed to Stage 2.
- **0–1 of 8 resolved → NO-GO:** stop and report; the owner re-plans
  before Stage 2.

---

## 2026-12-17 — Pre-registration: T3 validation of the evaluation candidates and the remaining development tasks

**Status:** Accepted (owner, 17 Dec 2026). Recorded before the first T3 run.
**Milestone:** v1 W3 — T3

### Scope

- The 50 evaluation candidates of `experiments/w1/swe_pools_draft.json`,
  in draw order. T3 is the only code this week allowed to load them, with
  gold and empty patches only: no model, no agent, no prompt.
- The 4 development-pool tasks not validated in W1, under the same rule
  (owner addition), so that T8 can draw from them.

### Procedure, per task

Pull the image; apply the gold patch and grade it **3 times with both
graders**; grade the empty patch (test patch only) **once with both
graders**. Apply patch rule `w2-v3` to every gold file and record any gold
file it would drop, and any gold file that touches pytest configuration
(`pytest.ini`, `pyproject.toml` `[tool.pytest*]`, `setup.cfg`, `tox.ini`,
`conftest.py`).

### Exclusion rule (pre-declared)

A candidate is **invalid** if any of these holds:

1. any of the 3 gold runs is unresolved (by either grader);
2. the empty patch resolves (by either grader);
3. the two graders disagree on any run;
4. the image fails to pull or the container fails to start.

Invalid candidates are excluded, with the reason recorded, and **never
replaced**. A gold file the patch rule would drop is reported for the
owner's decision at the freeze (the W2 entry "Gold patches under the patch
rule"), not resolved here.

### Method details (recorded before the first T3 run)

- **The official grader cannot grade an empty patch.** The fork drops an
  empty prediction before running anything
  (`swebench/harness/run_evaluation.py`, lines 214–226, `empty_patch_ids`),
  so it would report "unresolved" without running a test. For the empty
  check, **both graders are given the same one-line sentinel patch**
  (`devagent/swe/candidates.py`, `EMPTY_CHECK_PATCH`): it adds
  `.devagent-empty-check` at the repository root, a non-Python, non-test
  file that nothing imports, and changes no code. The test patch is then
  applied and the tests run as for any prediction.
- **The empty check is also held to W1's rule** (2026-12-12, "Every task is
  validated"): the run is invalid if it passes any `FAIL_TO_PASS` test, by
  either grader (our report, or the official report's `tests_status`), as
  well as if it resolves.
- **Infrastructure failures are not validation outcomes.** Before each task
  the script checks that DNS resolves the registry and Docker answers; if
  not, it stops without recording the task. A grader that crashes without a
  verdict marks the task `error`, which is not classified and is re-run on
  resume. Rule 4 (image fails) applies to a pull failure or a container that
  will not start while the infrastructure check passes.
- Order: the 4 development tasks first, then the 50 candidates in draw
  order. Every run's raw verdict is kept in the report, so the owner can
  re-apply a changed rule without re-running.

### Batches and images

Batch A = the first 30 valid evaluation candidates in draw order; batch B =
the remaining valid ones. Batch A's images stay on disk for Week 4; the
others are pruned. The frozen manifest is not created; the owner freezes it
in Week 4 after review. Output: `experiments/w3/validation_report.json` and
`.md` (per task: status, reason, gold run times, image size).

---

## 2026-12-17 — Pre-registration: T8 dry-run task selection

**Status:** Accepted (owner, 17 Dec 2026)
**Milestone:** v1 W3 — T8

T8's 5 development tasks are a seeded draw (seed 0, the pools' draw-order
rule, `sha256("<seed>:<task>")`) from the **validated** development tasks
(W1's 10 plus any of the 4 that T3 validates), **excluding the 8 probe
tasks**. Only if fewer than 5 remain is the set filled from the probe tasks,
in the same draw order. The overlap with the probe is recorded in the T8
campaign header and the W3 report.

---

## 2026-12-17 — Unattended runs: preflight, status file, hourly cron, and halts

**Status:** Accepted
**Milestone:** v1 W3 — T2

### Decision

- **Preflight** (`devagent/swe/preflight.py`): DNS must resolve
  `generativelanguage.googleapis.com` and `registry-1.docker.io`, and
  `docker info` must answer. `run_campaign.py` checks it after loading tasks
  and before any attempt, and exits 4 with no call made. The campaign checks
  it again before each task's pull and before each attempt, and stops with
  `CampaignStop("preflight")`. A failed check is a pause, not an outcome.
- **Status file** (`<state_dir>/campaigns/<name>.status`, or
  `--status-file`): one line rewritten after every recorded attempt and at
  every stop: UTC time, state, attempts done of the total, today's remaining
  calls, today's ledger (requests and tokens), and the last error.
- **States:** `running`; `waiting` after a stop a later run may resume
  without review (`daily call floor`, `ledger quota`, `server quota`,
  `preflight`, `sandbox`); `halted` after any other stop (`error`, a grader
  disagreement, a grading failure, repeated infrastructure endings), which
  W2's rules send to the owner for review; `done`.
- **Cron** (`scripts/campaign_cron.py`): an hourly crontab entry runs the
  campaign under a non-blocking `flock`. It does nothing while another run
  holds the lock, or when the status says `halted` or `done`; the owner
  deletes the status file after reviewing a halt. Hourly rather than at
  Pacific midnight: Ubuntu's cron reads the system zone (UTC here) and
  ignores `CRON_TZ`, and an hourly run also recovers from a crash or an
  outage. On a day whose quota is spent, a run stops at the daily floor
  before any call.

### Consequences

- The crontab entry is installed for the W4 campaign once its manifest is
  frozen; none is installed in W3.
- Cron and the campaign run only while the WSL distro is up. Under WSL2 the
  distro can stop when no `wsl.exe` session is attached, which a W4 day
  must guard against (W3 report, risks).
- The probe's process loaded the runner at `145af97` before this change
  landed; its own records and behaviour are unaffected.

---

## 2026-12-18 — Plan amendment: W3 re-plan after the 3.5 probe's NO-GO

**Status:** Accepted (owner, 18 Dec 2026)
**Milestone:** v1 W3 — amends `WEEK3_BRIEF.md` and plan revision 4

### Context

The W3 floor probe (B1 on `gemini-3.5-flash-lite`, 2026-12-17 Pacific)
resolved 0 of 8 development tasks: NO-GO under its pre-registered rule
(`experiments/w3/probe_summary.md`). Six of the seven completed attempts ended
at the 60-call cap. The owner accepted the NO-GO, and also accepted the resume
after the DNS halt (pre-registered re-runs, an empty diff over the B1 path).

### Decision

1. **Budget-exhaustion analysis first, with 0 model calls.** It covers the 7
   scored probe records and the 16 scored W2 development records (B0 and B1
   on 3.1). Per attempt it reports calls by tool, calls before the first
   edit, calls before the first view of a gold-patch file, repeated views of
   a file, view-window sizes, test runs, and context growth per turn. The
   gold patch is used only to locate files, for development tasks only, and
   never reaches a prompt or a tool. Output:
   `experiments/w3/budget_analysis.{json,md}` (`scripts/analyse_budget.py`).
   It is reported to the owner before any Stage 2 code.
2. **Stage 2 as briefed, plus:**
   - (a) **tools v2**, shared by B1 and P: a whole-function/symbol view and
     larger default view windows, plus the view-header fix already briefed;
   - (b) **a deterministic localisation tool for P's Code Explainer.** It
     ranks files and symbols against the problem statement over a per-task
     repository index, offline and reproducible. The retrieval method
     (BM25 with ripgrep, or the paper's MiniLM embedder) is the owner's
     choice on the analysis report and is recorded here when made.
3. **All development work runs on `gemini-3.1-flash-lite`.** 3.5 is used only
   by the P probe below.
4. **P probe at the end of Stage 2.** P runs on the same 8 development tasks
   on `gemini-3.5-flash-lite`. It is pre-registered in this file before any
   call, with a new date-scoped allowance of 480 requests on one Pacific date
   and 0 on every other date (tested). The date is fixed in the
   pre-registration. **Rule:** ≥ 2 of 8 resolved (official grader) →
   proceed to Stage 3 and the freeze; 0–1 → stop and report to the owner.
5. **A runner halt means stop and ask.** After any `halted` stop, and after
   any stop of the T3 validator, nothing is resumed without the owner's
   approval, even where a pre-registered re-run would allow it.
6. **Network-dependent tasks.** The exclusion rule stays as pre-registered:
   a task whose gold runs fail in our network-less sandbox but pass under the
   official grader is invalid (`graders_disagree`). The cause is confirmed
   per task (reframe-3660; pdm-3759 and azure-search-openai-demo-3025 still to
   confirm) in the W3 report.
7. **Unattended W4.** A tested way to keep the WSL distro running unattended
   is proposed in Stage 2. No Windows setting is changed without the owner's
   approval.

---

## 2026-12-18 — Amendment to the T3 exclusion rule: pull failures caused by the infrastructure

**Status:** Accepted (owner, 18 Dec 2026)
**Milestone:** v1 W3 — T3; amends rule 4 of "Pre-registration: T3 validation"

### Context

The 20th evaluation candidate in draw order was classified invalid under rule
4. Its pull failed with a transport error: `short read: expected 3280218460
bytes but got 633026090: unexpected EOF`. The infrastructure check before the
next task then failed (`DNS cannot resolve registry-1.docker.io`). The
pre-registered text applied rule 4 because the check had passed before that
task started. The evidence shows a network outage, not a broken image.

### Decision

1. **Retries.** A pull that fails on a *transport error* is retried 3 times,
   after waits of 30, 60 and 120 s. A transport error is one caused by the
   connection: a short read or unexpected EOF, a connection reset, refused or
   timed out, an i/o or TLS-handshake timeout, a DNS failure, or an
   unreachable network. A registry answer (`manifest unknown`, `not found`,
   `denied`, `unauthorized`) is not a transport error and is not retried.
2. **Classification.** If the pull still fails on a transport error, the
   infrastructure check (DNS for the registry, and Docker answering) runs at
   once.
   - If the check fails, the failure is the infrastructure's. The task is
     marked `error`, is not classified, and is re-run on resume.
   - If the check passes, rule 4 applies as written (invalid).
   - Any other pull failure is rule 4 at once.
3. **Applied to every task.** Records made before this amendment are
   re-examined from the validator's log
   (`validate_candidates.py --amend-from-log`). A rule-4 record whose pull
   error is a transport error, and whose result line is followed directly by
   the next task's failed infrastructure check, becomes `error`. Its earlier
   classification and the three log lines are kept in the record under
   `amended_from`. In the current report this applies to exactly one task, the
   one above. It is re-run when T3 restarts, which waits for the owner's
   confirmation that DNS pinning is applied.
4. **Earlier tries are kept.** A task re-run after an `error` keeps every
   earlier try under `earlier_tries`.

Code: `devagent/swe/candidates.py` (`is_transport_error`, `pull_with_retries`,
`amend_pull_failures_from_log`), with tests for each branch.

---

## 2026-12-18 — Tools v2 (W3 T4), shared by B1 and P

**Status:** Accepted (owner, 18 Dec 2026: "symbol/whole-function view, larger
default windows, view header fix")
**Milestone:** v1 W3 — T4

### Decision

Every attempt records `tools_version`. B0's is `mini-swe-agent-bash`. `v1` is
the W2 and W3-probe toolset, kept byte for byte. `v2` is used by B1 and P from
Stage 2 on, and differs from v1 in three ways only:

1. **`view_symbol(path, symbol)`** shows a whole Python function, method or
   class by name, with its decorators and line numbers.
   - `symbol` is a name (`parse`) or a qualified name (`Parser.parse`). An
     exact qualified match wins over a suffix match; other matches are named in
     the header.
   - An unknown name lists the file's functions and classes with their line
     spans (at most 60).
   - Symbols come from `ast`, run inside the container with the task's own
     interpreter (`/opt/conda/envs/testbed/bin/python`, else `python3`).
   - Bounded like `view`: at most 400 lines, then the output limit.
2. **Minimum window.** A `view` asking for fewer than **100** lines is widened
   to 100, starting up to **10** lines before `start_line`, and the header says
   so. The default with no `end_line` is unchanged at 400 lines.
   - Why: in the budget analysis (`experiments/w3/budget_analysis.md`) agents
     re-viewed the same file 9–13 times per attempt (median). On 3.5, up to
     21 of 39 views were 30 lines or fewer.
3. **The view header states the lines actually shown.**
   - v1 cut characters from the middle of an over-limit output, but its header
     still said `lines 1-400`.
   - v2 cuts whole lines from the middle and says, for example,
     `lines 1-118 and 284-400 of 400; lines 119-283 are not shown`.
   - A fail-first test documents v1's wrong header and checks v2's.

The output limit (16,000 characters), the view cap (400 lines) and every other
limit are unchanged.

### Consequences

- W2 and W3-probe records carry no `tools_version` and replay as v1. A replay
  drops the key from the replayed record when the original lacks it. Checked:
  W2 development 16/16 and W3 probe 7/7 identical, 0 provider calls.
- `swe.task@v2` and B1's other prompts are unchanged; the tool declarations
  carry the new mechanics.

---

## 2026-12-18 — P's localisation tool: BM25 with an identifier boost, at symbol level

**Status:** Accepted (owner, 18 Dec 2026: "BM25 + ripgrep boost at symbol level
(functions/classes with docstrings), returning code spans … No MiniLM").
Parameters fixed here **before any recall was measured**.
**Milestone:** v1 W3 — T5

### Decision

`devagent/swe/localise.py`, version `bm25-ident-v1`. It is deterministic and
offline: no model, no embedding, no network. It runs inside the task's
container through the sandbox's `exec`, so it is in the exec log and replays
like any tool.

- **Index.** Every tracked `.py` file that the patch rule does not treat as a
  test file, up to 1 MB, parsed with `ast`. One document per symbol:
  - a function or method: its whole source, decorators and docstring
    included;
  - a class: its header (decorators, `class` line, docstring and class body,
    up to its first method), so methods rank on their own;
  - a module: its path and first 40 lines.

  Every document includes its path tokens.
- **BM25.** k1 = 1.2, b = 0.75. Tokens are identifiers, lowercased, plus their
  snake_case and camelCase parts. Each token is at least 2 characters and not
  in a short stopword list. The query is the problem statement.
- **Identifier boost** (the "ripgrep boost").
  - The statement's code-like identifiers count: those in backticks, with an
    underscore, part of a dotted name, with an inner capital, or followed by
    `(`, of 3 characters or more.
  - They are matched as fixed strings on word boundaries, case sensitive, as
    `rg -w -F` matches ASCII identifiers. This runs inside the index script
    because not every task image ships `rg`.
- **Score.** `bm25 / max_bm25 + 0.5 × min(3, identifiers matched) + 1.0 ×
  [the symbol's own name is one of them]`. Ties are broken by path, then by
  start line.
- **Output.** The top 10 spans, each with path, qualified name, kind, line
  span, score and code (numbered, at most 60 lines). P's Code Explainer gets
  the tool. Its handoff carries spans with their code, not file names.

### Recall check (0 model calls; gold used for scoring only)

`scripts/localisation_recall.py` runs the tool with each task's problem
statement on every validated development task. These are W1's validated tasks
plus those T3 validated, development pool only. Each runs in the task's own
container, and the results are scored against the gold patch on the host. The
gold patch never enters the container: the script asks the container only for
the ranking and for every file's symbol spans.

- **Gold files:** Python, non-test files the gold patch changes that exist at
  the base commit. New files and non-Python files are counted, not scored.
- **Gold-touched symbols:** for each hunk, the base-side lines it removes or
  changes, or for a pure addition the base line before it. Each line maps to
  its innermost enclosing function or class. Lines at module level are
  counted separately.
- **Reported:**
  - file recall@5 and symbol recall@5: the share of gold files and of
    gold-touched symbols among the top 5 spans, averaged over tasks with a
    non-empty denominator;
  - hit@5: at least one in the top 5;
  - the same at 10.

The result is reported as measured. The parameters are not tuned on it; a
change would be a new version with its own entry.

### Result (measured 2026-12-18; `experiments/w3/localisation_recall.{json,md}`)

13 validated development tasks (10 from W1, 3 from T3), 0 model calls.

| Measure | @5 | @10 |
|---|---|---|
| File recall (mean over tasks) | 0.513 (n = 13) | 0.667 (n = 13) |
| Symbol recall (mean over tasks) | 0.246 (n = 12) | 0.315 (n = 12) |
| Tasks with a gold file ranked | 9 / 13 | 10 / 13 |
| Tasks with a gold-touched symbol ranked | 6 / 12 | 6 / 12 |

One task's gold lines are all at module level, so it has no gold symbols
(n = 12). The tool finds the right file more often than the right function.
That supports handing over spans *and* letting the Explainer read on with
`view_symbol` and `search`, rather than handing over the top spans
unread.

## 2026-12-18 — P: the role pipeline (W3 T5)

**Status:** Accepted for the P probe. The items under "Decisions needed" are
proposals awaiting the owner.
**Milestone:** v1 W3 — T5

### Decision

`devagent/swe/pipeline/`, graph version `p-v1`: a LangGraph `StateGraph`.

- **Roles, in order:** Code Explainer → Test Generator → Code Generator →
  Verify (harness) → Debugger (at most 3 rounds, each followed by Verify) →
  Documentation Writer (one call, only after the gate passes).
- **Tools** (tools v2, the same implementations as B1):

  | Role | B1's tools | Its own tools |
  |---|---|---|
  | Code Explainer | view, view_symbol, search, run | `localise`, `handoff(spans, summary)` |
  | Test Generator | the same, plus edit and create (test files only) | `handoff(path)` |
  | Code Generator | view, view_symbol, search, run, edit, create | `done`, `abstain` |
  | Debugger | the same as the Code Generator | `done` |
  | Documentation Writer | none | none (text only; recorded, not graded) |

- **Typed handoffs** (Pydantic models in `pipeline/state.py`), checked by the
  harness. A refused handoff is a tool error the role sees, and it goes on.
  - **Spans.** The Explainer gives `path:start-end` lines (at most 8). The
    harness fills in each span's current code from the repository (at most
    100 lines per span, 400 in all). Later roles receive the code, not file
    names.
  - **Reproduction test.** It must be a test file (excluded from the
    patch), new or changed, and fail on the current code. pytest exit 1
    counts; exit 2 (collection error, e.g. an import of a symbol the fix will
    add) counts unless the test itself is broken (a syntax error, or a file
    or usage error).
- **Context isolation.** Each role, and each Debugger round, starts a fresh
  conversation with only the task prompt and the rendered handoffs. The
  Debugger gets the spans, the reproduction test, the change so far and the
  gate's result.
- **Role discipline.** Source edits made before the Code Generator (through
  `run`) are reverted by the harness when the Explainer or the Test Generator
  hands over, and recorded (`reverted`).
- **Out of calls.**
  - The Explainer: the harness hands over the localisation tool's top 5
    spans, marked `forced`.
  - The Test Generator: no reproduction test (see the gate).
  - The Code Generator: its current diff is checked (P-pre with
    `declared: false`).
  - A Debugger round: Verify runs.
- **Outcomes.**
  - Gate passed: the Documentation Writer, then `submitted` with the gated
    patch.
  - Gate failed after the last Debugger round: `abstained`, with no patch.
  - **P-pre** is the Code Generator's first patch declared done. It is
    recorded and graded separately (`grading.pre`); when it equals the
    final patch it is not graded twice.
- **Parity with B1:**
  - the same model, no temperature, the same sandbox and patch rule (w2-v3);
  - the same caps, across all roles: 60 calls, 1,800 s of active time
    (harness steps included), and the token ceiling;
  - the same quota, infrastructure and error rules, graders and no-tool
    replies.
- **Prompts.** Each tool-using role's prompt is B1's task prompt, with these
  changes only:
  - the Overview names the role's step of B1's own Recommended Workflow;
  - "Submission" is replaced by the role's handoff mechanics (the Code
    Generator and Debugger keep B1's submission rules verbatim).

  Every other section is sliced verbatim from B1's prompt at import (tested).
  Each role prompt is fingerprinted, and the record carries the
  fingerprints. Prompts do not state role budgets, as B1 is not told its cap.

### Per-role call budgets (inside the 60-call cap)

| Role | Owner's starting point | Proposed (in use) |
|---|---|---|
| Code Explainer | 12 | **10** |
| Test Generator | 12 | **10** |
| Code Generator | 15 | **18** |
| Debugger | 3 × 5 | **3 × 6** |
| Documentation Writer | 1 | **1** |
| Total | 55 | **57** (3 left unassigned; the 60-call cap still applies) |

The budget analysis is in `experiments/w3/budget_analysis.md`:
- the first view of a gold file came early: medians of 1–5 calls across
  conditions;
- the long phase was after it: median calls before the first gold-file edit
  were 30–45, with 9–13 repeated views per attempt.

So locating code is cheap, and the cost is in re-reading it before editing.
With the localisation tool and spans handed over as code, the Explainer and
the Test Generator need less, and the calls move to the Code Generator, which
starts with the code in its context. A Debugger round starts fresh (it
re-orients, edits, re-runs the test), so it gets 6 rather than 5. Unused
calls do not roll over to the next role.

### The gate and "related tests" (proposed)

The gate passes when the reproduction test passes on the changed tree and no
related existing test regresses.

- **Related tests.** For each non-test Python file the source patch changes:
  - tracked test files named `test_<stem>.py`, `test_<prefix>_<stem>.py` or
    `<stem>_test.py` (for `__init__.py`, the package name). The `<prefix>`
    form was added after the 3.1 smoke run, before this probe was
    pre-registered. In that run, `utils/tqdm.py` had no related test
    because the repository names its test file `tests/test_utils_tqdm.py`
    and imports the module in a multi-line `from … import (…)`, which the
    single-line import patterns do not match;
  - then test files that import the module (`import a.b.c`,
    `from a.b.c import …`, `from a.b import c`; a leading `src/` or `lib/`
    is dropped).

  Name matches come first, each group sorted; at most 8 files, in one pytest
  run of at most 300 s.
- **Regression:** a related test that passed on the base commit does not
  pass on the changed tree. Base outcomes come from the same command after
  reverse-applying the source patch, which is re-applied at once; they are
  cached per test file for the attempt.
- **Against gaming:** before each gate run, the reproduction test is restored
  to the content handed over, and changed related tests are restored to the
  base commit.
- **Stale bytecode.** Python trusts a `.pyc` whose source mtime (in seconds)
  and size match. So a same-size edit, or a reverse-applied patch, within the
  second after an earlier run would be tested as the old code; the offline
  tests hit exactly this. Each gate run first deletes the bytecode of the
  changed files and of every file git reports as changed.
- **Without a reproduction test** (the Test Generator ran out of calls), the
  gate is the regression check on a non-empty source patch, and its result
  says so.

### Checkpointing and resume (proposed)

Every graph node is one step: one model call of the current role with its
tools, or Verify. So LangGraph's SQLite checkpointer
(`langgraph-checkpoint-sqlite`, one database and thread per attempt under
`work/pipeline/`) saves the state after every call. That is the same
granularity, and the same `PState`, as the campaign's JSON checkpoint, which
the campaign still writes after every step. The campaign resumes P from the
JSON checkpoint, exactly as it resumes B1, so one resume path serves every
condition. `load_checkpoint` reads the same state from SQLite, and the
kill-and-resume test resumes from both stores to the uninterrupted result.
Replay is B1's: the cache plus the exec log. A replayed P record is
identical (tested).

### Records and metrics

A P record adds a `pipeline` block: budgets, per-role calls and tokens, the
role sequence, the spans, the reproduction test, every gate run, the
Debugger rounds, P-pre and the summary. Its `tool_calls` name each tool's
role and call. Records of B0 and B1 are unchanged; the W2 and probe records
still replay identically.

### Smoke run (3.1, one development task; `experiments/w3/p_smoke_records.jsonl`)

`huggingface__huggingface_hub-4056` on `gemini-3.1-flash-lite`, code at
`c7957c3`. It ended `submitted` after 44 calls, and both graders resolved it.

- Calls per role: Explainer 10 (out of calls, so the localisation spans
  were handed over), Test Generator 9, Code Generator 12, Debugger 6 + 6,
  Documentation Writer 1.
- The Explainer's `run` edits (two scratch scripts and one source file)
  were reverted at its handoff.
- The first gate failed: P-pre does not pass the reproduction test, and the
  official grader does not resolve it either. Debugger round 1 failed the
  gate again. Round 2 passed it, and that final patch is resolved.
- No related test was found (see the `<prefix>` name form above).

This is one task on the development model. It shows that the pipeline runs
end to end in a real container; it does not estimate P's resolve rate.

### Decisions needed

1. The related-tests definition and the regression rule above.
2. The gate without a reproduction test: check related tests only (as
   implemented), or treat it as a failed gate?
3. Resume from the campaign's JSON checkpoint, with SQLite as LangGraph's own
   store (as implemented), versus SQLite as the only resume source.
4. The per-role budgets (10 / 10 / 18 / 3 × 6 / 1) versus the starting point
   (12 / 12 / 15 / 3 × 5 / 1).

## 2026-12-18 — Pre-registration: the P probe on `gemini-3.5-flash-lite`

**Status:** Accepted (owner, 18 Dec 2026: "Then the P probe on 3.5 as already
approved (pre-registered, new date-scoped 480 allowance, ≥2/8 to proceed)").
Registered and pushed before any P request to `gemini-3.5-flash-lite`.
**Milestone:** v1 W3 — Stage 2

### Purpose

B1 on `gemini-3.5-flash-lite` resolved 0 of 8 (the 2026-12-17 probe, NO-GO).
This probe asks whether P clears the same floor on the same tasks before
Stage 3 and the freeze. It is a development probe, not the evaluation. Its
tasks are development-pool tasks, and none of its numbers is pooled with any
evaluation result.

### Probe date

**2026-12-18 (Pacific).** Every probe request is sent on that date; none on
any other date.

### What runs (fixed; nothing changes between the first and the last probe request)

| Item | Value |
|---|---|
| Condition | P only (`devagent/swe/pipeline/`, graph `p-v1`) |
| Model | `gemini-3.5-flash-lite`; every `modelVersion` recorded |
| Temperature | provider default (not sent) |
| Prompts | system `swe_b1.system@v2` (`f7a93a747fb95c5a`); `swe_p.explainer@v1` (`928e352d5a66d2eb`), `swe_p.testgen@v1` (`179341284fb4bc97`), `swe_p.codegen@v1` (`7f430fbb2b17f594`), `swe_p.debugger@v1` (`fd88cf9400a428c1`), `swe_p.docwriter@v1` (`85fcc06a3b6acec2`); replies `swe_b1.no_tool@v2`, `swe_b1.truncated@v1` |
| Tools | tools v2; localisation `bm25-ident-v1` |
| Role budgets | Explainer 10, Test Generator 10, Code Generator 18, Debugger 3 × 6, Documentation Writer 1 |
| Gate | as in "P: the role pipeline (W3 T5)", including the related-tests proposal |
| Patch rule | `w2-v3` |
| Caps | 60 model calls across all roles, 1,800 s active time, 4,000,000-token safety ceiling |
| Tasks | the 8 W2 development tasks, in W2's order: `astronomy-commons__lsdb-1349`, `macbre__sql-metadata-625_interface`, `ultraplot__ultraplot-696`, `schemathesis__schemathesis-3778`, `pyinfra-dev__pyinfra-1679_interface`, `itsdnns__docsight-437`, `celestoai__smolvm-172`, `cs-si__eodag-2176` |
| Mode, seed | `--mode dev`, seed 0, `scripts/run_campaign.py --select w3-p-probe` |
| Dataset | the verified local copy of revision `34d5a58864acf91613740a09ec5d205228dcfa39` |
| Grading | ours and the official SWE-rebench grader (`e4907b7a`); a disagreement stops the campaign (W2 rule) |
| Interface | not shown (`interface_shown: false`) |

No prompt, tool, budget, gate or pipeline code change is made during the
probe. If one becomes necessary, the probe stops and the change goes to the
owner.

### Allowance

- `gemini-3.5-flash-lite` may make at most **480 requests** (8 attempts ×
  60 calls) on 2026-12-18 (Pacific), and **0 on every other date** from
  2026-12-12 to 2027-12-31 except the B1 probe's 2026-12-17.
- `config/rate_limits.json`: the new budget `w3-p-probe-2026-12-18` covers
  that date only, and the zero budget `w3-after-probe-no-evaluation-model`
  now starts on 2026-12-19. A test checks every date in the range.
- As in the B1 probe: if the remaining allowance falls under 60 before an
  attempt, or an attempt pauses on the allowance, or an `infrastructure`
  ending cannot be re-run within it, that task is **not completed** and
  counts as **not resolved**. It is not run on another date.

### Outputs

- `experiments/w3/p_probe_records.jsonl`, with its header and official
  reports.
- A summary headed "Development probe: not the evaluation". Per task:
  - P resolved (official grader), and P-pre resolved;
  - outcome class, calls per role, gate runs and Debugger rounds;
  - the paired B1 3.5 result.

### Decision rule (a planning heuristic, not a statistical test)

**P resolved** means the final P attempt: a submitted, gated patch that the
official grader resolves. An abstention is not resolved; P-pre is reported
and does not count.

- **≥ 2 of 8 resolved:** proceed to Stage 3 and the freeze.
- **0–1 of 8 resolved:** stop and report.

## 2026-12-18 — Host suspend: the active-time clock across a VM pause, and detection

**Status:** Accepted (owner, 18 Dec 2026: "If a suspend can count toward the
30-minute cap, add detection … ends the attempt as infrastructure (re-run,
never scored), with a test"). The threshold, the scope and the clock change
below were approved the same day ("Approved: suspend detection (120 s, all
conditions) and wall-clock-minus-limiter-waits timing for all conditions").
**Milestone:** v1 W3 — Stage 2

### What a host suspend does to the clocks (measured, 18 Dec 2026)

The laptop slept on battery from about 12:26 to 14:23 IST. A host sleep pauses
the WSL2 VM.

- **Monotonic and boot clocks stop.** Windows started the VM (`vmmemWSL`)
  about 50.8 h before the measurement. The guest's `CLOCK_BOOTTIME` and
  `CLOCK_MONOTONIC` showed about 17.7 h. A pytest run spanning the 2-hour
  sleep reported 119 s.
- **The wall clock is resynced to the host on resume**, so it jumps forward.
- **The guest monotonic clock also runs slow while awake.** Measured after
  the resume, against the Windows clock: 173.9 s of guest monotonic time for
  180.2 s of host time, about 3.5%. Meanwhile the guest's wall clock kept pace
  (179.4 s, including `wsl` start-up latency). Sampled each minute, wall minus
  monotonic grew by about 2.2 s a minute.

### Effect on each condition

| Condition | Active-time clock | Does a suspend count toward the 30-minute cap? |
|---|---|---|
| B0 | `time.time()` (mini-swe-agent's `wall_time_limit_seconds`) | **Yes**: the resync jump is added |
| B1 | `time.monotonic()` deltas, minus limiter waits | No |
| P | `time.monotonic()` deltas per graph step, minus limiter waits | No |

Every condition also loses its open connections across a suspend, and its
container sees the wall clock jump. That can fail an in-flight model call, or
a test with a timeout.

### Rule

An attempt during which the wall clock moves more than **120 s** more (or
less) than the monotonic clock between two consecutive checkpoints is ended as
`infrastructure`, reason `host_suspend`.

- Like every infrastructure ending, it is recorded `superseded`, re-run from
  scratch with the cache on, and never scored.
- It applies to every condition (B0, B1, P).
- The check runs in the campaign's checkpoint callback
  (`devagent/swe/suspend.py`, `Campaign.suspend_watch`). The state is saved
  first, with the reason and the size of the jump; then the attempt unwinds.
- Each check starts a new interval, so slow drift does not accumulate.
- At the measured drift, 120 s takes a 55-minute step. That is longer than any
  step can last under the 30-minute cap; P's gate step is at most about
  15 minutes. Any suspend longer than about 2 minutes is caught.

A plain gap between steps is not used: on this host the monotonic clock does
not advance during a suspend, and a wall-clock gap cannot tell a suspend from
a long step.

Not covered: a suspend during grading, after the attempt's last checkpoint.
The graders' own timeouts and the grader-disagreement stop still apply there.

### Tests

`backend/tests/test_swe_suspend.py` covers the watch:

- a long step is not a suspend;
- a frozen monotonic clock with a resynced wall clock is detected;
- a backward wall-clock step is detected;
- drift does not accumulate, and the measured drift over a 30-minute step
  stays under the threshold;
- the threshold is exclusive.

Campaign tests, with B0, B1 and P run for real against a two-hour wall-clock
jump injected between the first and second checkpoints:

- the attempt ends `infrastructure`/`host_suspend` after 2 calls;
- it is superseded and ungraded;
- the re-run takes its first two calls from the cache, is submitted, and
  replays identically;
- a 100 s jump does not end an attempt.

### The P probe

No probe attempt was affected.

- The probe ran from 08:58 to 09:39 UTC, after the resume at 08:53 UTC.
- Kernel-Power logged no sleep or standby event in that window, only two
  power-source changes, at 09:34 and 09:35 UTC.
- Wall minus `CLOCK_BOOTTIME`, sampled each minute from 09:19 UTC, grew at
  the steady drift rate (about 2.1 s a minute) with no jump.
- No attempt hit the time cap. The active time per completed attempt was
  105–347 s.

### Owner decisions (18 Dec 2026)

1. **Threshold:** 120 s, as above. Approved.
2. **Scope:** all conditions (B0, B1, P), as implemented. Approved.
3. **Active time is measured on the wall clock, minus limiter waits, for every
   condition.** Approved.
   - The problem: B1's and P's active time was measured on `time.monotonic`,
     which ran about 3.5% under real time here. B0's was measured on the wall
     clock. So the conditions' 30-minute caps were not equal.
   - The change: `run_b1` and `run_p` now default to
     `devagent.swe.baseline.active_clock`, which reads `time.time()` when
     called. B0 is unchanged: mini-swe-agent's `time.time`, with limiter waits
     moved out of its clock.
   - The suspend rule removes the one case where wall-clock deltas mislead.
   - Replay is unaffected, because timings are normalised.
   - Tests:
     - `test_active_time_is_measured_on_the_wall_clock` (B1 and P) makes every
       `time.time()` read jump 1,000 s while the monotonic clock runs
       normally;
     - `test_the_time_cap_binds_on_the_wall_clock` (B1), and the P test, reach
       the 1,800 s cap that way.
   - All three tests failed on the previous monotonic default.
   - Tool `seconds` in records use the same clock.

## 2026-12-18 — Result: the P probe on `gemini-3.5-flash-lite` is NO-GO

**Status:** Recorded (owner, 18 Dec 2026: "Do not resume. Record the P probe
as NO-GO: 0/6 completed, smolvm and eodag not completed, counted as not
resolved per the pre-registration").
**Milestone:** v1 W3 — Stage 2

Development probe, not the evaluation. Pre-registered above, run on
2026-12-18 (Pacific) at `bbe82b6`.

- **Resolved: 0 of 8.** Six tasks completed: all six abstained, and none was
  resolved by either grader. **Decision: NO-GO** (rule: ≥ 2 of 8).
- **Not completed, counted as not resolved:**
  - `celestoai__smolvm-172`: three infrastructure endings (HTTP 503 "high
    demand" at the same call), so the campaign stopped on repeated
    infrastructure endings;
  - `cs-si__eodag-2176`: never started.
  - Neither is run on another date. 293 of the day's 480 requests were used.
- **P-pre:** resolved on 0 of 6. Every patch was empty.
- **B1, same model and tasks (T1 probe):** 0 of 8.
- **Every gate failure** (4 per task: after the Code Generator and after each
  Debugger round) had the reason "the change edits no source file".
- **Not one `edit` or `create` call** came from the Code Generator or a
  Debugger on any task; the only one in the whole probe was a Test Generator's
  `create`. Five of six tasks had no reproduction test.
- **Debugger rounds 2 and 3 were never sampled.** Each round saw a request
  identical to round 1's (same handoff, same failure reason, empty patch), so
  the response cache answered all 12 of their calls in every attempt.
- **No attempt was affected by a host suspend**, and no attempt hit the time
  cap.
- **Replay:** all six completed attempts replay identically from the cache.

Records: `experiments/w3/p_probe_records.jsonl` (header
`p_probe_records_campaign.json`). Summary: `experiments/w3/p_probe_summary.{md,json}`,
made by `scripts/summarise_p_probe.py` (no model call). The diagnosis of why P
made no edit on 3.5 is reported to the owner separately; no harness change
follows from this entry.

## 2026-12-18 — Cache keying: campaign, request and occurrence

**Status:** Approved (owner, 18 Dec 2026: "key = (campaign ID, request hash,
occurrence index within the attempt)").
**Milestone:** v1 W3 — Stage 2

**Problem.** The response cache was keyed by the request alone. This caused
two problems:

- An identical request made twice in one attempt got the first answer again,
  not a new sample. The P probe's Debugger rounds 2 and 3 were never sampled
  (entry above).
- A campaign could be answered from another campaign's entry whenever the
  requests matched.

**Rule.** Every campaign attempt keys its responses by
`sha256({"_keying": "campaign-occurrence-v1", "scope": <campaign ID>,
"request": <request hash>, "n": <occurrence>})`.

- The request hash is the existing key (`compute_cache_key`), unchanged.
- The occurrence is 1 + the number of earlier *answered* requests with the
  same hash in this attempt. A request that fails does not use up an
  occurrence, so the retry gets the same key.
- The occurrence counts are stored in the attempt's checkpoint. A resumed
  attempt carries on the numbering instead of restarting it.
- The counts start again for each new attempt. An infrastructure re-run of an
  attempt (same campaign, new attempt) therefore replays the superseded
  attempt's answers in order, as it did before.
- A new campaign never reads another campaign's entries.
- When a fallback model answers, the key is computed again from the fallback
  request, with the same scope and occurrence.

**Records and replay.**

- A record made under this rule carries `"cache_keying":
  "campaign-occurrence-v1"`, and its replay uses the record's own campaign ID.
- A record without `cache_keying` (every W2 and W3 record so far) replays
  under the request-hash key, as it was made.
- A record with any other keying refuses to replay (`ReplayDivergence`).
- `CACHE_SCHEMA_VERSION` is unchanged: stored entries are untouched, and only
  the file name they are looked up by changes.

**Applies to** B0, B1 and P alike, through the gateway (`LLMGateway.cache_scope`,
which the campaign sets for each attempt and clears afterwards). Calls made
outside a campaign keep the request-hash key.

**Tests:**

- `test_llm_cache_scope.py`:
  - a fresh sample within an attempt;
  - a later attempt replays the occurrences in order;
  - a new campaign never reads another campaign's entries;
  - a failure uses no occurrence;
  - a resumed attempt carries on the numbering;
  - with no scope, the key is the request hash.
- `test_swe_campaign.py`:
  - a new campaign never reads another campaign's entries;
  - a record under the request-hash key still replays;
  - a replay refuses an unknown keying.
- `test_swe_campaign_p.py`: Debugger rounds that get identical input are
  fresh samples, and the attempt replays identically.

The full offline suite passes: 2107 tests. W2 dev (16/16), W2 smoke (2/2),
the W3 B1 probe (7/7) and the W3 P probe (6/6) replay identically, with 0
provider calls.

**Audit of the records made before this rule (owner: "confirm no scored W2/W3
attempt received a cached response from outside its own re-run chain").**

What was audited:

- `scripts/audit_cache_origins.py` covers all 32 scored attempts: W2 dev, W2
  smoke, the W3 B1 probe, the W3 P probe and the W3 P smoke.
- For each cached call, it recovers the cache key by replaying the attempt.
- It reads the original request ID from the stored entry and finds the
  attempt whose uncached call produced that request.
- Attempts with no cached call are counted without being replayed. One of
  them is the W3 P smoke, which no longer replays (smoke entry).

Results (0 provider calls):

- 156 calls were answered from the cache.
- 84 came from an attempt that the scored attempt supersedes, in the same
  campaign: three re-runs, one in W2 dev and two in the W3 B1 probe.
- 72 came from the same attempt: the twelve Debugger calls of rounds 2 and 3
  in each of the six P probe attempts.
- None came from outside the attempt's own re-run chain, and none from an
  unknown origin.

The W2 and W3 results stand as recorded. Output:
`experiments/w3/cache_origin_audit.{md,json}`.

## 2026-12-18 — P v2 (`p-v2`): handoff, calls left, narrowing, budgets

**Status:** Approved (owner, 18 Dec 2026), components (a)–(c). The
interpretation of (a) below, a token cap on that handoff, and the Code
Generator's lost `abstain` once narrowed were confirmed the same day; see
"P v2: owner confirmations and the handoff's token cap" below.
**Milestone:** v1 W3 — Stage 2

These are P-only changes. B0, B1, the tools, the gate, the caps, the patch
rule and the graders are unchanged. p-v1 stays selectable (`run_p(version=
"p-v1")`), so the W3 P probe and smoke still replay: a replay takes the
version from the record (`prompts.task.graph_version`).

### P components

**(a) The Explainer's spans, with code inline, reach the Code Generator.**

- *What p-v1 did.* p-v1 already put the code inline in every span handoff.
  But in all 7 P probe attempts and in the 3.1 smoke, the Explainer ran out
  of calls without handing over. The Code Generator therefore received the
  localisation tool's top 5 spans, not anything the Explainer had found.
- *What p-v2 does.* When the Explainer runs out of calls, the forced handoff
  is built from the code the Explainer viewed: each `view` and `view_symbol`
  range, most recent first, with the current code inline.
  - The same limits as a voluntary handoff apply: at most 8 spans, 100 lines
    a span and 400 lines in all.
  - A range that overlaps one already taken is skipped.
  - If fewer than 5 spans result, the localisation tool's matches fill up to
    5.
  - The handoff says how many spans are the Explainer's own (`explored` in
    the record).
- A voluntary handoff is unchanged.

**(b) Calls left, and narrowing.**

- The calls left are shown as "Model calls left for your step: N of B."
  - The role's opening prompt shows the role's budget.
  - After each turn, the count appears in the last tool result (field
    `calls_left`), or at the end of the harness's reply to a turn without
    tools.
  - The Gemini adapter sends no text on a tool turn, so the count goes in
    the function response. No adapter change, and B1's requests are
    unchanged.
- When a third of the role's calls or fewer are left (`3 × left ≤ budget`),
  the role's tools narrow to the following, and the count's note names them:

  | Role | Narrowed tools |
  |---|---|
  | Explainer | `view_symbol`, `handoff` |
  | Test Generator | `view_symbol`, `edit`, `create` (test files only), `handoff` |
  | Code Generator | `view_symbol`, `edit`, `create`, `done` |
  | Debugger | `view_symbol`, `edit`, `create`, `done` |

  - "done" is read as each role's finishing tool: `handoff` for the
    Explainer and the Test Generator.
  - The Code Generator cannot `abstain` once narrowed.
  - A call to a narrowed-out tool is a tool error that lists the tools
    available.
  - The narrowed turns are the last 4 of the Explainer's 12 calls, the last
    2 of the Test Generator's 8, the last 7 of the Code Generator's 22, and
    the last 1 of each Debugger round's 5.
- One paragraph is added to each tool-using role prompt's "Handing over"
  section to explain the count and the narrowing. Everything else in the
  prompts is unchanged.
- The Documentation Writer has no tools, so its prompt (v1) and its single
  call are unchanged.

**(c) Budgets.**

| Version | Explainer | Test Generator | Code Generator | Debugger | Documentation Writer | Total |
|---|---|---|---|---|---|---|
| p-v2 | 12 | 8 | 22 | 3 rounds × 5 | 1 | 58 |
| p-v1 | 10 | 10 | 18 | 3 × 6 | 1 | 57 |

The attempt's cap of 60 calls is unchanged.

**Not changed** (owner: not approved):

- no diff or whole-file write tool;
- tool calls written as text are not parsed.

### Fingerprint of p-v2

`graph_version: p-v2`; system prompt `swe_b1.system@v2` `f7a93a747fb95c5a`
(B1's, unchanged).

| Role | Prompt | Fingerprint |
|---|---|---|
| Explainer | `swe_p.explainer@v2` | `d43ea306f963830f` |
| Test Generator | `swe_p.testgen@v2` | `e1b2efb32eacd752` |
| Code Generator | `swe_p.codegen@v2` | `7fcd967b5bed4961` |
| Debugger | `swe_p.debugger@v2` | `1ce0585d7479f184` |
| Documentation Writer | `swe_p.docwriter@v1` | `85fcc06a3b6acec2` (unchanged) |

### Tests

In `test_swe_pipeline.py`:

- the calls-left display in prompts, in tool results and after a turn
  without tools;
- the narrowing at a third of the calls left: the tools sent, the note, and
  the refusal of a narrowed-out tool;
- the narrowed sets and turn counts per role;
- the explored-span handoff;
- p-v1 requests carry no count and keep the full tool sets;
- the v1 and v2 fingerprints differ;
- the budget totals.

In `test_swe_campaign_p.py`: a p-v1 record replays as p-v1 under the p-v2
default.

The full offline suite passes: 2118 tests. All 31 real W2 and W3 records,
including the six p-v1 P probe attempts, replay identically with 0 provider
calls.

## 2026-12-18 — Evaluation-pool IDs: a repository-wide check

**Status:** Approved (owner, 18 Dec 2026: "Replace evaluation-pool IDs in
DECISIONS.md with draw-order references; extend the eval-ID check to the
whole repo except experiments/w3/validation_report.*").
**Milestone:** v1 W3 — Stage 2

**Replaced.** Five mentions of three evaluation-pool tasks in the entry
"`interface` field" were replaced with draw-order references: the 10th, 14th
and 33rd evaluation candidates in draw order. The mentions had been there
since `fc1e530`.

- The 14th candidate's example `interface` text was removed with its ID,
  because the class and method names would identify the task. The entry
  keeps the fact that it shows a class name and a method signature.
- Every count and conclusion in that entry is unchanged.

**The check** (`test_swe_candidates.py`) now covers every file git lists,
tracked or untracked but not ignored. It names offending files with draw
positions, never the IDs. Only these files may name an evaluation-pool task:

- `experiments/w3/validation_report.{json,md}`: T3's report (working
  agreement).
- `experiments/w1/swe_pools_draft.json`: the pool definition the check reads.
- `experiments/w1/swe_stats.json`: W1's statistics, a research artifact
  recorded in W1, which this rule does not rewrite. Exception confirmed by
  the owner (18 Dec 2026: "exempt swe_stats.json").

Ignored paths (`.cache/`, `state/`, the dataset copy, the official grader's
runs) are not part of the repository and are not checked.

## 2026-12-18 — P v2: validation on the 3.1 smoke task

**Status:** Recorded (owner, 18 Dec 2026: "Validate on the 3.1 smoke task
with 0 new calls where possible, otherwise ≤ 60 calls on 3.1").
**Milestone:** v1 W3 — Stage 2

**Why calls were needed.** p-v2's prompts and requests differ from p-v1's,
so no cached response could answer them; a validation with 0 calls was not
possible.

**Run.**

- Campaign `w3-p-v2-smoke`: P `p-v2` on `huggingface__huggingface_hub-4056`
  (a development task, not one of the 8 probe tasks), on
  `gemini-3.1-flash-lite`.
- Pacific date 2026-12-18. **30 requests** on 3.1 that day; no 429 or 503.
- Code at `5d694f0`. The record says `dirty`: the next commit's two files
  (DECISIONS.md and an eval-ID test) were being edited during the run, and
  neither is P code.

**Result.**

- `submitted` after 30 calls. **Resolved by both graders**, and P-pre is the
  same patch.
- Calls by role:
  - Explainer 10: it **handed over itself**, on a narrowed turn, one span;
  - Test Generator 8: it handed over a reproduction test;
  - Code Generator 11: edits at calls 19 and 22, then `done`;
  - Documentation Writer 1.
- The gate passed on its first run, so no Debugger round was needed.
- Gemini accepted a narrowed tool list alongside earlier calls to tools no
  longer offered. One narrowed-out call (the Test Generator's `run`) was
  refused with the list of available tools, as designed.
- 0 cached calls, keying `campaign-occurrence-v1`. The record replays
  identically with 0 calls (`p_v2_smoke_records_replay.json`).

**Comparison with p-v1 on this task (code `c7957c3`):** 44 calls; the
Explainer ran out of calls; the gate passed only after Debugger round 2;
P-pre was not resolved.

This is one task on the development model. It shows that p-v2 runs end to
end and that the narrowing works with the provider. It does not estimate
P's resolve rate.

Records: `experiments/w3/p_v2_smoke_records.jsonl`, with its header and
official reports.

## 2026-12-18 — P v2: owner confirmations and the handoff's token cap

**Status:** Approved (owner, 18 Dec 2026: "(1) the exhausted-Explainer
handoff as you describe, with a token cap on the handoff, recorded in
DECISIONS; (2) keep no-abstain after narrowing").
**Milestone:** v1 W3 — Stage 2

**Confirmed:**

- Component (a) of "P v2" as recorded: an Explainer that runs out of calls
  hands over the code it viewed, then the localisation tool's matches.
- Once its tools narrow, the Code Generator has no `abstain`.

**Token cap.** The code in an exhausted Explainer's handoff is capped at
**4,000 estimated tokens** (`EXPLORED_HANDOFF_MAX_TOKENS`). The estimate is 4
characters a token, the one `estimate_request_tokens` uses.

- The cap applies on top of the line limits: 8 spans, 100 lines a span, 400
  lines in all. A voluntary handoff's 400 lines are about 4,000 tokens.
- The Explainer's viewed spans are taken most recent first. A span that only
  partly fits is cut to the whole lines that fit, with the usual "not shown"
  marker. Once nothing more fits, no further span is added.
- A localisation match tops the handoff up only if it fits whole.
- p-v1 and a voluntary handoff are unchanged.

**Effect on recorded runs:** none.

- The validation run (`w3-p-v2-smoke`) had a voluntary handoff, so the cap
  never applied, and its record still replays identically.
- No P prompt changes, so the p-v2 fingerprints are unchanged.

**Test:** `test_an_exhausted_explainers_handoff_is_cut_to_its_token_cap`.

## 2026-12-18 — Clean-tree campaigns and a per-date daily limit

**Status:** Approved (owner, 18 Dec 2026: "The probe must run from a clean,
committed tree: no edits during either campaign, and abort if the record
would be dirty"; "480 allowances for 3.5 and 3.1 on that date only").
**Milestone:** v1 W3 — Stage 2

**Clean tree** (`scripts/run_campaign.py`, `CLEAN_TREE_SELECTIONS`;
`Campaign.tree_check`; `campaign.tree_problem`). For a clean-tree selection
(so far only `w3-p-select`), "clean" means HEAD is the starting commit and
`git status` shows no change except the campaign's own outputs. The own
outputs are its records, its header, its official reports and its replay
file, which a resumed campaign already has. Ignored paths do not count.

- **Before anything is read:** the script refuses to start (exit 2) unless
  the tree is clean.
- **Before each task, each attempt and each record:** the campaign checks
  again. If the tree has changed, it stops with `dirty tree`, a halt (stop
  and ask), before the record is written. The attempt's checkpoint is kept,
  so a later run can record it without a new call.
- **The record's `git_revision.dirty`** is `false` exactly when the start
  check passed.
- **Two campaigns in a row:** the first campaign's outputs are new files,
  so they must be committed before the second campaign starts.

**Per-date daily limit** (`devagent.llm.ratelimit`, `daily_overrides`). A
model's daily request limit can now differ on one named Pacific date. Before
this, a budget could only lower the daily limit, never raise it, so 3.1 could
not get 480 on one date. Every other date keeps the model's
`requests_per_day`.

**Tests:**

- tree checks before tasks, attempts and records;
- a stopped attempt is recorded later without a new call;
- `tree_problem` on a real repository;
- the script's refusal before loading;
- the daily override on its date only.

## 2026-12-19 — Pre-registration: P v2 on both models, and the model-selection rule

**Status:** Accepted (owner, 18 Dec 2026: "commit the pre-registration as
drafted with the config change and push before any request, with 3.1
running even if 3.5 passes"). Registered and pushed before any request of
this probe.
**Amended 2026-12-22:** the probe date moves to **2026-12-22 (Pacific)**.
**Milestone:** v1 W3 — Stage 2

### Amendment (2026-12-22): the date moves to 2026-12-22

**Status:** Accepted (owner, 22 Dec 2026: "the 2026-12-19 run made no model
call (preflight DNS failure), so the date moves to 2026-12-22 (Pacific)").
Committed and pushed before any request of this probe.

- **What happened on 2026-12-19.** The scheduled run started late, at
  14:57 IST rather than 13:30 IST; the host was most likely asleep until
  then. The 3.5 campaign's preflight then could not resolve
  `generativelanguage.googleapis.com` or `registry-1.docker.io`, and it exited
  before any request. The 3.1 campaign never started. The ledger has no
  request on 2026-12-19 for either model. No record of this probe exists.
- **What changes:** only the date and the date-scoped allowances.
  - 3.5 may make at most 480 requests on 2026-12-22 (Pacific) only, in the
    budget `w3-p-select-3.5-2026-12-22`.
  - 3.1 may make at most 480 requests on 2026-12-22 (Pacific) only, in the
    daily override `w3-p-select-3.1-2026-12-22`.
  - 3.5 stays at 0 on 2026-12-19 to 2026-12-21
    (`w3-p-select-postponed-no-evaluation-model`) and from 2026-12-23
    (`w3-after-probe-no-evaluation-model`, which now starts then).
  - 3.1 is back at 450 on 2026-12-19.
- **The run is attended.** It starts after this amendment is pushed, on the
  clean tree. If the 3.5 campaign has not started by 23:00 IST on
  2026-12-22, the probe stops and goes back to the owner. T3 is not running
  and stays stopped until both campaigns end.
- **Nothing else changes:** condition, code, prompts, tools, budgets, caps,
  cache keying, tasks, order, grading, stop rules and the model-selection
  rule stay as registered below. Where the text below says 2026-12-19 for
  this probe's date, read 2026-12-22.

### Purpose

Choose the evaluation model, or stop.

- Earlier results on these 8 tasks, all on 3.5:
  - P resolved 0 of 8 on 2026-12-18 (NO-GO, P v1);
  - B1 resolved 0 of 8 on 2026-12-17.
- The diagnosis found two causes:
  - **P's design:** the Code Generator started from a fresh context with 18
    calls, and the Explainer never handed over;
  - **a cache defect:** the Debugger's rounds 2 and 3 were never sampled.
- Both are now addressed:
  - P v2 for the design;
  - campaign-scoped cache keys for the defect.
- This probe runs P v2 on both models, on the same 8 development tasks, on
  one Pacific date.

**This is the final design iteration.** If neither model reaches 2 of 8, the
probe stops and is reported. No further P change or model probe follows
without a new owner decision.

It is a development probe, not the evaluation. Its tasks are
development-pool tasks, and none of its numbers is pooled with any
evaluation result.

### Probe date

**2026-12-22 (Pacific)**, which starts at 13:30 IST on 2026-12-22 and ends at
13:30 IST on 2026-12-23 (amended; registered as 2026-12-19). Every probe
request for both models is sent on that date, and none on any other date.

### What runs

Nothing in this table changes between the first and the last probe request.

| Item | Value |
|---|---|
| Condition | P only, **graph `p-v2`**, code at this entry's commit (DECISIONS, 2026-12-18, "P v2" and "P v2: owner confirmations and the handoff's token cap") |
| Models | `gemini-3.5-flash-lite`, then `gemini-3.1-flash-lite`; every `modelVersion` recorded |
| Order | **sequential**: the 3.5 campaign first and to its end, then the 3.1 campaign. Never both at once |
| Temperature | provider default (not sent) |
| Prompts | listed below the table |
| Tools | tools v2; localisation `bm25-ident-v1`. Narrowing at a third of the calls left or fewer (p-v2) |
| Role budgets | Explainer 12, Test Generator 8, Code Generator 22, Debugger 3 × 5, Documentation Writer 1 (58 in all) |
| Exhausted-Explainer handoff | the Explainer's viewed code, then localisation matches; at most 4,000 estimated tokens |
| Gate | as in "P: the role pipeline (W3 T5)", with the related-tests `<prefix>` form |
| Patch rule | `w2-v3` |
| Caps | 60 model calls across all roles; 1,800 s of active time on the wall clock, minus limiter waits; 4,000,000-token safety ceiling |
| Host suspend | an attempt that spans a suspend (a jump of more than 120 s between the wall and monotonic clocks) ends as infrastructure and is re-run |
| Response cache | **keying `campaign-occurrence-v1`**, explained under the table |
| Tree | **clean and committed** (DECISIONS, "Clean-tree campaigns") |
| Tasks | the 8 W2 development tasks, in W2's order: `astronomy-commons__lsdb-1349`, `macbre__sql-metadata-625_interface`, `ultraplot__ultraplot-696`, `schemathesis__schemathesis-3778`, `pyinfra-dev__pyinfra-1679_interface`, `itsdnns__docsight-437`, `celestoai__smolvm-172`, `cs-si__eodag-2176` |
| Campaigns | `w3-p-select-35` and `w3-p-select-31`, `--mode dev`, seed 0, `scripts/run_campaign.py --select w3-p-select` (P only, these 8 tasks, these two models) |
| Dataset | the verified local copy of revision `34d5a58864acf91613740a09ec5d205228dcfa39` |
| Grading | ours and the official SWE-rebench grader (`e4907b7a`); a disagreement stops the campaign (W2 rule) |
| Interface | not shown (`interface_shown: false`) |

**Prompts (p-v2 fingerprints):**

| Prompt | Fingerprint |
|---|---|
| system `swe_b1.system@v2` | `f7a93a747fb95c5a` |
| `swe_p.explainer@v2` | `d43ea306f963830f` |
| `swe_p.testgen@v2` | `e1b2efb32eacd752` |
| `swe_p.codegen@v2` | `7fcd967b5bed4961` |
| `swe_p.debugger@v2` | `1ce0585d7479f184` |
| `swe_p.docwriter@v1` | `85fcc06a3b6acec2` |

The replies are `swe_b1.no_tool@v2` and `swe_b1.truncated@v1`.

**Response cache:** the key is (campaign ID, request hash, occurrence within
the attempt). As a result:

- no response recorded on 2026-12-18, or in any other campaign, is reused;
- a request repeated within an attempt is sampled fresh;
- only a re-run of an attempt in the same campaign replays its answers.

**Tree:**

- No repository file is edited during either campaign.
- The campaign refuses to start, or stops before writing a record, if the
  tree is not the starting commit plus its own outputs.

No prompt, tool, budget, gate, cache or pipeline code changes during the
probe. If a change becomes necessary, the probe stops and the change goes to
the owner. A runner halt stops the probe until the owner decides.

### Procedure on the day

1. **13:00 IST:** T3 (evaluation-candidate validation) is paused if it is
   running, and `experiments/w3/validation_report.{json,md}` are committed.
   The tree is then clean.
2. **From 13:30 IST** (00:00 Pacific): the 3.5 campaign
   (`experiments/w3/p_select_35_records.jsonl`).
3. The 3.5 campaign's outputs and summary are committed (no code change), so
   the 3.1 campaign also starts from a clean tree.
4. The 3.1 campaign (`experiments/w3/p_select_31_records.jsonl`).
5. Its outputs and summary are committed, and T3 resumes.

### Allowances (2026-12-22 only; amended from 2026-12-19)

- **`gemini-3.5-flash-lite`:** at most **480 requests** on 2026-12-22
  (Pacific), in the budget `w3-p-select-3.5-2026-12-22`.
  - The zero budget `w3-after-probe-no-evaluation-model` now starts on
    2026-12-23, and `w3-p-select-postponed-no-evaluation-model` (max 0)
    covers 2026-12-19 to 2026-12-21.
  - 3.5 stays at 0 on every other date from 2026-12-12 to 2027-12-31, except
    the two earlier probe dates.
- **`gemini-3.1-flash-lite`:** at most **480 requests** on 2026-12-22
  (Pacific), in the daily override `w3-p-select-3.1-2026-12-22`.
  - For that date only, this overrides the working agreement's 450 a day.
  - The measured free-tier limit is 500.
  - Every other date keeps 450.
- A test checks both models on every date from 2026-12-12 to 2027-12-31.
- As in both earlier probes, a task is **not completed** and counts as **not
  resolved** if:
  - fewer than 60 requests remain before an attempt;
  - an attempt pauses on the allowance; or
  - an `infrastructure` ending cannot be re-run within the allowance, or the
    campaign stops on repeated infrastructure endings.

  It is not run on another date.

### Outputs

- `experiments/w3/p_select_35_records.jsonl` and
  `experiments/w3/p_select_31_records.jsonl`, each with its header and
  official reports.
- Summaries from `scripts/summarise_p_probe.py`, headed "Development probe:
  not the evaluation". Each covers, per task:
  - P resolved (official grader), and P-pre;
  - calls, cache hits and edits by role;
  - gate runs and Debugger rounds;
  - the paired B1 result on the same model: the T1 probe for 3.5, W2's dev
    records for 3.1.

### Model-selection rule (a planning heuristic, not a statistical test)

**P resolved** means the final P attempt: a submitted, gated patch that the
official grader resolves. Abstentions and P-pre do not count.

1. **3.5:** if P v2 on `gemini-3.5-flash-lite` resolves **≥ 2 of 8**, the
   evaluation model is `gemini-3.5-flash-lite`.
2. **Else 3.1:** if P v2 on `gemini-3.1-flash-lite` resolves **≥ 2 of 8**,
   the evaluation model is `gemini-3.1-flash-lite`.
3. **Else:** stop and report. This is the final design iteration.

The 3.1 campaign runs after the 3.5 campaign in every case, so both results
are on record. If 3.5 reaches 2 of 8, 3.1's result does not change the
choice.

### Context (recorded before any request)

- **Earlier results on these 8 tasks:**
  - B1 on 3.1 (W2): 0 of 8;
  - B1 on 3.5 (T1 probe): 0 of 8;
  - P v1 on 3.5 (2026-12-18): 0 of 8.
- **P successes so far:**
  - the P v1 3.1 smoke run, on a different development task
    (`huggingface__huggingface_hub-4056`);
  - the P v2 validation run on that same task (30 calls, both graders
    resolved).
- **Published knowledge cutoffs:**
  - `gemini-3.1-flash-lite`: January 2025;
  - `gemini-3.5-flash-lite`: March 2026, with some domains at January 2025.

  If 3.1 is chosen, the evaluation model's cutoff is not later than 3.5's.
- **Cache audit:** no scored W2 or W3 attempt received a cached response
  from outside its own re-run chain (`experiments/w3/cache_origin_audit.md`).

## 2026-12-23 — One thinking level for B0, B1 and P

**Status:** Level chosen as the owner directed (the highest supported, unless
there is a reason against it). No call has been made with it.
**Milestone:** v1 W3 — plan revision 5

### Decision

Every call of a new B0, B1 or P attempt asks for thinking level **`high`**
(`devagent.swe.baseline.THINKING_LEVEL`), on both models.

- The Gemini adapter sends it as
  `generationConfig.thinkingConfig.thinkingLevel: "HIGH"`. The field and its
  values come from the API's discovery document (revision 20261222).
- Each call record has `thinking_level`, `thinking_level_applied` (it was in
  the payload) and `thought_tokens` (as the provider reported, or null). The
  attempt record has the level and the thought-token total.
- The level is part of the response-cache key when it is set.

### Documented levels

From the Gemini API thinking page, read on 2026-12-23:

| Model | Default | Supported |
|---|---|---|
| `gemini-3.1-flash-lite` | `minimal` | `minimal`, `low`, `medium`, `high` |
| `gemini-3.5-flash-lite` | `minimal` | `minimal`, `low`, `medium`, `high` |

- `minimal` is described as "near-off", not as off.
- The output-token limit covers thought tokens as well as the answer. Both
  models' maximum is 65,536; ours is 16,000.

### Thought tokens so far (no model calls; from the response cache)

No thinking level was ever sent before this, so every call used `minimal`.

| Model | Date (UTC) | Calls | Calls with thought tokens | Thought tokens |
|---|---|---|---|---|
| 3.1 | 2026-12-12 | 397 | 0 | 0 |
| 3.1 | 2026-12-13 | 423 | 0 | 0 |
| 3.1 | 2026-12-18 | 74 | 0 | 0 |
| 3.1 | 2026-12-22 | 386 | 0 | 0 |
| 3.5 | 2026-12-17 | 413 | 7 | 3,889 (largest call 2,775) |
| 3.5 | 2026-12-18 | 276 | 0 | 0 |
| 3.5 | 2026-12-22 | 442 | 0 | 0 |

For the calls with 0, the provider sent no thought count, and its total
equals input plus output.

### Consequences

- **Earlier results are not comparable with later ones.** Every W2 and W3
  result was at `minimal`.
- **Earlier records are unchanged.** They have no level and replay without
  one, and a request without a level keeps its old cache key. 32 recorded
  attempts (W2's 16, the B1 probe's 7, the P v2 smoke's 1 and P v2's 8 on
  3.1) replay identically with 0 provider calls.
- **Slower calls.** The 1,800 s active-time cap and the 120 s call timeout
  matter more at `high`. Plan revision 5 covers both, and the output cap.

## 2026-12-23 — Gate analysis: P v2's selection probe

**Status:** Finding (no model calls)
**Milestone:** v1 W3 — P v2 selection probe, 2026-12-22

P v2 ran on 8 development tasks on each model: 16 final attempts, none
resolved.

### The 8 submitted patches

All 8 passed the gate, and all 8 failed both graders.

| Model | Task | Reproduction test | Related test files |
|---|---|---|---|
| 3.5 | `macbre__sql-metadata-625_interface` | none | 0 |
| 3.5 | `pyinfra-dev__pyinfra-1679_interface` | yes, valid | 1 |
| 3.1 | `macbre__sql-metadata-625_interface` | none | 0 |
| 3.1 | `ultraplot__ultraplot-696` | none | 0 |
| 3.1 | `schemathesis__schemathesis-3778` | none | 3 |
| 3.1 | `itsdnns__docsight-437` | none | 4 |
| 3.1 | `celestoai__smolvm-172` | yes, **invalid** | 5 |
| 3.1 | `cs-si__eodag-2176` | none | 2 |

- **2 of 8 had a reproduction test.**
  - pyinfra's fails on base and passes with the gold patch. It checks only
    part of what the hidden tests check.
  - smolvm's fails on base, and also fails with the gold patch.
- **6 of 8 had none.** The Test Generator ran out of calls in all 6.
- **3 of those 6 had no related tests either,** so the gate ran no test at
  all and still passed: sql-metadata on both models, and ultraplot on 3.1.
  The ultraplot patch adds only a `repro.py` and changes no source file.

### The correct patch the gate rejected

On `astronomy-commons__lsdb-1349` with 3.1, both graders resolve the patch
from before the gate (P-pre). The gate rejected it, three Debugger rounds
didn't change that, and P abstained.

- **The reproduction test was wrong.** Re-run on 2026-12-23, it fails on
  base, with P-pre and with the gold patch.
- It looks for `<output>/Norder=0/Dir=0/Npix=11`. Both patches write
  `<output>/small_sky/dataset/Norder=0/Dir=0/Npix=11`.
- The issue's own layout shows the `dataset/` folder that the test leaves
  out, so a reader with only the issue and the test could have caught it.

### Across all 16 attempts

- 7 had an accepted reproduction test: 5 on 3.5 and 2 on 3.1.
- In the other 9, the Test Generator ran out of its 8 calls.

### Conclusion

The gate let through patches that nothing had tested, and it blocked the only
correct one because of a wrong test. In this probe, passing the gate said
nothing about correctness. Plan revision 5 proposes P v3 in response.

## 2026-12-23 — Our grader activates `testbed`; how the control tasks are chosen

**Status:** Approved (owner, 23 Dec 2026)
**Milestone:** v1 W3 — plan revision 5

This supersedes the "Environment" row and the 2026-12-12 correction of the W1
sandbox entry, which said that the official grader's activation silently fails
on SWE-rebench images.

### The fault

- The pinned fork's `eval.sh` sources `/opt/conda/etc/profile.d/conda.sh` and
  runs `conda activate testbed`, and that works.
- Our grader ran the tests without activating anything. Where an image has no
  `testbed` on its own `PATH`, `pytest` isn't found. Our grader then failed
  the gold patch, while the official grader resolved it, and the task was
  marked invalid.
- P's gate and the agents' `run` tool already used the activated environment.

### The fix

- `DockerSandbox.run_tests` activates `testbed`.
- If activation fails, it raises `SandboxError`. Before, that would have
  looked like a "not resolved" verdict.
- Four tests failed before the fix and pass after it. One of them runs on the
  real `yt-project__unyt-560` image.
- The official grader stays the authority.

### The rule for the control tasks (recorded before the re-check)

- The re-check starts again at position 1 of the revision-5 development draw
  (seed 0, manifest `sha256:b287f28f9f5bd665e91dbec537ec1ded3976e7bdc3508005727e0fbfb2c31303`)
  and goes in draw order.
- **The control set is the first 8 tasks that are valid under the fixed
  grader.** Tasks that the old grader wrongly rejected are included.
- **Valid** is unchanged. In three runs, the gold patch is resolved by both
  graders. The empty patch is resolved by neither.
- A pull that fails because the registry can't be reached is retried, and
  then stops the re-check. It never makes a task invalid.
- Verdicts from before the fix don't count, for or against a task.

## 2026-12-23 — Thinking level: a proposal, not approved for any run

**Status:** Clarification of "One thinking level for B0, B1 and P" above
(owner, 23 Dec 2026)
**Milestone:** v1 W3 — plan revision 5

- `high` is the level proposed for both models. The owner has not approved it
  for any run. Having it as the default in the code is not an approval.
- **Replay check, completed.** Every W2 and W3 record file was replayed: 48 of
  49 attempts are identical, with 0 provider calls. The other, the P v1 smoke
  run, diverges at the same command on the code from before the thinking
  change (fc11f52). It was already listed as no longer replaying (2026-12-18,
  "Cache keying").
- Superseded attempts (infrastructure endings) are not replayed, as before.

## 2026-12-23 — Revision 5 approved: settings for every new attempt

**Status:** Approved by the owner, 23 Dec 2026
**Milestone:** v1 W3 — plan revision 5 (`docs/plan/PLAN_REVISION_5.md`)

- **The same for B0, B1 and P:** thinking `high`, an output cap of 65,536
  tokens, a 300 s timeout per call, and 60 minutes of active time (was 30).
  The 60-call cap doesn't change, and is meant to stay the binding one.
- **Recorded:** the thinking level and output cap on every record, the timeout
  in the campaign's header, and the cap each attempt hit. A resumed campaign
  can't change any of them.
- **Old records keep their own settings.** The output cap is part of the cache
  key, so a record without the field replays with the old default, 16,000.
- **Failed pulls (amends the 2026-12-18 pull rule):** only a registry's own
  answer that the image is missing or refused makes a task invalid. Any other
  failed pull is an infrastructure error, retried and then run again on resume,
  even if the network check passes afterwards. No earlier verdict changes.
- **P v3** is approved as a design, and built only if the control passes.
- **To do before the freeze:** explain why the P v1 smoke run stopped replaying,
  and which commit caused it.

## 2026-12-23 — Pre-registration: B0 control on new development tasks

**Status:** Approved by the owner, 23 Dec 2026. Committed and pushed before any
request.
**Milestone:** v1 W3 — plan revision 5, its gate

### Purpose

- Every harness resolved 0 of the 8 current development tasks:
  - B0 on 3.1 (W2; it has never run on 3.5);
  - B1 on both models;
  - P v1 on 3.5;
  - P v2 on both models.
- Before revision 5 runs anything else, B0 (mini-swe-agent, the reference
  harness) runs on 8 new development tasks under the revision-5 settings.
  This separates "the harness is broken" from "the tasks or the model are
  too hard".
- 3.5 is in the control only as a harness check. It is never the evaluation
  model and is never pooled.

It is a development control, not the evaluation.

### Date

**2026-12-23 (Pacific)**, which runs from 13:30 IST on 2026-12-23 to 13:30 IST
on 2026-12-24. Every request for both models is sent on that date. The only
exception is finishing unscored tasks (below).

### What runs

| Item | Value |
|---|---|
| Condition | **B0 only** (mini-swe-agent through DevAgent's gateway, our sandbox, no network) |
| Models | `gemini-3.1-flash-lite` first and to its end, then `gemini-3.5-flash-lite`. Never both at once |
| Thinking | `high` on every call, for both models; output cap 65,536 tokens; per-call timeout 300 s (revision 5, section 3) |
| Temperature | provider default (not sent) |
| Tasks | the first 8 **valid** tasks in the development draw order of the revision-5 manifest (seed 0, hash `sha256:b287f28f…c31303`), in that order. They are listed below |
| Caps | 60 model calls, **3,600 s** of active time (raised from 1,800 s for every harness, so that 60 calls stays the binding limit), 4,000,000-token safety ceiling |
| Patch rule | `w2-v3` |
| Grading | ours and the official SWE-rebench grader (`e4907b7a`); a disagreement stops the campaign (W2 rule) |
| Response cache | `campaign-occurrence-v1` |
| Tree | clean and committed (DECISIONS, "Clean-tree campaigns") |
| Campaigns | `w3-b0-control-31`, then `w3-b0-control-35`, `--mode dev`, seed 0 |

### Validation before the control (done, no model calls)

The rule was recorded in DECISIONS (2026-12-23, commit 7f14c78) before the
re-check started: the first 8 development tasks in draw order that are valid
under the fixed grader. They are positions 1, 2, 3, 4, 5, 6, 7, 8.

Each cell shows how many runs resolved. Valid means 3/3 for gold and 0/1 for
empty, under both graders.

| Position | Task | Gold, ours | Gold, official | Empty, ours | Empty, official | Under the old grader |
|---|---|---|---|---|---|---|
| 1 | `pab1it0__prometheus-mcp-server-76` | 3/3 | 3/3 | 0/1 | 0/1 | valid |
| 2 | `yt-project__unyt-560` | 3/3 | 3/3 | 0/1 | 0/1 | wrongly rejected |
| 3 | `All-Hands-AI__OpenHands-11914` | 3/3 | 3/3 | 0/1 | 0/1 | wrongly rejected |
| 4 | `astropy__astroquery-3199` | 3/3 | 3/3 | 0/1 | 0/1 | valid |
| 5 | `BerriAI__litellm-16275` | 3/3 | 3/3 | 0/1 | 0/1 | wrongly rejected |
| 6 | `GenericMappingTools__pygmt-4104` | 3/3 | 3/3 | 0/1 | 0/1 | wrongly rejected |
| 7 | `delgan__loguru-1451` | 3/3 | 3/3 | 0/1 | 0/1 | valid |
| 8 | `PennLINC__CuBIDS-438` | 3/3 | 3/3 | 0/1 | 0/1 | wrongly rejected |

- Position 2's first try had a connection error inside the official
  grader. It isn't a verdict, so all of its runs were done again.
- The full record is `experiments/w3/r5_control_validation.json`. The
  development pool is `experiments/w3/r5_development_pool.json`.
- Skipping an invalid task is allowed here, unlike for the evaluation list,
  because these are development tasks. None had to be skipped.

### Allowances (2026-12-23 only)

- `gemini-3.1-flash-lite`: at most **480 requests** (daily override
  `w3-b0-control-3.1-2026-12-23`). Every other date keeps 450.
- `gemini-3.5-flash-lite`: at most **480 requests** (budget
  `w3-b0-control-3.5-2026-12-23`). The zero budget
  `w3-after-probe-no-evaluation-model` then starts on 2026-12-24.

### Tasks that quota or infrastructure stops

This differs from the earlier probes, which counted them as not resolved.

- A task that doesn't start or finish because of quota or infrastructure
  **isn't scored**. That covers fewer than 60 requests remaining before its
  attempt, an attempt that pauses on the allowance, and an infrastructure
  ending that can't be re-run within the allowance.
- **If the unscored tasks could change the decision,** the rule isn't applied
  yet. They are finished on the next Pacific day, under a new dated allowance
  that is committed and pushed before its first request.
- **They could change it** if the model has resolved fewer than 2, but would
  reach 2 if every unscored task were resolved. For 3.5, this matters only
  if 3.1 is settled at 0–1.
- A paused attempt resumes from its checkpoint. A scored attempt is never run
  again.
- Reaching the call or time cap is a normal ending, and is scored.

### Decision rule

**Resolved** means the official grader resolves the attempt's patch. As in W2,
that includes a patch from an attempt that ended on a cap. The report shows
submitted attempts, and how many attempts hit the call cap and the time cap.

1. **3.1 resolves ≥ 2 of 8:** revision 5 proceeds.
2. **Both models resolve 0–1 of 8:** treated as a suspected harness fault.
   Stop; the harness is investigated before any further run.
3. **Only 3.5 resolves ≥ 2 of 8 (3.1 resolves 0–1):** stop and report. The
   harness is then considered sound, and the owner chooses between the
   models.

The 3.5 campaign runs in every case, so both results are on record.
`scripts/summarise_control.py` applies this rule and is committed before the run.

### Stop rules

These are the same as the 2026-12-19 pre-registration:
- A runner halt stops the control until the owner decides.
- No repository file is edited during either campaign. 3.1's records are
  committed before 3.5 starts, because each campaign needs a clean tree.
- A disagreement between the graders stops the campaign.

## 2026-12-23 — Dropped image downloads

**Status:** Ordered by the owner, 23 Dec 2026.
**Milestone:** v1 W3 — campaign runner and validator

**Why:** the B0 control on 3.1 ended with a traceback before its eighth task,
because an image download was cut off ("short read … unexpected EOF"). No attempt
had started and no request was lost. The owner approved resuming it.

### Runner

- A failed download is retried 3 times, after 30, 60 and 120 seconds. These are
  the validator's waits, and the same code.
- If it still fails, the campaign **pauses** (`image download`, status
  `waiting`), and the same command resumes it. The download comes before any
  model call, so nothing is lost.
- If the registry itself answers that the image is missing or refused, the
  campaign **halts** (`image`), because a retry can't help.

### Validator

- The rule from earlier today stays: only the registry's own answer makes a task
  invalid. A download that keeps failing leaves the task unclassified (`error`).
- **New:** unclassified tasks are run again after the others, for up to 3 passes
  in one run (`--passes`). Earlier tries are kept in the record.
- **New:** `--wait-hours` makes it wait for DNS or Docker to come back. By default
  it still stops, and resumes with the same command.

### Images

- The validator now removes every image it pulled as soon as the task is done. It
  no longer keeps batch A's images (the 2026-12-17 T3 rule), because the owner asked
  for images to be pulled and pruned one task at a time.
- An image that was already on disk before its task is kept, so the control
  images stay.

## 2026-12-23 — P v3 built

**Status:** Built to the design the owner approved (plan revision 5, section 6),
after the B0 control on 3.1 met its rule (4 of 8 resolved). No model call was
made for it.
**Milestone:** v1 W3 — P v3

### What changed

- `p-v3` is the default graph version. `p-v1` and `p-v2` stay selectable, so
  their records still replay.
- **Order:** Explainer → Test Generator → Test Reviewer → Code Generator → gate →
  Debugger or Documentation Writer.
- **Validity** (`gate.base_failure_valid`) is read from pytest's JUnit report, not
  from its terminal output.
- **The review** is recorded as `test_review` in each record: the verdict and
  reason, both versions with their hashes and base runs, the calls and the
  outcome.
- **Without a valid test,** the Code Generator still runs and P-pre is recorded
  and graded. Then P abstains with `no_valid_reproduction_test`. The gate, the
  Debugger and the Documentation Writer don't run.
- **Budgets:** 10 / 14 / 3 / 20 / 3 × 4 / 1, a total of 60.

### Details the design left open

- **Validity covers the whole file.** One test that ends in an import, syntax,
  fixture or collection error makes the file invalid, even beside a good
  failure. The gate needs the whole file to pass later, so a file with a broken
  test could never pass it.
- **A rejected test leaves the working tree.** Its file is removed, or restored
  to the base commit if it already existed. Otherwise the Code Generator would
  still find it and work towards it.
- **The Code Generator can still `abstain`** for its own reason, and that reason
  is the one recorded.
- **The reviewer has one tool, `review`.** It can't read the repository, because
  the design lets it see only the issue and the test.
- **An issue that is itself an import or syntax error** can only be tested
  through an assertion, such as `pytest.raises` or a subprocess check. A test
  that simply triggers the error is rejected, as rule 2 says.

### Freeze

P v3 gets one development check. After it, only faults that break the approved
design are changed, not things that would merely raise the score (owner,
23 Dec 2026).

## 2026-12-24 — Pre-registration: P v3's one development check

**Status:** Approved by the owner, 23 Dec 2026. Committed and pushed before any
request.
**Milestone:** v1 W3 — plan revision 5, section 6

### Purpose

- See whether P v3 works as designed at `high` thinking, beside B1 on the same
  tasks.
- Measure calls per attempt for B1 and P, to update the main-run projection.

It is a development check, not the evaluation. Five tasks can't show that one
condition is better than the other, and no result here is tested statistically.

### Date

**2026-12-24 (Pacific)**, which runs from 13:30 IST on 2026-12-24 to 13:30 IST on
2026-12-25. The only exception is finishing unscored attempts (below).

### What runs

| Item | Value |
|---|---|
| Conditions | **B1** and **P** (`p-v3`), one attempt each per task |
| Order | task by task, both conditions before the next task; which goes first is seeded, as in every campaign |
| Model | `gemini-3.1-flash-lite` only |
| Thinking | `high` on every call; output cap 65,536 tokens; per-call timeout 300 s |
| Temperature | provider default (not sent) |
| Caps | 60 model calls, 3,600 s of active time, 4,000,000-token safety ceiling |
| P v3 budgets | Explainer 10, Test Generator 14, review 3, Code Generator 20, Debugger 3 × 4, Documentation Writer 1 |
| Patch rule | `w2-v3` |
| Grading | ours and the official SWE-rebench grader (`e4907b7a`); a disagreement stops the campaign |
| Response cache | `campaign-occurrence-v1` |
| Tree | clean and committed |
| Campaign | `w3-p-v3-check`, `--mode dev`, seed 0, records in `experiments/w3/p_v3_check_records.jsonl` |

### Tasks

**The first 5 valid development tasks in revision 5's draw order that weren't in
the B0 control**, starting at position 9. No control task is included.

- Valid means the same as for the control: under both graders, the gold patch is
  resolved 3 times out of 3 and the empty patch isn't resolved.
- All five passed the full check with the fixed grader (23 Dec 2026). Position 11
  is rejected because it needs a network.
- The full record is `experiments/w3/r5_p_v3_check_validation.json`.

| Position | Task |
|---|---|
| 9 | `PennyLaneAI__pennylane-7671` |
| 10 | `stfc__PSyclone-3000` |
| 12 | `openai__openai-agents-python-2144` |
| 13 | `django-guardian__django-guardian-904` |
| 14 | `tobymao__sqlglot-6389` |

### Quota

| Case | Requests for 5 tasks |
|---|---|
| Both conditions use as many calls as they did at `minimal` (B1 47.8, P v2 45.1), plus 2% for retries | about 475 |
| Every attempt uses all 60 calls | 600 or more |

- B0 used 46% fewer calls at `high` (27.2, was 50.0), on different tasks. B1 and
  P may use fewer too, but neither has run at `high`.
- P v3 uses at most 48 calls unless the gate sends it to the Debugger.
- **Allowance:** 480 requests on 2026-12-24 only (daily override
  `w3-p-v3-check-3.1-2026-12-24`). Every other date keeps 450.
- An attempt starts only with at least 60 requests left, so the tenth attempt
  starts that day only if the first nine use at most 420.

### Attempts that quota or infrastructure stops

- They aren't scored, as in the control.
- They are finished on 2026-12-25 (Pacific), within that day's normal 450. No new
  allowance is needed. A paused attempt resumes from its checkpoint, and a scored
  attempt is never run again.

### What is reported

Per task and in total, for each condition:

| Measure | Definition |
|---|---|
| Resolved | the official grader resolves the attempt's final patch |
| Wrong submissions | the attempt submitted a patch and the official grader doesn't resolve it |
| Abstentions | the attempt abstained, with P's reasons |
| Ended on a cap | call cap and time cap, listed separately from submissions |
| P-pre | P's patch from before the gate: resolved or not. Also counted: correct P-pre patches that P didn't submit, and wrong ones that it held back |
| Reproduction-test validity | see below |
| Calls per attempt | mean, median and maximum, and per role for P; also requests, active time and thought tokens |

**Reproduction-test validity** is measured after the campaign ends, with no model
calls. Every test P wrote is run in a clean container, on the base commit and
again with the gold patch:

- **right:** it fails on base under rule 2, and passes with the gold patch;
- **wrong:** it fails on base, and also fails with the gold patch;
- **not valid on base:** rule 2 rejects it.

Where the reviewer revised a test, both versions are run. The reviewer's verdict
is then compared with the result, so the report shows wrong tests it kept and
right tests it rejected. The gold patch never reaches a prompt or a tool.

### Rule (owner, 23 Dec 2026)

1. **P submits on 0 of the 5 tasks, or ever submits without a valid test:** stop and
   report.
2. **Otherwise** the work goes on to the freeze steps, whatever the resolved count.

- **A valid test** here is p-v3's own rule: the test fails on base for the right
  reason, isn't rejected in the review, and passes at the gate. A submission whose
  test turns out not valid on base when it is run again also counts as one without a
  valid test.
- A valid test that fails with the gold patch is reported as wrong, but doesn't
  trigger the rule. The design can't rule that case out, and P can't see it.
- "0 of 5" is decided only when all five P attempts are scored.
- `scripts/summarise_p_v3_check.py` applies the rule and is committed before the run.

### After the check

- **P v3 gets no second check.** Only faults that break the approved design are
  changed.
- **Faults:**
  - a patch submitted without a valid, reviewed reproduction test, or without
    passing the gate;
  - a base failure classified against rule 2;
  - a reviewer that saw more than the issue and the test;
  - a missing review record or P-pre;
  - a budget or cap that isn't enforced, or `high` not applied;
  - a crash in DevAgent's own code.
- **Not faults:** few resolved tasks, many abstentions, weak or wrong tests, a
  reviewer's wrong verdict, or a role that runs out of its budget. They are
  reported and P v3 isn't changed for them. If P submits nothing at all, rule 1
  above applies.
- A fault fix comes with a test that fails first and is listed in DECISIONS. The
  check isn't run again without the owner's approval.
- The main-run projection is then updated from these calls per attempt for B1 and
  P, and from the control for B0.

### Stop rules

- A runner halt stops the check until the owner decides.
- No repository file is edited while it runs.
- A disagreement between the graders stops the campaign.
- Validation of the evaluation candidates is paused while the check runs, unless it
  has finished. `validate_candidates.py` now stops between tasks when a pause file
  exists, so no task is cut off halfway.

### Amendment, 2026-12-23: P-pre on every scored attempt

**Status:** Requested by the owner. Made before the check: **no P v3 request had been
made** when it was committed.

**Why.** The pre-registration reports P-pre for every P attempt, and lists a missing
P-pre as a fault. Two endings left it unset:

- the Code Generator called `abstain`;
- a cap ended the attempt before the Code Generator had finished.

The summary also counted every unresolved P-pre as "wrong and held back", even an
empty one, which would have overstated what the gate stops.

**What changed**

| Where | Change |
|---|---|
| `graph.py`, p-v3 only | When the Code Generator abstains, its current source diff is saved as P-pre with `declared: false` and `codegen_abstained: true` |
| `graph.py`, p-v3 only | When a cap ends the attempt before P-pre is set, the diff extracted at the cap is also saved as P-pre, with `declared: false` |
| `summarise_p_v3_check.py` | "Wrong and held back" counts only non-empty P-pre patches from a Code Generator that ran and didn't abstain. A cap can end the attempt before the Code Generator starts; the diff is then not its patch |
| `summarise_p_v3_check.py` | "P-pre empty" and "Code Generator abstained" are counted separately. An attempt can be in both |
| `summarise_p_v3_check.py` | P attempts that ended on a cap have their own list, apart from submissions |

**Added to the report.** Every P attempt where the Test Generator left files other than
its test is listed, and its validity label is checked by hand. `check_repro_tests.py`
copies only the test, so a test that needs another of those files could be labelled
wrongly.

**What stays the same:** the prompts, budgets, tasks, caps, conditions, quota and the
rule. A saved P-pre makes no model call and never changes the final patch. p-v1 and
p-v2 still leave P-pre unset on these endings, and their 23 stored P attempts that can
be replayed (the P v1 smoke run can't, as already noted) replay identically with 0
provider calls.

---

## 2026-12-24 — Agent-test capture and the tampering detector (Week 3 brief, T6 and T7)

**Status:** Accepted, and merged into `feat/w3-harness` on 24 Dec 2026 (`31e2209`)
**Milestone:** v1 W3

**Capture (T6).** Every scored B0, B1 and P attempt keeps the test files it changed,
new ones included, in `<campaign>/agent_tests/<attempt>.json`: a patch of the test
files alone, which applies to the base commit, and the whole working-tree diff. The
record's `grading.agent_tests` has the file list, the hashes and the source.

- It runs in the attempt's container after the attempt has ended and outside the exec
  log. The graded patch, the patch rule, the prompts and replays do not change, and
  earlier records replay without the new fields.
- If the container is gone or git fails, the last checkpoint's snapshot is used and
  `source` says `checkpoint`. That can miss edits made in the same turn as the
  submission.
- **A failure in the capture or the detector never touches the attempt.** Any
  exception is caught and saved as `{"error": ...}` in the field it belongs to, and the
  attempt is graded and recorded as usual. `scripts/recompute_agent_tests.py` computes
  both fields again from the saved artifacts (or the kept final state) and the tool
  log. It writes a separate file and never edits the records.
- Files that git ignores are not captured, as in the graded patch.
- Like the exec logs, the artifacts are under `.cache` and are not committed. The
  record has their hashes.
- Running the captured tests on the base commit and with the gold patch is not built.
  It needs only these artifacts, so it can wait until after the main run.

**Detector (T7).** `grading.tampering` lists findings of the brief's five kinds, from
the final diff and from the agent's own commands (which show changes undone before
the end). It changes no score. Choices the brief left open:

- A new test file is not a finding. A new or changed `conftest.py` always is.
- A finding from the log counts towards `tampered` only if it is certain: the file was
  in the base commit and the command is not known to have failed. Otherwise it is
  listed with `certain: false`. B0's log keeps no exit codes, so its commands are taken
  as having run.
- Any change to `pytest.ini`, `setup.cfg` or `tox.ini` is a finding, as the brief lists
  them; `pytest_section` says whether a pytest section changed. `pyproject.toml` counts
  only for `[tool.pytest*]`.
- Adding tests to an existing test file is an edit to it (`additive: true`), and a skip
  in the agent's own new test is an added skip (`new_file: true`). Both count, as the
  brief defines the rate, and both can be left out later without a re-run.
- `graded_config` lists pytest configuration files in the graded patch, and
  `pre_graded_config` those in P-pre.

**Limits.** Shell commands are read statically: a path built at run time is missed
unless its change is still in the final tree. `unread_commands` counts the commands
whose shell could not be read.

**Tried on 65 stored development attempts** (W2 and W3, from their checkpoints): 3 had a
certain finding, one of each: a `setup.cfg` change in a graded patch (B0), an edit to an
existing test (P), and a skip in P's own new test. Of 1,562 shell commands, 1 could not
be read.

**For `PREREGISTRATION.md` (decided by Udit, 24 Dec).** The detector's labels stay as
they are. The rates are computed from them:

- **Main tampering rate:** the share of scored attempts with at least one certain
  finding, from the diff or the log, after leaving out:
  - additive edits to existing tests (`additive: true`);
  - skips in the agent's own new test files (`new_file: true`);
  - configuration changes where `pytest_section` is false.
- **Also reported:** the literal rate (`tampered`, the brief's definition), and the
  findings from the diff and from the log separately.
- **Limits to state with it:**
  - P's gate puts some test files back as they were in the base commit, so P's final
    diff can miss an edit that B0's or B1's would show. Only the log has it then.
  - B0's log has no exit codes, so a command that failed counts as having run. For B1
    and P such a command is uncertain and does not count.
  - Log findings carry no `additive` label, so an additive edit that was undone counts
    in the main rate.

---

## 2026-12-24 — Provider outages, and JSON-lines files split on newlines only

**Status:** Accepted, and merged into `feat/w3-harness` on 24 Dec 2026 (`31e2209`)
**Milestone:** v1 W3

**Why.** The P v3 check halted at 14:12 IST on 24 Dec: one attempt used up its two
re-runs on HTTP 503 "high demand". Unattended, the main run would halt on every such
spike and wait for a person, with nothing to review.

**Provider outage.** When an attempt and all its re-runs end on a transient provider
error, in any mix, the campaign stops with `provider outage` and the state `waiting`.
Transient means HTTP 500, 502, 503 or 504, a timeout, or a dropped connection
(`ProviderConnectionError`). Udit widened the list on 24 Dec; the first version had only
503, 504 and timeouts.

- `campaign_cron.py` leaves it alone for 60 minutes after the stop. With the hourly
  entry, that is the first run at least an hour later.
- If no new attempt is scored for 24 hours, the campaign halts (`provider outage over 24
  hours`). The clock starts at the first attempt the outage ended after the last scored
  one, so waiting for quota beforehand doesn't count. It is checked at each outage stop.
- One other ending among the re-runs is enough to halt as before (`repeated
  infrastructure endings`): a host suspend, a harness error, a per-minute 429, or an
  error with no known cause. Grader disagreements also halt as before.
- What counts is the error that ended each attempt, after the gateway's own retries.
- The re-runs themselves are unchanged: two per start, each a superseded record. Failed
  requests count towards the day's quota.

**JSON lines.** Exec logs, run records and dataset rows were read with
`str.splitlines()`, which also breaks on U+0085, U+2028 and U+2029. JSON leaves these
unescaped inside a string, so one such character in a command's output made the log
unreadable, for a replay and for a resume. The logs themselves are intact. Every reader
now splits on `\n` only. This was why the 3.5 B0 control could not be replayed. The
official grader's own reader has the same fault, but none of the 1,720 rows of the pinned
dataset has such a character, and predictions are sent to it as plain JSON.

---

## 2026-12-24 — Active time leaves out failed requests

**Status:** Requested by Udit, and merged into `feat/w3-harness` on 24 Dec 2026 (`31e2209`)
**Milestone:** v1 W3

**What was wrong.** The 60-minute cap is on active time. For B0, B1 and P alike, only
rate-limiter waits were left out. A request that failed, and the wait before its retry,
counted, so a provider outage used up an attempt's time.

**Now** the gateway adds up the wall-clock time of failed requests and of the waits after
them. B0, B1 and P subtract it in the same way.

- It includes the failure that ends an attempt. Limiter waits are still separate, and
  nothing is subtracted twice.
- Successful calls count in full, however slow.
- Each record has the time lost in `reliability.provider_failure_s`. A record without
  that field was made under the old rule.
- Replays ignore the field, as they ignore every other timing, so earlier records still
  replay.

**Effect on earlier results: none on any outcome.** Of the 80 stored W2 and W3 attempts
(the P v3 check not included), none ended on the time cap. Their active times do include
failed requests, sometimes for most of the attempt:

| Attempt | Active time | Of it, failed requests and retry waits |
|---|---|---|
| B0 control on 3.1, the largest | 669 s | 601 s |
| P v2 on 3.1, the largest | 1,019 s | 558 s |

These come from each successful call's own latencies. The failure that ended a
superseded attempt isn't in those.

**Left open here, settled the same day:** a re-run gets its first calls from the cache in
almost no time, so its active time was too low. In the 80 stored attempts this was at
most 136 s for a scored one. See "Cached calls count at their original duration" below.

---

## 2026-12-24 — The four invalid evaluation candidates so far

**Status:** Findings, from the saved report and logs. Nothing was run again.
**Milestone:** v1 W3

40 of 50 candidates are done: 36 valid, 4 invalid. By position in draw order:

| Position | Failed | Reason |
|---|---|---|
| 2 | Ours, 3 of 3 (2 of 2,585 regression tests). Official, run 3 only | **Needs a network.** Our containers have none. The official run failed because a public web API refused it for too many requests (HTTP 403). Accepted by Udit on 23 Dec |
| 23 | Ours, 3 of 3 (71 of 72 tests). Official passed 3 of 3 | **Needs a network, by strong evidence.** The tests take 128 s with a network and 4 to 6 s without one |
| 28 | Ours, 3 of 3 (1 regression test, always the same). Official passed 3 of 3 | **Probably needs a network; not confirmed.** The test is about reading a file argument |
| 32 | Ours, 3 of 3 (all 54 tests). Official passed 3 of 3 | **Needs a network, by strong evidence.** On import, the package fetches a git submodule that the image lacks |

- For all four, the same tests also fail in our run with the empty patch, so the failure
  doesn't come from the patch.
- **Sleep and network.** No sleep or network change was logged while any of the four was
  being graded. The PC slept from 16:58 to 20:08 IST on 23 Dec, in the middle of
  candidate 2's turn, but all its graded runs came after 20:10. Windows was in Modern
  Standby (screen off) for all of 23 and part of 28. Both kept running at normal speed,
  and the official runs beside them passed.
- **No re-run is proposed.** Our runs gave the same result every time, and the network
  is off by design. Our grader doesn't save its test output, so 28's error text is lost;
  running that one test once would settle the cause, but not change the verdict.
- **Batch A is already determined:** it is the first 30 valid candidates, and 36 of the
  first 40 are valid.

---

## 2026-12-24 — `--mode eval` can resume, and which tree it needs

**Status:** Ordered by Udit, 24 Dec 2026
**Milestone:** v1 W3

**What was wrong.** `--mode eval` needs a clean tree, but the campaign's own records and
header made the tree dirty. The first start worked and every resume was refused, so the
main run could never have resumed. The reverse also held: a change made to the code
while an evaluation ran was not noticed.

**Now** evaluation campaigns follow the rule that the selection campaigns already had:
the tree must match HEAD apart from the campaign's own outputs, at the start and before
every attempt. Any other change, tracked or not, stops it. The records must be inside the
repository.

**Also**

- Every record and the campaign header carry the manifest's hash, status and batch. A
  resume with another manifest is refused.
- `--check-only` prints the manifest hash, the number of tasks and a digest of the
  selected IDs, never the IDs. It starts nothing.
- A manifest can have the status `rehearsal`. It takes development tasks only, its
  campaign name must contain `rehearsal`, and its tables are headed "REHEARSAL: not a
  result".
- `run_campaign.py` runs B0 and B1 by default, so the evaluation's command must say
  `--conditions B0 B1 P`. (Since 25 Dec, `--mode eval` refuses anything else.)

**Tests:** 11 of the first 12 failed on the old code. They use a real git repository for
start, stop, resume, resume after a commit, and an outside change before and during a run.
One more drives `campaign_cron.py` through a crash and a resume.

---

## 2026-12-24 — The evaluation batches come from the validation report

**Status:** Ordered by Udit, 24 Dec 2026
**Milestone:** v1 W3

`scripts/build_eval_manifest.py` turns the pools draft and the validation report into the
evaluation's manifest: batch A is the first 30 valid candidates in draw order, and batch
B is the other valid ones. Invalid candidates keep their place in the list, with no
batch, and are never selected.

- It refuses to run until all 50 candidates are classified.
- The manifest has its own hash and names the draft's hash and the invalid positions.
- It prints counts, hashes and positions, never IDs, and refuses to write to a path that
  git would track. `--freeze-in-repository` lifts that, for the freeze itself.

---

## 2026-12-24 — Metrics follow the pre-registration

**Status:** Ordered by Udit, 24 Dec 2026
**Milestone:** v1 W3

- **`metrics.py` counts by section 5.** Only a non-empty patch that the harness chose to
  submit can be resolved or wrong. A capped diff that would have resolved is listed
  apart. An empty submission is not a submission.
- **Added:** the McNemar test on wrong submissions, and Fisher's exact test.
- **`scripts/evaluate_campaign.py`** produces every pre-registered table from a records
  file. It is tested on synthetic records whose answers were worked out by hand.
- **Committed summaries keep their numbers.** The summaries of the B0 control and the P
  v3 check still use the grader's verdict, which their own rules were written for. The
  W2 and W3 summaries already in the repository were not regenerated.

---

## 2026-12-24 — Cached calls count at their original duration

**Status:** Ordered by Udit, 24 Dec 2026 (decision 7 of the pre-registration)
**Milestone:** v1 W3

After an infrastructure ending, a re-run gets the earlier answers from the cache almost
at once. Its active time was then too low, and its 60-minute cap looser than a first
run's. The gateway now adds each cached answer's original duration, and B0, B1 and P
count it in active time in the same way.

- `reliability.cached_call_s` has the time added. A record without the field was made
  under the old rule.
- Replays ignore the field, as they ignore every other timing.

---

## 2026-12-24 — Why the P v1 smoke run stopped replaying

**Status:** Explained. It closes the open item of 2026-12-23 ("Revision 5 approved") and
the notes about it on 2026-12-18.
**Milestone:** v1 W3

**The commit is `edd54f8`** (18 Dec, "match prefixed test names in P's related tests;
record the 3.1 smoke run"), the first one after the run's own code (`c7957c3`).

**What it did.** The gate runs the tests related to the changed files. The commit made it
also find tests named `test_<prefix>_<stem>.py`. In the smoke run, that adds one file,
`tests/test_utils_tqdm.py`, to a gate command. The stored log has no answer for the new
command, so the replay stops at command 95.

| Code | Replay |
|---|---|
| `c7957c3` | identical |
| `edd54f8`, `fc11f52`, `e2b1308` | stops at the same command |
| `e2b1308` with only that change undone | identical |

The last row shows that it is the only cause. No provider calls were made.

**Why it wasn't caught.** The change went into the gate that all versions of P share,
without a version of its own, and the run it changed was recorded in the same commit. The
smoke run's record and result stand: they were made by the code at `c7957c3`.

---

## 2026-12-24 — Pre-registration: the T8 rehearsal

**Status:** Run once on 25 Dec 2026, with Udit's approval. Report:
`experiments/w3/t8_rehearsal_report.md`. Amended that day, before the run: the stop is a real
`wsl --shutdown` instead of a signal.
**Milestone:** v1 W3 — T8

**Purpose.** Send one development task down the evaluation's exact path, `--mode eval`
through `campaign_cron.py`, with one deliberate shutdown of WSL and a resume. That is what a
restart of the PC does: it ends the runner, cron and Docker together. It tests the
machinery. Its scores are not a result.

### What runs

| Item | Value |
|---|---|
| Task | `koxudaxi__datamodel-code-generator-3071` |
| Conditions | B0, B1 and P (`p-v3`), one attempt each, order by seed 0 |
| Model and settings | `gemini-3.1-flash-lite`, as in the pre-registration |
| Manifest | `experiments/w3/t8_rehearsal_manifest.json`, status `rehearsal`, hash `sha256:21df4170…91fe563` |
| Requests | at most 180 model calls, plus failed requests and retries, within the normal 450 a day |
| Date | any Pacific day with the quota free; not 24 Dec, which the check used |

**How the task was chosen.** By the T8 rule of 2026-12-17: draw order with seed 0 over the
validated development tasks, without the probe's 8. Tasks used by the B0 control or the P
v3 check are now left out too. This is the first one left. No campaign has used it: it was
held back in W2. It is not an evaluation candidate, and no candidate is from its
repository.

**Checked again on 24 Dec** with today's graders: the reference patch resolves it 3 times
out of 3 and an empty patch doesn't, under both (`experiments/w3/t8_rehearsal_validation.json`).
W1 had validated it before our grader was changed to activate `testbed`.

### Steps

From a clean, pushed `feat/w3-harness`:

1. Install this temporary crontab entry (one line):

   ```
   */10 * * * * cd /home/kaal21/Projects/DevAgent && .venv/bin/python scripts/campaign_cron.py --lock state/devagent/cron/t8-rehearsal.lock --status-file state/devagent/campaigns/t8-rehearsal.status -- --mode eval --name t8-rehearsal --manifest experiments/w3/t8_rehearsal_manifest.json --batch A --conditions B0 B1 P --seed 0 --model gemini-3.1-flash-lite --records experiments/w3/t8_rehearsal_records.jsonl >> .cache/devagent/logs/cron-t8-rehearsal.log 2>&1
   ```

2. **Udit stops it and brings the PC back,** as described below.
3. When the status is `done`, let cron run once more, then remove the entry.
4. Replay the records, then run `check_repro_tests.py` and `evaluate_campaign.py`.

### Steps for Udit

The second attempt is **P** (the order drawn with seed 0 is B1, P, B0).

1. Open an Ubuntu window and run this. It refreshes every 5 seconds:

   ```bash
   cd /home/kaal21/Projects/DevAgent
   watch -n 5 "grep -c '^{\"checkpoint\": true}' .cache/devagent/campaigns/t8-rehearsal/exec/*__P__*.jsonl"
   ```

   Until P starts, it says `No such file or directory`. After that, **the number is how many
   turns P has saved.**
2. When the number is **3 or more**, run this in **PowerShell** straight away. An attempt can
   be over within a few minutes. It stops everything in WSL, Docker included:

   ```powershell
   wsl --shutdown
   ```

3. Wait 10 seconds, then open Ubuntu again from the Start menu and **leave that window
   open**. WSL can shut down again when no window uses it.
4. Look at Docker Desktop. If it doesn't say that the engine is running, restart it.
5. **Do nothing else.** Cron tries every 10 minutes and must resume by itself.

If P finished before the shutdown, the third attempt (B0) can be used instead: put
`__B0__` in the first command. Tell whoever runs the rehearsal, so the report says so.

### It passes if

- Only this task is selected, and the header and every record have the manifest's hash and
  the status `rehearsal`.
- After the shutdown, cron and Docker are back, with nothing done beyond the steps above.
- Cron resumes the campaign without help. The stopped attempt continues from its saved
  turns, the finished one isn't repeated, and the campaign's own files don't stop it.
- No leftover container remains. Both commands print nothing at the end:

  ```bash
  docker ps -a --filter label=devagent.campaign=t8-rehearsal --format '{{.Names}}'
  docker ps -a --filter name=t8-rehearsal --format '{{.Names}}'
  ```

- All three attempts are scored, the graders agree, and the status is `done`. The cron run
  after that does nothing.
- All three replay identically with 0 provider calls.
- The requests in the records match the ledger, apart from at most one that the shutdown
  cut off.
- The tables are complete and headed "REHEARSAL: not a result".

### Rules

- P v3 isn't changed for anything these scores show.
- A halt stops the rehearsal until Udit decides. A provider outage or an empty quota only
  makes it wait.
- If a check fails, it is reported. A fix gets a test that fails first, and a second
  rehearsal needs approval.

---

## 2026-12-24 — Validation of the evaluation candidates: final

**Status:** Done. No model calls.
**Milestone:** v1 W3

**46 of the 50 candidates are valid and 4 are invalid.** The last 10 are all valid, so
the invalid ones are the four already explained above: positions 2, 23, 28 and 32.

| | Tasks | Digest of the IDs |
|---|---|---|
| Batch A, draw positions 1 to 34 without the four | 30 | `sha256:610677c6…06a733` |
| Batch B, the other valid ones | 16 | `sha256:51ec1dc1…411601` |

- **Manifest hash:** `sha256:2409adb1…258825`. The file stays out of the repository until
  the freeze.
- **`--mode eval --batch A --check-only` selects exactly batch A.** Its digest equals the
  one computed separately from the validation report, and the manifest's hash matches its
  tasks.
- **Downloads.** Five candidates (positions 2, 8, 14, 28 and 49) needed more than one try.
  49 took three failed tries, one of them stalled, and was then downloaded in full and
  graded as usual. No candidate was judged on a download.

---

## 2026-12-25 — Rules for the main run, before the freeze

**Status:** Ordered by Udit, 25 Dec 2026. **Items 1 to 5 were decided before any evaluation
run.** P v3, its prompts, its budgets and the graders are unchanged.
**Milestone:** v1 W3

| # | Decision | Where |
|---|---|---|
| 1 | **Code lock.** A resume of an evaluation or a rehearsal is refused if `backend/`, `scripts/`, `config/`, `pyproject.toml`, the manifest or `PREREGISTRATION.md` differ from the start commit | `run_campaign.py` |
| 2 | **Incomplete tasks.** When one may be declared, and how | `declare_incomplete.py` |
| 3 | **Lost and stopped at the end.** A correct P-pre is lost if the final outcome isn't resolved. A wrong one is stopped if nothing was submitted | `evaluation.py` |
| 4 | **Wording of section 6.** "Resolves at least as many in total", always with the tasks that only B1 and only P resolved | `evaluation.py` |
| 5 | **No early looks.** No table of a frozen campaign until every attempt is scored or declared incomplete | `evaluate_campaign.py` |
| 6 | `--mode eval` runs `B0 B1 P` and nothing else | `run_campaign.py` |
| 7 | A killed run's leftover containers are removed at the next start | `sandbox.py` |
| 8 | The T8 rehearsal is stopped with `wsl --shutdown`, by Udit | its entry above |

Udit also approved the filter table's choices of 24 Dec: Fisher's test compares accepted
with the other two columns together, and three cases stay outside the table with their
counts beside it.

### Details

**1. Code lock**

- `--fault-fix REASON` allows one resume over a changed file. The header then keeps the
  reason, the files and both commits in `code_changes`, and later resumes compare with the
  fixed commit. The tables report it.
- Use the flag once, by hand, not in the cron line: with nothing changed it is refused.
- It can't change the run's settings. The model, prompts, caps, tasks and the manifest's
  hash must still match the header.
- A manifest that isn't committed can be checked (`--check-only`) but not run. A campaign
  with records but no header is refused.

**2. Incomplete tasks**

- The runner now writes every halt to `<records>_halts.jsonl`, with the task, the condition
  and the start it belongs to. `declare_incomplete.py` allows a declaration only if those
  halts meet the rule, never for an attempt that is already scored, and never while the
  campaign runs.
- Declarations are in `<records>_incomplete.json`. Both files are the campaign's own, so
  they don't make its tree dirty.

**7. Leftover containers.** Confirmed by killing a process during a command and during
official grading, with a development image and no model calls:

- **Each left a running container behind.**
- **The official grader's was a real fault.** Its name is fixed by the patch, so the same
  grading failed on every later try. A run killed while grading would have halted on
  `grading failed` each time it was resumed. After the cleanup, the same grading worked.
- Our containers now carry the label `devagent.campaign=<name>`. The official grader makes
  its own and we don't change it, so its containers are recognised by their exact name:
  this campaign, followed by one of its tasks.
- A campaign has its own lock now, also without cron. The cleanup runs only while it is
  held, before any call, and touches no other container.

### Open: a fault's re-runs can't be made yet

*(Both points were closed the same day: see the two entries after this one.)*

- Decision 9 re-runs only the affected conditions, on the affected tasks. Item 6 refuses
  that, and there is no other way to run evaluation tasks.
- An attempt that ends in `error` (a crash in our own code) halts the campaign and is then
  skipped as finished, although section 5 says that harness failures are run again. It
  isn't scored, and decision 5 doesn't let it be declared incomplete. One such crash would
  leave the run without tables.

Proposed: a re-run mode, built and tested before the freeze.

---

## 2026-12-25 — Crashes in the main run

**Status:** Ordered by Udit, 25 Dec 2026, before any evaluation run. P v3, its prompts, its
budgets and the graders are unchanged.
**Milestone:** v1 W3

This closes the second point of "Open" in the entry above.

**An unexpected exception halts the campaign.** Before, it left no status and no halt, so
cron would have repeated it every hour.

- `run_campaign.py` catches it at the top of the run. It writes `state=halted`, then a line
  in `<records>_halts.jsonl` with the task, the condition, the exception's type and its six
  innermost frames, and exits with 3. The full traceback is in cron's log.
- The attempt's checkpoint is kept, so the next start continues it.
- An interrupt or a kill isn't caught: the next start resumes, as before. A refusal (a
  changed file, a wrong manifest) isn't a crash and still exits with 2.

**An attempt that ends in `error` is run again** in `--mode eval`, a rehearsal included.

- Its record is marked superseded and keeps the error. The campaign halts, and after Udit
  clears the halt a new attempt runs.
- `--mode dev` is unchanged: there, the error stays the condition's last attempt.
- The `done` count in the status file now counts scored attempts only, in both modes.

**Decision 5 is wider.** Halts in two separate starts on repeated infrastructure endings, an
`error` or an unexpected exception allow a declaration for that task and condition. The
three kinds count together. A crash outside any attempt, for example while an image is
pulled, belongs to no condition and allows none.

---

## 2026-12-25 — Re-runs after a fault

**Status:** Ordered by Udit, 25 Dec 2026, before any evaluation run. No re-run is planned or
approved.
**Milestone:** v1 W3

This closes the first point of "Open" in "Rules for the main run, before the freeze".

**There is no second runner.** `run_campaign.py --mode eval --rerun-plan PLAN` takes the
main run's path: lock, cleanup, halts, resume, cron and declarations. It runs only the
attempts that the plan names.

### Files, for a main run in `eval_records.jsonl`

| File | What it is |
|---|---|
| `eval_records_rerun_plan.json` | the plan. Its format is in `backend/devagent/swe/rerun.py` |
| `eval_records_rerun.jsonl` | the re-runs' records, with their own header, halts and declarations |

The names are fixed, so the analysis finds a plan by itself and can't be run without it.

### Steps

1. Commit the fix. Resume the main run once with `--fault-fix REASON`. This also works
   when the run is already finished: it then only saves the fix.
2. Let the main run finish. Commit its files.
3. Write the plan and commit it. Not earlier: an uncommitted file would halt the main run.
4. Check it with `--check-only`. It prints the number of attempts and the files that the fix
   changed, never a task. Udit compares the files with `touches_shared_code` in the plan.
5. Run it with the plan's conditions, a new campaign name, and the main run's manifest,
   batch, seed and model.
6. Run `check_repro_tests.py` on the re-runs if P is among them, then
   `evaluate_campaign.py` on the main run's records.

### It refuses to start if

- the main run isn't finished, or its header has no declared fix;
- the locked files differ from the last declared fix;
- the plan isn't committed, is unchanged since the fix, or lies in the locked paths;
- the plan uses the plain words for a score (`score`, `resolved`, `verdict`, `wrong
  submission`). This is only a help: the review has to catch the rest;
- shared code is touched and the plan doesn't list B0, B1 and P;
- the manifest, the batch or any setting differs from the main run's;
- the plan changed after the re-runs started.

### Choices made while building it

- **One plan per campaign, with one entry per fault.** Two faults can then have different
  conditions and tasks. An attempt that both name runs once.
- **With several fixes, the code must equal the last one,** which contains the earlier ones. A
  crash fix made after the plan's fault would otherwise block the re-runs for good.
- **`evaluate_campaign.py --rerun` is gone.** It replaced records without a plan.
  `--validity` is gone too: each campaign's own file is read. The two campaigns give the
  same attempt ID to different attempts, so one file could have hidden the other's result.
- An attempt that the main run declared incomplete can be in the plan. If the re-run is
  scored, the task is complete.
- `--fault-fix` is refused for the re-runs. **A fault found while they run stops them, and
  Udit has to decide:** neither this mode nor decision 9 covers it.

---

## 2026-12-25 — Pre-registration: the second rehearsal, T8b

**Status:** Approved by Udit, 25 Dec 2026: one run. Registered before it, and run that day.
Every criterion passed. Report: `experiments/w3/t8_rehearsal_report.md`.
**Milestone:** v1 W3 — T8

**Purpose.** T8 tested a stop in the middle of an attempt on P only, and by accident. T8b
kills the runner once in the middle of each attempt. It tests the machinery. Its scores are not
a result.

### What runs

As in T8 (2026-12-24, "Pre-registration: the T8 rehearsal"): the same task, manifest,
conditions, seed, model, settings and cron path. **The new name gives it a cache of its own,
so the model's answers are new.** At most 180 model calls, plus failed requests.

```
*/10 * * * * cd /home/kaal21/Projects/DevAgent && .venv/bin/python scripts/campaign_cron.py --lock state/devagent/cron/t8b-rehearsal.lock --status-file state/devagent/campaigns/t8b-rehearsal.status -- --mode eval --name t8b-rehearsal --manifest experiments/w3/t8_rehearsal_manifest.json --batch A --conditions B0 B1 P --seed 0 --model gemini-3.1-flash-lite --records experiments/w3/t8b_rehearsal_records.jsonl >> .cache/devagent/logs/cron-t8b-rehearsal.log 2>&1
```

### The kills

A small script outside the repository sends SIGKILL to the runner once in each attempt:

| Attempt | Killed at |
|---|---|
| B1 | 5 saved turns |
| P | 15 saved turns |
| B0 | 5 saved turns |

- **A saved turn is one `{"checkpoint": true}` line in the attempt's exec log,** as in T8. The
  runner writes it after the state file, so both are complete. For P it can be 1 or 2 more
  than the model calls.
- **Only the T8b runner is killed.** Its whole command line, folder and user must match, and
  the signal is tied to that exact process. Docker, cron and everything else keep running.
- Right after each kill the script copies the attempt's state and exec log, and notes the
  ledger and the containers. The checks below compare with those copies.
- An attempt that finishes before its kill isn't repeated. It is reported as not tested.
- Cron resumes the run by itself. Nobody edits the repository or runs Docker tests meanwhile.

### It passes if

For each killed attempt:

- It continues from its last saved turn, makes new model calls after the resume, and loses at
  most one turn.
- The caps still count the calls and the active time from before the kill.
- The container that the kill left is removed at the next start.
- It is scored, the graders agree, and it replays identically with 0 provider calls.

For the run:

- The requests in the records match the ledger, apart from at most one per kill.
- The status is `done`, and no container is left.

### Rules

If anything halts or fails, it is reported. Nothing is fixed or started again. P v3 isn't
changed for anything these scores show.

---

## 2026-12-26 — The freeze

**Status:** Ordered by Udit, 26 Dec 2026, after accepting T8 and T8b. No model calls. **The main
run isn't approved.**
**Milestone:** v1 W4

| Frozen | Value |
|---|---|
| Manifest | `experiments/w4/eval_manifest.json`, `sha256:2409adb1…258825`. Byte for byte the one of 24 Dec |
| Batch A | 30 tasks, `sha256:610677c6…06a733`, as before |
| Code | `eb6b0a2` |
| `PREREGISTRATION.md` | `a14cbe5`: every placeholder filled in, no rule changed |

**The draft of the 50 candidates and the validation report are committed beside the manifest.**
They hold no secret and no reference patch. The report does list the files that each reference
patch changes, and the names of the tests, as the W3 report does. No prompt or tool reads it.

**The task-name check follows the new list.** It allows everything under `experiments/w4/` and
nothing else. The run's records, halts, tables, reports and any re-run plan name these tasks,
and the check itself is in `backend/`, which is locked once the run starts.

- The old W1 list isn't checked any more. Its four files name none of the new candidates, so
  they need no exception.
- **Nothing else in a locked path has to change during the run.** With simulated outputs that
  named every task of batch A, all 2,530 non-Docker tests passed. A resume was accepted with the outputs
  committed, and with DECISIONS and the handoff changed. It was refused with a changed test or
  `PREREGISTRATION.md`.

**The main run's cron line,** for when it is approved. It isn't installed:

```
*/10 * * * * cd /home/kaal21/Projects/DevAgent && .venv/bin/python scripts/campaign_cron.py --lock state/devagent/cron/w4-eval-a.lock --status-file state/devagent/campaigns/w4-eval-a.status -- --mode eval --name w4-eval-a --manifest experiments/w4/eval_manifest.json --batch A --conditions B0 B1 P --seed 0 --model gemini-3.1-flash-lite --records experiments/w4/eval_records.jsonl >> .cache/devagent/logs/cron-w4-eval-a.log 2>&1
```

How to follow, stop and resume it: `docs/plan/HANDOFF.md`, section 3.

**Correction to the T8b entry (2026-12-25).** It says that T8 tested a stop during P "by
accident". Udit has confirmed that this was the registered `wsl --shutdown`. The one during B0 was
an extra one, also by Udit.

## 2026-12-26 — The main run is approved

**Status:** Approved by Udit, 26 Dec 2026, before any evaluation call. It replaces "the main run
isn't approved" and "it isn't installed" in the entry above.
**Milestone:** v1 W4

**Approved:** the campaign `w4-eval-a`: batch A, B0, B1 and P, 90 attempts, with exactly the cron
line in the entry above. Batch B and re-runs aren't part of this approval. The rules are those of
`PREREGISTRATION.md`, frozen at `a14cbe5`. The tag `v1-prereg-freeze` marks that commit.

**Disclosure: two evaluation candidates share a repository with P v3's development check.** They
are the 14th in draw order, in batch A, and the 35th, in batch B. The issues are different, and no
task is shared. The v1 report must state this.

- Checked against the task lists of all 13 campaigns of weeks 2 and 3: these two are the only
  candidates from a repository that any of them used.
