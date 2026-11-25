"""Typed refusals for the experiment layer.

Every one of these stops a pilot before it produces a number. That is the
point: an experiment that runs with the wrong embedding model, an unfrozen
store or a contaminated corpus still produces a results file, and nothing in
that file says it should not be believed.
"""

from __future__ import annotations

from typing import Sequence

__all__ = [
    "ExperimentError",
    "PreconditionError",
    "ManifestError",
    "IntegrityError",
]


class ExperimentError(RuntimeError):
    """Base class for experiment refusals."""

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(f"{message}: {detail}" if detail else message)
        self.message = message
        self.detail = detail

    @property
    def error_type(self) -> str:
        return type(self).__name__


class PreconditionError(ExperimentError):
    """A hard precondition for a publishable run was not met.

    Carries every failed check rather than the first, so a misconfigured
    environment is fixed in one pass instead of one error at a time.
    """

    def __init__(self, failures: Sequence[str]) -> None:
        super().__init__(
            "the experiment refuses to start", detail="; ".join(failures)
        )
        self.failures = list(failures)


class ManifestError(ExperimentError):
    """The task manifest could not be built as specified."""


class IntegrityError(ExperimentError):
    """A recorded result contradicts the run that produced it."""
