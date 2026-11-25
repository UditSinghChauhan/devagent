"""Descriptive metrics for the pilot. Counts, means, medians -- and nothing else.

Deliberately absent: significance tests, confidence intervals, effect sizes,
and any language of the form "improves" or "outperforms". A pilot of this size
cannot support them, and computing them here would make it far too easy to
report them. Every number in this module is a count, a rate over stated
denominators, a mean or a median.

Two integrity rules the code enforces rather than states:

* **A rate with no denominator is ``None``, not zero.** An empty cell reports
  ``success_rate=None`` and ``completed=0``, so a cell that never ran cannot be
  read as a cell that always failed.
* **Only completed items enter a rate.** Provider failures and infrastructure
  failures are counted, reported and excluded from the numerator *and* the
  denominator, because neither is evidence about the model's ability.
"""

from __future__ import annotations

import statistics
from typing import Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from devagent.schemas import (
    ItemResult,
    ItemStatus,
    OutcomeChange,
    OutcomeComparison,
    RetrievalScope,
    TaskType,
)

__all__ = [
    "CellMetrics",
    "ExperimentMatrix",
    "RetrievalMetrics",
    "CostMetrics",
    "ConditionSummary",
    "AggregateMetrics",
    "aggregate",
    "build_matrix",
    "compare_conditions",
    "ScopeContrast",
    "scope_contrast_summary",
    "success_rate_chart",
    "tables",
]


