"""Shared data contracts for DevAgent.

Every module in the platform -- agents, memory, execution sandbox, retrieval
and evaluation -- exchanges data using the models defined here. This module is
deliberately *behaviour free*: it declares shapes and validation rules only, so
that later milestones can be implemented against a stable contract.

Rules for later milestones:

* Do **not** redefine :class:`Episode` or :class:`ExecutionResult` elsewhere.
  Extend them here instead, so serialised run artifacts stay comparable.
* Keep this module free of I/O, network access and provider SDK imports.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, ClassVar, Literal, Optional

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticUndefined

from devagent.utils.hashing import combined_hash, content_hash

__all__ = [
    "AgentRole",
    "TaskType",
    "TaskStatus",
    "ExecutionStatus",
    "TaskItem",
    "AgentRequest",
    "AgentResponse",
    "ExecutionResult",
    "Episode",
    "RetrievalMatch",
    "RetrievalResult",
    "RunConfig",
    "TokenUsage",
    "ToolSpec",
    "ToolCall",
    "ToolResult",
    "ConversationTurn",
    "LLMRequest",
    "LLMResponse",
    "LLMCallRecord",
    # Execution + evaluation (Milestone 4)
    "TestStatus",
    "ExecutionFailureKind",
    "ExecutionKind",
    "TestVisibility",
    "ResourceLimits",
    "SandboxInfo",
    "GeneratedArtifact",
    "TestArtifact",
    "TestSpecification",
    "ExecutionRequest",
    "TestCaseResult",
    "TestRunResult",
    "MutationRecord",
    "Mutant",
    "PublicTaskMaterial",
    "EvaluationOnlyMaterial",
    "EvaluationTask",
    "GenerationEvaluation",
    "DebuggingEvaluation",
    "MutationEvaluation",
    # Episodic memory + retrieval scope (Milestone 5)
    "RetrievalScope",
    "EpisodeSplit",
    "OutcomeChange",
    "MemoryConfig",
    "ScopedOutcome",
    "OutcomeComparison",
    # Pilot experiment records (Milestone 6)
    "ItemStatus",
    "PromptIdentity",
    "ExperimentConfig",
    "ItemResult",
]


def _utcnow() -> datetime:
    """Timezone-aware UTC timestamp (naive timestamps do not round-trip safely)."""
    return datetime.now(timezone.utc)


class AgentRole(str, Enum):
    """Roles an agent can take within a run.

    All three roles are defined now because they are part of the durable
    episode contract. Only a subset will be implemented in early milestones;
    adding a role later would invalidate previously recorded episodes.
    """

    CODE_GENERATOR = "code_generator"
    DEBUGGER = "debugger"
    TEST_GENERATOR = "test_generator"


class TaskType(str, Enum):
    """The kind of software-development work a task represents.

    Distinct from :class:`AgentRole`: the task type describes *what is being
    asked*, the role describes *which agent answers*. They map one-to-one under
    the fixed architecture, and the router performs that mapping -- but keeping
    them separate means a routing decision is a recorded, auditable step rather
    than an identity.

    All three are defined now, matching :class:`AgentRole`, because both are
    serialised into stored episodes.
    """

    CODE_GENERATION = "code_generation"
    DEBUGGING = "debugging"
    TEST_GENERATION = "test_generation"


class TaskStatus(str, Enum):
    """Lifecycle state of a :class:`TaskItem`."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ExecutionStatus(str, Enum):
    """Outcome of running generated code or tests."""

    SUCCESS = "success"
    FAILURE = "failure"
    ERROR = "error"
    TIMEOUT = "timeout"


class TestStatus(str, Enum):
    """Outcome of a test-suite run, distinct from the process outcome.

    A process can exit non-zero for reasons that have nothing to do with the
    assertions (a syntax error during collection, a missing dependency), and an
    experiment must not score those as ordinary test failures.
    """

    #: pytest would otherwise try to collect this class as a test suite
    #: purely because of its name. It is a data contract, not a test.
    __test__ = False

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    COLLECTION_ERROR = "collection_error"
    NO_TESTS = "no_tests"
    TIMEOUT = "timeout"
    NOT_RUN = "not_run"


class ExecutionFailureKind(str, Enum):
    """Why an execution did not succeed.

    Classified once, at the point where the evidence exists, so that later
    aggregation never has to re-derive a reason by pattern-matching stderr.
    """

    NONE = "none"
    NONZERO_EXIT = "nonzero_exit"
    TEST_FAILURE = "test_failure"
    COLLECTION_ERROR = "collection_error"
    TIMEOUT = "timeout"
    KILLED_BY_SIGNAL = "killed_by_signal"
    RESOURCE_LIMIT = "resource_limit"
    INTERPRETER_MISSING = "interpreter_missing"
    SANDBOX_ERROR = "sandbox_error"
    NO_TESTS_COLLECTED = "no_tests_collected"


class ExecutionKind(str, Enum):
    """What the sandbox was asked to run."""

    SCRIPT = "script"
    TEST_SUITE = "test_suite"


class TestVisibility(str, Enum):
    """Whether a test may be shown to a model.

    ``PUBLIC`` tests are part of the task statement and may appear in a prompt.
    ``HIDDEN`` tests are evaluator-only: they exist to score an answer, and a
    model that has seen them is no longer being measured on generalisation.
    """

    #: pytest would otherwise try to collect this class as a test suite
    #: purely because of its name. It is a data contract, not a test.
    __test__ = False

    PUBLIC = "public"
    HIDDEN = "hidden"


class _Base(BaseModel):
    """Common configuration for every DevAgent model."""

    model_config = ConfigDict(
        extra="forbid",
        use_enum_values=False,
        validate_assignment=True,
        str_strip_whitespace=True,
    )


class TaskItem(_Base):
    """A single unit of software-development work handed to the platform."""

    task_id: str = Field(description="Stable identifier for the task.")
    title: str = Field(min_length=1, description="Short human-readable summary.")
    description: str = Field(default="", description="Full task statement / prompt.")
    language: str = Field(default="python", description="Target programming language.")
    task_type: Optional[TaskType] = Field(
        default=None,
        description=(
            "Declared kind of work. When set, the router honours it and does "
            "not infer; None means 'infer from the task'."
        ),
    )
    status: TaskStatus = TaskStatus.PENDING
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentRequest(_Base):
    """Input handed to an agent. Produced by the orchestrator, never by an agent."""

    request_id: str
    run_id: str
    role: AgentRole
    task: TaskItem
    instruction: str = Field(
        default="",
        description="Role-specific instruction layered on top of the task description.",
    )
    context: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("context", "memory_context"),
        description=(
            "Caller-supplied context snippets -- the memory-context contract. "
            "This is the single injection point for retrieved episodic memory "
            "in a later milestone; agents render it verbatim, never query it, "
            "and never rewrite their prompts from it. Accepts the name "
            "`memory_context` as well, and defaults to empty, so the S0 "
            "no-retrieval condition is the natural default rather than a "
            "special case."
        ),
    )
    source_code: Optional[str] = Field(
        default=None,
        description="Existing code the agent works on -- the buggy source for a repair.",
    )
    failing_test: Optional[str] = Field(
        default=None, description="Test that reproduces the failure, if one exists."
    )
    failure_output: Optional[str] = Field(
        default=None,
        description="Observed failure: traceback, assertion text, or a description.",
    )
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: Optional[NonNegativeInt] = None
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def memory_context(self) -> list[str]:
        """The memory-context contract, under its experimental name.

        Identical to :attr:`context`. Both names read the same field so that
        experiment code can speak of ``memory_context`` while the schema keeps
        one storage location -- there is no second place for retrieved material
        to enter an agent.
        """
        return self.context

    @property
    def has_memory_context(self) -> bool:
        """True when any retrieved context was supplied (condition S1+, not S0)."""
        return any(entry.strip() for entry in self.context)


