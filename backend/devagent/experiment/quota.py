"""Counting the model calls a campaign will make, before it makes them.

A pilot on a free-tier key is a fixed budget of requests. Discovering that
halfway through leaves a half-filled matrix and a wasted allocation, so the
count is computed up front from the manifest and the conditions, and a campaign
that exceeds its budget refuses to start.

The estimate is exact rather than approximate: this workflow issues **one model
call per item per condition**, plus one per warm-up item. Retries are not
counted -- they are a property of the network on the day, not of the design --
so the estimate is a floor, and the budget should leave room for them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from devagent.experiment.errors import ExperimentError

__all__ = ["QuotaExceededError", "CallEstimate", "estimate_calls"]

#: One agent call per item per condition. If a later milestone adds a
#: multi-step agent, this is the constant that changes.
CALLS_PER_ITEM = 1


class QuotaExceededError(ExperimentError):
    """The planned campaign needs more calls than the budget allows."""

    def __init__(self, estimate: "CallEstimate", budget: int) -> None:
        super().__init__(
            "the planned campaign exceeds its call budget",
            detail=(
                f"{estimate.total} calls needed ({estimate.warmup_calls} warm-up + "
                f"{estimate.evaluation_calls} evaluation), budget is {budget}"
            ),
        )
        self.estimate = estimate
        self.budget = budget


@dataclass(frozen=True)
class CallEstimate:
    """How many model calls a campaign plans to make, and where they go."""

    warmup_items: int
    evaluation_items: int
    conditions: int
    warmup_calls: int
    evaluation_calls: int

    @property
    def total(self) -> int:
        return self.warmup_calls + self.evaluation_calls

    def as_metadata(self) -> dict[str, int]:
        return {
            "warmup_items": self.warmup_items,
            "evaluation_items": self.evaluation_items,
            "conditions": self.conditions,
            "warmup_calls": self.warmup_calls,
            "evaluation_calls": self.evaluation_calls,
            "total_calls": self.total,
        }

    def within(self, budget: Optional[int]) -> bool:
        return budget is None or self.total <= budget


def estimate_calls(
    *,
    evaluation_items: int,
    conditions: Sequence[object],
    warmup_items: int = 0,
    budget: Optional[int] = None,
) -> CallEstimate:
    """Count the calls, and raise if a budget is given and would be exceeded.

    Raises:
        QuotaExceededError: The plan needs more calls than ``budget``.
    """
    estimate = CallEstimate(
        warmup_items=warmup_items,
        evaluation_items=evaluation_items,
        conditions=len(conditions),
        warmup_calls=warmup_items * CALLS_PER_ITEM,
        evaluation_calls=evaluation_items * len(conditions) * CALLS_PER_ITEM,
    )
    if not estimate.within(budget):
        raise QuotaExceededError(estimate, budget or 0)
    return estimate
