"""Provider-independent inference cost.

Cost is reported **only** when prices are supplied in configuration. There is
no built-in price table: a hardcoded one silently goes stale when a provider
changes rates, and a stale cost figure in a published cost comparison is worse
than no figure at all. ``.env.example`` documents where to find current rates.

Token counts come from the provider. When a provider reports no usage, cost is
``None`` -- it is never derived from an estimated token count.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from devagent.schemas import TokenUsage

__all__ = ["Pricing", "estimate_cost_usd"]

_TOKENS_PER_UNIT = 1_000_000


@dataclass(frozen=True)
class Pricing:
    """USD per million tokens for one model."""

    input_cost_per_million: float
    output_cost_per_million: float

    @classmethod
    def from_settings(cls, settings) -> Optional["Pricing"]:
        """Build pricing from settings, or None when it is not configured.

        Both halves are required: charging input tokens while treating output
        tokens as free would understate cost by roughly the ratio between the
        two rates.
        """
        input_cost = settings.input_token_cost_per_million
        output_cost = settings.output_token_cost_per_million
        if input_cost is None or output_cost is None:
            return None
        return cls(
            input_cost_per_million=float(input_cost),
            output_cost_per_million=float(output_cost),
        )

    def cost_for(self, usage: TokenUsage) -> Optional[float]:
        """Cost of ``usage``, or None when the provider reported no counts.

        Cache-read and cache-write tokens are billed at different rates that
        are not modelled here; they are reported in the usage record but do not
        contribute to this figure. The metadata on each call record notes when
        cached tokens were present so a cost figure is never read as exact.
        """
        if usage.input_tokens is None and usage.output_tokens is None:
            return None
        input_tokens = usage.input_tokens or 0
        output_tokens = usage.output_tokens or 0
        return (
            input_tokens * self.input_cost_per_million
            + output_tokens * self.output_cost_per_million
        ) / _TOKENS_PER_UNIT


def estimate_cost_usd(
    usage: TokenUsage, pricing: Optional[Pricing]
) -> Optional[float]:
    """Cost for ``usage``, or None when pricing or usage is unavailable."""
    if pricing is None:
        return None
    return pricing.cost_for(usage)
