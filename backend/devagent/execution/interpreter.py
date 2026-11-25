"""Explicit interpreter resolution.

Nothing in the execution path ever runs a bare ``python``. Which interpreter is
on ``PATH`` depends on the shell that happened to start the process, and a
result attributed to "python" is not attributable at all.

The default is :data:`sys.executable` -- the interpreter already running
DevAgent, which in this repository is the project virtual environment and is
therefore guaranteed to have the test framework installed. Any other
interpreter must be named explicitly, and is validated before it is used.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from devagent.execution.errors import InterpreterNotFoundError

__all__ = ["Interpreter", "resolve_interpreter", "PROBE_TIMEOUT_SECONDS"]

#: Interpreter probes are trivial one-liners; anything slower is a broken
#: environment rather than a slow one.
PROBE_TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True)
class Interpreter:
    """A validated interpreter, with the versions a run must record."""

    path: str
    version: Optional[str]
    is_current: bool
    pytest_version: Optional[str]

    @property
    def exists(self) -> bool:
        return Path(self.path).is_file()


def _probe(path: str, expression: str) -> Optional[str]:
    """Run a fixed one-line probe against ``path``; None if it does not answer.

    The argv is a constant list built here -- there is no shell, and no part of
    it comes from a caller other than the interpreter path itself.
    """
    try:
        completed = subprocess.run(
            [path, "-c", expression],
            shell=False,
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


@lru_cache(maxsize=8)
def _versions(path: str, is_current: bool) -> tuple[Optional[str], Optional[str]]:
    """``(python_version, pytest_version)`` for ``path``, cached per process."""
    if is_current:
        try:
            from importlib.metadata import version

            pytest_version: Optional[str] = version("pytest")
        except Exception:  # pragma: no cover - metadata backend differences
            pytest_version = None
        return platform.python_version(), pytest_version
    return (
        _probe(path, "import platform; print(platform.python_version())"),
        _probe(path, "import pytest; print(pytest.__version__)"),
    )


def resolve_interpreter(path: Optional[str] = None) -> Interpreter:
    """Validate and describe the interpreter a sandbox will use.

    Args:
        path: An explicit interpreter. Defaults to :data:`sys.executable`.

    Raises:
        InterpreterNotFoundError: The path does not exist, is not a file, or is
            not executable by this process.
    """
    resolved = str(Path(path).expanduser()) if path else sys.executable
    candidate = Path(resolved)
    if not candidate.exists():
        raise InterpreterNotFoundError(
            f"interpreter not found: {resolved}",
            detail="Name an existing interpreter, or leave it unset to use sys.executable.",
        )
    if not candidate.is_file():
        raise InterpreterNotFoundError(f"interpreter is not a file: {resolved}")
    if not os.access(candidate, os.X_OK):
        raise InterpreterNotFoundError(f"interpreter is not executable: {resolved}")

    is_current = str(candidate) == sys.executable
    version, pytest_version = _versions(str(candidate), is_current)
    return Interpreter(
        path=str(candidate),
        version=version,
        is_current=is_current,
        pytest_version=pytest_version,
    )
