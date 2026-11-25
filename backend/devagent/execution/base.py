"""The provider-independent execution abstraction.

An execution backend turns an :class:`~devagent.schemas.ExecutionRequest` into
an :class:`~devagent.schemas.ExecutionResult`. Nothing above this line knows
how the code was run -- a subprocess today, a container or a remote worker
later -- and nothing below it knows why the code was generated.

The protocol is the same shape as :mod:`devagent.llm.base`: a small structural
interface, so a second backend is an addition rather than an edit.

Only Python is implemented (Milestone 4). :meth:`ExecutionBackend.supports` is
how a caller finds that out, rather than discovering it from an exception.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from devagent.schemas import ExecutionRequest, ExecutionResult

__all__ = ["ExecutionBackend", "SUPPORTED_LANGUAGES"]

#: Languages any backend in this milestone can execute.
SUPPORTED_LANGUAGES = ("python",)


@runtime_checkable
class ExecutionBackend(Protocol):
    """Anything that can execute a request and describe what it did."""

    #: Human-readable backend name, recorded on every result.
    backend_name: str
    #: Honest description of the isolation actually achieved.
    isolation_level: str

    def supports(self, language: str) -> bool:
        """True when this backend can execute ``language``."""
        ...

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        """Execute ``request`` and return a structured result.

        Implementations must not raise for a failing program: a non-zero exit,
        a timeout or a crash is an ordinary outcome and belongs in the result.
        Exceptions are reserved for refusals and setup failures.
        """
        ...
