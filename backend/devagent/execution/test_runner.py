"""Deterministic test execution, reported as data rather than as terminal text.

The runner invokes ``<interpreter> -m pytest`` inside the sandbox and reads
pytest's own machine-readable JUnit XML report back out of the workspace. Exit
codes alone are not enough: exit status 1 covers both "an assertion failed" and
"a fixture raised", and an experiment that scores those identically is
measuring the wrong thing. The exit code remains the fallback for the case
where no report was produced at all -- a collection crash, a timeout -- and the
result says which of the two it used, through ``report_parsed``.

Only pytest is supported, and no plugin is required: ``--junit-xml`` is built
into pytest itself.
"""

from __future__ import annotations

import xml.etree.ElementTree as ElementTree
from typing import Mapping, Optional, Sequence

from devagent.execution.sandbox import LocalPythonSandbox
from devagent.logging_setup import StructuredLogger, get_logger
from devagent.schemas import (
    AgentRole,
    ExecutionFailureKind,
    ExecutionKind,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    GeneratedArtifact,
    ResourceLimits,
    TestCaseResult,
    TestRunResult,
    TestSpecification,
    TestStatus,
)
from devagent.utils.ids import new_run_id

__all__ = [
    "PytestRunner",
    "REPORT_FILENAME",
    "BASE_PYTEST_ARGS",
    "RUNNER_ENV",
    "MAX_MESSAGE_CHARS",
]

#: Report file written inside the workspace and read back before cleanup. The
#: leading underscore keeps it from being collected as a test module itself.
REPORT_FILENAME = "_devagent_report.xml"

#: Fixed arguments for every run. Chosen for determinism and isolation:
#: no cache directory is written, no plugin is auto-loaded from the developer's
#: environment, and the report goes to a known path.
BASE_PYTEST_ARGS = (
    "-p", "no:cacheprovider",
    "--junit-xml", REPORT_FILENAME,
    "-q",
    "--no-header",
)

#: Third-party pytest plugins installed in the interpreter's environment would
#: otherwise load into every sandboxed run and change its behaviour from one
#: machine to the next. Determinism requires them off.
RUNNER_ENV = {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}

#: Failure messages are evidence, not transcripts. Bounded so one exploding
#: assertion cannot dominate a stored run artifact.
MAX_MESSAGE_CHARS = 2_000

#: pytest's documented exit codes.
_EXIT_OK = 0
_EXIT_TESTS_FAILED = 1
_EXIT_INTERRUPTED = 2
_EXIT_INTERNAL_ERROR = 3
_EXIT_USAGE_ERROR = 4
_EXIT_NO_TESTS_COLLECTED = 5


