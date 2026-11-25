"""Typed failures for the episodic-memory subsystem.

The same rule the sandbox follows applies here: **refusals raise, results
return.** A retrieval that finds nothing is a result -- abstention is expected
under a threshold policy and is recorded, not raised. A retrieval that would
be *invalid* -- a store that is still open for writes, an episode carrying
evaluator material, a scope filter the store did not honour -- raises, because
silently continuing would produce a number that looks like evidence.

The base class is deliberately not called ``MemoryError``: that name belongs to
a builtin, and shadowing it in tracebacks costs more than the shorter name
saves.
"""

from __future__ import annotations

from typing import Optional, Sequence

__all__ = [
    "EpisodicMemoryError",
    "EmbeddingError",
    "EmbeddingBackendUnavailableError",
    "StoreError",
    "FrozenStoreError",
    "ScopeViolationError",
    "HoldoutViolationError",
    "ConfigurationMismatchError",
]


class EpisodicMemoryError(RuntimeError):
    """Base class for every refusal raised by :mod:`devagent.memory`."""

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(f"{message}: {detail}" if detail else message)
        self.message = message
        self.detail = detail

    @property
    def error_type(self) -> str:
        return type(self).__name__


class EmbeddingError(EpisodicMemoryError):
    """An embedding could not be produced."""


class EmbeddingBackendUnavailableError(EmbeddingError):
    """A pinned embedding backend is not installed or its model is not local.

    Raised rather than quietly falling back: an experiment whose embedding
    model changed halfway through is not comparing retrieval scopes.
    """

    def __init__(self, backend: str, detail: str = "") -> None:
        super().__init__(f"embedding backend {backend!r} is unavailable", detail=detail)
        self.backend = backend


class StoreError(EpisodicMemoryError):
    """The episode store could not satisfy a request."""


class FrozenStoreError(StoreError):
    """A write was attempted against a frozen store.

    The freeze exists so that every evaluated item sees the same corpus. A
    write after the freeze contaminates every subsequent retrieval, and would
    be invisible in the results.
    """

    def __init__(self, collection: str, detail: str = "") -> None:
        super().__init__(f"store {collection!r} is frozen", detail=detail)
        self.collection = collection


class ScopeViolationError(EpisodicMemoryError):
    """The store returned an episode the requested scope excludes.

    This is a bug in the eligibility filter, and it invalidates the only
    variable the experiment manipulates -- so it stops the run.
    """

    def __init__(self, scope: str, role: Optional[str], offenders: Sequence[str]) -> None:
        super().__init__(
            f"scope {scope!r} for role {role!r} returned ineligible episodes",
            detail=", ".join(offenders),
        )
        self.scope = scope
        self.role = role
        self.offenders = list(offenders)


class HoldoutViolationError(EpisodicMemoryError):
    """An evaluation item's own episode was about to be indexed.

    Retrieving your own recorded answer measures memorisation of the answer,
    not the effect of retrieval scope.
    """

    def __init__(self, task_ids: Sequence[str]) -> None:
        super().__init__(
            "evaluation items may not contribute episodes to the retrieval corpus",
            detail=", ".join(sorted(task_ids)),
        )
        self.task_ids = list(task_ids)


class ConfigurationMismatchError(EpisodicMemoryError):
    """Two conditions differ in something other than retrieval scope."""

    def __init__(self, differing: dict[str, tuple[object, object]]) -> None:
        rendered = ", ".join(
            f"{name}: {left!r} vs {right!r}" for name, (left, right) in sorted(differing.items())
        )
        super().__init__(
            "conditions differ in more than retrieval scope", detail=rendered
        )
        self.differing = dict(differing)
