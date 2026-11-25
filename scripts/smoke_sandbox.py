#!/usr/bin/env python3
"""Manual smoke test: execute code in the sandbox and evaluate it.

The Milestone 4 companion to ``smoke_llm.py`` and ``smoke_agent.py``. Unlike
those two it needs **no API key and no network**: everything here is local
execution and deterministic evaluation.

Like them, it is never executed by pytest: the suite collects ``backend/tests``
only, this file is outside it, its name does not match ``test_*``, and its call
sits behind a ``__main__`` guard.

What it demonstrates, in order:

1. a temporary Python artifact executed through the sandbox
2. a failing program, to show structured failure classification
3. a pytest suite run against the artifact, reported as data
4. a deterministic mutant, and the debugging evaluation that scores its repair

Usage
-----
    python scripts/smoke_sandbox.py
    python scripts/smoke_sandbox.py --json          # full result payloads
    python scripts/smoke_sandbox.py --timeout 5     # tighter wall-clock limit

Exit status is 0 when every stage behaves as expected, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from devagent.evaluation.harness import EvaluationHarness, build_specification  # noqa: E402
from devagent.evaluation.mutation import generate_mutants  # noqa: E402
from devagent.execution.errors import SandboxError  # noqa: E402
from devagent.execution.limits import DEFAULT_LIMITS  # noqa: E402
from devagent.execution.sandbox import LocalPythonSandbox  # noqa: E402
from devagent.execution.test_runner import PytestRunner  # noqa: E402
from devagent.logging_setup import configure_logging  # noqa: E402
from devagent.schemas import (  # noqa: E402
    EvaluationOnlyMaterial,
    EvaluationTask,
    GeneratedArtifact,
    PublicTaskMaterial,
    TestArtifact,
    TestVisibility,
)
from devagent.utils.ids import new_run_id  # noqa: E402

SOLUTION = (
    "def total_above(items, threshold):\n"
    "    total = 0\n"
    "    for item in items:\n"
    "        if item > threshold:\n"
    "            total = total + item\n"
    "    return total\n"
)

VISIBLE_TEST = (
    "from solution import total_above\n"
    "\n"
    "def test_sums_values_above_the_threshold():\n"
    "    assert total_above([1, 20, 30], 10) == 50\n"
)

HIDDEN_TEST = (
    "from solution import total_above\n"
    "\n"
    "def test_boundary_is_exclusive():\n"
    "    assert total_above([10, 11], 10) == 11\n"
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Execute code in the DevAgent sandbox and evaluate it.",
        epilog="Fully offline: no API key, no network. Never run by pytest.",
    )
    parser.add_argument(
        "--timeout", type=float, default=None, help="Wall-clock limit, seconds."
    )
    parser.add_argument(
        "--json", action="store_true", help="Print the full result payloads as JSON."
    )
    parser.add_argument(
        "--keep-workspace",
        action="store_true",
        help="Leave the temporary directories on disk for inspection.",
    )
    return parser


def heading(text: str) -> None:
    print(f"\n{'=' * 72}\n{text}\n{'=' * 72}")


def show(label: str, payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        width = max(len(key) for key in payload)
        for key, value in payload.items():
            print(f"  {key.ljust(width)}  {value}")
    print(f"  ({label})")


def build_task() -> EvaluationTask:
    """A task whose public half and evaluator-only half are kept apart."""
    return EvaluationTask(
        task_id="smoke-total-above",
        public=PublicTaskMaterial(
            task_id="smoke-total-above",
            title="Total the values above a threshold",
            problem_statement="Implement total_above(items, threshold).",
            visible_tests=[
                TestArtifact(
                    test_id="visible-1",
                    task_id="smoke-total-above",
                    filename="test_visible.py",
                    visibility=TestVisibility.PUBLIC,
                    source=VISIBLE_TEST,
                )
            ],
        ),
        evaluation=EvaluationOnlyMaterial(
            task_id="smoke-total-above",
            reference_solution=SOLUTION,
            hidden_tests=[
                TestArtifact(
                    test_id="hidden-1",
                    task_id="smoke-total-above",
                    filename="test_hidden.py",
                    visibility=TestVisibility.HIDDEN,
                    source=HIDDEN_TEST,
                )
            ],
        ),
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    run_id = new_run_id(prefix="smoke")
    configure_logging(run_id=run_id, level="WARNING")

    limits = DEFAULT_LIMITS
    if args.timeout is not None:
        limits = limits.model_copy(update={"timeout_seconds": args.timeout})

    try:
        sandbox = LocalPythonSandbox(limits=limits, keep_workspace=args.keep_workspace)
    except SandboxError as exc:
        print(f"sandbox unavailable: {exc}", file=sys.stderr)
        return 1

    print(f"run_id      {run_id}")
    print(f"interpreter {sandbox.interpreter.path} ({sandbox.interpreter.version})")
    print(f"pytest      {sandbox.interpreter.pytest_version}")

    ok = True

    # ---- 1. a temporary artifact, executed -------------------------------
    heading("1. Execute a temporary Python artifact")
    artifact = GeneratedArtifact(
        artifact_id="smoke-candidate",
        task_id="smoke-total-above",
        run_id=run_id,
        filename="solution.py",
        source=SOLUTION,
    )
    script = SOLUTION + "\nprint(total_above([1, 20, 30], 10))\n"
    result = sandbox.run_source(script, run_id=run_id, task_id=artifact.task_id)
    show(
        "ExecutionResult",
        {
            "execution_id": result.execution_id,
            "status": result.status.value,
            "success": result.success,
            "exit_code": result.exit_code,
            "stdout": result.stdout.strip(),
            "duration_ms": round(result.duration_ms, 1),
            "timed_out": result.timed_out,
            "failure_kind": result.failure_kind.value,
            "artifact_hash": artifact.source_hash,
            "workdir": result.sandbox.workdir,
            "workspace_removed": result.sandbox.workspace_removed,
            "isolation_level": result.sandbox.isolation_level,
            "enforced_limits": result.sandbox.enforced_limits,
            "child_env": ", ".join(result.sandbox.env_var_names),
        },
        args.json,
    )
    ok = ok and result.success and result.stdout.strip() == "50"

    print("\n  what this sandbox does NOT isolate:")
    for item in result.sandbox.does_not_isolate:
        print(f"    - {item}")

    # ---- 2. a failing program --------------------------------------------
    heading("2. Classify a failing program")
    failure = sandbox.run_source("raise ValueError('boom')\n", run_id=run_id)
    show(
        "ExecutionResult",
        {
            "status": failure.status.value,
            "exit_code": failure.exit_code,
            "failure_kind": failure.failure_kind.value,
            "failure_reason": failure.failure_reason,
            "stderr_tail": failure.stderr.strip().splitlines()[-1] if failure.stderr else "",
        },
        args.json,
    )
    ok = ok and not failure.success

    # ---- 3. a pytest suite ------------------------------------------------
    heading("3. Run a pytest suite against the artifact")
    task = build_task()
    specification = build_specification(task)
    runner = PytestRunner(sandbox)
    run = runner.run_artifact(artifact, specification, run_id=run_id)
    show(
        "TestRunResult",
        {
            "test_status": run.test_status.value,
            "passed": run.passed,
            "failed": run.failed,
            "errors": run.errors,
            "collected": run.collected,
            "report_parsed": run.report_parsed,
            "exit_code": run.exit_code,
            "duration_ms": round(run.duration_ms, 1),
            "test_hash": run.test_hash,
            "cases": ", ".join(f"{case.name}={case.outcome}" for case in run.test_cases),
        },
        args.json,
    )
    ok = ok and run.all_passed

    # ---- 4. mutation and debugging evaluation ------------------------------
    heading("4. Inject a deterministic fault, then score its repair")
    harness = EvaluationHarness(runner=runner)
    mutant = generate_mutants(artifact, limit=1)[0]
    detection = harness.evaluate_mutant(task, mutant, run_id=run_id)
    show(
        "MutationEvaluation",
        {
            "mutation_id": detection.mutation_id,
            "operator_id": detection.operator_id,
            "change": mutant.record.description,
            "line": mutant.record.lineno,
            "detected_by_tests": detection.detected,
            "test_status": detection.test_status.value,
        },
        args.json,
    )

    debugging = harness.evaluate_debugging(task, mutant.artifact, artifact, run_id=run_id)
    show(
        "DebuggingEvaluation",
        {
            "evaluation_id": debugging.evaluation_id,
            "mutation_id": debugging.mutation_id,
            "before_fix_passed": debugging.before_fix_passed,
            "after_fix_passed": debugging.after_fix_passed,
            "fixed_successfully": debugging.fixed_successfully,
            "reproduced_failure": debugging.reproduced_failure,
            "duration_ms": round(debugging.duration_ms, 1),
        },
        args.json,
    )
    ok = ok and detection.detected and debugging.fixed_successfully

    heading("Summary")
    print(f"  every stage behaved as expected: {ok}")
    print("  no network access and no API credential were used.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
