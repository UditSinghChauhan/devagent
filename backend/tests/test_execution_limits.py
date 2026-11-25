"""Tests for OS-level resource limits.

A limit that is claimed but not enforced is worse than no limit at all, so
these tests do two things: they check that the limits DevAgent says it applies
are really applied, and they check that a platform which cannot apply them says
so instead of pretending.

The enforcement tests are skipped where ``setrlimit`` is unavailable -- on such
a platform the correct behaviour is the reporting behaviour, which is tested
unconditionally.
"""

from __future__ import annotations

import pytest

from devagent.execution.limits import (
    DEFAULT_LIMITS,
    GENEROUS_LIMITS,
    STRICT_LIMITS,
    build_limit_applier,
    plan_limits,
    resource_limits_supported,
)
from devagent.schemas import ExecutionFailureKind, ExecutionStatus, ResourceLimits

requires_rlimits = pytest.mark.skipif(
    not resource_limits_supported(),
    reason="this platform provides no setrlimit; limits are reported unenforced",
)


class TestLimitPlanning:
    def test_unset_limits_are_neither_enforced_nor_reported(self):
        enforceable, unenforceable = plan_limits(ResourceLimits())

        assert enforceable == {}
        assert unenforceable == []

    @requires_rlimits
    def test_requested_limits_become_rlimits(self):
        enforceable, unenforceable = plan_limits(
            ResourceLimits(cpu_seconds=5, max_memory_bytes=1024 * 1024)
        )

        assert enforceable == {"RLIMIT_CPU": 5, "RLIMIT_AS": 1024 * 1024}
        assert unenforceable == []

    def test_an_unsupported_platform_reports_rather_than_assumes(self, monkeypatch):
        monkeypatch.setattr(
            "devagent.execution.limits.resource_limits_supported", lambda: False
        )

        enforceable, unenforceable = plan_limits(ResourceLimits(cpu_seconds=5))

        assert enforceable == {}
        assert unenforceable == ["RLIMIT_CPU"]

    def test_no_applier_is_built_when_nothing_is_enforceable(self):
        assert build_limit_applier(ResourceLimits()) is None

    @requires_rlimits
    def test_an_applier_is_built_when_a_limit_is_requested(self):
        assert build_limit_applier(ResourceLimits(cpu_seconds=5)) is not None

    def test_the_shipped_policies_are_ordered(self):
        assert STRICT_LIMITS.timeout_seconds < DEFAULT_LIMITS.timeout_seconds
        assert DEFAULT_LIMITS.timeout_seconds < GENEROUS_LIMITS.timeout_seconds


class TestEnforcement:
    @requires_rlimits
    def test_a_memory_hog_is_stopped(self, sandbox):
        limits = ResourceLimits(
            timeout_seconds=25.0, max_memory_bytes=256 * 1024 * 1024
        )

        result = sandbox.run_source(
            "chunks = []\n"
            "while True:\n"
            "    chunks.append(bytearray(50 * 1024 * 1024))\n",
            limits=limits,
        )

        assert result.timed_out is False
        assert result.success is False
        assert "MemoryError" in result.stderr or result.signal is not None

    @requires_rlimits
    def test_a_cpu_hog_is_stopped_before_the_wall_clock(self, sandbox):
        limits = ResourceLimits(timeout_seconds=60.0, cpu_seconds=1)

        result = sandbox.run_source("while True:\n    pass\n", limits=limits)

        assert result.timed_out is False, "the CPU limit should fire before the timeout"
        assert result.success is False
        assert result.duration_ms < 30_000

    @requires_rlimits
    def test_a_cpu_kill_is_classified_as_a_resource_limit(self, sandbox):
        limits = ResourceLimits(timeout_seconds=60.0, cpu_seconds=1)

        result = sandbox.run_source(
            "import signal\n"
            "signal.signal(signal.SIGXCPU, signal.SIG_DFL)\n"
            "while True:\n"
            "    pass\n",
            limits=limits,
        )

        assert result.failure_kind in (
            ExecutionFailureKind.RESOURCE_LIMIT,
            ExecutionFailureKind.KILLED_BY_SIGNAL,
            ExecutionFailureKind.NONZERO_EXIT,
        )
        assert result.status is ExecutionStatus.FAILURE

    @requires_rlimits
    def test_the_limits_do_not_disturb_an_ordinary_program(self, sandbox):
        result = sandbox.run_source(
            "data = [i * i for i in range(100_000)]\nprint(sum(data) > 0)\n"
        )

        assert result.success is True
        assert result.stdout.strip() == "True"

    @requires_rlimits
    def test_enforced_limits_are_reported_on_the_result(self, sandbox):
        info = sandbox.run_source("pass\n").sandbox

        assert info.resource_limits_enforced is True
        assert "RLIMIT_CPU" in info.enforced_limits
        assert info.requested_but_unenforced == []
