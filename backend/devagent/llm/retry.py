"""Bounded retry with exponential backoff.

The policy is deliberately small and injectable: the ``sleep`` callable is a
constructor argument so the test suite can assert on the delay schedule without
spending wall-clock time, and so a caller can substitute an async or
instrumented sleep later.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable, Optional

from devagent.llm.errors import LLMError

__all__ = ["RetryPolicy"]

#: Hard ceiling on attempts regardless of configuration, so a mis-set
#: environment variable cannot turn a provider outage into an unbounded loop.
MAX_ATTEMPTS_HARD_LIMIT = 10


@dataclass
class RetryPolicy:
    """Exponential backoff with an absolute attempt bound.

    Attributes:
        max_retries: Retries *after* the first attempt. 0 means a single try.
        initial_backoff_seconds: Delay before the first retry.
        max_backoff_seconds: Ceiling applied to every computed delay.
        multiplier: Growth factor between successive delays.
        jitter: Randomise each delay within ``[0.5 * d, d]`` to desynchronise
            concurrent clients. Deterministic when False.
        sleep: Injected for testing; defaults to ``time.sleep``.
        random_fn: Injected for testing; defaults to ``random.random``.
    """

    max_retries: int = 3
    initial_backoff_seconds: float = 0.5
    max_backoff_seconds: float = 8.0
    multiplier: float = 2.0
    jitter: bool = True
    sleep: Optional[Callable[[float], None]] = None
    random_fn: Optional[Callable[[], float]] = None

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries must not be negative")
        if self.multiplier < 1.0:
            raise ValueError("multiplier must be >= 1.0")
        if self.max_backoff_seconds < 0 or self.initial_backoff_seconds < 0:
            raise ValueError("backoff seconds must not be negative")

    @property
    def max_attempts(self) -> int:
        """Total attempts including the first, clamped to the hard limit."""
        return min(self.max_retries + 1, MAX_ATTEMPTS_HARD_LIMIT)

    def should_retry(self, error: LLMError, attempt: int) -> bool:
        """Decide whether attempt number ``attempt`` (1-based) may be repeated."""
        if not error.retryable:
            return False
        return attempt < self.max_attempts

    def backoff_for(self, attempt: int, error: Optional[LLMError] = None) -> float:
        """Delay in seconds before the retry that follows attempt ``attempt``.

        A provider-supplied ``retry_after_seconds`` wins over the computed
        delay -- it reflects the server's own view of when to come back -- but
        is still capped so a hostile or buggy header cannot stall a run.
        """
        if error is not None and error.retry_after_seconds is not None:
            return max(0.0, min(error.retry_after_seconds, self.max_backoff_seconds))

        raw = self.initial_backoff_seconds * (self.multiplier ** max(0, attempt - 1))
        delay = min(raw, self.max_backoff_seconds)
        if self.jitter and delay > 0:
            rand = self.random_fn or random.random
            delay = delay * (0.5 + 0.5 * rand())
        return delay

    def wait(self, attempt: int, error: Optional[LLMError] = None) -> float:
        """Sleep for the computed backoff and return the delay used."""
        delay = self.backoff_for(attempt, error)
        if delay > 0:
            sleeper = self.sleep
            if sleeper is None:
                import time

                sleeper = time.sleep
            sleeper(delay)
        return delay

    @classmethod
    def from_settings(cls, settings, **overrides) -> "RetryPolicy":
        """Build a policy from :class:`~devagent.config.Settings`."""
        kwargs = {
            "max_retries": settings.max_retries,
            "initial_backoff_seconds": settings.retry_initial_backoff_seconds,
            "max_backoff_seconds": settings.retry_max_backoff_seconds,
            "multiplier": settings.retry_backoff_multiplier,
            "jitter": settings.retry_jitter,
        }
        kwargs.update(overrides)
        return cls(**kwargs)
