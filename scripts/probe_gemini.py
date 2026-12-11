#!/usr/bin/env python3
"""W1 provider probe: Gemini model IDs, tool-calling round trips, throughput.

Everything goes through DevAgent's own gateway and rate limiter, never a bare
HTTP call, so what passes here is what the harness will use:

1. List the models the key can see; record the two pinned IDs.
2. For each model, a two-turn ``add(a, b)`` round trip: the model calls the
   tool, the result goes back with the model's parts *unchanged*, and the model
   answers. Signatures, latency, usage and ``modelVersion`` are recorded.
3. On the development model only, 20 small sequential requests through the
   rate limiter: throughput and any 429/503.

Quota rules (W1 brief): the evaluation model is touched only by step 2, and
its request budget in ``config/rate_limits.json`` (10 this week) is enforced by
the persistent ledger -- a run that would exceed it stops with QuotaExhausted.
Calls bypass the response cache so each round trip is a live measurement.

Usage:
    python scripts/probe_gemini.py [--skip-throughput] [--output PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from devagent.config import get_settings  # noqa: E402
from devagent.llm.errors import LLMError, QuotaExhausted  # noqa: E402
from devagent.llm.gateway import LLMGateway  # noqa: E402
from devagent.llm.providers.gemini import GeminiProvider  # noqa: E402
from devagent.llm.ratelimit import RateLimiter  # noqa: E402
from devagent.schemas import (  # noqa: E402
    ConversationTurn,
    LLMCallRecord,
    LLMRequest,
    LLMResponse,
    ToolResult,
    ToolSpec,
)

EVAL_MODEL = "gemini-3.5-flash-lite"
DEV_MODEL = "gemini-3.1-flash-lite"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "experiments" / "w1" / "provider_probe.json"

ADD_TOOL = ToolSpec(
    name="add",
    description="Return the sum of two integers a and b.",
    parameters={
        "type": "object",
        "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
        "required": ["a", "b"],
    },
)
A, B = 1234, 5678
PROMPT = (
    f"What is {A} + {B}? You must call the add tool to compute it, then reply "
    "with only the resulting number."
)


class AttemptLog:
    """Wraps the provider to record every attempt, including retried ones."""

    def __init__(self, provider: GeminiProvider) -> None:
        self.provider = provider
        self.name = provider.name
        self.attempts: list[dict[str, Any]] = []

    def capabilities(self, model_name: str):
        return self.provider.capabilities(model_name)

    def complete(self, request: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        try:
            response = self.provider.complete(request)
        except LLMError as error:
            self.attempts.append(
                {
                    "model": request.model_name,
                    "ok": False,
                    "status_code": error.status_code,
                    "error_type": error.error_type,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            )
            raise
        self.attempts.append(
            {
                "model": request.model_name,
                "ok": True,
                "status_code": 200,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        )
        return response

    def status_counts(self, model: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for attempt in self.attempts:
            if attempt["model"] == model:
                key = str(attempt["status_code"])
                counts[key] = counts.get(key, 0) + 1
        return counts


def turn_summary(response: LLMResponse, record: Optional[LLMCallRecord]) -> dict[str, Any]:
    parts = response.parts or []
    return {
        "model_version": response.reported_model,
        "finish_reason": response.metadata.get("provider_finish_reason"),
        "latency_ms": round(response.latency_ms, 1),
        "attempts": response.attempts,
        "usage": response.usage.model_dump(),
        "usage_extra": {
            k: v
            for k, v in response.metadata.items()
            if k in ("provider_thought_tokens", "provider_tool_use_tokens", "provider_total_tokens")
        },
        "part_shapes": [sorted(part.keys()) for part in parts],
        "thought_signatures": response.metadata.get("provider_thought_signatures", 0),
        "tool_calls": [call.model_dump() for call in response.tool_calls],
        "text": response.text,
        "retry_count": record.retry_count if record else None,
    }


def round_trip(gateway: LLMGateway, model: str) -> dict[str, Any]:
    """Two turns through the gateway; pass means the answer used the tool result."""
    result: dict[str, Any] = {"model": model, "passed": False}
    try:
        first = gateway.complete(
            PROMPT, tools=[ADD_TOOL], model_name=model, model_snapshot=model, use_cache=False
        )
        result["turn_1"] = turn_summary(first, gateway.last_record)
        calls = [c for c in first.tool_calls if c.name == "add"]
        if not calls:
            result["failure"] = "turn 1 did not call add()"
            return result
        call = calls[0]
        a, b = call.arguments.get("a"), call.arguments.get("b")
        tool_turn = ConversationTurn(
            role="tool",
            tool_results=[
                ToolResult(
                    name="add",
                    response={"result": (a or 0) + (b or 0)},
                    call_id=call.call_id,
                )
            ],
        )
        model_turn = first.as_turn()
        second = gateway.complete(
            PROMPT,
            tools=[ADD_TOOL],
            history=[model_turn, tool_turn],
            model_name=model,
            model_snapshot=model,
            use_cache=False,
        )
        result["turn_2"] = turn_summary(second, gateway.last_record)
        result["signature_present_turn_1"] = result["turn_1"]["thought_signatures"] > 0
        result["parts_returned_unchanged"] = json.dumps(model_turn.raw_parts) == json.dumps(
            first.parts
        )
        result["tool_arguments_correct"] = (a, b) == (A, B)
        result["answer_correct"] = str(A + B) in second.text.replace(",", "")
        result["passed"] = bool(
            result["tool_arguments_correct"]
            and result["answer_correct"]
            and result["parts_returned_unchanged"]
            and not second.tool_calls
        )
        if not result["passed"]:
            result["failure"] = "turn 2 did not answer with the tool result"
    except QuotaExhausted as error:
        result["failure"] = f"QuotaExhausted: {error.message}"
    except LLMError as error:
        result["failure"] = f"{error.error_type} (HTTP {error.status_code}): {error.message}"
        result["retries_exhausted"] = error.retries_exhausted
    return result


def throughput(gateway: LLMGateway, attempts: AttemptLog, n: int) -> dict[str, Any]:
    rows = []
    started = time.monotonic()
    for i in range(n):
        t0 = time.monotonic()
        row: dict[str, Any] = {"i": i, "started_s": round(t0 - started, 2)}
        try:
            response = gateway.complete(
                f"Reply with only the number {i}.",
                model_name=DEV_MODEL,
                model_snapshot=DEV_MODEL,
                max_tokens=256,
                use_cache=False,
            )
            row.update(ok=True, text=response.text.strip()[:20], attempts=response.attempts)
        except LLMError as error:
            row.update(ok=False, error_type=error.error_type, status_code=error.status_code)
        row["elapsed_s"] = round(time.monotonic() - t0, 2)
        rows.append(row)
    total = time.monotonic() - started
    return {
        "requests": n,
        "succeeded": sum(1 for r in rows if r["ok"]),
        "total_seconds": round(total, 1),
        "requests_per_minute": round(n / total * 60, 2) if total else None,
        "limiter_wait_seconds": round(gateway.rate_limiter.waited_seconds[DEV_MODEL], 1),
        "rows": rows,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--skip-throughput", action="store_true")
    parser.add_argument("--throughput-requests", type=int, default=20)
    args = parser.parse_args(argv)

    settings = get_settings()
    provider = GeminiProvider(
        api_key=settings.provider_api_key.get_secret_value(),
        base_url=settings.provider_base_url,
        timeout_seconds=settings.request_timeout_seconds,
    )
    attempts = AttemptLog(provider)
    limiter = RateLimiter.from_settings(settings)
    gateway = LLMGateway(settings, primary=attempts, fallback=None, rate_limiter=limiter)

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "surface": "generateContent REST (v1beta) via devagent LLMGateway",
        "temperature": settings.temperature,
        "max_retries": settings.max_retries,
    }

    models = provider.list_models()
    wanted = {f"models/{EVAL_MODEL}", f"models/{DEV_MODEL}"}
    report["models_visible"] = len(models)
    report["pinned_models"] = {
        m["name"]: {
            k: m.get(k) for k in ("version", "displayName", "inputTokenLimit", "outputTokenLimit")
        }
        | {"supported_methods": m.get("supportedGenerationMethods")}
        for m in models
        if m.get("name") in wanted
    }

    report["round_trips"] = {
        EVAL_MODEL: round_trip(gateway, EVAL_MODEL),
        DEV_MODEL: round_trip(gateway, DEV_MODEL),
    }
    if not args.skip_throughput:
        report["throughput_dev_model"] = throughput(gateway, attempts, args.throughput_requests)

    report["attempt_status_counts"] = {
        m: attempts.status_counts(m) for m in (EVAL_MODEL, DEV_MODEL)
    }
    report["ledger_today"] = {m: limiter.usage(m) for m in (EVAL_MODEL, DEV_MODEL)}
    report["eval_model_budgets"] = [
        {
            "name": b.name,
            "max_requests": b.max_requests,
            "window": [b.start.isoformat(), b.end.isoformat()],
            "used": limiter.budget_used(EVAL_MODEL, b),
        }
        for b in limiter.config.for_model(EVAL_MODEL).budgets
    ]

    text = json.dumps(report, indent=2, default=str)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    passed = report["round_trips"][EVAL_MODEL]["passed"]
    print(f"probe: evaluation model round trip {'PASSED' if passed else 'FAILED'}", file=sys.stderr)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