class AgentResponse(_Base):
    """Output returned by an agent for one :class:`AgentRequest`.

    This is the row an experiment aggregates, so it pins everything needed to
    attribute a result: the role and task type that produced it, the exact
    model, the exact prompt version, and what the call cost.
    """

    response_id: str
    request_id: str
    run_id: str
    role: AgentRole
    task_type: Optional[TaskType] = None
    task_id: Optional[str] = None

    # ---- the deliverable -------------------------------------------------
    code: Optional[str] = Field(
        default=None,
        description=(
            "Extracted candidate solution. None when the model returned no "
            "usable code -- never a silently truncated or guessed fragment."
        ),
    )
    language: Optional[str] = Field(default=None, description="Language of the extracted code.")
    content: str = Field(default="", description="Raw text returned by the model.")
    artifacts: dict[str, str] = Field(
        default_factory=dict,
        description="Named output files, e.g. {'solution.py': '...'}.",
    )

    # ---- model attribution ----------------------------------------------
    provider: Optional[str] = None
    model_name: Optional[str] = None
    model_snapshot: Optional[str] = Field(
        default=None, description="Exact provider model version that produced this."
    )
    reported_model: Optional[str] = Field(
        default=None, description="Model id the provider echoed back."
    )

    # ---- prompt attribution ---------------------------------------------
    prompt_id: Optional[str] = None
    prompt_version: Optional[str] = None
    prompt_fingerprint: Optional[str] = Field(
        default=None,
        description=(
            "Hash of the prompt text actually used. A version string can be "
            "forgotten when the text is edited; a fingerprint cannot."
        ),
    )

    # ---- cost and provenance --------------------------------------------
    llm_request_id: Optional[str] = Field(
        default=None, description="Gateway request id, linking to the LLMCallRecord."
    )
    prompt_tokens: Optional[NonNegativeInt] = None
    completion_tokens: Optional[NonNegativeInt] = None
    cost_usd: Optional[NonNegativeFloat] = None
    latency_ms: Optional[NonNegativeFloat] = None
    attempts: Optional[PositiveInt] = None
    cached: bool = False
    used_fallback: bool = False
    stop_reason: Optional[str] = None

    error: Optional[str] = Field(
        default=None,
        description=(
            "Set when the model answered but the answer was unusable (no code "
            "could be extracted). A provider failure raises instead, so a "
            "caller can never mistake one for a completion."
        ),
    )
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def succeeded(self) -> bool:
        """True when usable code was produced."""
        return self.error is None and bool(self.code)


class _VerbatimBase(_Base):
    """Base for models that carry source code or captured process output.

    Overrides ``str_strip_whitespace`` from :class:`_Base`. Leading and
    trailing whitespace is *data* here: it changes an artifact's hash, it is
    part of what an interpreter actually received, and captured stdout has to
    be reproduced byte-for-byte to be evidence of anything.
    """

    model_config = ConfigDict(str_strip_whitespace=False)


class ResourceLimits(_Base):
    """Limits applied to one sandboxed execution.

    Only the wall-clock timeout and the capture bounds are enforced on every
    platform. The optional OS-level limits are applied through ``setrlimit``
    where the platform provides it; when it does not, they are recorded as
    *requested but not enforced* rather than silently assumed. A limit this
    project cannot actually impose must never be reported as if it were.
    """

    timeout_seconds: PositiveFloat = Field(
        default=30.0, description="Wall-clock ceiling for the whole execution."
    )
    max_stdout_bytes: PositiveInt = Field(
        default=1_000_000,
        description="Captured stdout is truncated past this many bytes.",
    )
    max_stderr_bytes: PositiveInt = Field(
        default=1_000_000,
        description="Captured stderr is truncated past this many bytes.",
    )
    cpu_seconds: Optional[PositiveInt] = Field(
        default=None,
        description="RLIMIT_CPU for the child. None means no CPU limit is claimed.",
    )
    max_memory_bytes: Optional[PositiveInt] = Field(
        default=None,
        description="RLIMIT_AS for the child. None means no memory limit is claimed.",
    )
    max_output_file_bytes: Optional[PositiveInt] = Field(
        default=None, description="RLIMIT_FSIZE: largest file the child may write."
    )
    max_processes: Optional[PositiveInt] = Field(
        default=None,
        description=(
            "RLIMIT_NPROC: cap on processes for the running *user*, not just "
            "this child -- so it is off by default, since a low value would "
            "affect the developer's own session."
        ),
    )


class SandboxInfo(_Base):
    """What actually executed the code, and what that did and did not isolate.

    Recorded on every :class:`ExecutionResult` so a published number can be
    traced to the exact interpreter and policy that produced it -- and so the
    isolation claim attached to a result is the honest one, written by the
    sandbox itself rather than by a README.
    """

    backend: str = Field(description="Execution backend name, e.g. 'local_subprocess'.")
    isolation_level: str = Field(
        description=(
            "Honest label for the isolation actually achieved: 'process' means "
            "a separate OS process with a scrubbed environment and a private "
            "working directory -- not a container, VM or seccomp jail."
        )
    )
    language: str = "python"
    workdir: str = Field(default="", description="Private working directory used.")
    interpreter_path: str = ""
    interpreter_version: Optional[str] = None
    pytest_version: Optional[str] = None
    platform: str = ""
    resource_limits_enforced: bool = Field(
        default=False,
        description="True only when OS-level rlimits were actually applied.",
    )
    enforced_limits: dict[str, int] = Field(
        default_factory=dict, description="The rlimits that were really set."
    )
    requested_but_unenforced: list[str] = Field(
        default_factory=list,
        description="Limits asked for that this platform could not apply.",
    )
    env_var_names: list[str] = Field(
        default_factory=list,
        description="Every environment variable name visible to the child.",
    )
    isolates: list[str] = Field(default_factory=list, description="What the sandbox does isolate.")
    does_not_isolate: list[str] = Field(
        default_factory=list,
        description="What it explicitly does NOT isolate. Never left empty.",
    )
    workspace_removed: bool = False


class ExecutionResult(_VerbatimBase):
    """Result of executing code or a test suite.

    This is the single canonical definition; the execution module populates
    this model rather than declaring its own. It is deliberately *not* related
    to :class:`LLMResponse`: a model call and a process run are different
    events with different failure modes, and merging them would make "the code
    failed" indistinguishable from "the provider failed".
    """

    execution_id: str
    status: ExecutionStatus
    success: bool = Field(
        default=False,
        description=(
            "Mirror of ``status is SUCCESS``, derived on validation. It exists "
            "as a stored field so metric aggregation reads one boolean instead "
            "of re-deriving the enum comparison in every consumer."
        ),
    )
    run_id: Optional[str] = None
    task_id: Optional[str] = None
    role: Optional[AgentRole] = None
    language: Optional[str] = None
    kind: Optional[ExecutionKind] = None

    command: list[str] = Field(
        default_factory=list,
        description=(
            "The argv actually executed, as a list. A list, never a string: "
            "there is no shell in the execution path to re-split it."
        ),
    )
    exit_code: Optional[int] = None
    signal: Optional[int] = Field(
        default=None, description="Signal number when the child was killed by one."
    )
    stdout: str = ""
    stderr: str = ""
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    stdout_bytes: NonNegativeInt = Field(
        default=0, description="Total bytes the child wrote, before truncation."
    )
    stderr_bytes: NonNegativeInt = 0
    duration_ms: NonNegativeFloat = 0.0
    timed_out: bool = False

    test_status: Optional[TestStatus] = Field(
        default=None, description="Set only when the execution ran a test suite."
    )
    failure_kind: ExecutionFailureKind = ExecutionFailureKind.NONE
    failure_reason: Optional[str] = Field(
        default=None, description="Short human-readable explanation of the failure."
    )

    sandbox: Optional[SandboxInfo] = None
    limits: Optional[ResourceLimits] = None

    artifact_hash: Optional[str] = None
    test_hash: Optional[str] = None
    mutation_id: Optional[str] = None

    collected_files: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Files read back out of the workspace after the run (bounded in "
            "size), keyed by their relative name."
        ),
    )
    workspace_listing: list[str] = Field(
        default_factory=list,
        description="Files present in the workspace when the run finished.",
    )

    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _derive_success(cls, data: Any) -> Any:
        """Force ``success`` to agree with ``status``.

        Derived rather than trusted, so the two can never disagree in a stored
        artifact -- a disagreement would make every downstream count ambiguous.
        """
        if isinstance(data, dict):
            status = data.get("status")
            if status is not None:
                value = status.value if isinstance(status, ExecutionStatus) else status
                data = {**data, "success": value == ExecutionStatus.SUCCESS.value}
        return data

    @property
    def succeeded(self) -> bool:
        return self.status is ExecutionStatus.SUCCESS


# ---------------------------------------------------------------------------
# Episodic memory contracts (Milestone 5)
#
# The experiment these support varies exactly one thing between conditions --
# which episodes are *eligible* for retrieval -- so every other retrieval
# parameter is carried on the record itself. A retrieval that cannot be
# reproduced from its own serialised form is not evidence.
# ---------------------------------------------------------------------------


class RetrievalScope(str, Enum):
    """Which episodes are eligible for retrieval. The manipulated variable.

    This enum *is* the experimental factor. Nothing else about retrieval --
    embedding model, query text, ``k``, threshold, ordering, formatting --
    may differ between these values; see :class:`MemoryConfig`.
    """

    #: S0. No retrieval at all. The agent runs with ``memory_context = None``.
    NONE = "none"
    #: S1. Only episodes recorded by the requesting agent's own role.
    OWN_ROLE = "own_role"
    #: S2. Episodes from every role.
    ALL_ROLES = "all_roles"
    #: S3. Only episodes from roles *other* than the requesting agent's.
    OTHER_ROLES = "other_roles"

    @property
    def label(self) -> str:
        """The condition label used in the study: S0, S1, S2, S3."""
        return _SCOPE_LABELS[self]

    @property
    def retrieves(self) -> bool:
        """False only for :attr:`NONE`, the baseline condition."""
        return self is not RetrievalScope.NONE


