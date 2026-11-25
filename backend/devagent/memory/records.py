"""Per-item outcome records, and the pairing that identifies harmful retrieval.

Harmful retrieval is defined at the level of a single item: it passed without
memory and failed with it. The reverse is a rescue. Both are *pairings*, not
statistics, and this module goes no further than pairing -- aggregate rates,
significance and effect sizes belong to the experiment milestone, and computing
them early would invite reporting them from a corpus built to test the
plumbing.
"""

from __future__ import annotations

from typing import Iterable, Optional

from devagent.schemas import (
    AgentRole,
    MemoryConfig,
    OutcomeComparison,
    RetrievalResult,
    RetrievalScope,
    ScopedOutcome,
    TaskType,
    TestStatus,
)

__all__ = ["record_outcome", "compare_outcomes", "pair_outcomes"]


def record_outcome(
    *,
    item_id: str,
    run_id: str,
    role: AgentRole,
    config: MemoryConfig,
    success: bool,
    retrieval: Optional[RetrievalResult] = None,
    task_type: Optional[TaskType] = None,
    task_family_id: Optional[str] = None,
    test_status: Optional[TestStatus] = None,
    error_class: Optional[str] = None,
    **cost: object,
) -> ScopedOutcome:
    """One item's result under one condition, with the resolved config attached.

    The config is copied onto the record rather than referenced. A settings
    file that has been edited since cannot describe what actually ran.
    """
    return ScopedOutcome(
        item_id=item_id,
        run_id=run_id,
        role=role,
        scope=config.scope,
        success=success,
        task_type=task_type,
        task_family_id=task_family_id,
        memory_config=config,
        retrieval=retrieval,
        test_status=test_status,
        error_class=error_class,
        **cost,  # type: ignore[arg-type]
    )


def compare_outcomes(
    baseline: ScopedOutcome, memory: ScopedOutcome
) -> OutcomeComparison:
    """Pair one item's baseline result with its result under a memory condition.

    Raises:
        ValueError: The two records are not about the same item, or the
            baseline is not the no-memory condition. Either would make the
            resulting label meaningless.
    """
    if baseline.item_id != memory.item_id:
        raise ValueError(
            "outcomes for different items cannot be paired: "
            f"{baseline.item_id!r} vs {memory.item_id!r}"
        )
    if baseline.scope is not RetrievalScope.NONE:
        raise ValueError(
            "the baseline of a harmful-retrieval pairing must be S0, "
            f"not {baseline.scope.label}"
        )
    return OutcomeComparison(
        item_id=baseline.item_id,
        baseline_scope=baseline.scope,
        memory_scope=memory.scope,
        baseline_success=baseline.success,
        memory_success=memory.success,
        role=memory.role,
        task_family_id=memory.task_family_id or baseline.task_family_id,
        metadata={
            "baseline_run_id": baseline.run_id,
            "memory_run_id": memory.run_id,
            "retrieved": memory.used_memory,
        },
    )


def pair_outcomes(
    baselines: Iterable[ScopedOutcome], memories: Iterable[ScopedOutcome]
) -> list[OutcomeComparison]:
    """Pair every item that appears in both sets. Unpaired items are dropped.

    Dropping is deliberate and visible: an item without a baseline cannot be
    classified as harmful or rescued, and inventing a default for it would put
    a fabricated row into the analysis.
    """
    by_item = {outcome.item_id: outcome for outcome in baselines}
    return [
        compare_outcomes(by_item[outcome.item_id], outcome)
        for outcome in memories
        if outcome.item_id in by_item
    ]
