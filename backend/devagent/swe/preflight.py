"""Infrastructure preflight: DNS and Docker, checked before anything spends a call.

W2 lost attempts to two local DNS outages (W2 report, risks). A campaign that
starts, or starts its next attempt, while DNS or Docker is down turns the
outage into provider connection errors, retries and superseded attempts, and
retries are requests on the ledger. This check costs no model call: a name
lookup per host and ``docker info``.

A failed lookup is retried for up to :data:`DNS_WAIT_S` (5 minutes, one
deadline shared by every host) before it counts as a problem. On 2026-12-22 a
P campaign stopped on a DNS failure, and a check two minutes later found DNS
working again; a short outage now waits instead of stopping a campaign or T3.
"""

from __future__ import annotations

import socket
import subprocess
import time
from typing import Any, Callable, Optional, Sequence

__all__ = [
    "DEFAULT_HOSTS",
    "DNS_RETRY_INTERVAL_S",
    "DNS_WAIT_S",
    "dns_problems",
    "first_problem",
    "infrastructure_problems",
]

#: The model provider and the image registry.
DEFAULT_HOSTS = ("generativelanguage.googleapis.com", "registry-1.docker.io")
#: How long failed lookups are retried before they count as a problem.
DNS_WAIT_S = 300.0
#: The pause between retries.
DNS_RETRY_INTERVAL_S = 15.0


def dns_problems(
    hosts: Sequence[str] = DEFAULT_HOSTS,
    *,
    resolve: Callable[[str, int], Any] = socket.getaddrinfo,
    wait_s: float = DNS_WAIT_S,
    interval_s: float = DNS_RETRY_INTERVAL_S,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[str]:
    """Hosts that still do not resolve after retrying until one shared deadline.

    Each host is looked up once; any that fail are retried every
    ``interval_s`` until they resolve or ``wait_s`` has passed since the first
    lookup. The result names each host still failing, with its last error.
    """
    deadline = clock() + wait_s
    failing: dict[str, OSError] = {}
    pending = list(hosts)
    while True:
        for host in pending:
            try:
                resolve(host, 443)
            except OSError as exc:
                failing[host] = exc
            else:
                failing.pop(host, None)
        pending = [h for h in hosts if h in failing]
        remaining = deadline - clock()
        if not pending or remaining <= 0:
            break
        sleep(min(interval_s, remaining))
    return [f"DNS cannot resolve {host}: {failing[host]}" for host in pending]


def infrastructure_problems(
    hosts: Sequence[str] = DEFAULT_HOSTS,
    *,
    resolve: Callable[[str, int], Any] = socket.getaddrinfo,
    run: Callable[..., Any] = subprocess.run,
    docker: str = "docker",
    dns_wait_s: float = DNS_WAIT_S,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[str]:
    """Every reason a campaign cannot run right now; empty when it can."""
    problems = dns_problems(hosts, resolve=resolve, wait_s=dns_wait_s, sleep=sleep, clock=clock)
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
