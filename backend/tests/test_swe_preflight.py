"""devagent.swe.preflight: DNS and Docker checks that cost no model call."""

from __future__ import annotations

import subprocess

from devagent.swe.preflight import DEFAULT_HOSTS, first_problem, infrastructure_problems


class Done:
    def __init__(self, returncode: int):
        self.returncode = returncode


def resolves(host, port):
    return [("addr",)]


def test_nothing_is_wrong_when_every_host_resolves_and_docker_answers():
    assert infrastructure_problems(resolve=resolves, run=lambda *a, **k: Done(0)) == []
    assert first_problem(resolve=resolves, run=lambda *a, **k: Done(0)) is None


def test_each_unresolvable_host_is_named():
    def fails(host, port):
        raise OSError("Temporary failure in name resolution")

    problems = infrastructure_problems(resolve=fails, run=lambda *a, **k: Done(0))

    assert problems == [
        f"DNS cannot resolve {h}: Temporary failure in name resolution" for h in DEFAULT_HOSTS
    ]


def test_docker_that_exits_non_zero_or_hangs_is_a_problem():
    def hangs(*args, **kwargs):
        raise subprocess.TimeoutExpired("docker", 60)

    assert infrastructure_problems(resolve=resolves, run=lambda *a, **k: Done(1)) == [
        "docker is not answering: exit 1"
    ]
    assert first_problem(resolve=resolves, run=hangs).startswith("docker is not answering")


def test_the_default_hosts_are_the_provider_and_the_image_registry():
    assert DEFAULT_HOSTS == ("generativelanguage.googleapis.com", "registry-1.docker.io")
