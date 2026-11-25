"""The minimum evaluation harness: does the generated code satisfy the task?

Two paths exist at this milestone, matching the two implemented agents.

*Code generation*: run the candidate against the scoring suite; the task
succeeds when every test passes.

*Debugging*: run the buggy artifact, then the repaired one. A repair counts
only when the suite failed before and passes after -- ``fixed_successfully``
carries that precondition, because a "repair" scored against a suite that was
already green measures nothing at all.

A third, supporting path verifies that an injected fault is actually detected
by the suite. A mutant no test can see is not a debugging task; it is noise,
and it is cheaper to exclude it here than to explain it in the results.

The harness is the *only* component that touches evaluator-only material. It
never builds a prompt: agents receive their input from
:mod:`devagent.evaluation.leakage`, which cannot see the answer key. Agents do
not execute code, and the sandbox is never invoked implicitly -- evaluation
code calls it explicitly, here.
"""

from __future__ import annotations

from typing import Optional, Sequence

from devagent.execution.sandbox import LocalPythonSandbox
from devagent.execution.test_runner import PytestRunner
from devagent.logging_setup import StructuredLogger, get_logger
from devagent.schemas import (
    AgentRole,
    DebuggingEvaluation,
    ExecutionFailureKind,
    EvaluationTask,
    GeneratedArtifact,
    GenerationEvaluation,
    Mutant,
    MutationEvaluation,
    ResourceLimits,
    TestArtifact,
    TestRunResult,
    TestSpecification,
    TestStatus,
)
from devagent.utils.ids import new_run_id

__all__ = ["EvaluationHarness", "execution_failed", "build_specification"]

#: Failure kinds that mean the *process* went wrong rather than an assertion.
#: A failed test is a result; a timeout or a crashed interpreter is not.
_PROCESS_FAILURES = frozenset(
    kind
    for kind in ExecutionFailureKind
    if kind not in (ExecutionFailureKind.NONE, ExecutionFailureKind.TEST_FAILURE)
)


def execution_failed(run: TestRunResult) -> bool:
    """True when the suite could not be evaluated, as opposed to failing."""
    return run.execution.failure_kind in _PROCESS_FAILURES


def build_specification(
    task: EvaluationTask,
    *,
    include_visible: bool = True,
    include_hidden: bool = True,
    extra_args: Sequence[str] = (),
) -> TestSpecification:
    """Assemble the suite an evaluation runs.

    Hidden tests are included **by default**, because scoring is exactly the
    context in which they may be used. They enter a sandbox, never a prompt.

    Raises:
        ValueError: Visible and hidden tests collide on a file name (pydantic
            reports it), which would silently drop one of them.
    """
    tests: list[TestArtifact] = []
    if include_visible:
        tests.extend(task.public.visible_tests)
    if include_hidden:
        tests.extend(task.evaluation.hidden_tests)
    suffix = f"{'v' if include_visible else ''}{'h' if include_hidden else ''}" or "none"
    return TestSpecification(
        spec_id=f"spec_{task.task_id}_{suffix}",
        task_id=task.task_id,
        tests=tests,
        extra_args=list(extra_args),
    )


