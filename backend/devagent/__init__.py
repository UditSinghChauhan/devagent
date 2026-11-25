"""DevAgent: an AI-powered multi-agent platform for intelligent software
development assistance.

Pilot-experiment stage (Milestone 6). This package provides configuration,
structured logging, run identifiers, the shared data contracts, a
provider-agnostic LLM gateway, the first two specialised agents (code generator
and debugger) behind a deterministic router, a controlled local execution
sandbox with a deterministic test runner, the evaluation core (scoring, leakage
controls, deterministic mutation), episodic memory with a fixed retrieval
policy under an explicit retrieval scope, and a controlled pilot experiment
that runs the retrieval-scope ablation and writes machine-readable evidence.

Memory reaches an agent only as ``memory_context``, built outside it: agents
never query the store, never embed anything and never choose what to retrieve.

The sandbox contains accidents, not adversaries: see
:mod:`devagent.execution.sandbox` for what it does and does not isolate.

Configuration is *not* loaded at import time -- call
:func:`devagent.config.get_settings` when credentials are actually needed.
"""

from __future__ import annotations

__version__ = "0.1.0"

from devagent.config import (
    ConfigurationError,
    InvalidConfigurationError,
    MissingConfigurationError,
    Settings,
    get_settings,
    load_settings,
    reset_settings_cache,
)
from devagent.agents import (
    BaseAgent,
    CodeGeneratorAgent,
    DebuggerAgent,
    Router,
    RoutingDecision,
    UnknownTaskTypeError,
    role_for_task_type,
    build_agent,
)
from devagent.evaluation import (
    EvaluationHarness,
    LeakageError,
    apply_mutation,
    build_agent_request,
    build_episode,
    build_specification,
    generate_mutants,
)
from devagent.execution import (
    DEFAULT_LIMITS,
    ExecutionBackend,
    InterpreterNotFoundError,
    LocalPythonSandbox,
    PytestRunner,
    SandboxError,
    SandboxWorkspace,
)
from devagent.experiment import (
    DIFFICULTY_PROTOCOL_VERSION,
    ExperimentError,
    ExperimentRunner,
    PilotCampaign,
    PreconditionError,
    aggregate,
    build_experiment_config,
    build_manifest,
    assess_code_generation,
    check_preconditions,
    estimate_calls,
    read_results,
    scope_contrast_summary,
)
from devagent.llm import LLMError, LLMGateway
from devagent.memory import (
    ChromaEpisodeStore,
    EpisodicMemoryError,
    HashingEmbedder,
    InMemoryEpisodeStore,
    MemoryContextBundle,
    MemoryCorpus,
    MemoryPipeline,
    MemoryRetriever,
    MiniLMEmbedder,
    StoreSnapshot,
    build_memory_context,
    compare_outcomes,
    eligible_roles,
    episode_from_debugging,
    episode_from_generation,
    record_outcome,
    resolve_embedder,
)
from devagent.logging_setup import (
    LoggingContext,
    StructuredLogger,
    configure_logging,
    get_logger,
    reset_logging,
)
from devagent.schemas import (
    AgentRequest,
    AgentResponse,
    AgentRole,
    DebuggingEvaluation,
    Episode,
    EvaluationOnlyMaterial,
    EvaluationTask,
    ExecutionKind,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    GeneratedArtifact,
    GenerationEvaluation,
    Mutant,
    MutationRecord,
    EpisodeSplit,
    ExperimentConfig,
    ItemResult,
    ItemStatus,
    MemoryConfig,
    OutcomeChange,
    OutcomeComparison,
    PublicTaskMaterial,
    ResourceLimits,
    RetrievalScope,
    ScopedOutcome,
    SandboxInfo,
    TestArtifact,
    TestRunResult,
    TestSpecification,
    TestStatus,
    TestVisibility,
    RetrievalMatch,
    RetrievalResult,
    LLMCallRecord,
    LLMRequest,
    LLMResponse,
    RunConfig,
    TaskItem,
    TaskStatus,
    TaskType,
    TokenUsage,
)
from devagent.utils.ids import new_run_id

__all__ = [
    "__version__",
    # config
    "Settings",
    "get_settings",
    "load_settings",
    "reset_settings_cache",
    "ConfigurationError",
    "MissingConfigurationError",
    "InvalidConfigurationError",
    # logging
    "configure_logging",
    "get_logger",
    "reset_logging",
    "LoggingContext",
    "StructuredLogger",
    # llm gateway
    "LLMGateway",
    "LLMError",
    # execution sandbox
    "LocalPythonSandbox",
    "PytestRunner",
    "SandboxWorkspace",
    "ExecutionBackend",
    "SandboxError",
    "InterpreterNotFoundError",
    "DEFAULT_LIMITS",
    # evaluation
    "EvaluationHarness",
    "build_specification",
    "build_agent_request",
    "build_episode",
    "LeakageError",
    "generate_mutants",
    "apply_mutation",
    # pilot experiment
    "PilotCampaign",
    "ExperimentRunner",
    "build_manifest",
    "build_experiment_config",
    "check_preconditions",
    "assess_code_generation",
    "estimate_calls",
    "scope_contrast_summary",
    "DIFFICULTY_PROTOCOL_VERSION",
    "aggregate",
    "read_results",
    "ExperimentError",
    "PreconditionError",
    # episodic memory
    "MemoryRetriever",
    "MemoryPipeline",
    "MemoryContextBundle",
    "MemoryCorpus",
    "InMemoryEpisodeStore",
    "ChromaEpisodeStore",
    "StoreSnapshot",
    "MiniLMEmbedder",
    "HashingEmbedder",
    "resolve_embedder",
    "build_memory_context",
    "eligible_roles",
    "episode_from_generation",
    "episode_from_debugging",
    "record_outcome",
    "compare_outcomes",
    "EpisodicMemoryError",
    # agents
    "BaseAgent",
    "CodeGeneratorAgent",
    "DebuggerAgent",
    "Router",
    "RoutingDecision",
    "UnknownTaskTypeError",
    "role_for_task_type",
    "build_agent",
    # ids
    "new_run_id",
    # schemas
    "AgentRole",
    "TaskStatus",
    "ExecutionStatus",
    "TaskItem",
    "TaskType",
    "AgentRequest",
    "AgentResponse",
    "ExecutionResult",
    "ExecutionRequest",
    "ExecutionKind",
    "ResourceLimits",
    "SandboxInfo",
    "GeneratedArtifact",
    "TestArtifact",
    "TestSpecification",
    "TestRunResult",
    "TestStatus",
    "TestVisibility",
    "MutationRecord",
    "Mutant",
    "PublicTaskMaterial",
    "EvaluationOnlyMaterial",
    "EvaluationTask",
    "GenerationEvaluation",
    "DebuggingEvaluation",
    "Episode",
    "EpisodeSplit",
    "RetrievalMatch",
    "RetrievalResult",
    "RetrievalScope",
    "MemoryConfig",
    "ExperimentConfig",
    "ItemResult",
    "ItemStatus",
    "ScopedOutcome",
    "OutcomeComparison",
    "OutcomeChange",
    "RunConfig",
    "LLMRequest",
    "LLMResponse",
    "LLMCallRecord",
    "TokenUsage",
]
