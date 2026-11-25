#!/usr/bin/env python3
"""Manual smoke test: one real LLM request through the gateway.

Runs against whichever provider is configured. Out of the box that is
**Gemini** (``DEVAGENT_PROVIDER=gemini``, ``DEVAGENT_MODEL_NAME=gemini-3.8-flash``);
nothing in this script is provider-specific, so it exercises Anthropic just as
well by changing configuration.

This is the ONLY thing in the repository that makes a network call, and it is
never executed by pytest -- the suite collects ``backend/tests`` only, this
file is outside it, and its name does not match ``test_*``.

Setup
-----
    cp .env.example .env
    # then edit .env and set:
    #   DEVAGENT_PROVIDER_API_KEY=<your Gemini key from aistudio.google.com/apikey>
    #   DEVAGENT_PROVIDER=gemini
    #   DEVAGENT_MODEL_NAME=gemini-3.8-flash
    #   DEVAGENT_MODEL_SNAPSHOT=gemini-3.8-flash

Usage
-----
    python scripts/smoke_llm.py
    python scripts/smoke_llm.py --prompt "Reverse a linked list in Python."
    python scripts/smoke_llm.py --no-cache --log-prompts --json

It costs a real API call. Exit status is 0 on success, 1 on a provider or
configuration failure, so it is usable as a deployment check.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Make the package importable when run from a checkout without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from devagent.config import ConfigurationError, load_settings  # noqa: E402
from devagent.llm import LLMError, LLMGateway  # noqa: E402
from devagent.logging_setup import configure_logging, get_logger  # noqa: E402
from devagent.utils.ids import new_run_id  # noqa: E402

DEFAULT_PROMPT = (
    "Reply with exactly the word OK and nothing else. Do not explain."
)
DEFAULT_SYSTEM = "You are a terse assistant used for a connectivity smoke test."


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Send one real request through the DevAgent LLM gateway, using "
            "whichever provider is configured (Gemini by default)."
        ),
        epilog=(
            "Requires a configured provider API key in .env or the environment. "
            "This call costs money. It is never run by pytest."
        ),
    )
    parser.add_argument("--prompt", default=DEFAULT_PROMPT, help="User prompt to send.")
    parser.add_argument("--system", default=DEFAULT_SYSTEM, help="System prompt.")
    parser.add_argument("--model", default=None, help="Override the configured model.")
    parser.add_argument(
        "--temperature",
        type=float,
        default=None,
        help=(
            "Override the configured temperature. Sent unchanged; a value "
            "outside the provider's recommended range is reported, not clamped."
        ),
    )
    parser.add_argument(
        "--max-tokens", type=int, default=64, help="Output-token ceiling (default: 64)."
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass the response cache so the provider is really contacted.",
    )
    parser.add_argument(
        "--log-prompts",
        action="store_true",
        help="Include prompt text in the structured log (off by default).",
    )
    parser.add_argument(
        "--json", action="store_true", help="Print the call record as JSON only."
    )
    parser.add_argument(
        "--log-level", default="INFO", help="Logging threshold (default: INFO)."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    # ---- configuration -----------------------------------------------------
    try:
        overrides = {}
        if args.log_prompts:
            overrides["log_prompts"] = True
        settings = load_settings(**overrides)
    except ConfigurationError as exc:
        print(f"Configuration error:\n{exc}", file=sys.stderr)
        return 1

    run_id = new_run_id(prefix="smoke")
    context = configure_logging(
        run_id=run_id, level=args.log_level, run_dir=settings.run_dir
    )
    log = get_logger("devagent.smoke")

    if not args.json:
        print(f"run_id         : {run_id}")
        print(f"provider       : {settings.provider}")
        print(f"model_name     : {args.model or settings.model_name}")
        print(f"model_snapshot : {settings.model_snapshot}")
        temperature = (
            settings.temperature if args.temperature is None else args.temperature
        )
        print(f"temperature    : {temperature}")
        print(f"max_tokens     : {args.max_tokens}")
        print(f"fallback       : {settings.fallback_provider or '(none configured)'}")
        print(f"log file       : {context.log_path}")
        print("-" * 60)

    # ---- the call ----------------------------------------------------------
    gateway = LLMGateway(settings)
    log.info("smoke.started", provider=settings.provider, model=settings.model_name)

    try:
        response = gateway.complete(
            args.prompt,
            system=args.system,
            run_id=run_id,
            model_name=args.model,
            max_tokens=args.max_tokens,
            use_cache=not args.no_cache,
            **({} if args.temperature is None else {"temperature": args.temperature}),
        )
    except LLMError as exc:
        log.error("smoke.failed", error_type=exc.error_type, error_message=str(exc))
        print(f"\nLLM call failed [{exc.error_type}]: {exc}", file=sys.stderr)
        if gateway.last_record is not None and args.json:
            print(gateway.last_record.model_dump_json(indent=2), file=sys.stderr)
        return 1

    # ---- report ------------------------------------------------------------
    record = gateway.last_record
    if args.json:
        print(record.model_dump_json(indent=2) if record else "{}")
        return 0

    print(f"completion     : {response.text!r}")
    print(f"stop_reason    : {response.stop_reason}")
    print(f"reported_model : {response.reported_model}")
    print(f"cached         : {response.cached}")
    print(f"used_fallback  : {response.used_fallback}")
    print(f"attempts       : {response.attempts}")
    print(f"latency_ms     : {response.latency_ms:.1f}")
    print(
        "tokens         : "
        f"in={response.usage.input_tokens} "
        f"out={response.usage.output_tokens} "
        f"total={response.usage.total_tokens}"
    )
    print(
        f"cost_usd       : "
        f"{response.cost_usd if response.cost_usd is not None else '(pricing not configured)'}"
    )
    advisory = (record.metadata or {}).get("provider_advisory") if record else None
    if advisory:
        print(f"\nProvider advisory: {advisory}")
    if response.is_refusal:
        print("\nNote: the model declined this request (stop_reason=refusal).")
    print("-" * 60)
    print("Structured call record:")
    print(json.dumps(record.model_dump(mode="json", exclude_none=True), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