class PytestRunner:
    """Runs a :class:`TestSpecification` against candidate source, in a sandbox.

    Args:
        sandbox: The execution backend. Defaults to a fresh
            :class:`~devagent.execution.sandbox.LocalPythonSandbox`.
        logger: Structured logger; defaults to ``devagent.execution.tests``.
    """

    framework = "pytest"

    def __init__(
        self,
        sandbox: Optional[LocalPythonSandbox] = None,
        *,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self.sandbox = sandbox or LocalPythonSandbox()
        self.log = logger or get_logger("devagent.execution.tests")

    # ---- public API ------------------------------------------------------
    def run_artifact(
        self,
        artifact: GeneratedArtifact,
        specification: TestSpecification,
        *,
        filename: Optional[str] = None,
        run_id: Optional[str] = None,
        task_id: Optional[str] = None,
        role: Optional[AgentRole] = None,
        limits: Optional[ResourceLimits] = None,
        extra_files: Optional[Mapping[str, str]] = None,
    ) -> TestRunResult:
        """Execute ``specification`` against ``artifact``.

        Args:
            filename: Name the artifact is written under. Defaults to the
                artifact's own ``filename``; a caller passes this when the
                suite imports a specific module name.
        """
        files: dict[str, str] = {filename or artifact.filename: artifact.source}
        if extra_files:
            files.update(extra_files)
        return self.run_suite(
            files,
            specification,
            run_id=run_id,
            task_id=task_id or artifact.task_id,
            role=role or artifact.role,
            limits=limits,
            artifact_hash=artifact.source_hash,
            mutation_id=artifact.mutation_id,
        )

    def run_suite(
        self,
        files: Mapping[str, str],
        specification: TestSpecification,
        *,
        run_id: Optional[str] = None,
        task_id: Optional[str] = None,
        role: Optional[AgentRole] = None,
        limits: Optional[ResourceLimits] = None,
        artifact_hash: Optional[str] = None,
        mutation_id: Optional[str] = None,
    ) -> TestRunResult:
        """Execute ``specification`` against an explicit set of workspace files."""
        if specification.framework != self.framework:
            raise ValueError(
                f"{type(self).__name__} runs {self.framework}; "
                f"specification asks for {specification.framework!r}"
            )

        payload = dict(files)
        payload.update(specification.support_files)
        for test in specification.tests:
            payload[test.filename] = test.source

        request = ExecutionRequest(
            request_id=new_run_id(prefix="exreq"),
            run_id=run_id,
            task_id=task_id,
            role=role,
            language="python",
            kind=ExecutionKind.TEST_SUITE,
            files=payload,
            test_paths=specification.filenames or ["."],
            script_args=[*BASE_PYTEST_ARGS, *specification.extra_args],
            limits=limits,
            collect_files=[REPORT_FILENAME],
            env_extra=dict(RUNNER_ENV),
            artifact_hash=artifact_hash,
            test_hash=specification.test_hash,
            mutation_id=mutation_id,
        )
        execution = self.sandbox.run(request)
        return self.interpret(execution, specification=specification)

    # ---- interpretation --------------------------------------------------
    def interpret(
        self,
        execution: ExecutionResult,
        *,
        specification: Optional[TestSpecification] = None,
    ) -> TestRunResult:
        """Turn a raw execution into a structured test verdict.

        Separated from :meth:`run_suite` so the classification can be tested
        against synthetic executions without spawning a process.
        """
        report = execution.collected_files.get(REPORT_FILENAME)
        counts, cases, parsed = _parse_junit(report)
        status = _classify(execution, counts, parsed)
        failure_kind, exec_status = _execution_verdict(status, execution)

        refined = ExecutionResult(
            **{
                **execution.model_dump(),
                "status": exec_status,
                "test_status": status,
                "failure_kind": failure_kind,
                "failure_reason": execution.failure_reason or _reason_for(status),
            }
        )
        return TestRunResult(
            execution=refined,
            test_status=status,
            passed=counts["passed"],
            failed=counts["failed"],
            errors=counts["errors"],
            skipped=counts["skipped"],
            collected=counts["collected"],
            test_cases=cases,
            report_parsed=parsed,
            artifact_hash=execution.artifact_hash,
            test_hash=execution.test_hash
            or (specification.test_hash if specification else None),
            mutation_id=execution.mutation_id,
        )


def _empty_counts() -> dict[str, int]:
    return {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "collected": 0}


def _parse_junit(
    report: Optional[str],
) -> tuple[dict[str, int], list[TestCaseResult], bool]:
    """Parse pytest's JUnit XML. Never raises: an unreadable report is 'absent'.

    The document is written by pytest, not by the code under test, but it
    embeds test names and failure text that *are* attacker-influenced. A parse
    failure therefore degrades to exit-code-only classification rather than
    propagating an exception into the evaluation path.
    """
    counts = _empty_counts()
    if not report:
        return counts, [], False
    try:
        root = ElementTree.fromstring(report)
    except (ElementTree.ParseError, ValueError):
        return counts, [], False

    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    cases: list[TestCaseResult] = []
    for suite in suites:
        for case in suite.iter("testcase"):
            outcome = "passed"
            message = ""
            for child in case:
                if child.tag in ("failure", "error", "skipped"):
                    outcome = "failed" if child.tag == "failure" else child.tag
                    message = (child.get("message") or child.text or "")[:MAX_MESSAGE_CHARS]
                    break
            counts["collected"] += 1
            if outcome == "passed":
                counts["passed"] += 1
            elif outcome == "failed":
                counts["failed"] += 1
            elif outcome == "error":
                counts["errors"] += 1
            else:
                counts["skipped"] += 1
            cases.append(
                TestCaseResult(
                    name=case.get("name", ""),
                    classname=case.get("classname", ""),
                    outcome=outcome,
                    duration_ms=float(case.get("time", 0.0) or 0.0) * 1000.0,
                    message=message,
                )
            )
    return counts, cases, True


def _classify(
    execution: ExecutionResult, counts: Mapping[str, int], parsed: bool
) -> TestStatus:
    """Decide the suite-level verdict.

    Order matters: process-level outcomes (timeout, crash, collection failure)
    are decided before assertion counts, because a suite that never ran cannot
    be described by the number of tests that passed.
    """
    if execution.timed_out:
        return TestStatus.TIMEOUT
    if execution.failure_kind in (
        ExecutionFailureKind.INTERPRETER_MISSING,
        ExecutionFailureKind.SANDBOX_ERROR,
    ):
        return TestStatus.NOT_RUN
    if execution.failure_kind is ExecutionFailureKind.RESOURCE_LIMIT:
        return TestStatus.ERROR

    code = execution.exit_code
    if code == _EXIT_NO_TESTS_COLLECTED:
        return TestStatus.NO_TESTS
    if code in (_EXIT_INTERRUPTED, _EXIT_USAGE_ERROR):
        return TestStatus.COLLECTION_ERROR
    if code == _EXIT_INTERNAL_ERROR:
        return TestStatus.ERROR
    if code == _EXIT_OK:
        if parsed and counts["collected"] == 0:
            return TestStatus.NO_TESTS
        return TestStatus.PASSED
    if code == _EXIT_TESTS_FAILED:
        if parsed and counts["failed"] == 0 and counts["errors"] > 0:
            return TestStatus.ERROR
        return TestStatus.FAILED
    return TestStatus.ERROR


def _execution_verdict(
    status: TestStatus, execution: ExecutionResult
) -> tuple[ExecutionFailureKind, ExecutionStatus]:
    """Map the test verdict back onto the process-level result fields."""
    if status is TestStatus.PASSED:
        return ExecutionFailureKind.NONE, ExecutionStatus.SUCCESS
    if status is TestStatus.TIMEOUT:
        return ExecutionFailureKind.TIMEOUT, ExecutionStatus.TIMEOUT
    if status is TestStatus.FAILED:
        return ExecutionFailureKind.TEST_FAILURE, ExecutionStatus.FAILURE
    if status is TestStatus.COLLECTION_ERROR:
        return ExecutionFailureKind.COLLECTION_ERROR, ExecutionStatus.ERROR
    if status is TestStatus.NO_TESTS:
        return ExecutionFailureKind.NO_TESTS_COLLECTED, ExecutionStatus.ERROR
    if status is TestStatus.NOT_RUN:
        return execution.failure_kind, ExecutionStatus.ERROR
    return (
        execution.failure_kind
        if execution.failure_kind is not ExecutionFailureKind.NONE
        else ExecutionFailureKind.TEST_FAILURE
    ), ExecutionStatus.ERROR


def _reason_for(status: TestStatus) -> Optional[str]:
    return {
        TestStatus.FAILED: "one or more tests failed",
        TestStatus.ERROR: "the suite raised outside an assertion",
        TestStatus.COLLECTION_ERROR: "pytest could not collect the suite",
        TestStatus.NO_TESTS: "no tests were collected",
        TestStatus.NOT_RUN: "the suite never started",
    }.get(status)
