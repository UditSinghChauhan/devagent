#!/usr/bin/env python3
"""Manual smoke test: route a task and run the selected agent for real.

The Milestone 3 companion to ``smoke_llm.py``. It exercises the full path --
router -> agent -> prompt -> LLM gateway -> provider -> code extraction -- and
prints the structured result an experiment would record.

Like ``smoke_llm.py``, this is never executed by pytest: the suite collects
``backend/tests`` only, this file is outside it, its name does not match
``test_*``, and its call sits behind a ``__main__`` guard.

Setup
-----
    cp .env.example .env      # then set DEVAGENT_PROVIDER_API_KEY

Usage
-----
    # Code generation (routes to code_generator)
    python scripts/smoke_agent.py --title "Reverse a linked list" \
        --description "Write reverse_list(head) returning the new head."

    # Debugging (routes to debugger: source + failure evidence)
    python scripts/smoke_agent.py --title "Sum a list" \
        --description "total(xs) must return the sum of xs." \
        --source-code "def total(xs):\n    return 0" \
        --failure-output "AssertionError: assert 0 == 6"

    python scripts/smoke_agent.py --dry-run     # show routing + prompts, no API call

It costs a real API call unless --dry-run is given. Exit status is 0 on
success, 1 on a configuration, routing, or provider failure.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from devagent.agents import (  # noqa: E402
    AgentNotAvailableError,
    Router,
    build_agent,
)
from devagent.config import ConfigurationError, load_settings  # noqa: E402
from devagent.llm import LLMError, LLMGateway  # noqa: E402
from devagent.logging_setup import configure_logging, get_logger  # noqa: E402
from devagent.schemas import TaskItem, TaskType  # noqa: E402
from devagent.utils.ids import new_run_id  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Route a task to an agent and run it against the configured provider.",
        epilog="Requires a configured provider API key. Never run by pytest.",
    )
    parser.add_argument("--title", default="Add two numbers", help="Task title.")
    parser.add_argument(
        "--description",
        default="Write a function add(a, b) that returns the sum of a and b.",
        help="Task specification.",
    )
    parser.add_argument("--language", default="python", help="Target language.")
    parser.add_argument("--task-id", default="smoke-task-1", help="Task identifier.")
    parser.add_argument(
        "--task-type",
        choices=[t.value for t in TaskType],
        default=None,
        help="Declare the task type explicitly instead of letting the router infer it.",
    )
    parser.add_argument("--tags", default="", help="Comma-separated task tags.")
    parser.add_argument("--source-code", default=None, help="Existing/buggy source.")
    parser.add_argument("--failing-test", default=None, help="Test reproducing the failure.")
    parser.add_argument("--failure-output", default=None, help="Traceback or assertion text.")
    parser.add_argument(
        "--context",
        "--memory-context",
        dest="context",
        action="append",
        default=[],
        help=(
            "A memory-context snippet to inject (repeatable). Stands in for the "
            "retrieved memory a later milestone will supply; omitting it is the "
            "S0 no-retrieval condition."
        ),
    )
    parser.add_argument("--max-tokens", type=int, default=1024, help="Output-token ceiling.")
    parser.add_argument("--temperature", type=float, default=None, help="Override temperature.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the routing decision and the prompts, then stop. No API call.",
    )
    parser.add_argument("--json", action="store_true", help="Print the result as JSON only.")
    parser.add_argument("--log-level", default="INFO", help="Logging threshold.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"Configuration error:\n{exc}", file=sys.stderr)
        return 1

    run_id = new_run_id(prefix="smoke")
    context = configure_logging(run_id=run_id, level=args.log_level, run_dir=settings.run_dir)
    log = get_logger("devagent.smoke")

    task = TaskItem(
        task_id=args.task_id,
        title=args.title,
        description=args.description,
        language=args.language,
        task_type=TaskType(args.task_type) if args.task_type else None,
        tags=[t.strip() for t in args.tags.split(",") if t.strip()],
    )

    # ---- routing (deterministic, no model call) ---------------------------
    decision = Router().route(
        task,
        source_code=args.source_code,
        failing_test=args.failing_test,
        failure_output=args.failure_output,
    )
    log.info("smoke.routed", **decision.as_metadata())

    if not args.json:
        print(f"run_id         : {run_id}")
        print(f"provider       : {settings.provider}")
        print(f"model_name     : {settings.model_name}")
        print(f"model_snapshot : {settings.model_snapshot}")
        print("-" * 66)
        print(f"routed role    : {decision.role.value}")
        print(f"task type      : {decision.task_type.value}")
        print(f"routing rule   : {decision.rule}")
        print(f"routing reason : {decision.reason}")
        print("-" * 66)

    # ---- agent -----------------------------------------------------------
    gateway = LLMGateway(settings)
    try:
        agent = build_agent(decision.role, gateway)
    except AgentNotAvailableError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1

    request = agent.build_request(
        task,
        run_id=run_id,
        context=args.context,
        source_code=args.source_code,
        failing_test=args.failing_test,
        failure_output=args.failure_output,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
    )

    if args.dry_run:
        print(f"agent          : {type(agent).__name__}")
        print(f"prompt         : {agent.prompt.key} (fingerprint {agent.prompt.fingerprint})")
        print("\n=== SYSTEM PROMPT ===")
        print(agent.system_prompt())
        print("=== USER PROMPT ===")
        print(agent.compose_prompt(request))
        print("\n(dry run -- no API call was made)")
        return 0

    try:
        response = agent.run(request)
    except LLMError as exc:
        log.error("smoke.failed", error_type=exc.error_type, error_message=str(exc))
        print(f"\nAgent call failed [{exc.error_type}]: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(response.model_dump_json(indent=2))
        return 0

    print(f"agent          : {type(agent).__name__}")
    print(
        f"prompt         : {response.prompt_id}@{response.prompt_version} "
        f"(fingerprint {response.prompt_fingerprint})"
    )
    print(f"succeeded      : {response.succeeded}")
    print(
        f"extraction     : {response.metadata['extraction_strategy']} "
        f"(contract_violation={response.metadata['contract_violation']})"
    )
    print(f"reported_model : {response.reported_model}")
    print(f"stop_reason    : {response.stop_reason}")
    print(f"tokens         : in={response.prompt_tokens} out={response.completion_tokens}")
    print(
        f"cost_usd       : "
        f"{response.cost_usd if response.cost_usd is not None else '(pricing not configured)'}"
    )
    print(f"latency_ms     : {response.latency_ms:.1f}" if response.latency_ms else "")
    print(f"log file       : {context.log_path}")

    print("-" * 66)
    if response.code:
        print(f"--- {response.language or 'code'} ---")
        print(response.code)
    else:
        print(f"No code extracted. error: {response.error}")
        print("--- raw completion ---")
        print(response.content)

    print("-" * 66)
    print("Structured agent result:")
    record = response.model_dump(mode="json", exclude_none=True)
    record.pop("content", None)  # already printed above
    print(json.dumps(record, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
