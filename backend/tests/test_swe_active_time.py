"""Active time: a failed request and its retry wait never count; a successful call always does.

DECISIONS, 2026-12-24, "Active time leaves out failed requests". The same scripted outage
is put in front of B0, B1 and P, on a wall clock the test moves.
"""

# ruff: noqa: F811 - pytest fixtures imported from the conditions' own tests

from __future__ import annotations

import time

import pytest
import test_swe_baseline as b1
import test_swe_baseline_b0 as b0
import test_swe_pipeline as p
from test_swe_baseline_b0 import whole_task  # noqa: F401 - fixture
from test_swe_pipeline import repo  # noqa: F401 - fixture

from devagent.llm.cache import ResponseCache
from devagent.llm.errors import ProviderOverloadedError, ProviderTimeoutError
from devagent.swe.baseline import Caps
from devagent.swe.campaign import normalise
from devagent.swe.pipeline import run_p

#: One failed request, and the backoff after it, in seconds.
FAILED_S, BACKOFF_S = 300.0, 8.0


class Wall:
    """The real wall clock plus an offset a script moves."""

    def __init__(self) -> None:
        self.real, self.offset = time.time, 0.0

    def __call__(self) -> float:
        return self.real() + self.offset

    def fails(self, error):
        """A request that takes ``FAILED_S`` and then fails."""

        def respond(request):
            self.offset += FAILED_S
            raise error

        return respond

    def slow(self, step, seconds):
        """A request that takes ``seconds`` and succeeds."""

        def respond(request):
            self.offset += seconds
            return step(request).model_copy(update={"latency_ms": seconds * 1000})

        return respond


@pytest.fixture
def wall(monkeypatch):
    clock = Wall()
    monkeypatch.setattr(time, "time", clock)
    return clock


def run(condition, script, wall, make_settings, whole_task, repo, *, cap, cache=None):
    """One attempt of ``condition``; backoffs move the wall clock by ``BACKOFF_S``."""
    module = {"B0": b0, "B1": b1, "P": p}[condition]
    gateway = module.gateway_for(make_settings, script)
    gateway = gateway[0] if condition == "P" else gateway
    if cache is not None:
        gateway.cache = cache
    root, commit = repo[:2]

    def sleep(seconds):
        wall.offset += BACKOFF_S

    gateway.retry_policy.sleep = sleep
    if condition == "P":
        return run_p(
            whole_task.public.model_copy(update={"base_commit": commit}),
            gateway=gateway, sandbox=p.LocalShellSandbox(root), model_name=p.MODEL,
            root=str(root), pytest=p.PYTEST, version="p-v2", caps=Caps(wall_time_s=cap),
        )  # fmt: skip
    task = whole_task if condition == "B0" else whole_task.public
    return module.attempt(task, repo[:2], gateway, caps=Caps(wall_time_s=cap))[0]


STEPS = {
    "B0": [b0.bash(b0.EDIT), b0.bash(b0.MAKE_PATCH), b0.bash(b0.SUBMIT)],
    "B1": [b1.step(b1.VIEW), b1.step(b1.EDIT), b1.step(b1.SUBMIT)],
    "P": p.HAPPY,
}
ALL = pytest.mark.parametrize("condition", ["B0", "B1", "P"])


@ALL
def test_failed_requests_and_their_retry_waits_are_not_active_time(
    condition, wall, make_settings, whole_task, repo
):
    first, *rest = STEPS[condition]
    script = [
        wall.fails(ProviderOverloadedError("high demand", status_code=503)),
        wall.fails(ProviderTimeoutError("timed out")),
        wall.slow(first, 40.0),
        *rest,
    ]
    # 616 s of failures against a 200 s cap; 40 s and a little real time are active.
    state = run(condition, script, wall, make_settings, whole_task, repo, cap=200)

    assert state.status == "submitted", state.error
    assert state.provider_failure_s == pytest.approx(2 * (FAILED_S + BACKOFF_S), abs=2)
    assert 40 <= state.elapsed_s < 140
    assert len(state.provider_events) == 2


