"""The controlled pilot experiment (Milestone 6).

Runs a small, real ablation over the retrieval scopes built in Milestone 5 --
S0 (no memory), S1 (own-role) and S2 (all roles) -- across code-generation and
debugging items, and writes machine-readable evidence: a resolved
configuration, one JSONL row per evaluated item, a condition matrix with true
counts, and descriptive aggregates.

The parts, in the order a campaign uses them:

* :mod:`~devagent.experiment.pilot_tasks` -- the problem set.
* :mod:`~devagent.experiment.manifest` -- typed items, with screened mutants
  for the debugging half.
* :mod:`~devagent.experiment.config` -- the resolved configuration, written
  before execution and never edited after.
* :mod:`~devagent.experiment.preconditions` -- the checks that refuse to start
  a run whose numbers could not be published.
* :mod:`~devagent.experiment.campaign` -- warm up, index, freeze, evaluate.
* :mod:`~devagent.experiment.runner` -- one item, one condition, one row.
* :mod:`~devagent.experiment.records` -- append-only JSONL.
* :mod:`~devagent.experiment.metrics` -- descriptive statistics only.

What is **not** here, deliberately: significance testing, effect sizes, and any
aggregation that would let a pilot of this size be read as a result.
"""

from __future__ import annotations

from devagent.experiment.campaign import (
    DEFAULT_CONDITIONS,
    DEFAULT_TASK_TYPES,
    CampaignPaths,
    CampaignResult,
    PilotCampaign,
)
from devagent.experiment.config import (
    build_experiment_config,
    git_revision,
    prompt_identities,
    write_config,
)
from devagent.experiment.difficulty import (
    DIFFICULTY_PROTOCOL_VERSION,
    DifficultyReport,
    analyse_source,
    assess_code_generation,
    describe_criteria,
)
from devagent.experiment.errors import (
    ExperimentError,
    IntegrityError,
    ManifestError,
    PreconditionError,
)
from devagent.experiment.manifest import (
    PilotItem,
    PilotManifest,
    build_manifest,
    build_task,
)
from devagent.experiment.metrics import (
    AggregateMetrics,
    CellMetrics,
    ConditionSummary,
    CostMetrics,
    ExperimentMatrix,
    RetrievalMetrics,
    ScopeContrast,
    aggregate,
    build_matrix,
    compare_conditions,
    scope_contrast_summary,
    success_rate_chart,
    tables,
)
from devagent.experiment.pilot_tasks import MANIFEST_VERSION, PROBLEMS, Problem
from devagent.experiment.pilot_tasks_v2 import (
    MANIFEST_VERSION_V2,
    PROBLEMS_V2,
    ProblemV2,
    problems_for_v2,
)
from devagent.experiment.preconditions import (
    REQUIRED_EMBEDDING_BACKEND,
    REQUIRED_EMBEDDING_MODEL,
    assert_ready,
    check_preconditions,
)
from devagent.experiment.quota import CallEstimate, QuotaExceededError, estimate_calls
from devagent.experiment.records import (
    RESULTS_FILENAME,
    ResultWriter,
    read_results,
    write_results,
)
from devagent.experiment.runner import ExperimentRunner, RunOutcome

__all__ = [
    # tasks + manifest
    "Problem",
    "PROBLEMS",
    "MANIFEST_VERSION",
    "ProblemV2",
    "PROBLEMS_V2",
    "MANIFEST_VERSION_V2",
    "problems_for_v2",
    "PilotItem",
    "PilotManifest",
    "build_manifest",
    "build_task",
    # configuration + preconditions
    "build_experiment_config",
    "write_config",
    "prompt_identities",
    "git_revision",
    "check_preconditions",
    "assert_ready",
    "REQUIRED_EMBEDDING_BACKEND",
    "REQUIRED_EMBEDDING_MODEL",
    "DIFFICULTY_PROTOCOL_VERSION",
    "DifficultyReport",
    "analyse_source",
    "assess_code_generation",
    "describe_criteria",
    "estimate_calls",
    "CallEstimate",
    "QuotaExceededError",
    # execution
    "PilotCampaign",
    "CampaignPaths",
    "CampaignResult",
    "DEFAULT_CONDITIONS",
    "DEFAULT_TASK_TYPES",
    "ExperimentRunner",
    "RunOutcome",
    # records + metrics
    "ResultWriter",
    "read_results",
    "write_results",
    "RESULTS_FILENAME",
    "aggregate",
    "build_matrix",
    "compare_conditions",
    "scope_contrast_summary",
    "ScopeContrast",
    "tables",
    "success_rate_chart",
    "AggregateMetrics",
    "ExperimentMatrix",
    "CellMetrics",
    "ConditionSummary",
    "RetrievalMetrics",
    "CostMetrics",
    # errors
    "ExperimentError",
    "PreconditionError",
    "ManifestError",
    "IntegrityError",
]
