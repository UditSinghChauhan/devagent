"""Host-suspend detection: the wall clock moving against the monotonic clock."""

from __future__ import annotations

import pytest

from devagent.swe.suspend import SUSPEND_JUMP_S, HostSuspended, SuspendWatch


class Clocks:
    def __init__(self):
        self.wall_s, self.mono_s = 1_000_000.0, 50.0

    def advance(self, seconds: float, *, frozen_monotonic: bool = False) -> None:
        self.wall_s += seconds
        if not frozen_monotonic:
            self.mono_s += seconds

    def watch(self, **kwargs) -> SuspendWatch:
        return SuspendWatch(wall=lambda: self.wall_s, monotonic=lambda: self.mono_s, **kwargs)


def test_a_long_step_is_not_a_suspend():
    clocks = Clocks()
    watch = clocks.watch()
    clocks.advance(1500)  # a 25-minute gate step moves both clocks
    assert watch.jump() is None


def test_a_suspend_freezes_the_monotonic_clock_and_is_detected():
    clocks = Clocks()
    watch = clocks.watch()
    clocks.advance(20)
    assert watch.jump() is None
    clocks.advance(7200, frozen_monotonic=True)  # WSL2: the VM is paused, wall resynced
    clocks.advance(5)
    assert watch.jump() == pytest.approx(7200)
    # The next interval starts after the jump.
    clocks.advance(10)
    assert watch.jump() is None


def test_a_backward_wall_step_counts_too():
    clocks = Clocks()
    watch = clocks.watch()
    clocks.wall_s -= 600
    assert watch.jump() == pytest.approx(-600)


def test_slow_drift_does_not_add_up_across_checkpoints():
    clocks = Clocks()
    watch = clocks.watch()
    for _ in range(60):  # the measured drift (about 2.2 s a minute), for an hour
        clocks.advance(60)
        clocks.wall_s += 2.2
        assert watch.jump() is None


def test_the_measured_drift_over_the_longest_step_stays_under_the_threshold():
    clocks = Clocks()
    watch = clocks.watch()
    clocks.advance(30 * 60)  # a step as long as the whole active-time cap
    clocks.wall_s += 30 * 60 * 0.036
    assert watch.jump() is None


@pytest.mark.parametrize(
    ("jump", "detected"),
    [(SUSPEND_JUMP_S, False), (SUSPEND_JUMP_S + 1, True), (-SUSPEND_JUMP_S - 1, True)],
)
def test_the_threshold_is_exclusive(jump, detected):
    clocks = Clocks()
    watch = clocks.watch()
    clocks.wall_s += jump
    assert (watch.jump() is not None) is detected


def test_host_suspended_carries_the_saved_state():
    state = object()
    error = HostSuspended(state, 7200.4)
    assert error.state is state and error.jump_s == 7200.4
    assert "+7200 s" in str(error)
