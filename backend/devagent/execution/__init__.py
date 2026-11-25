"""Controlled local code execution (Milestone 4).

A provider-independent execution abstraction and the one backend that
implements it: :class:`~devagent.execution.sandbox.LocalPythonSandbox`, which
runs Python in a subprocess with a scrubbed environment, inside a private
temporary directory, under a wall-clock timeout with bounded output capture.

This package deliberately knows nothing about agents, prompts or models. An
agent never executes code; evaluation code calls a sandbox explicitly.

**The sandbox is not a security boundary.** It contains accidents, not
adversaries -- see :mod:`devagent.execution.sandbox` for exactly what is and is
not isolated. That distinction is recorded on every result rather than left to
documentation.
"""

from __future__ import annotations

from devagent.execution.base import SUPPORTED_LANGUAGES, ExecutionBackend
from devagent.execution.environment import (
    BASE_ENV_VARS,
    build_child_env,
    is_credential_like,
    screen_extra_env,
)
from devagent.execution.errors import (
    InterpreterNotFoundError,
    SandboxError,
    UnsafeEnvironmentError,
    UnsafePathError,
    UnsupportedLanguageError,
    WorkspaceError,
)
from devagent.execution.interpreter import Interpreter, resolve_interpreter
from devagent.execution.limits import (
    DEFAULT_LIMITS,
    GENEROUS_LIMITS,
    STRICT_LIMITS,
    plan_limits,
    resource_limits_supported,
)
from devagent.execution.sandbox import (
    DOES_NOT_ISOLATE,
    ISOLATES,
    LocalPythonSandbox,
    ProcessOutcome,
)
from devagent.execution.test_runner import REPORT_FILENAME, PytestRunner
from devagent.execution.workspace import WORKSPACE_PREFIX, SandboxWorkspace

__all__ = [
    # abstraction
    "ExecutionBackend",
    "SUPPORTED_LANGUAGES",
    # sandbox
    "LocalPythonSandbox",
    "ProcessOutcome",
    "ISOLATES",
    "DOES_NOT_ISOLATE",
    # test execution
    "PytestRunner",
    "REPORT_FILENAME",
    # workspace
    "SandboxWorkspace",
    "WORKSPACE_PREFIX",
    # interpreter
    "Interpreter",
    "resolve_interpreter",
    # limits
    "DEFAULT_LIMITS",
    "STRICT_LIMITS",
    "GENEROUS_LIMITS",
    "plan_limits",
    "resource_limits_supported",
    # environment
    "BASE_ENV_VARS",
    "build_child_env",
    "is_credential_like",
    "screen_extra_env",
    # errors
    "SandboxError",
    "InterpreterNotFoundError",
    "UnsupportedLanguageError",
    "UnsafeEnvironmentError",
    "UnsafePathError",
    "WorkspaceError",
]
