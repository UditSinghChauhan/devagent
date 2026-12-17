"""Infrastructure preflight: DNS and Docker, checked before anything spends a call.

W2 lost attempts to two local DNS outages (W2 report, risks). A campaign that
starts, or starts its next attempt, while DNS or Docker is down turns the
outage into provider connection errors, retries and superseded attempts, and
retries are requests on the ledger. This check costs no model call: a name
lookup per host and ``docker info``.
"""

from __future__ import annotations

import socket
import subprocess
from typing import Any, Callable, Optional, Sequence

__all__ = ["DEFAULT_HOSTS", "first_problem", "infrastructure_problems"]

#: The model provider and the image registry.
DEFAULT_HOSTS = ("generativelanguage.googleapis.com", "registry-1.docker.io")


def infrastructure_problems(
    hosts: Sequence[str] = DEFAULT_HOSTS,
    *,
    resolve: Callable[[str, int], Any] = socket.getaddrinfo,
    run: Callable[..., Any] = subprocess.run,
    docker: str = "docker",
) -> list[str]:
    """Every reason a campaign cannot run right now; empty when it can."""
    problems: list[str] = []
    for host in hosts:
        try:
            resolve(host, 443)
        except OSError as exc:
            problems.append(f"DNS cannot resolve {host}: {exc}")
    try:
        done = run(
            [docker, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        problems.append(f"docker is not answering: {exc}")
    else:
        if done.returncode != 0:
            problems.append(f"docker is not answering: exit {done.returncode}")
    return problems


def first_problem(**kwargs: Any) -> Optional[str]:
    """The problems joined into one line, or ``None``."""
    problems = infrastructure_problems(**kwargs)
    return "; ".join(problems) if problems else None