class EvaluationHarness:
    """Executes candidate artifacts against a task's tests and scores them.

    Args:
        sandbox: Execution backend. Defaults to a fresh
            :class:`~devagent.execution.sandbox.LocalPythonSandbox`.
        runner: Test runner. Defaults to a :class:`PytestRunner` over ``sandbox``.
        limits: Resource policy for every run. Defaults to the sandbox's.
        logger: Structured logger; defaults to ``devagent.evaluation.harness``.
    """

    def __init__(
        self,
        *,
        sandbox: Optional[LocalPythonSandbox] = None,
        runner: Optional[PytestRunner] = None,
        limits: Optional[ResourceLimits] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self.sandbox = sandbox or (runner.sandbox if runner else LocalPythonSandbox())
        self.runner = runner or PytestRunner(self.sandbox)
        self.limits = limits
        self.log = logger or get_logger("devagent.evaluation.harness")

    # ---- shared ----------------------------------------------------------
    def run_tests(
        self,
        task: EvaluationTask,
        artifact: GeneratedArtifact,
        *,
        specification: Optional[TestSpecification] = None,
        run_id: Optional[str] = None,
        role: Optional[AgentRole] = None,
    ) -> TestRunResult:
        """Execute a task's suite against one artifact.

        The artifact is written under the task's ``entrypoint_filename``, not
        under its own: the suite decides which module name it imports, and a
        candidate saved beside the tests under a different name would simply
        not be tested.
        """
        suite = specification or build_specification(task)
        return self.runner.run_artifact(
            artifact,
            suite,
            filename=task.public.entrypoint_filename,
            run_id=run_id,
            task_id=task.task_id,
            role=role or artifact.role,
            limits=self.limits,
        )

    # ---- code generation -------------------------------------------------
    def evaluate_generation(
        self,
        task: EvaluationTask,
        artifact: GeneratedArtifact,
        *,
        specification: Optional[TestSpecification] = None,
        run_id: Optional[str] = None,
        evaluation_id: Optional[str] = None,
        role: Optional[AgentRole] = AgentRole.CODE_GENERATOR,
    ) -> GenerationEvaluation:
        """Score one code-generation candidate against the task's tests."""
        run = self.run_tests(
            task, artifact, specification=specification, run_id=run_id, role=role
        )
        evaluation = GenerationEvaluation(
            evaluation_id=evaluation_id or new_run_id(prefix="eval"),
            run_id=run_id,
            task_id=task.task_id,
            role=role,
            artifact_id=artifact.artifact_id,
            artifact_hash=artifact.source_hash,
            test_hash=run.test_hash,
            task_success=run.all_passed,
            test_passed=run.passed,
            test_failed=run.failed,
            test_errors=run.errors,
            test_collected=run.collected,
            execution_failed=execution_failed(run),
            timed_out=run.timed_out,
            duration_ms=run.duration_ms,
            exit_code=run.exit_code,
            test_status=run.test_status,
            failure_kind=run.execution.failure_kind,
            test_run=run,
        )
        self.log.info(
            "evaluation.generation",
            run_id=run_id,
            task_id=task.task_id,
            evaluation_id=evaluation.evaluation_id,
            task_success=evaluation.task_success,
            test_status=run.test_status.value,
            passed=run.passed,
            failed=run.failed,
            duration_ms=round(run.duration_ms, 3),
        )
        return evaluation

    # ---- debugging -------------------------------------------------------
    def evaluate_debugging(
        self,
        task: EvaluationTask,
        buggy: GeneratedArtifact,
        repaired: GeneratedArtifact,
        *,
        specification: Optional[TestSpecification] = None,
        before_run: Optional[TestRunResult] = None,
        run_id: Optional[str] = None,
        evaluation_id: Optional[str] = None,
        role: Optional[AgentRole] = AgentRole.DEBUGGER,
    ) -> DebuggingEvaluation:
        """Score a repair: run the buggy artifact, then the repaired one.

        Args:
            before_run: A previously computed run of ``buggy`` against the same
                suite. Supplying it skips a redundant execution -- the buggy
                state does not change between attempts, and re-running it would
                inflate the measured cost of a repair.
        """
        suite = specification or build_specification(task)
        before = before_run or self.run_tests(
            task, buggy, specification=suite, run_id=run_id, role=role
        )
        after = self.run_tests(
            task, repaired, specification=suite, run_id=run_id, role=role
        )

        before_passed = before.all_passed
        after_passed = after.all_passed
        evaluation = DebuggingEvaluation(
            evaluation_id=evaluation_id or new_run_id(prefix="eval"),
            run_id=run_id,
            task_id=task.task_id,
            role=role,
            mutation_id=buggy.mutation_id,
            buggy_artifact_id=buggy.artifact_id,
            repaired_artifact_id=repaired.artifact_id,
            artifact_hash=repaired.source_hash,
            test_hash=after.test_hash,
            before_fix_passed=before_passed,
            after_fix_passed=after_passed,
            fixed_successfully=(not before_passed) and after_passed,
            reproduced_failure=before.test_status
            in (TestStatus.FAILED, TestStatus.ERROR),
            task_success=(not before_passed) and after_passed,
            test_passed=after.passed,
            test_failed=after.failed,
            execution_failed=execution_failed(after),
            timed_out=after.timed_out,
            duration_ms=before.duration_ms + after.duration_ms,
            exit_code=after.exit_code,
            test_status=after.test_status,
            failure_kind=after.execution.failure_kind,
            before_run=before,
            after_run=after,
        )
        self.log.info(
            "evaluation.debugging",
            run_id=run_id,
            task_id=task.task_id,
            evaluation_id=evaluation.evaluation_id,
            mutation_id=buggy.mutation_id,
            before_fix_passed=before_passed,
            after_fix_passed=after_passed,
            fixed_successfully=evaluation.fixed_successfully,
            duration_ms=round(evaluation.duration_ms, 3),
        )
        return evaluation

    # ---- mutation support ------------------------------------------------
    def evaluate_mutant(
        self,
        task: EvaluationTask,
        mutant: Mutant,
        *,
        specification: Optional[TestSpecification] = None,
        run_id: Optional[str] = None,
        evaluation_id: Optional[str] = None,
    ) -> MutationEvaluation:
        """Check whether the task's suite detects ``mutant``.

        An undetected mutant must not be used as a debugging stimulus: the
        repair could not be scored, since the suite passes either way.
        """
        run = self.run_tests(
            task, mutant.artifact, specification=specification, run_id=run_id
        )
        detected = not run.all_passed and not execution_failed(run)
        evaluation = MutationEvaluation(
            evaluation_id=evaluation_id or new_run_id(prefix="eval"),
            run_id=run_id,
            task_id=task.task_id,
            mutation_id=mutant.record.mutation_id,
            operator_id=mutant.record.operator_id,
            detected=detected,
            test_status=run.test_status,
            test_passed=run.passed,
            test_failed=run.failed,
            timed_out=run.timed_out,
            duration_ms=run.duration_ms,
            exit_code=run.exit_code,
            test_run=run,
        )
        self.log.info(
            "evaluation.mutation",
            run_id=run_id,
            task_id=task.task_id,
            mutation_id=mutant.record.mutation_id,
            operator_id=mutant.record.operator_id,
            detected=detected,
            test_status=run.test_status.value,
        )
        return evaluation
