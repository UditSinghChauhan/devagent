"""devagent.swe.preflight: DNS and Docker checks that cost no model call."""

from __future__ import annotations

import subprocess

from devagent.swe.preflight import (
    DEFAULT_HOSTS,
    DNS_RETRY_INTERVAL_S,
    DNS_WAIT_S,
    dns_problems,
    first_problem,
    infrastructure_problems,
)


class Done:
    def __init__(self, returncode: int):
        self.returncode = returncode


class FakeClock:
    """A monotonic clock that only moves when the code under test sleeps."""

    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def resolves(host, port):
    return [("addr",)]


def fails(host, port):
    raise OSError("Temporary failure in name resolution")


def test_nothing_is_wrong_when_every_host_resolves_and_docker_answers():
    clock = FakeClock()
    kwargs = {
        "resolve": resolves,
        "run": lambda *a, **k: Done(0),
        "sleep": clock.sleep,
        "clock": clock,
    }

    assert infrastructure_problems(**kwargs) == []
    assert first_problem(**kwargs) is None
    assert clock.sleeps == []  # nothing to wait for


def test_each_unresolvable_host_is_named_after_the_wait():
    clock = FakeClock()

    problems = infrastructure_problems(
        resolve=fails, run=lambda *a, **k: Done(0), sleep=clock.sleep, clock=clock
    )

    assert problems == [
        f"DNS cannot resolve {h}: Temporary failure in name resolution" for h in DEFAULT_HOSTS
    ]
    assert clock.now == DNS_WAIT_S  # waited the full five minutes, and no longer


def test_dns_is_retried_for_up_to_five_minutes_before_it_is_a_problem():
    assert (DNS_WAIT_S, DNS_RETRY_INTERVAL_S) == (300.0, 15.0)
    clock = FakeClock()
    lookups: list[tuple[str, float]] = []

    def flaky(host, port):  # DNS comes back after two minutes
        lookups.append((host, clock.now))
        if clock.now < 120:
            raise OSError("Temporary failure in name resolution")
        return [("addr",)]

    assert dns_problems(resolve=flaky, sleep=clock.sleep, clock=clock) == []
    assert clock.now == 120 and set(clock.sleeps) == {15.0}
    assert {host for host, _ in lookups} == set(DEFAULT_HOSTS)


def test_the_deadline_is_shared_by_every_host_and_never_overshot():
    clock = FakeClock()

    dns_problems(
        ("a", "b", "c"), resolve=fails, wait_s=40, interval_s=15, sleep=clock.sleep, clock=clock
    )

    assert clock.sleeps == [15, 15, 10] and clock.now == 40  # 40 s in all, not 40 s a host


def test_a_host_that_resolves_is_not_looked_up_again():
    clock = FakeClock()
    seen: list[str] = []

    def only_b_fails(host, port):
        seen.append(host)
        if host == "b" and clock.now < 30:
            raise OSError("no")
        return [("addr",)]

    assert dns_problems(("a", "b"), resolve=only_b_fails, sleep=clock.sleep, clock=clock) == []
    assert seen == ["a", "b", "b", "b"]


def test_zero_wait_checks_once():
    clock = FakeClock()

    problems = dns_problems(("a",), resolve=fails, wait_s=0, sleep=clock.sleep, clock=clock)

    assert problems == ["DNS cannot resolve a: Temporary failure in name resolution"]
    assert clock.sleeps == []


def test_docker_that_exits_non_zero_or_hangs_is_a_problem():
    def hangs(*args, **kwargs):
        raise subprocess.TimeoutExpired("docker", 60)

    assert infrastructure_problems(resolve=resolves, run=lambda *a, **k: Done(1)) == [
        "docker is not answering: exit 1"
    ]
    assert first_problem(resolve=resolves, run=hangs).startswith("docker is not answering")


def test_the_default_hosts_are_the_provider_and_the_image_registry():
    assert DEFAULT_HOSTS == ("generativelanguage.googleapis.com", "registry-1.docker.io")