class _Report(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


def _mean(values: Sequence[float]) -> Optional[float]:
    return statistics.fmean(values) if values else None


def _median(values: Sequence[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def _rate(numerator: int, denominator: int) -> Optional[float]:
    """A rate, or ``None`` when there is nothing to divide by."""
    return (numerator / denominator) if denominator else None


class CellMetrics(_Report):
    """One (condition x task type) cell of the experiment matrix."""

    condition: str
    scope: RetrievalScope
    task_type: TaskType
    planned: NonNegativeInt = 0
    recorded: NonNegativeInt = 0
    completed: NonNegativeInt = 0
    successes: NonNegativeInt = 0
    provider_failures: NonNegativeInt = 0
    infrastructure_failures: NonNegativeInt = 0
    no_code_items: NonNegativeInt = 0
    success_rate: Optional[float] = Field(
        default=None,
        description="Successes over completed items. None when nothing completed.",
    )
    cached_items: NonNegativeInt = 0

    # ---- debugging only --------------------------------------------------
    reproduced_failure: NonNegativeInt = Field(
        default=0, description="Items whose buggy state actually failed first."
    )
    fixed: NonNegativeInt = 0
    fix_rate: Optional[float] = None

    @property
    def complete(self) -> bool:
        """True when every planned item produced a completed result."""
        return self.planned > 0 and self.completed == self.planned


class RetrievalMetrics(_Report):
    """What retrieval did in one condition. Empty under S0 by construction."""

    condition: str
    scope: RetrievalScope
    items: NonNegativeInt = 0
    items_with_retrieval: NonNegativeInt = 0
    abstentions: NonNegativeInt = 0
    abstention_rate: Optional[float] = None
    mean_retrieved: Optional[float] = None
    mean_candidates: Optional[float] = None
    mean_top_similarity: Optional[float] = None
    mean_similarity: Optional[float] = None
    mean_family_matches: Optional[float] = None
    mean_retrieval_latency_ms: Optional[float] = None
    role_composition: dict[str, int] = Field(default_factory=dict)


class CostMetrics(_Report):
    """Inference cost and latency for one condition.

    ``total_cost_usd`` is ``None`` unless pricing was configured. DevAgent
    ships no price table, so a cost figure is either measured from configured
    rates or absent.
    """

    condition: str
    scope: RetrievalScope
    items: NonNegativeInt = 0
    items_reporting_tokens: NonNegativeInt = 0
    input_tokens: NonNegativeInt = 0
    output_tokens: NonNegativeInt = 0
    total_tokens: NonNegativeInt = 0
    mean_input_tokens: Optional[float] = None
    mean_output_tokens: Optional[float] = None
    mean_llm_latency_ms: Optional[float] = None
    median_llm_latency_ms: Optional[float] = None
    mean_total_latency_ms: Optional[float] = None
    median_total_latency_ms: Optional[float] = None
    mean_execution_latency_ms: Optional[float] = None
    cached_items: NonNegativeInt = 0
    total_cost_usd: Optional[float] = None


class ConditionSummary(_Report):
    """Everything about one condition, across task types."""

    condition: str
    scope: RetrievalScope
    cells: list[CellMetrics] = Field(default_factory=list)
    retrieval: RetrievalMetrics
    cost: CostMetrics
    completed: NonNegativeInt = 0
    successes: NonNegativeInt = 0
    success_rate: Optional[float] = None


class ExperimentMatrix(_Report):
    """The condition x task-type matrix, with true counts in every cell."""

    experiment_id: str
    cells: list[CellMetrics] = Field(default_factory=list)
    planned_total: NonNegativeInt = 0
    recorded_total: NonNegativeInt = 0
    completed_total: NonNegativeInt = 0

    def cell(self, condition: str, task_type: TaskType) -> Optional[CellMetrics]:
        for cell in self.cells:
            if cell.condition == condition and cell.task_type is task_type:
                return cell
        return None

    @property
    def partial_cells(self) -> list[CellMetrics]:
        """Cells that did not complete every planned item. Reported, never hidden."""
        return [cell for cell in self.cells if not cell.complete]


class AggregateMetrics(_Report):
    """The whole pilot, summarised. Descriptive only."""

    experiment_id: str
    matrix: ExperimentMatrix
    conditions: list[ConditionSummary] = Field(default_factory=list)
    comparisons: list[OutcomeComparison] = Field(default_factory=list)
    scope_contrast: Optional[ScopeContrast] = Field(
        default=None,
        description=(
            "Whether the two memory conditions retrieved different episodes, "
            "measured from the recorded ids."
        ),
    )
    rescued: NonNegativeInt = 0
    harmful: NonNegativeInt = 0
    unchanged: NonNegativeInt = 0
    item_count: NonNegativeInt = 0
    note: str = Field(
        default=(
            "Descriptive pilot statistics. No significance testing was performed "
            "and none should be inferred from these numbers."
        )
    )


def _cell_metrics(
    rows: Sequence[ItemResult],
    *,
    scope: RetrievalScope,
    task_type: TaskType,
    planned: int,
) -> CellMetrics:
    completed = [row for row in rows if row.status is ItemStatus.COMPLETED]
    successes = [row for row in completed if row.success]
    debugging = task_type is TaskType.DEBUGGING
    reproduced = [row for row in completed if row.before_fix_passed is False]
    fixed = [row for row in completed if row.fixed_successfully]
    return CellMetrics(
        condition=scope.label,
        scope=scope,
        task_type=task_type,
        planned=planned,
        recorded=len(rows),
        completed=len(completed),
        successes=len(successes),
        provider_failures=sum(
            1 for row in rows if row.status is ItemStatus.PROVIDER_FAILURE
        ),
        infrastructure_failures=sum(
            1 for row in rows if row.status is ItemStatus.INFRASTRUCTURE_FAILURE
        ),
        no_code_items=sum(1 for row in rows if row.error_type == "no_code_extracted"),
        success_rate=_rate(len(successes), len(completed)),
        cached_items=sum(1 for row in rows if row.cached),
        reproduced_failure=len(reproduced) if debugging else 0,
        fixed=len(fixed) if debugging else 0,
        fix_rate=_rate(len(fixed), len(completed)) if debugging else None,
    )


def build_matrix(
    results: Sequence[ItemResult],
    *,
    experiment_id: str,
    conditions: Sequence[RetrievalScope],
    task_types: Sequence[TaskType],
    planned_per_cell: Optional[dict[str, int]] = None,
) -> ExperimentMatrix:
    """The full matrix, including cells that produced nothing.

    A planned cell with no rows still appears, with ``completed=0`` and
    ``success_rate=None``. Dropping it would make an incomplete run look whole.
    """
    cells: list[CellMetrics] = []
    for scope in conditions:
        for task_type in task_types:
            rows = [
                row
                for row in results
                if row.scope is scope and row.task_type is task_type
            ]
            planned = (planned_per_cell or {}).get(task_type.value, len(rows))
            cells.append(
                _cell_metrics(rows, scope=scope, task_type=task_type, planned=planned)
            )
    return ExperimentMatrix(
        experiment_id=experiment_id,
        cells=cells,
        planned_total=sum(cell.planned for cell in cells),
        recorded_total=sum(cell.recorded for cell in cells),
        completed_total=sum(cell.completed for cell in cells),
    )


def _retrieval_metrics(
    rows: Sequence[ItemResult], scope: RetrievalScope
) -> RetrievalMetrics:
    with_retrieval = [row for row in rows if row.abstained is not None]
    abstentions = [row for row in with_retrieval if row.abstained]
    composition: dict[str, int] = {}
    for row in rows:
        for role, count in row.role_composition.items():
            composition[role] = composition.get(role, 0) + count
    similarities = [row.mean_similarity for row in rows if row.mean_similarity is not None]
    tops = [row.top_similarity for row in rows if row.top_similarity is not None]
    return RetrievalMetrics(
        condition=scope.label,
        scope=scope,
        items=len(rows),
        items_with_retrieval=len(with_retrieval),
        abstentions=len(abstentions),
        abstention_rate=_rate(len(abstentions), len(with_retrieval)),
        mean_retrieved=_mean([row.retrieved_count for row in with_retrieval]),
        mean_candidates=_mean([row.candidate_count for row in with_retrieval]),
        mean_top_similarity=_mean(tops),
        mean_similarity=_mean(similarities),
        mean_family_matches=_mean([row.family_match_count for row in with_retrieval]),
        mean_retrieval_latency_ms=_mean(
            [row.retrieval_latency_ms for row in rows if row.retrieval_latency_ms is not None]
        ),
        role_composition=dict(sorted(composition.items())),
    )


def _cost_metrics(rows: Sequence[ItemResult], scope: RetrievalScope) -> CostMetrics:
    reporting = [row for row in rows if row.prompt_tokens is not None]
    costs = [row.cost_usd for row in rows if row.cost_usd is not None]
    return CostMetrics(
        condition=scope.label,
        scope=scope,
        items=len(rows),
        items_reporting_tokens=len(reporting),
        input_tokens=sum(row.prompt_tokens or 0 for row in reporting),
        output_tokens=sum(row.completion_tokens or 0 for row in reporting),
        total_tokens=sum(row.total_tokens or 0 for row in reporting),
        mean_input_tokens=_mean([row.prompt_tokens or 0 for row in reporting]),
        mean_output_tokens=_mean([row.completion_tokens or 0 for row in reporting]),
        mean_llm_latency_ms=_mean(
            [row.llm_latency_ms for row in rows if row.llm_latency_ms is not None]
        ),
        median_llm_latency_ms=_median(
            [row.llm_latency_ms for row in rows if row.llm_latency_ms is not None]
        ),
        mean_total_latency_ms=_mean(
            [row.total_latency_ms for row in rows if row.total_latency_ms is not None]
        ),
        median_total_latency_ms=_median(
            [row.total_latency_ms for row in rows if row.total_latency_ms is not None]
        ),
        mean_execution_latency_ms=_mean(
            [row.execution_latency_ms for row in rows if row.execution_latency_ms is not None]
        ),
        cached_items=sum(1 for row in rows if row.cached),
        # None unless pricing was configured; never derived from a guess.
        total_cost_usd=sum(costs) if costs else None,
    )


def compare_conditions(
    results: Sequence[ItemResult],
    *,
    baseline: RetrievalScope = RetrievalScope.NONE,
) -> list[OutcomeComparison]:
    """Pair each item's baseline outcome with each memory condition's.

    Only completed items are paired: an item that failed for infrastructure
    reasons under one condition has no outcome to compare.
    """
    by_item: dict[tuple[str, RetrievalScope], ItemResult] = {
        (row.item_id, row.scope): row
        for row in results
        if row.status is ItemStatus.COMPLETED
    }
    comparisons: list[OutcomeComparison] = []
    for (item_id, scope), row in sorted(
        by_item.items(), key=lambda entry: (entry[0][1].value, entry[0][0])
    ):
        if scope is baseline:
            continue
        reference = by_item.get((item_id, baseline))
        if reference is None:
            continue
        comparisons.append(
            OutcomeComparison(
                item_id=item_id,
                baseline_scope=baseline,
                memory_scope=scope,
                baseline_success=reference.success,
                memory_success=row.success,
                role=row.role,
                task_family_id=row.task_family_id,
                metadata={
                    "task_type": row.task_type.value if row.task_type else None,
                    "retrieved": row.retrieved_count,
                },
            )
        )
    return comparisons


def aggregate(
    results: Sequence[ItemResult],
    *,
    experiment_id: str,
    conditions: Sequence[RetrievalScope],
    task_types: Sequence[TaskType],
    planned_per_cell: Optional[dict[str, int]] = None,
) -> AggregateMetrics:
    """Summarise a completed pilot. Descriptive statistics only."""
    matrix = build_matrix(
        results,
        experiment_id=experiment_id,
        conditions=conditions,
        task_types=task_types,
        planned_per_cell=planned_per_cell,
    )
    summaries: list[ConditionSummary] = []
    for scope in conditions:
        rows = [row for row in results if row.scope is scope]
        completed = [row for row in rows if row.status is ItemStatus.COMPLETED]
        successes = [row for row in completed if row.success]
        summaries.append(
            ConditionSummary(
                condition=scope.label,
                scope=scope,
                cells=[cell for cell in matrix.cells if cell.scope is scope],
                retrieval=_retrieval_metrics(rows, scope),
                cost=_cost_metrics(rows, scope),
                completed=len(completed),
                successes=len(successes),
                success_rate=_rate(len(successes), len(completed)),
            )
        )

    comparisons = compare_conditions(results)
    memory_scopes = [scope for scope in conditions if scope.retrieves]
    contrast = (
        scope_contrast_summary(
            results, left=memory_scopes[0], right=memory_scopes[-1]
        )
        if len(memory_scopes) >= 2
        else None
    )
    return AggregateMetrics(
        experiment_id=experiment_id,
        matrix=matrix,
        conditions=summaries,
        comparisons=comparisons,
        scope_contrast=contrast,
        rescued=sum(1 for c in comparisons if c.classification is OutcomeChange.RESCUED),
        harmful=sum(1 for c in comparisons if c.classification is OutcomeChange.HARMFUL),
        unchanged=sum(
            1
            for c in comparisons
            if c.classification
            in (OutcomeChange.UNCHANGED_PASS, OutcomeChange.UNCHANGED_FAIL)
        ),
        item_count=len(results),
    )


class ScopeContrast(_Report):
    """Whether two conditions actually retrieved different episodes.

    Measured from the recorded episode ids, never from the condition's name: a
    configuration that says "all roles" but returns the same three episodes as
    "own role" produced no contrast for that item, and an analysis that assumed
    otherwise would attribute an identical prompt to a different treatment.
    """

    left: str
    right: str
    items_compared: NonNegativeInt = 0
    differing: NonNegativeInt = 0
    identical: NonNegativeInt = 0
    contrast_rate: Optional[float] = None
    identical_item_ids: list[str] = Field(default_factory=list)
    mean_shared_episodes: Optional[float] = None


def scope_contrast_summary(
    results: Sequence[ItemResult],
    *,
    left: RetrievalScope = RetrievalScope.OWN_ROLE,
    right: RetrievalScope = RetrievalScope.ALL_ROLES,
) -> ScopeContrast:
    """Compare what two conditions actually retrieved, item by item.

    Only items that produced a retrieval under both conditions are compared;
    an item that failed under one of them has nothing to contrast.
    """
    by_scope: dict[RetrievalScope, dict[str, list[str]]] = {left: {}, right: {}}
    for row in results:
        if row.scope in by_scope and row.status is ItemStatus.COMPLETED:
            by_scope[row.scope][row.item_id] = list(row.retrieved_episode_ids)

    shared_items = sorted(set(by_scope[left]) & set(by_scope[right]))
    differing: list[str] = []
    identical: list[str] = []
    overlaps: list[float] = []
    for item_id in shared_items:
        left_ids = by_scope[left][item_id]
        right_ids = by_scope[right][item_id]
        overlaps.append(len(set(left_ids) & set(right_ids)))
        if left_ids != right_ids:
            differing.append(item_id)
        else:
            identical.append(item_id)

    return ScopeContrast(
        left=left.label,
        right=right.label,
        items_compared=len(shared_items),
        differing=len(differing),
        identical=len(identical),
        contrast_rate=_rate(len(differing), len(shared_items)),
        identical_item_ids=identical,
        mean_shared_episodes=_mean(overlaps),
    )


def success_rate_chart(metrics: AggregateMetrics) -> dict[str, object]:
    """Bar-chart data: success rate by condition, with its denominator.

    The denominator travels with every bar. A rate drawn without one is the
    easiest way for a pilot result to be over-read.
    """
    return {
        "chart": "success_rate_by_condition",
        "note": metrics.note,
        "series": [
            {
                "condition": summary.condition,
                "scope": summary.scope.value,
                "success_rate": summary.success_rate,
                "successes": summary.successes,
                "completed": summary.completed,
                "by_task_type": [
                    {
                        "task_type": cell.task_type.value,
                        "success_rate": cell.success_rate,
                        "successes": cell.successes,
                        "completed": cell.completed,
                    }
                    for cell in summary.cells
                ],
            }
            for summary in metrics.conditions
        ],
    }


def tables(metrics: AggregateMetrics, *, distribution: dict[str, object]) -> dict[str, object]:
    """The four paper tables as data. No prose, no claims -- just the numbers."""
    return {
        "table_1_task_distribution": distribution,
        "table_2_task_performance": [
            {
                "condition": cell.condition,
                "task_type": cell.task_type.value,
                "planned": cell.planned,
                "completed": cell.completed,
                "successes": cell.successes,
                "success_rate": cell.success_rate,
                "fixed": cell.fixed,
                "fix_rate": cell.fix_rate,
                "reproduced_failure": cell.reproduced_failure,
                "provider_failures": cell.provider_failures,
                "infrastructure_failures": cell.infrastructure_failures,
                "no_code_items": cell.no_code_items,
            }
            for cell in metrics.matrix.cells
        ],
        "table_3_retrieval": [
            summary.retrieval.model_dump() for summary in metrics.conditions
        ],
        "table_4_cost_latency": [
            summary.cost.model_dump() for summary in metrics.conditions
        ],
        "scope_contrast": (
            metrics.scope_contrast.model_dump() if metrics.scope_contrast else None
        ),
        "outcome_changes": {
            "rescued": metrics.rescued,
            "harmful": metrics.harmful,
            "unchanged": metrics.unchanged,
            "pairs": len(metrics.comparisons),
        },
        "note": metrics.note,
    }
