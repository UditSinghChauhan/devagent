"""Host-suspend detection for campaign attempts (DECISIONS, 2026-12-18, "Host suspend").

On WSL2 a host sleep pauses the whole Linux VM. Inside it, ``CLOCK_MONOTONIC``
(and ``CLOCK_BOOTTIME``) stop while the VM is paused, and the wall clock is
moved forward to the host's time on resume. Measured on the development
machine: after about 51 h of host time the guest's boot clock showed about
18 h, and a pytest run spanning a 2-hour sleep reported 119 s.

So B1's and P's active time (``time.monotonic`` deltas) never counts a
suspend, but B0's does (mini-swe-agent times its wall-time cap with
``time.time``), and every condition loses its open sockets and sees its
container's clock jump. An attempt that spans a suspend is therefore ended as
``infrastructure`` (reason :data:`HOST_SUSPEND`): it is re-run and never
scored.

The signal is the wall clock moving more (or less) than the monotonic clock
between two checkpoints. A legitimate step, however long, moves both by the
same amount, apart from a slow drift (see :data:`SUSPEND_JUMP_S`) that stays
far under the threshold within one interval. A plain wall-clock gap between steps cannot tell a
suspend from a long step (P's gate step can run for 15 minutes), so it is not
used.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Optional

__all__ = ["HOST_SUSPEND", "SUSPEND_JUMP_S", "HostSuspended", "SuspendWatch"]

#: ``infrastructure_reason`` of an attempt ended by a host suspend.
HOST_SUSPEND = "host_suspend"

#: The wall-versus-monotonic jump, in seconds, between two checkpoints that
#: ends an attempt. Either direction counts. Measured on the development
#: machine after a resume: the guest's monotonic clock ran about 3.5% slow
#: against the host (173.9 s for 180.2 s) while its wall clock kept pace, so
#: one interval drifts about 2.2 s a minute; 120 s needs a 55-minute step.
#: The longest step is far shorter: four tries of a 300 s call, or P's gate.
SUSPEND_JUMP_S = 120.0


class HostSuspended(Exception):
    """Raised from a checkpoint to end the attempt; ``state`` is the state it saved."""

    def __init__(self, state: Any, jump_s: float):
        super().__init__(
            f"host suspend: wall clock jumped {jump_s:+.0f} s against the monotonic clock"
        )
        self.state = state
        self.jump_s = jump_s


class SuspendWatch:
    """Compares wall-clock and monotonic progress between successive :meth:`jump` calls."""

    def __init__(
        self,
        threshold_s: float = SUSPEND_JUMP_S,
        *,
        wall: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self.threshold_s = threshold_s
        self._wall = wall
        self._monotonic = monotonic
        self._last = (wall(), monotonic())

    def jump(self) -> Optional[float]:
        """The jump since the previous call (or construction) if it exceeds the threshold.

        Each call starts a new interval, so slow time-sync drift never adds up
        across an attempt.
        """
        now = (self._wall(), self._monotonic())
        jump = (now[0] - self._last[0]) - (now[1] - self._last[1])
        self._last = now
        return jump if abs(jump) > self.threshold_s else None
