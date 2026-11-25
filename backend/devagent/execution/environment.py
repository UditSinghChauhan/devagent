"""Construction of the child process environment.

The child's environment is built from **nothing**, not filtered down from the
parent's. That direction matters: a deny-list applied to ``os.environ`` leaks
every variable nobody thought to name, while an allow-list built from an empty
dict leaks only what is written here.

DevAgent's own configuration -- provider API keys, ``.env`` contents, run
directories -- is therefore absent from every sandboxed process by
construction, not by filtering.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Mapping, Optional

from devagent.execution.errors import UnsafeEnvironmentError

__all__ = [
    "BASE_ENV_VARS",
    "CREDENTIAL_NAME_MARKERS",
    "CREDENTIAL_NAME_PREFIXES",
    "build_child_env",
    "is_credential_like",
    "screen_extra_env",
    "leaked_names",
    "parent_environment_is_excluded",
]

#: Substrings that make a variable name credential-shaped.
CREDENTIAL_NAME_MARKERS = (
    "KEY",
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "AUTH",
    "SESSION",
    "COOKIE",
    "PRIVATE",
    "SIGNATURE",
)

#: Prefixes belonging to DevAgent itself or to a vendor whose variables carry
#: credentials. Matched case-insensitively against the whole name.
CREDENTIAL_NAME_PREFIXES = (
    "DEVAGENT_",
    "GEMINI",
    "GOOGLE",
    "ANTHROPIC",
    "OPENAI",
    "AWS_",
    "AZURE_",
    "GCP_",
    "GH_",
    "GITHUB_",
    "GIT_",
    "SSH_",
    "GPG_",
    "NPM_",
    "DOCKER_",
    "HF_",
    "HUGGINGFACE",
    "SLACK_",
    "STRIPE_",
    "VAULT_",
)

#: The complete fixed set of variables a sandboxed process may see, before the
#: per-run values (``HOME``, ``TMPDIR``) are filled in. ``PATH`` is deliberately
#: minimal: the interpreter is invoked by absolute path, so nothing in the child
#: needs to search for an executable.
BASE_ENV_VARS: dict[str, str] = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    # Determinism: a fixed hash seed makes set/dict iteration order repeatable,
    # which is the difference between a flaky generated test and a real result.
    "PYTHONHASHSEED": "0",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONNOUSERSITE": "1",
    "PYTHONUNBUFFERED": "1",
    "PYTHONUTF8": "1",
    "PYTHONIOENCODING": "utf-8",
}


def is_credential_like(name: str) -> bool:
    """True when a variable name looks like it could carry a secret."""
    upper = name.strip().upper()
    if any(upper.startswith(prefix) for prefix in CREDENTIAL_NAME_PREFIXES):
        return True
    return any(marker in upper for marker in CREDENTIAL_NAME_MARKERS)


def screen_extra_env(extra: Mapping[str, str]) -> dict[str, str]:
    """Validate caller-supplied environment additions.

    Raises:
        UnsafeEnvironmentError: A name is credential-shaped, is malformed, or
            would override one of the fixed base variables.
    """
    screened: dict[str, str] = {}
    for name, value in extra.items():
        if not name or "=" in name or "\x00" in name:
            raise UnsafeEnvironmentError(f"invalid environment variable name: {name!r}")
        if is_credential_like(name):
            raise UnsafeEnvironmentError(
                f"refusing to pass credential-shaped variable {name!r} into a "
                "sandboxed process"
            )
        if name in BASE_ENV_VARS or name in ("HOME", "TMPDIR", "PWD", "PYTHONPATH"):
            raise UnsafeEnvironmentError(
                f"{name!r} is controlled by the sandbox and cannot be overridden"
            )
        screened[name] = str(value)
    return screened


def build_child_env(
    workdir: Path, *, extra: Optional[Mapping[str, str]] = None
) -> dict[str, str]:
    """Build the complete environment for a sandboxed child process.

    Args:
        workdir: The private workspace. Becomes ``HOME`` and ``TMPDIR`` so that
            anything the child writes to "its" home lands inside the directory
            that is deleted afterwards -- not in the developer's real home.
        extra: Additional non-credential variables, screened first.

    Returns:
        A fresh mapping. Nothing is inherited from :data:`os.environ`.
    """
    env = dict(BASE_ENV_VARS)
    env["HOME"] = str(workdir)
    env["TMPDIR"] = str(workdir)
    env["PWD"] = str(workdir)
    if extra:
        env.update(screen_extra_env(extra))
    return env


def leaked_names(env: Mapping[str, str], candidates: Iterable[str]) -> list[str]:
    """Names from ``candidates`` that are present in ``env``. Used by tests."""
    return [name for name in candidates if name in env]


def parent_environment_is_excluded(env: Mapping[str, str]) -> bool:
    """True when no credential-shaped variable from this process reached ``env``."""
    return not any(
        name in env for name in os.environ if is_credential_like(name)
    )