@ALL
def test_a_slow_successful_call_counts_in_full(condition, wall, make_settings, whole_task, repo):
    first, *rest = STEPS[condition]
    script = [wall.slow(first, 250.0), *rest]
    state = run(condition, script, wall, make_settings, whole_task, repo, cap=200)

    assert (state.status, state.cap_hit) == ("budget_exhausted", "wall_time")
    assert state.elapsed_s >= 250 and state.provider_failure_s == 0


@ALL
def test_the_failure_that_ends_an_attempt_is_not_active_time_either(
    condition, wall, make_settings, whole_task, repo
):
    script = [wall.fails(ProviderOverloadedError("high demand", status_code=503))] * 10
    state = run(condition, script, wall, make_settings, whole_task, repo, cap=200)

    tries = len(state.provider_events)
    assert state.status == "infrastructure" and tries > 1
    expected = tries * FAILED_S + (tries - 1) * BACKOFF_S
    assert state.provider_failure_s == pytest.approx(expected, abs=2)
    assert state.elapsed_s < 100


@ALL
def test_a_call_answered_from_the_cache_counts_with_its_original_duration(
    condition, wall, make_settings, whole_task, repo
):
    """A re-run gets the superseded attempt's answers at once; its time cap must not loosen."""
    first, *rest = STEPS[condition]
    cache = ResponseCache()
    args = (wall, make_settings, whole_task, repo)
    # The original dies on its second request, after one 150 s call.
    script = [
        wall.slow(first, 150.0),
        *[wall.fails(ProviderOverloadedError("high demand", status_code=503))] * 10,
    ]
    original = run(condition, script, *args, cap=1000, cache=cache)
    assert original.status == "infrastructure" and original.elapsed_s >= 150
    assert original.cached_call_s == 0

    # B0's first step edits the file, so the re-run needs the base commit's tree.
    b1.git(repo[0], "checkout", "-q", ".")
    rerun = run(condition, [wall.slow(rest[0], 60.0), *rest[1:]], *args, cap=200, cache=cache)

    assert [c.cached for c in rerun.calls] == [True, False]
    assert (rerun.status, rerun.cap_hit) == ("budget_exhausted", "wall_time")
    assert rerun.cached_call_s == pytest.approx(150, abs=0.01)
    assert 210 <= rerun.elapsed_s < 260


def test_the_time_added_for_cached_calls_is_recorded_and_ignored_by_a_replay():
    old = {"reliability": {"slow_turns": 0}}
    new = {"reliability": {"slow_turns": 0, "cached_call_s": 150.0}}
    assert normalise(old) == normalise(new)


def test_a_limiter_wait_between_retries_is_counted_once(wall, make_settings, whole_task, repo):
    script = [wall.fails(ProviderTimeoutError("timed out")), *STEPS["B1"]]
    gateway = b1.gateway_for(make_settings, script)

    class Limiter(b1.WaitingLimiter):
        def acquire(self, model_name, estimated_tokens):
            wall.offset += self.wait
            self.total += self.wait
            return object()

    gateway.rate_limiter = Limiter(60.0)
    state, _ = b1.attempt(whole_task.public, repo[:2], gateway, caps=Caps(wall_time_s=1000))

    assert state.status == "submitted"
    assert state.limiter_wait_s == pytest.approx(240.0)  # four requests
    assert state.provider_failure_s == pytest.approx(FAILED_S, abs=2)
    assert state.elapsed_s < 100


def test_a_record_from_before_the_rule_compares_equal():
    old = {"reliability": {"limiter_wait_s": 1.0, "slow_turns": 0}}
    new = {"reliability": {"limiter_wait_s": 0.0, "slow_turns": 0, "provider_failure_s": 3.0}}
    assert normalise(old) == normalise(new)
