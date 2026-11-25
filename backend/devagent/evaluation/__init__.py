"""Evaluation core: scoring, leakage control and deterministic fault injection.

Three pieces, matching the three things an empirical result needs.

:mod:`~devagent.evaluation.harness`
    Runs a candidate artifact against a task's tests and produces flat,
    aggregatable metrics for code generation and for debugging.

:mod:`~devagent.evaluation.leakage`
    Keeps evaluator-only material (reference solutions, hidden tests, expected
    labels) out of prompts and out of stored episodes.

:mod:`~devagent.evaluation.mutation`
    Injects small, deterministic, stably identified faults, so debugging tasks
    have known bugs rather than improvised ones.

No retrieval, no memory, no experiment matrix: those belong to later
milestones. What exists here is the machinery they will call.
"""

from __future__ import annotations

from devagent.evaluation.harness import (
    EvaluationHarness,
    build_specification,
    execution_failed,
)
from devagent.evaluation.leakage import (
    LeakageError,
    assert_no_leakage,
    build_agent_request,
    build_episode,
    find_leaks,
    protected_fragments,
    redacted_execution,
)
from devagent.evaluation.mutation import (
    OPERATORS,
    ArithmeticOperatorReplacement,
    BooleanOperatorReplacement,
    ComparisonOperatorReplacement,
    ConstantPerturbation,
    MutationError,
    MutationOperator,
    MutationSite,
    apply_mutation,
    build_mutation_id,
    generate_mutants,
    get_operator,
    mutation_sites,
)

__all__ = [
    # harness
    "EvaluationHarness",
    "build_specification",
    "execution_failed",
    # leakage
    "LeakageError",
    "assert_no_leakage",
    "build_agent_request",
    "build_episode",
    "find_leaks",
    "protected_fragments",
    "redacted_execution",
    # mutation
    "MutationError",
    "MutationOperator",
    "MutationSite",
    "OPERATORS",
    "ArithmeticOperatorReplacement",
    "ComparisonOperatorReplacement",
    "BooleanOperatorReplacement",
    "ConstantPerturbation",
    "apply_mutation",
    "build_mutation_id",
    "generate_mutants",
    "get_operator",
    "mutation_sites",
]
