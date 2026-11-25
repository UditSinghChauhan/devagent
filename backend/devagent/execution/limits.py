"""Resource limits, and honesty about which of them are real.

Two kinds of limit exist here.

*Always enforced*: the wall-clock timeout and the stdout/stderr capture bounds.
Both are implemented by DevAgent itself, in the parent process, and work on
every platform.

*Enforced where the OS allows it*: CPU seconds, address space, file size and
process count, applied with :func:`resource.setrlimit` in the child between
``fork`` and ``exec``. Where the platform has no ``resource`` module, these are
recorded as **requested but not enforced** and reported that way on the
execution result -- never assumed.
"""

from __future__ import annotations

from typing import Callable, Optional

from devagent.schemas import ResourceLimits

__all__ = [
    "DEFAULT_LIMITS",
    "STRICT_LIMITS",
    "GENEROUS_LIMITS",
    "resource_limits_supported",
    "plan_limits",
    "build_limit_applier",
]

try:  # pragma: no cover - platform dependent
    import resource as _resource
except ImportError:  # pragma: no cover - Windows
    _resource = None  # type: ignore[assignment]


#: The policy used when a caller does not supply one. Wall-clock and capture
#: bounds are conservative enough for a single generated program; the CPU and
#: address-space caps stop a runaway loop or an accidental allocation from
#: taking the developer's machine with it.
DEFAULT_LIMITS = ResourceLimits(
    timeout_seconds=30.0,
    max_stdout_bytes=256_000,
    max_stderr_bytes=256_000,
    cpu_seconds=20,
    max_memory_bytes=2 * 1024 * 1024 * 1024,
    max_output_file_bytes=64 * 1024 * 1024,
)

#: For short, well-understood snippets: fails fast rather than waiting.
STRICT_LIMITS = ResourceLimits(
    timeout_seconds=5.0,
    max_stdout_bytes=64_000,
    max_stderr_bytes=64_000,
    cpu_seconds=5,
    max_memory_bytes=512 * 1024 * 1024,
    max_output_file_bytes=8 * 1024 * 1024,
)

#: For a full test suite on a slow machine.
GENEROUS_LIMITS = ResourceLimits(
    timeout_seconds=120.0,
    max_stdout_bytes=1_000_000,
    max_stderr_bytes=1_000_000,
    cpu_seconds=90,
    max_memory_bytes=4 * 1024 * 1024 * 1024,
    max_output_file_bytes=256 * 1024 * 1024,
)

#: Limit name -> ``resource`` constant name. Kept as names so the mapping is
#: readable on a platform where the module is missing entirely.
_RLIMIT_NAMES = {
    "cpu_seconds": "RLIMIT_CPU",
    "max_memory_bytes": "RLIMIT_AS",
    "max_output_file_bytes": "RLIMIT_FSIZE",
    "max_processes": "RLIMIT_NPROC",
}


def resource_limits_supported() -> bool:
    """True when OS-level limits can actually be applied on this platform."""
    return _resource is not None and hasattr(_resource, "setrlimit")


def plan_limits(limits: ResourceLimits) -> tuple[dict[str, int], list[str]]:
    """Split requested OS limits into ``(enforceable, unenforceable)``.

    Returns:
        A mapping of ``rlimit name -> value`` that will really be set, and the
        list of limit names that were asked for but cannot be applied here.
    """
    enforceable: dict[str, int] = {}
    unenforceable: list[str] = []
    supported = resource_limits_supported()
    for field, rlimit_name in _RLIMIT_NAMES.items():
        value = getattr(limits, field, None)
        if value is None:
            continue
        if supported and hasattr(_resource, rlimit_name):
            enforceable[rlimit_name] = int(value)
        else:
            unenforceable.append(rlimit_name)
    return enforceable, unenforceable


def build_limit_applier(limits: ResourceLimits) -> Optional[Callable[[], None]]:
    """Return a child-side callable that applies the OS limits, or None.

    The returned function runs in the forked child before ``exec``. It is kept
    deliberately tiny -- a few ``setrlimit`` calls and nothing else -- because
    code between ``fork`` and ``exec`` may only use async-signal-safe
    operations, and a failure there is much harder to diagnose than a missing
    limit.
    """
    enforceable, _ = plan_limits(limits)
    if not enforceable or _resource is None:
        return None

    plan = [
        (getattr(_resource, name), value, name) for name, value in enforceable.items()
    ]

    def _apply() -> None:  # pragma: no cover - executed in the forked child
        for rlimit, value, name in plan:
            if name == "RLIMIT_CPU":
                # A one-second grace between SIGXCPU and SIGKILL lets CPython
                # unwind and print something usable instead of dying silently.
                _resource.setrlimit(rlimit, (value, value + 1))
            else:
                _resource.setrlimit(rlimit, (value, value))

    return _apply
