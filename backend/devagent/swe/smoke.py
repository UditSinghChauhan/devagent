"""Summaries for the one-task smoke attempt (T8).

The attempt runs mini-swe-agent with every API attempt logged as one JSON
event (``scripts/_mini_bootstrap.py``). This module turns those events and the
agent's trajectory into the numbers the week report needs: calls, tokens,
wall time, 429/503 counts and reliability events.

A **reliability event** is any attempt that failed with HTTP 503 and any
attempt (failed or not) that took longer than 60 seconds. Reliability events
are reported as infrastructure, never as agent behaviour.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping

__all__ = ["SLOW_TURN_SECONDS", "summarise_attempts", "summarise_trajectory"]

SLOW_TURN_SECONDS = 60.0


def _status(event: Mapping[str, Any]) -> str:
    if event.get("ok"):
        return "ok"
    status = event.get("status")
    return str(status) if status is not None else str(event.get("error") or "error")


def summarise_attempts(
    events: Iterable[Mapping[str, Any]], *, slow_seconds: float = SLOW_TURN_SECONDS
) -> dict[str, object]:
    events = list(events)
    ok = [e for e in events if e.get("ok")]
    by_status = Counter(_status(e) for e in events)
    reliability = []
    for e in events:
        reasons = []
        if not e.get("ok") and str(e.get("status")) == "503":
            reasons.append("http_503")
        if (e.get("seconds") or 0) > slow_seconds:
            reasons.append(f"turn_over_{int(slow_seconds)}s")
        if reasons:
            reliability.append(
                {
                    "started": e.get("started"),
                    "seconds": e.get("seconds"),
                    "ok": bool(e.get("ok")),
                    "status": e.get("status"),
                    "reasons": reasons,
                    "message": (e.get("message") or "")[:200],
                }
            )
    latencies = sorted(e["seconds"] for e in ok if e.get("seconds") is not None)

    def total(key: str) -> int:
        return sum(int(e.get(key) or 0) for e in ok)

    return {
        "attempts": len(events),
        "successful_calls": len(ok),
        "failed_attempts": len(events) - len(ok),
        "by_status": dict(sorted(by_status.items())),
        "http_429": sum(1 for e in events if str(e.get("status")) == "429"),
        "http_503": sum(1 for e in events if str(e.get("status")) == "503"),
        "input_tokens": total("prompt_tokens"),
        "output_tokens": total("completion_tokens"),
        "total_tokens": total("total_tokens"),
        "models_reported": sorted({str(e.get("model_reported")) for e in ok}),
        "latency_seconds": {
            "median": latencies[len(latencies) // 2] if latencies else None,
            "max": latencies[-1] if latencies else None,
        },
        "reliability_events": reliability,
    }


def summarise_trajectory(traj: Mapping[str, Any]) -> dict[str, object]:
    info = traj.get("info") or {}
    stats = info.get("model_stats") or {}
    messages = traj.get("messages") or []
    patch = info.get("submission") or ""
    return {
        "exit_status": info.get("exit_status"),
        "mini_version": info.get("mini_version"),
        "api_calls": stats.get("api_calls"),
        "steps": sum(1 for m in messages if m.get("role") == "assistant"),
        "patch_bytes": len(patch.encode("utf-8")),
        "patch": patch,
    }