_SCOPE_LABELS: dict["RetrievalScope", str] = {}


class EpisodeSplit(str, Enum):
    """Which half of the protocol an episode belongs to.

    Warm-up episodes are indexed before evaluation begins and are the only
    material retrieval may see. An episode recorded *during* evaluation is
    marked :attr:`EVALUATION` and stays out of the frozen store, which is what
    stops an item from retrieving its own answer.
    """

    WARMUP = "warmup"
    EVALUATION = "evaluation"


class OutcomeChange(str, Enum):
    """How one item's outcome moved between the baseline and a memory condition."""

    UNCHANGED_PASS = "unchanged_pass"
    UNCHANGED_FAIL = "unchanged_fail"
    #: Passed without memory, failed with it.
    HARMFUL = "harmful"
    #: Failed without memory, passed with it.
    RESCUED = "rescued"


class Episode(_Base):
    """One recorded agent interaction, the unit stored in experiential memory.

    An episode links what was asked, what the agent answered, and what happened
    when the answer was executed.

    Two rules govern its contents:

    * **Deterministic.** The summaries are derived from structured results, not
      written by a second model, so the same attempt yields the same episode.
      :attr:`episode_hash` covers exactly the fields that make it what it is --
      not its identifier and not its timestamp.
    * **Safe to retrieve.** No reference solution, no hidden test, no
      evaluator-only expectation ever reaches this object; it is built through
      :func:`devagent.evaluation.leakage.build_episode`, which refuses.
    """

    episode_id: str
    run_id: str
    role: AgentRole
    task_id: str

    # ---- what the episode is about --------------------------------------
    task_type: Optional[TaskType] = Field(
        default=None, description="Kind of work this episode came from."
    )
    task_family_id: Optional[str] = Field(
        default=None,
        description=(
            "Group of related tasks (variants of one problem). Retrieval "
            "records whether a hit came from the query's own family, which is "
            "the labelled signal available without hand-annotating relevance."
        ),
    )
    language: str = Field(default="python")
    split: EpisodeSplit = Field(
        default=EpisodeSplit.WARMUP,
        description="Warm-up episodes are indexable; evaluation episodes are not.",
    )

    # ---- the deterministic summary triple --------------------------------
    input_summary: str = Field(default="", description="What was asked, in public terms only.")
    action_summary: str = Field(default="", description="What the agent did about it.")
    outcome_summary: str = Field(
        default="", description="What happened when the answer was executed."
    )
    error_class: Optional[str] = Field(
        default=None,
        description=(
            "Coarse failure family (e.g. 'assertion_error', 'timeout'), derived "
            "from the structured result rather than parsed from prose."
        ),
    )

    # ---- raw text (optional; the summaries are what gets embedded) --------
    prompt: str = Field(default="", description="Prompt presented to the agent.")
    response: str = Field(default="", description="Response text produced by the agent.")
    execution: Optional[ExecutionResult] = None
    success: bool = False
    score: Optional[float] = Field(default=None, description="Optional quality signal in [0, 1].")
    source_artifact_hash: Optional[str] = Field(
        default=None, description="Hash of the artifact this episode was recorded for."
    )

    # ---- reproducibility metadata ----------------------------------------
    embedding_model: Optional[str] = None
    embedding_dim: Optional[NonNegativeInt] = None
    embedding_version: Optional[str] = None
    prompt_id: Optional[str] = None
    prompt_version: Optional[str] = None
    prompt_fingerprint: Optional[str] = None
    provider: Optional[str] = None
    model_name: Optional[str] = None
    model_snapshot: Optional[str] = None

    episode_hash: str = Field(
        default="",
        description=(
            "Content identity, derived on validation. Covers the summaries and "
            "their attribution, so two runs that produced the same episode are "
            "recognisable as such -- a timestamp alone would not show that."
        ),
    )
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _derive_episode_hash(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        def text(key: str) -> str:
            # Fall back to the declared default, so a hash computed at
            # construction matches one computed from a dump where the
            # defaults have been made explicit.
            value = data.get(key, cls.model_fields[key].default)
            if value is None or value is PydanticUndefined:
                return ""
            return value.value if isinstance(value, Enum) else str(value)

        return {
            **data,
            "episode_hash": combined_hash(
                [
                    text("role"),
                    text("task_id"),
                    text("task_type"),
                    text("task_family_id"),
                    text("language"),
                    text("input_summary"),
                    text("action_summary"),
                    text("outcome_summary"),
                    text("error_class"),
                    str(bool(data.get("success", False))),
                    text("source_artifact_hash"),
                    text("prompt_fingerprint"),
                    text("model_snapshot"),
                ]
            ),
        }

    @property
    def family(self) -> str:
        """The family this episode belongs to; its own task when none is set."""
        return self.task_family_id or self.task_id


class RetrievalMatch(_Base):
    """A single scored hit returned by memory retrieval.

    Carries the eligibility attributes (role, family, split) alongside the
    score, so a retrieval record can be audited for scope correctness without
    re-reading the store.
    """

    episode_id: str
    score: float = Field(description="Similarity score; higher means more similar.")
    rank: NonNegativeInt = Field(
        default=0, description="1-based position in the returned ordering."
    )
    distance: Optional[float] = Field(
        default=None, description="Raw store distance, before conversion to similarity."
    )
    role: Optional[AgentRole] = Field(
        default=None, description="Role that recorded the episode -- the scope filter."
    )
    task_id: Optional[str] = None
    task_type: Optional[TaskType] = None
    task_family_id: Optional[str] = None
    split: Optional[EpisodeSplit] = None
    success: Optional[bool] = None
    episode: Optional[Episode] = Field(
        default=None, description="Hydrated episode, when the store returns it."
    )
    snippet: str = Field(default="", description="Excerpt used for the match.")


class RetrievalResult(_Base):
    """The full outcome of one retrieval query, including its parameters.

    The query parameters are carried alongside the matches so a run's retrieval
    behaviour can be reproduced from its logs alone -- and so that S1 and S2
    records can be shown to differ in nothing but :attr:`scope`.
    """

    query: str
    matches: list[RetrievalMatch] = Field(default_factory=list)
    scope: RetrievalScope = RetrievalScope.NONE
    top_k: NonNegativeInt = 0
    similarity_threshold: float = Field(default=0.0, ge=0.0, le=1.0)
    similarity_metric: str = Field(default="cosine")
    role: Optional[AgentRole] = Field(
        default=None,
        validation_alias=AliasChoices("role", "requested_role"),
        description=(
            "Role that asked. Accepts `requested_role` as well, so experiment "
            "code can use the study's vocabulary without a second field to "
            "keep in sync."
        ),
    )
    query_task_id: Optional[str] = None
    query_task_family_id: Optional[str] = None

    # ---- what the store did ----------------------------------------------
    candidate_count: NonNegativeInt = Field(
        default=0, description="Eligible episodes the store considered."
    )
    latency_ms: NonNegativeFloat = Field(default=0.0)
    embedding_model: Optional[str] = None
    embedding_dim: Optional[NonNegativeInt] = None
    store_backend: Optional[str] = None
    store_version: Optional[str] = None
    collection: Optional[str] = None
    store_frozen: bool = Field(
        default=False, description="Whether the store was frozen when queried."
    )
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def requested_role(self) -> Optional[AgentRole]:
        """The role that asked, under the study's name for it."""
        return self.role

    @property
    def is_empty(self) -> bool:
        return not self.matches

    @property
    def returned_count(self) -> int:
        return len(self.matches)

    @property
    def abstained(self) -> bool:
        """True when retrieval ran but returned nothing usable.

        Abstention is a result, not an error: under a threshold policy an
        unfamiliar task is *supposed* to retrieve nothing.
        """
        return not self.matches

    @property
    def scores(self) -> list[float]:
        return [match.score for match in self.matches]

    @property
    def top_score(self) -> Optional[float]:
        return self.matches[0].score if self.matches else None

    @property
    def role_composition(self) -> dict[str, int]:
        """How many returned episodes came from each role."""
        counts: dict[str, int] = {}
        for match in self.matches:
            if match.role is not None:
                counts[match.role.value] = counts.get(match.role.value, 0) + 1
        return counts

    @property
    def family_match_count(self) -> int:
        """Returned episodes from the query's own task family.

        The one relevance signal that exists without hand-labelling. It is not
        called precision, because it is not one.
        """
        if self.query_task_family_id is None:
            return 0
        return sum(1 for match in self.matches if match.task_family_id == self.query_task_family_id)


class MemoryConfig(_Base):
    """Everything that determines a retrieval, in one serialisable record.

    The experimental design lives in this object: two conditions are a valid
    comparison exactly when their configs differ in :attr:`scope` and nothing
    else. :meth:`differs_only_by_scope` is that check, and the tests use it.
    """

    scope: RetrievalScope = RetrievalScope.NONE
    embedding_model: str = Field(default="all-MiniLM-L6-v2")
    embedding_backend: str = Field(
        default="auto",
        description="Which implementation provides the model: auto, minilm or hashing.",
    )
    store_backend: str = Field(default="chroma", description="chroma or memory.")
    collection: str = Field(default="devagent_episodes")
    store_version: str = Field(
        default="v1", description="Schema/snapshot identity recorded on every retrieval."
    )
    persist_directory: Optional[str] = Field(
        default=None, description="Where a persistent store lives; None means ephemeral."
    )
    top_k: NonNegativeInt = Field(default=5)
    similarity_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    similarity_metric: str = Field(default="cosine")
    max_episode_chars: NonNegativeInt = Field(
        default=8_000, description="Character cap applied to an injected episode."
    )
    max_context_entries: NonNegativeInt = Field(
        default=5, description="Hard ceiling on injected entries, independent of k."
    )
    require_frozen_store: bool = Field(
        default=True,
        description=(
            "Refuse to retrieve from a store that is still being written to. "
            "Online contamination is silent otherwise."
        ),
    )
    allow_writes_when_frozen: bool = Field(
        default=False,
        description="Escape hatch for a deliberately online experiment. Off by default.",
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    #: Fields that must be identical across conditions for the comparison to
    #: mean anything. Everything except the manipulated variable.
    CONTROLLED_FIELDS: ClassVar[tuple[str, ...]] = (
        "embedding_model",
        "embedding_backend",
        "store_backend",
        "collection",
        "store_version",
        "persist_directory",
        "top_k",
        "similarity_threshold",
        "similarity_metric",
        "max_episode_chars",
        "max_context_entries",
        "require_frozen_store",
        "allow_writes_when_frozen",
    )

    @property
    def condition(self) -> str:
        """The condition label: S0, S1, S2 or S3."""
        return self.scope.label

    def for_scope(self, scope: RetrievalScope) -> "MemoryConfig":
        """The same configuration under a different scope. The only knob."""
        return self.model_copy(update={"scope": scope})

    def controlled_values(self) -> dict[str, Any]:
        """The held-constant half of the configuration."""
        return {name: getattr(self, name) for name in self.CONTROLLED_FIELDS}

    def differs_only_by_scope(self, other: "MemoryConfig") -> bool:
        """True when ``other`` is this configuration with only the scope changed."""
        return self.controlled_values() == other.controlled_values()

    @classmethod
    def from_settings(cls, settings: Any, **overrides: Any) -> "MemoryConfig":
        """Build from :class:`devagent.config.Settings`, honouring its retrieval knobs."""
        fields: dict[str, Any] = {
            "top_k": settings.top_k,
            "similarity_threshold": settings.similarity_threshold,
            "max_episode_chars": settings.max_episode_chars,
        }
        fields.update(overrides)
        return cls(**fields)


class ScopedOutcome(_Base):
    """One evaluation item, run under one retrieval condition.

    This is the row the later experiment aggregates. It deliberately records
    the *resolved* configuration rather than a reference to it: a config file
    that has since been edited cannot be trusted to describe what ran.
    """

    item_id: str = Field(description="The evaluated item (usually the task id).")
    run_id: str
    role: AgentRole
    scope: RetrievalScope
    success: bool
    task_type: Optional[TaskType] = None
    task_family_id: Optional[str] = None
    memory_config: Optional[MemoryConfig] = None
    retrieval: Optional[RetrievalResult] = Field(
        default=None, description="None under S0, where no retrieval happened."
    )
    test_status: Optional[TestStatus] = None
    error_class: Optional[str] = None
    prompt_tokens: Optional[NonNegativeInt] = None
    completion_tokens: Optional[NonNegativeInt] = None
    cost_usd: Optional[NonNegativeFloat] = None
    latency_ms: Optional[NonNegativeFloat] = None
    duration_ms: Optional[NonNegativeFloat] = None
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def condition(self) -> str:
        return self.scope.label

    @property
    def used_memory(self) -> bool:
        """True when retrieved context actually reached the agent."""
        return self.retrieval is not None and not self.retrieval.abstained


class OutcomeComparison(_Base):
    """One item's outcome under the baseline against one memory condition.

    Records the pairing that identifies harmful and rescued items. It compares
    a single item; no aggregate is computed here, and none should be until the
    experiment milestone.
    """

    item_id: str
    baseline_scope: RetrievalScope = RetrievalScope.NONE
    memory_scope: RetrievalScope
    baseline_success: bool
    memory_success: bool
    role: Optional[AgentRole] = None
    task_family_id: Optional[str] = None
    classification: OutcomeChange = Field(
        default=OutcomeChange.UNCHANGED_FAIL,
        description="Derived from the two outcomes; never set by hand.",
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _derive_classification(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if "baseline_success" not in data or "memory_success" not in data:
            return data
        baseline = bool(data.get("baseline_success"))
        memory = bool(data.get("memory_success"))
        if baseline and memory:
            change = OutcomeChange.UNCHANGED_PASS
        elif baseline and not memory:
            change = OutcomeChange.HARMFUL
        elif memory and not baseline:
            change = OutcomeChange.RESCUED
        else:
            change = OutcomeChange.UNCHANGED_FAIL
        return {**data, "classification": change}

    @property
    def harmful(self) -> bool:
        return self.classification is OutcomeChange.HARMFUL

    @property
    def rescued(self) -> bool:
        return self.classification is OutcomeChange.RESCUED


_SCOPE_LABELS.update(
    {
        RetrievalScope.NONE: "S0",
        RetrievalScope.OWN_ROLE: "S1",
        RetrievalScope.ALL_ROLES: "S2",
        RetrievalScope.OTHER_ROLES: "S3",
    }
)


class RunConfig(_Base):
    """Reproducibility snapshot of the settings a run was executed with.

    Written to ``runs/<run_id>/`` so an experiment can be re-created later.
    It deliberately contains **no secrets** -- API keys never appear here.
    """

    run_id: str
    provider: str
    model_name: str
    model_snapshot: str
    temperature: float = Field(ge=0.0, le=2.0)
    max_tokens: Optional[PositiveInt] = Field(
        default=None, description="Output-token ceiling the run was executed with."
    )
    fallback_provider: Optional[str] = Field(
        default=None,
        description=(
            "Secondary provider available during the run. Recorded because a "
            "fallback changes which model produced a result."
        ),
    )
    fallback_model_snapshot: Optional[str] = None
    top_k: NonNegativeInt
    similarity_threshold: float = Field(ge=0.0, le=1.0)
    max_episode_chars: NonNegativeInt
    max_memory_tokens: NonNegativeInt
    log_level: str = "INFO"
    seed: Optional[int] = None
    notes: str = ""
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# LLM gateway contracts (Milestone 2)
#
# These are provider-agnostic. Provider identity is carried *explicitly* on
# both the request and the response rather than hidden behind the abstraction,
# because every experiment must be able to state which model produced a result.
# ---------------------------------------------------------------------------


class _LLMBase(_Base):
    """Base for LLM payloads.

    Overrides ``str_strip_whitespace`` from :class:`_Base`: prompts and
    completions are sent to and returned from a model verbatim, and silently
    trimming them would both change model behaviour and make the cache key
    disagree with what was actually sent.
    """

    model_config = ConfigDict(str_strip_whitespace=False)


class TokenUsage(_LLMBase):
    """Normalised token accounting for one model call.

    Every field is optional. A provider that does not report usage yields an
    empty :class:`TokenUsage`; counts are never estimated or invented, because
    a fabricated number would silently corrupt the cost comparison that the
    retrieval-scope study depends on.
    """

    input_tokens: Optional[NonNegativeInt] = None
    output_tokens: Optional[NonNegativeInt] = None
    cache_read_input_tokens: Optional[NonNegativeInt] = None
    cache_creation_input_tokens: Optional[NonNegativeInt] = None

    @property
    def total_tokens(self) -> Optional[int]:
        """Sum of input and output tokens, or None if either is unreported."""
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens

    @property
    def is_reported(self) -> bool:
        """True if the provider reported any usage at all."""
        return any(
            value is not None
            for value in (
                self.input_tokens,
                self.output_tokens,
                self.cache_read_input_tokens,
                self.cache_creation_input_tokens,
            )
        )


class ToolSpec(_LLMBase):
    """A function the model may call, described provider-neutrally.

    ``parameters`` is a JSON-Schema object. Adapters translate it into their
    own wire shape; the spec itself never names a vendor.
    """

    name: str = Field(min_length=1)
    description: str = ""
    parameters: dict[str, Any] = Field(default_factory=dict)


class ToolCall(_LLMBase):
    """One function call the model asked for."""

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    call_id: Optional[str] = Field(
        default=None, description="Provider-issued id, echoed back on the result when present."
    )


class ToolResult(_LLMBase):
    """The caller's answer to one :class:`ToolCall`."""

    name: str
    response: dict[str, Any] = Field(default_factory=dict)
    call_id: Optional[str] = None


class ConversationTurn(_LLMBase):
    """One turn after the opening prompt in a multi-turn conversation.

    A ``model`` turn carries ``raw_parts``: the provider's own response parts,
    stored exactly as returned and sent back exactly as stored. They are opaque
    -- they may hold signatures the provider validates on the next turn -- so
    nothing may rewrite, reorder or drop them. ``provider`` names who produced
    them, so an adapter never replays another vendor's parts.
    """

    role: Literal["user", "model", "tool"]
    text: str = ""
    tool_results: list[ToolResult] = Field(default_factory=list)
    raw_parts: Optional[list[dict[str, Any]]] = None
    provider: Optional[str] = None

    @model_validator(mode="after")
    def _check_shape(self) -> "ConversationTurn":
        if self.role == "model" and self.raw_parts is None:
            raise ValueError("a model turn must carry the provider's raw_parts")
        if self.role == "tool" and not self.tool_results:
            raise ValueError("a tool turn must carry at least one tool result")
        if self.role != "model" and self.raw_parts is not None:
            raise ValueError("only a model turn carries raw_parts")
        return self


#: The levels both Gemini Flash-Lite models support (DECISIONS, 2026-12-23).
ThinkingLevel = Literal["minimal", "low", "medium", "high"]


class LLMRequest(_LLMBase):
    """A provider-agnostic model call.

    Carries everything that can change the output, which is exactly the set of
    fields the cache key is derived from.

    ``prompt`` is always the opening user turn. A multi-turn call repeats it and
    appends the turns that followed in ``history`` (model turn, tool results,
    ...), so the conversation is fully described by the request itself and a
    cached conversation replays without any server-held state.
    """

    request_id: str
    run_id: str
    provider: str
    model_name: str
    model_snapshot: str
    prompt: str = Field(description="User-turn content.")
    system: str = Field(default="", description="System prompt; empty means none.")
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    thinking_level: Optional[ThinkingLevel] = Field(
        default=None, description="Thinking depth to ask for; None sends no setting."
    )
    max_tokens: PositiveInt = 4096
    stop_sequences: list[str] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)
    history: list[ConversationTurn] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(_LLMBase):
    """The result of one model call, successful by construction.

    Failures are raised as :class:`devagent.llm.errors.LLMError`, not returned
    as a response with an error flag -- a caller must not be able to mistake a
    failure for a completion.
    """

    request_id: str
    run_id: str
    provider: str
    model_name: str
    model_snapshot: str
    text: str = ""
    stop_reason: Optional[str] = None
    usage: TokenUsage = Field(default_factory=TokenUsage)
    latency_ms: NonNegativeFloat = 0.0
    cost_usd: Optional[NonNegativeFloat] = Field(
        default=None,
        description="Computed only when pricing is configured; never guessed.",
    )
    reported_model: Optional[str] = Field(
        default=None, description="Model id the provider echoed back."
    )
    cached: bool = False
    used_fallback: bool = False
    attempts: PositiveInt = 1
    tool_calls: list[ToolCall] = Field(default_factory=list)
    parts: Optional[list[dict[str, Any]]] = Field(
        default=None,
        description=(
            "The provider's response parts exactly as returned (signatures "
            "included). Send them back unchanged via as_turn()."
        ),
    )
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def is_refusal(self) -> bool:
        """True when the model declined the request (an HTTP 200 outcome)."""
        return self.stop_reason == "refusal"

    def as_turn(self) -> ConversationTurn:
        """This response as the model turn of the next request's history."""
        if self.parts is None:
            raise ValueError("this response carries no provider parts to replay")
        return ConversationTurn(role="model", raw_parts=self.parts, provider=self.provider)


class LLMCallRecord(_LLMBase):
    """Structured observability record for one gateway invocation.

    Written for every call, successful or not. This is the row later
    experiments aggregate to compare inference cost across retrieval scopes,
    so it pins the full model identity rather than just a provider name.

    Prompt fields are populated only when prompt logging is explicitly enabled;
    they are ``None`` by default.
    """

    run_id: str
    request_id: str
    provider: str
    model_name: str
    model_snapshot: str
    timestamp: datetime = Field(default_factory=_utcnow)
    latency_ms: NonNegativeFloat = 0.0
    success: bool = False
    usage: TokenUsage = Field(default_factory=TokenUsage)
    cost_usd: Optional[NonNegativeFloat] = None
    retry_count: NonNegativeInt = 0
    cached: bool = False
    used_fallback: bool = False
    temperature: Optional[float] = None
    temperature_applied: bool = Field(
        default=False,
        description=(
            "Whether the provider actually accepted the temperature. Some "
            "models reject sampling parameters; recording this prevents a run "
            "from claiming a temperature the model never used."
        ),
    )
    thinking_level: Optional[ThinkingLevel] = None
    max_tokens: Optional[PositiveInt] = None
    stop_reason: Optional[str] = None
    cache_key: Optional[str] = None
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    reported_model: Optional[str] = None
    system_prompt: Optional[str] = Field(
        default=None, description="Only set when prompt logging is enabled."
    )
    user_prompt: Optional[str] = Field(
        default=None, description="Only set when prompt logging is enabled."
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Execution and evaluation contracts (Milestone 4)
#
# Two rules shape this section.
#
# 1. An *artifact* is defined by its bytes. Every model that carries source
#    code derives its own hash on validation, so an identifier can never drift
#    away from the content it names.
# 2. Public task material and evaluation-only material are different types,
#    not two keys in one dictionary. A reference solution and a hidden test
#    can only reach a prompt if someone writes the type name that holds them,
#    which makes the leak visible in review rather than emergent at runtime.
# ---------------------------------------------------------------------------

#: Characters and shapes rejected in a sandbox-relative file name. The check is
#: containment, not sanitisation: a suspicious name is refused, never rewritten.
_UNSAFE_PATH_PARTS = ("..",)


def _check_relative_path(value: str) -> str:
    """Validate a path that will be materialised inside a sandbox workspace.

    Raises:
        ValueError: The name is absolute, escapes upwards, or is otherwise not
            a plain relative path. Rejecting here means the sandbox never has
            to reason about a hostile name at write time.
    """
    name = value.strip()
    if not name:
        raise ValueError("file name must not be empty")
    if name.startswith(("/", "\\", "~")) or (len(name) > 1 and name[1] == ":"):
        raise ValueError(f"file name must be relative, got {value!r}")
    if "\x00" in name:
        raise ValueError("file name must not contain a NUL byte")
    parts = name.replace("\\", "/").split("/")
    if any(part in _UNSAFE_PATH_PARTS for part in parts):
        raise ValueError(f"file name must not traverse upwards, got {value!r}")
    if any(part == "" for part in parts[:-1]):
        raise ValueError(f"file name has an empty path segment, got {value!r}")
    return name


class GeneratedArtifact(_VerbatimBase):
    """A concrete piece of source code produced for a task.

    Produced by an agent, by a mutation operator, or by a fixture. The model
    does not care which: what it guarantees is that ``source_hash`` always
    describes ``source``, so an execution result can be matched back to the
    exact bytes that were run.
    """

    artifact_id: str
    task_id: str
    run_id: Optional[str] = None
    role: Optional[AgentRole] = Field(
        default=None, description="Agent role that produced this, when it came from one."
    )
    language: str = "python"
    filename: str = Field(
        default="solution.py", description="Name used inside the sandbox workspace."
    )
    source: str = Field(description="The code itself, verbatim.")
    source_hash: str = Field(
        default="",
        description="sha256 of `source`, derived on validation. Identity, not security.",
    )
    parent_artifact_id: Optional[str] = Field(
        default=None,
        description="The artifact this was derived from -- set on mutants and repairs.",
    )
    mutation_id: Optional[str] = Field(
        default=None, description="Set when this artifact is a mutant."
    )
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("filename")
    @classmethod
    def _safe_filename(cls, value: str) -> str:
        return _check_relative_path(value)

    @model_validator(mode="before")
    @classmethod
    def _derive_source_hash(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("source"), str):
            data = {**data, "source_hash": content_hash(data["source"])}
        return data


class TestArtifact(_VerbatimBase):
    """One test file, tagged with whether a model is allowed to see it.

    :attr:`visibility` is the load-bearing field of the whole leakage story.
    It is required to be explicit at every construction site, so nobody adds a
    hidden test and forgets to say that it is hidden.
    """

    #: pytest would otherwise try to collect this class as a test suite
    #: purely because of its name. It is a data contract, not a test.
    __test__ = False

    test_id: str
    task_id: Optional[str] = None
    filename: str = "test_solution.py"
    source: str
    visibility: TestVisibility
    framework: str = "pytest"
    test_hash: str = Field(default="", description="sha256 of `source`, derived.")
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("filename")
    @classmethod
    def _safe_filename(cls, value: str) -> str:
        return _check_relative_path(value)

    @model_validator(mode="before")
    @classmethod
    def _derive_test_hash(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("source"), str):
            data = {**data, "test_hash": content_hash(data["source"])}
        return data

    @property
    def is_hidden(self) -> bool:
        return self.visibility is TestVisibility.HIDDEN


class TestSpecification(_VerbatimBase):
    """The test suite one evaluation run executes.

    A suite is hashed as a whole -- names and bodies together -- because a test
    file renamed is a different suite even when every assertion is unchanged.
    """

    #: pytest would otherwise try to collect this class as a test suite
    #: purely because of its name. It is a data contract, not a test.
    __test__ = False

    spec_id: str
    task_id: Optional[str] = None
    framework: str = "pytest"
    tests: list[TestArtifact] = Field(default_factory=list)
    support_files: dict[str, str] = Field(
        default_factory=dict,
        description="Extra files the suite needs (fixtures, conftest.py), verbatim.",
    )
    extra_args: list[str] = Field(
        default_factory=list,
        description=(
            "Additional runner arguments, passed as separate argv entries. "
            "Never joined into a string, and never sourced from model output."
        ),
    )
    test_hash: str = Field(default="", description="sha256 over every test name+body.")
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("support_files")
    @classmethod
    def _safe_support_names(cls, value: dict[str, str]) -> dict[str, str]:
        return {_check_relative_path(name): body for name, body in value.items()}

    @model_validator(mode="after")
    def _derive_test_hash(self) -> "TestSpecification":
        names = [test.filename for test in self.tests]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            # Two tests written to one path means one silently replaces the
            # other in the workspace, and the suite scores fewer assertions
            # than it claims to. Refuse rather than lose a test.
            raise ValueError(
                f"test file names must be unique within a suite; duplicated: "
                f"{', '.join(duplicates)}"
            )
        collisions = sorted(set(names) & set(self.support_files))
        if collisions:
            raise ValueError(f"support files collide with test files: {', '.join(collisions)}")
        parts: list[str] = []
        for test in self.tests:
            parts.extend((test.filename, test.source))
        for name in sorted(self.support_files):
            parts.extend((name, self.support_files[name]))
        digest = combined_hash(parts)
        if self.test_hash != digest:
            # Assign through __dict__: validate_assignment would re-enter this
            # validator, and the value is already fully validated.
            self.__dict__["test_hash"] = digest
        return self

    @property
    def filenames(self) -> list[str]:
        return [test.filename for test in self.tests]

    @property
    def contains_hidden_tests(self) -> bool:
        """True when this suite includes evaluator-only material."""
        return any(test.is_hidden for test in self.tests)


class ExecutionRequest(_VerbatimBase):
    """One unit of work for the execution sandbox.

    The request describes *files and an entry point*, never a command line.
    There is no field anywhere in this model that becomes a shell string, which
    is what makes "the model wrote the command" structurally impossible.
    """

    request_id: str
    run_id: Optional[str] = None
    task_id: Optional[str] = None
    role: Optional[AgentRole] = None
    language: str = "python"
    kind: ExecutionKind = ExecutionKind.SCRIPT

    files: dict[str, str] = Field(
        default_factory=dict,
        description="Workspace contents: relative file name -> verbatim body.",
    )
    entrypoint: Optional[str] = Field(
        default=None, description="File to run. Required for a SCRIPT execution."
    )
    test_paths: list[str] = Field(
        default_factory=list,
        description="Files or directories the test runner collects from.",
    )
    script_args: list[str] = Field(
        default_factory=list,
        description=(
            "Arguments appended to argv after the entry point. Separate list "
            "entries, so a value containing shell metacharacters is one "
            "argument and cannot become a second command."
        ),
    )
    limits: Optional[ResourceLimits] = Field(
        default=None,
        description=(
            "Limits for this run. None means the sandbox's own policy applies, "
            "so there is exactly one default rather than two that can drift."
        ),
    )
    collect_files: list[str] = Field(
        default_factory=list,
        description=(
            "Files to read back out of the workspace before it is deleted -- "
            "how a machine-readable test report escapes an ephemeral directory."
        ),
    )
    env_extra: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Extra environment variables for the child. Screened by the "
            "sandbox against a credential deny-list before anything is set."
        ),
    )
    artifact_hash: Optional[str] = None
    test_hash: Optional[str] = None
    mutation_id: Optional[str] = None
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("files")
    @classmethod
    def _safe_file_names(cls, value: dict[str, str]) -> dict[str, str]:
        return {_check_relative_path(name): body for name, body in value.items()}

    @field_validator("entrypoint")
    @classmethod
    def _safe_entrypoint(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _check_relative_path(value)

    @field_validator("test_paths", "collect_files")
    @classmethod
    def _safe_test_paths(cls, value: list[str]) -> list[str]:
        return [_check_relative_path(path) for path in value]

    @model_validator(mode="after")
    def _check_entrypoint(self) -> "ExecutionRequest":
        if self.kind is ExecutionKind.SCRIPT:
            if not self.entrypoint:
                raise ValueError("a SCRIPT execution requires an entrypoint")
            if self.entrypoint not in self.files:
                raise ValueError(f"entrypoint {self.entrypoint!r} is not among the request's files")
        else:
            if not self.test_paths:
                raise ValueError("a TEST_SUITE execution requires at least one test path")
        return self


class TestCaseResult(_Base):
    """One test case, as reported by the runner's machine-readable report."""

    #: pytest would otherwise try to collect this class as a test suite
    #: purely because of its name. It is a data contract, not a test.
    __test__ = False

    name: str
    classname: str = ""
    outcome: str = Field(description="passed | failed | error | skipped")
    duration_ms: NonNegativeFloat = 0.0
    message: str = Field(default="", description="Failure message, truncated.")


class TestRunResult(_VerbatimBase):
    """Structured outcome of running a test suite.

    Wraps the raw :class:`ExecutionResult` rather than replacing it, so a
    caller can always see both the test-level verdict and the process-level
    facts that produced it.
    """

    #: pytest would otherwise try to collect this class as a test suite
    #: purely because of its name. It is a data contract, not a test.
    __test__ = False

    execution: ExecutionResult
    test_status: TestStatus = TestStatus.NOT_RUN
    passed: NonNegativeInt = 0
    failed: NonNegativeInt = 0
    errors: NonNegativeInt = 0
    skipped: NonNegativeInt = 0
    collected: NonNegativeInt = 0
    test_cases: list[TestCaseResult] = Field(default_factory=list)
    report_parsed: bool = Field(
        default=False,
        description=(
            "True when the runner's structured report was read. False means "
            "the counts below are unknown and only the exit code was available."
        ),
    )
    artifact_hash: Optional[str] = None
    test_hash: Optional[str] = None
    mutation_id: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def all_passed(self) -> bool:
        """True only on a clean, non-empty, fully passing run."""
        return self.test_status is TestStatus.PASSED

    @property
    def exit_code(self) -> Optional[int]:
        return self.execution.exit_code

    @property
    def duration_ms(self) -> float:
        return self.execution.duration_ms

    @property
    def timed_out(self) -> bool:
        return self.execution.timed_out

    @property
    def stdout(self) -> str:
        return self.execution.stdout

    @property
    def stderr(self) -> str:
        return self.execution.stderr


class MutationRecord(_VerbatimBase):
    """Provenance for one deterministically injected fault.

    The record is what makes a mutant reusable as an experimental stimulus: the
    same source, operator and site always produce the same ``mutation_id``, so
    a debugging result can be compared across runs and across conditions.
    """

    mutation_id: str
    operator_id: str
    task_id: str
    original_artifact_id: str
    mutant_artifact_id: str
    original_source_hash: str
    mutant_source_hash: str
    site_index: NonNegativeInt = Field(
        description="Index of the mutated site in deterministic traversal order."
    )
    lineno: Optional[int] = None
    original_snippet: str = ""
    mutant_snippet: str = ""
    description: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class Mutant(_VerbatimBase):
    """A buggy artifact plus the record explaining how it was produced."""

    artifact: GeneratedArtifact
    record: MutationRecord

    @property
    def mutation_id(self) -> str:
        return self.record.mutation_id


class PublicTaskMaterial(_VerbatimBase):
    """Everything about a task that a model is allowed to see.

    This is the *only* task type that prompt-building code accepts. It cannot
    hold a reference solution or a hidden test: there is no field for one, and
    the visible-test list rejects anything marked hidden.
    """

    task_id: str
    title: str = Field(min_length=1)
    problem_statement: str = ""
    starter_code: Optional[str] = None
    visible_tests: list[TestArtifact] = Field(
        default_factory=list,
        description="Tests shipped as part of the problem statement. Public by rule.",
    )
    language: str = "python"
    entrypoint_filename: str = "solution.py"
    task_family_id: Optional[str] = Field(
        default=None,
        description=(
            "Group of related tasks. Public on purpose: it is metadata about "
            "which problem this is, never about what the answer is, and "
            "retrieval records whether a hit came from the query's own family."
        ),
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("visible_tests")
    @classmethod
    def _reject_hidden(cls, value: list[TestArtifact]) -> list[TestArtifact]:
        hidden = [test.test_id for test in value if test.is_hidden]
        if hidden:
            raise ValueError(
                "visible_tests may not contain evaluation-only tests: "
                f"{', '.join(hidden)} are marked hidden"
            )
        return value

    @field_validator("entrypoint_filename")
    @classmethod
    def _safe_entrypoint(cls, value: str) -> str:
        return _check_relative_path(value)


class EvaluationOnlyMaterial(_VerbatimBase):
    """Everything about a task that a model must never see.

    Kept in its own type so that "does this reach the prompt?" is answerable by
    looking at a function signature. Its ``repr`` is redacted, because a stray
    log line or an exception rendering a task object is a perfectly ordinary
    way for a reference solution to end up somewhere it was never meant to be.
    """

    task_id: str
    reference_solution: Optional[str] = Field(
        default=None, description="A known-correct implementation. Evaluator only."
    )
    hidden_tests: list[TestArtifact] = Field(
        default_factory=list, description="Scoring tests. Evaluator only."
    )
    expected_outputs: dict[str, Any] = Field(
        default_factory=dict, description="Expected values for scoring. Evaluator only."
    )
    expected_labels: dict[str, Any] = Field(
        default_factory=dict, description="Ground-truth labels. Evaluator only."
    )
    notes: str = Field(default="", description="Evaluator notes. Never shown to a model.")
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("hidden_tests")
    @classmethod
    def _require_hidden(cls, value: list[TestArtifact]) -> list[TestArtifact]:
        visible = [test.test_id for test in value if not test.is_hidden]
        if visible:
            raise ValueError(
                "hidden_tests must all be marked TestVisibility.HIDDEN; "
                f"{', '.join(visible)} are not"
            )
        return value

    def __repr__(self) -> str:
        return (
            f"EvaluationOnlyMaterial(task_id={self.task_id!r}, "
            f"hidden_tests={len(self.hidden_tests)}, "
            f"reference_solution={'<redacted>' if self.reference_solution else None})"
        )

    __str__ = __repr__

    @property
    def is_empty(self) -> bool:
        return not (
            self.reference_solution
            or self.hidden_tests
            or self.expected_outputs
            or self.expected_labels
        )

    def protected_strings(self) -> tuple[str, ...]:
        """Every text fragment that must never appear in a prompt or an episode.

        The leakage guard scans against exactly this tuple, so adding a field
        above without adding it here is the one way to widen the hole -- which
        is why the tuple is built from the fields rather than passed in.
        """
        values: list[str] = []
        if self.reference_solution:
            values.append(self.reference_solution)
        for test in self.hidden_tests:
            values.append(test.source)
        for mapping in (self.expected_outputs, self.expected_labels):
            for value in mapping.values():
                if isinstance(value, str):
                    values.append(value)
        if self.notes:
            values.append(self.notes)
        return tuple(values)


class EvaluationTask(_VerbatimBase):
    """A task with its public half and its evaluator-only half kept apart.

    Nothing here merges the two. :meth:`to_task_item` and
    :meth:`public_payload` are the only ways out towards an agent or a stored
    episode, and both are built from :attr:`public` alone.
    """

    task_id: str
    public: PublicTaskMaterial
    evaluation: EvaluationOnlyMaterial
    task_type: Optional[TaskType] = None
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _ids_agree(self) -> "EvaluationTask":
        if self.public.task_id != self.task_id or self.evaluation.task_id != self.task_id:
            raise ValueError(
                "public and evaluation-only material must carry the same task_id "
                f"as the task ({self.task_id!r})"
            )
        return self

    @property
    def task_family_id(self) -> str:
        """The family this task belongs to; its own id when none is declared."""
        return self.public.task_family_id or self.task_id

    def to_task_item(self) -> TaskItem:
        """The prompt-facing view of this task. Public material only."""
        statement = self.public.problem_statement
        if self.public.starter_code:
            statement = (
                f"{statement}\n\nStarter code ({self.public.entrypoint_filename}):\n"
                f"{self.public.starter_code}"
            )
        for test in self.public.visible_tests:
            statement = f"{statement}\n\nVisible test ({test.filename}):\n{test.source}"
        return TaskItem(
            task_id=self.task_id,
            title=self.public.title,
            description=statement,
            language=self.public.language,
            task_type=self.task_type,
            tags=list(self.tags),
        )

    def public_payload(self) -> dict[str, Any]:
        """Serialisable public view -- what an episode is allowed to record."""
        return self.public.model_dump(mode="json")


class GenerationEvaluation(_VerbatimBase):
    """Metrics for one code-generation attempt.

    Field names are chosen to be aggregated verbatim by a later experiment, so
    they are flat, boolean-or-numeric, and never require re-parsing text.
    """

    evaluation_id: str
    run_id: Optional[str] = None
    task_id: str
    role: Optional[AgentRole] = None
    artifact_id: Optional[str] = None
    artifact_hash: Optional[str] = None
    test_hash: Optional[str] = None

    task_success: bool = False
    test_passed: NonNegativeInt = 0
    test_failed: NonNegativeInt = 0
    test_errors: NonNegativeInt = 0
    test_collected: NonNegativeInt = 0
    execution_failed: bool = False
    timed_out: bool = False
    duration_ms: NonNegativeFloat = 0.0
    exit_code: Optional[int] = None
    test_status: TestStatus = TestStatus.NOT_RUN
    failure_kind: ExecutionFailureKind = ExecutionFailureKind.NONE

    test_run: Optional[TestRunResult] = None
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DebuggingEvaluation(_VerbatimBase):
    """Metrics for one repair attempt: the before state and the after state.

    ``fixed_successfully`` requires the *before* run to have failed. A repair
    scored against a suite that already passed measures nothing, and recording
    the precondition explicitly keeps that case out of the aggregate.
    """

    evaluation_id: str
    run_id: Optional[str] = None
    task_id: str
    role: Optional[AgentRole] = None
    mutation_id: Optional[str] = None
    buggy_artifact_id: Optional[str] = None
    repaired_artifact_id: Optional[str] = None
    artifact_hash: Optional[str] = None
    test_hash: Optional[str] = None

    before_fix_passed: bool = False
    after_fix_passed: bool = False
    fixed_successfully: bool = False
    reproduced_failure: bool = Field(
        default=False,
        description="True when the buggy artifact actually failed the suite.",
    )

    task_success: bool = False
    test_passed: NonNegativeInt = 0
    test_failed: NonNegativeInt = 0
    execution_failed: bool = False
    timed_out: bool = False
    duration_ms: NonNegativeFloat = 0.0
    exit_code: Optional[int] = None
    test_status: TestStatus = TestStatus.NOT_RUN
    failure_kind: ExecutionFailureKind = ExecutionFailureKind.NONE

    before_run: Optional[TestRunResult] = None
    after_run: Optional[TestRunResult] = None
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MutationEvaluation(_VerbatimBase):
    """Whether a test suite detects one injected fault.

    Recorded before a mutant is used as a debugging stimulus: an undetected
    mutant is not a bug the suite can score, and a test-generation experiment
    would be measuring nothing when it used one.
    """

    evaluation_id: str
    run_id: Optional[str] = None
    task_id: str
    mutation_id: str
    operator_id: str
    detected: bool = Field(default=False, description="True when the suite failed on the mutant.")
    test_status: TestStatus = TestStatus.NOT_RUN
    test_passed: NonNegativeInt = 0
    test_failed: NonNegativeInt = 0
    timed_out: bool = False
    duration_ms: NonNegativeFloat = 0.0
    exit_code: Optional[int] = None
    test_run: Optional[TestRunResult] = None
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Pilot experiment records (Milestone 6)
#
# What a run must preserve to be believable afterwards: the fully resolved
# configuration it executed under, and one row per evaluated item. Derived
# report structures (the condition matrix, aggregate metrics) live with the
# code that computes them, in :mod:`devagent.experiment.metrics`; only the
# things a run *records* belong here.
# ---------------------------------------------------------------------------


class ItemStatus(str, Enum):
    """How far an evaluation item got.

    The distinction matters for honesty: a provider outage and a model that
    answered badly are different facts, and pooling them would report an
    infrastructure problem as a task failure.
    """

    #: The item ran and was scored. ``success`` is meaningful.
    COMPLETED = "completed"
    #: The provider call failed after the gateway's bounded retries.
    PROVIDER_FAILURE = "provider_failure"
    #: The sandbox, the runner or the harness could not evaluate the answer.
    INFRASTRUCTURE_FAILURE = "infrastructure_failure"
    #: Planned but not attempted.
    SKIPPED = "skipped"

    @property
    def scored(self) -> bool:
        """True only when this item contributes to a success rate."""
        return self is ItemStatus.COMPLETED


class PromptIdentity(_Base):
    """Which prompt text actually produced a result."""

    role: AgentRole
    prompt_id: str
    version: str
    fingerprint: str = Field(
        description="Hash of the rendered prompt. A version can be forgotten; this cannot."
    )


class ExperimentConfig(_Base):
    """The fully resolved configuration a pilot executed under.

    Written **before** execution and never edited afterwards: a configuration
    file amended after the fact cannot describe what ran. Everything here is
    resolved -- no defaults left to be looked up later, no references to
    settings that may since have changed.

    It contains no secrets. The API key is not read into it, and there is no
    field it could occupy.
    """

    experiment_id: str
    run_id: str
    description: str = ""
    conditions: list[RetrievalScope] = Field(min_length=1)
    task_types: list[TaskType] = Field(min_length=1)

    # ---- task material ---------------------------------------------------
    manifest_version: str
    manifest_hash: str
    manifest_item_count: NonNegativeInt = 0
    warmup_manifest_version: str = ""
    warmup_manifest_hash: str = ""
    warmup_item_count: NonNegativeInt = 0
    families: list[str] = Field(default_factory=list)
    difficulty_protocol: Optional[str] = Field(
        default=None,
        description=(
            "Version of the pre-specified difficulty criteria the task set was "
            "screened against. None when the set was not screened."
        ),
    )
    task_selection: str = Field(
        default="outcome_blind",
        description=(
            "How items were chosen. The pilot admits only outcome-blind "
            "selection: no candidate is kept or dropped on an observed result."
        ),
    )
    estimated_calls: NonNegativeInt = Field(
        default=0, description="Model calls the campaign planned to make."
    )
    call_budget: Optional[NonNegativeInt] = Field(
        default=None, description="Ceiling the campaign was allowed, if any."
    )

    # ---- model identity --------------------------------------------------
    provider: str
    model_name: str
    model_snapshot: str
    temperature: float = Field(ge=0.0, le=2.0)
    max_tokens: Optional[PositiveInt] = None
    fallback_provider: Optional[str] = None
    prompts: list[PromptIdentity] = Field(default_factory=list)

    # ---- memory ----------------------------------------------------------
    memory: MemoryConfig
    embedding_backend: str = Field(
        description="The pinned backend, e.g. 'minilm'. What the run asked for."
    )
    embedding_implementation: str = Field(
        default="",
        description=(
            "Which build actually computed the vectors -- 'chroma-onnx' or "
            "'sentence-transformers'. The pin says what was required; this says "
            "what ran."
        ),
    )
    embedding_model: str
    embedding_dim: NonNegativeInt
    embedding_version: str = ""
    store_backend: str
    store_collection: str
    store_version: str
    store_identity: str = Field(
        default="", description="Version plus corpus fingerprint: the snapshot's identity."
    )
    store_episode_count: NonNegativeInt = 0
    store_episode_ids_hash: str = ""
    store_frozen: bool = False

    # ---- execution -------------------------------------------------------
    sandbox_backend: str = ""
    sandbox_isolation: str = ""
    interpreter_version: str = ""
    pytest_version: str = ""
    limits: Optional[ResourceLimits] = None

    # ---- reproducibility -------------------------------------------------
    seed: int = 0
    order_strategy: str = Field(
        default="manifest",
        description="How item order was fixed. The pilot runs one fixed order.",
    )
    item_order: list[str] = Field(default_factory=list)
    git_revision: Optional[str] = None
    git_dirty: Optional[bool] = None
    devagent_version: str = ""
    python_version: str = ""
    platform: str = ""
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def condition_labels(self) -> list[str]:
        return [scope.label for scope in self.conditions]

    @property
    def planned_cells(self) -> list[tuple[str, str]]:
        """Every (condition, task type) cell this configuration plans to fill."""
        return [
            (scope.label, task_type.value)
            for scope in self.conditions
            for task_type in self.task_types
        ]

    def prompt_for(self, role: AgentRole) -> Optional[PromptIdentity]:
        for prompt in self.prompts:
            if prompt.role is role:
                return prompt
        return None

    @model_validator(mode="after")
    def _memory_conditions_need_a_store(self) -> "ExperimentConfig":
        if any(scope.retrieves for scope in self.conditions) and not self.store_version:
            raise ValueError("a memory condition was requested but no store version was resolved")
        return self


class ItemResult(ScopedOutcome):
    """One evaluated item, under one condition. The unit written to JSONL.

    Extends :class:`ScopedOutcome` with everything a pilot must be able to
    reconstruct: which experiment, what status, which model and prompt, what
    was retrieved, what it cost, and -- when the item is a repair -- the before
    and after states that make ``fixed_successfully`` mean something.
    """

    experiment_id: str
    task_id: str
    status: ItemStatus = ItemStatus.COMPLETED
    item_index: NonNegativeInt = Field(default=0, description="Position in the fixed run order.")

    # ---- model + prompt attribution --------------------------------------
    provider: Optional[str] = None
    model_name: Optional[str] = None
    model_snapshot: Optional[str] = Field(
        default=None, description="Exact model version the result is attributable to."
    )
    prompt_id: Optional[str] = None
    prompt_version: Optional[str] = None
    prompt_fingerprint: Optional[str] = None
    attempts: Optional[PositiveInt] = None
    cached: bool = False
    used_fallback: bool = False

    # ---- scoring ---------------------------------------------------------
    test_passed: NonNegativeInt = 0
    test_failed: NonNegativeInt = 0
    test_errors: NonNegativeInt = 0
    test_collected: NonNegativeInt = 0
    before_fix_passed: Optional[bool] = None
    after_fix_passed: Optional[bool] = None
    fixed_successfully: Optional[bool] = None
    mutation_id: Optional[str] = None
    artifact_hash: Optional[str] = None
    code_lines: NonNegativeInt = 0

    # ---- retrieval, flattened for tables ---------------------------------
    retrieved_count: NonNegativeInt = 0
    candidate_count: NonNegativeInt = 0
    abstained: Optional[bool] = None
    top_similarity: Optional[float] = None
    mean_similarity: Optional[float] = None
    family_match_count: NonNegativeInt = 0
    role_composition: dict[str, int] = Field(default_factory=dict)
    retrieval_latency_ms: Optional[NonNegativeFloat] = None
    injected_entries: NonNegativeInt = 0
    retrieved_episode_ids: list[str] = Field(
        default_factory=list,
        description=(
            "The episodes actually returned, in rank order. Scope contrast is "
            "computed from these, never from the condition's name."
        ),
    )
    scope_contrast: Optional[bool] = Field(
        default=None,
        description=(
            "True when this row retrieved a different episode set (identity or "
            "ranking) from the earlier memory condition for the same item. None "
            "when there is no earlier memory condition to compare against -- "
            "under S0, and for the first memory condition run."
        ),
    )
    scope_contrast_against: Optional[RetrievalScope] = Field(
        default=None, description="The condition this row's contrast was measured against."
    )
    embedding_model: Optional[str] = None
    store_version: Optional[str] = None
    store_identity: Optional[str] = None

    # ---- cost and time ---------------------------------------------------
    total_tokens: Optional[NonNegativeInt] = None
    llm_latency_ms: Optional[NonNegativeFloat] = None
    execution_latency_ms: Optional[NonNegativeFloat] = None
    total_latency_ms: Optional[NonNegativeFloat] = None

    # ---- failure ---------------------------------------------------------
    error_type: Optional[str] = None
    error_message: Optional[str] = None

    @model_validator(mode="after")
    def _unscored_items_are_not_successes(self) -> "ItemResult":
        if self.status is not ItemStatus.COMPLETED and self.success:
            raise ValueError(
                f"an item with status {self.status.value!r} cannot be recorded as a "
                "success: a run that did not complete has no outcome to report"
            )
        return self
