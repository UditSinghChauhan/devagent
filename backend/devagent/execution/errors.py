"""Typed failures raised by the execution sandbox.

Everything the sandbox refuses to do raises one of these, named for the reason.
A caller must never have to read a message to find out whether a run failed
because the interpreter was missing, because a file name tried to escape the
workspace, or because a credential was about to be handed to a child process --
those are different bugs with different fixes.

Failures *inside* a correctly launched child (a non-zero exit, a timeout, a
failed assertion) are **not** exceptions. They are ordinary outcomes and are
reported as a structured :class:`~devagent.schemas.ExecutionResult`, so that an
experiment can record "the generated code was wrong" without an error path.
"""

from __future__ import annotations

from typing import Optional

__all__ = [
    "SandboxError",
    "InterpreterNotFoundError",
    "UnsupportedLanguageError",
    "UnsafeEnvironmentError",
    "UnsafePathError",
    "WorkspaceError",
]


class SandboxError(RuntimeError):
    """Base class for every refusal or setup failure in the execution layer."""

    def __init__(self, message: str, *, detail: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail

    @property
    def error_type(self) -> str:
        """Stable name used in structured logs."""
        return type(self).__name__


class InterpreterNotFoundError(SandboxError):
    """The configured interpreter does not exist, or is not executable.

    Raised eagerly when a sandbox is constructed, rather than at the first run:
    a research batch must fail on its first line, not halfway through.
    """


class UnsupportedLanguageError(SandboxError):
    """Execution was requested for a language this backend does not implement."""


class UnsafeEnvironmentError(SandboxError):
    """A caller tried to place a credential-shaped variable into a child process.

    The sandbox refuses instead of filtering silently, because a silently
    dropped variable looks exactly like a working one until the day it matters.
    """


class UnsafePathError(SandboxError):
    """A file name would have written outside the sandbox working directory."""


class WorkspaceError(SandboxError):
    """The temporary workspace could not be created, populated or removed."""
