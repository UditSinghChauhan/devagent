"""Tests for the deterministic test runner.

Half of these run pytest inside the sandbox for real; the other half feed
synthetic executions to :meth:`PytestRunner.interpret`, because the interesting
classification cases (an internal pytest error, a report that fails to parse)
are easier to construct than to provoke.
"""

from __future__ import annotations

import pytest

from devagent.execution.test_runner import (
    REPORT_FILENAME,
    PytestRunner,
    _parse_junit,
)
from devagent.schemas import (
    ExecutionFailureKind,
    ExecutionResult,
    ExecutionStatus,
    GeneratedArtifact,
    ResourceLimits,
    TestArtifact,
    TestSpecification,
    TestStatus,
    TestVisibility,
)

SOLUTION = "def add(a, b):\n    return a + b\n"

PASSING_TEST = (
    "from solution import add\n"
    "\n"
    "def test_adds():\n"
    "    assert add(2, 3) == 5\n"
    "\n"
    "def test_adds_negatives():\n"
    "    assert add(-1, 1) == 0\n"
)


def make_spec(source: str = PASSING_TEST, **overrides) -> TestSpecification:
    test = TestArtifact(
        test_id="t1",
        task_id="task-1",
        filename="test_solution.py",
        visibility=TestVisibility.PUBLIC,
        source=source,
    )
    fields = {"spec_id": "spec-1", "task_id": "task-1", "tests": [test]}
    fields.update(overrides)
    return TestSpecification(**fields)


def make_artifact(source: str = SOLUTION) -> GeneratedArtifact:
    return GeneratedArtifact(
        artifact_id="art-1", task_id="task-1", filename="solution.py", source=source
    )


class TestPassingSuite:
    def test_a_passing_suite_is_reported_structurally(self, runner):
        run = runner.run_artifact(make_artifact(), make_spec())

        assert run.test_status is TestStatus.PASSED
        assert run.all_passed is True
        assert (run.passed, run.failed, run.errors) == (2, 0, 0)
        assert run.collected == 2
        assert run.report_parsed is True

    def test_the_process_result_agrees_with_the_test_verdict(self, runner):
        run = runner.run_artifact(make_artifact(), make_spec())

        assert run.execution.status is ExecutionStatus.SUCCESS
        assert run.execution.success is True
        assert run.execution.test_status is TestStatus.PASSED
        assert run.execution.failure_kind is ExecutionFailureKind.NONE

    def test_individual_cases_are_recorded(self, runner):
        run = runner.run_artifact(make_artifact(), make_spec())

        assert {case.name for case in run.test_cases} == {
            "test_adds",
            "test_adds_negatives",
        }
        assert all(case.outcome == "passed" for case in run.test_cases)

    def test_hashes_are_carried_through(self, runner):
        artifact = make_artifact()
        spec = make_spec()

        run = runner.run_artifact(artifact, spec)

        assert run.artifact_hash == artifact.source_hash
        assert run.test_hash == spec.test_hash

    def test_the_report_file_never_pollutes_the_result(self, runner):
        run = runner.run_artifact(make_artifact(), make_spec())

        assert REPORT_FILENAME in run.execution.collected_files
        assert run.execution.sandbox.workspace_removed is True


class TestFailingSuite:
    def test_a_failing_assertion_is_a_test_failure(self, runner):
        run = runner.run_artifact(make_artifact("def add(a, b):\n    return a - b\n"), make_spec())

        assert run.test_status is TestStatus.FAILED
        assert run.failed == 2
        assert run.passed == 0
        assert run.execution.failure_kind is ExecutionFailureKind.TEST_FAILURE
        assert run.execution.status is ExecutionStatus.FAILURE

    def test_a_partial_failure_reports_both_counts(self, runner):
        run = runner.run_artifact(
            make_artifact("def add(a, b):\n    return a + b + 0 if a >= 0 else 99\n"),
            make_spec(),
        )

        assert run.test_status is TestStatus.FAILED
        assert run.passed + run.failed == 2

    def test_failure_messages_are_captured(self, runner):
        run = runner.run_artifact(make_artifact("def add(a, b):\n    return 0\n"), make_spec())

        failed = [case for case in run.test_cases if case.outcome == "failed"]
        assert failed
        assert failed[0].message

    def test_an_error_outside_an_assertion_is_not_a_failure(self, runner):
        spec = make_spec(
            "import pytest\n"
            "\n"
            "@pytest.fixture\n"
            "def broken():\n"
            "    raise RuntimeError('fixture exploded')\n"
            "\n"
            "def test_uses_fixture(broken):\n"
            "    assert True\n"
        )

        run = runner.run_artifact(make_artifact(), spec)

        assert run.test_status is TestStatus.ERROR
        assert run.errors == 1
        assert run.failed == 0


class TestCollectionProblems:
    def test_a_syntax_error_in_the_candidate_is_a_collection_error(self, runner):
        run = runner.run_artifact(make_artifact("def add(a, b)\n    return a + b\n"), make_spec())

        assert run.test_status is TestStatus.COLLECTION_ERROR
        assert run.execution.failure_kind is ExecutionFailureKind.COLLECTION_ERROR
        assert run.all_passed is False

    def test_a_missing_symbol_is_a_collection_error(self, runner):
        run = runner.run_artifact(make_artifact("def subtract(a, b):\n    return a - b\n"), make_spec())

        assert run.test_status is TestStatus.COLLECTION_ERROR

    def test_an_empty_suite_is_not_a_pass(self, runner):
        run = runner.run_artifact(make_artifact(), make_spec("x = 1\n"))

        assert run.test_status is TestStatus.NO_TESTS
        assert run.all_passed is False
        assert run.execution.failure_kind is ExecutionFailureKind.NO_TESTS_COLLECTED


class TestTimeout:
    def test_a_hanging_test_times_out(self, runner):
        spec = make_spec("import time\n\ndef test_hangs():\n    time.sleep(30)\n")

        run = runner.run_artifact(
            make_artifact(), spec, limits=ResourceLimits(timeout_seconds=1.0)
        )

        assert run.test_status is TestStatus.TIMEOUT
        assert run.timed_out is True
        assert run.execution.status is ExecutionStatus.TIMEOUT
        assert run.all_passed is False


class TestDeterminism:
    def test_the_same_inputs_produce_the_same_verdict(self, runner):
        first = runner.run_artifact(make_artifact(), make_spec())
        second = runner.run_artifact(make_artifact(), make_spec())

        assert first.test_status == second.test_status
        assert (first.passed, first.failed) == (second.passed, second.failed)
        assert first.test_hash == second.test_hash
        assert first.artifact_hash == second.artifact_hash

    def test_versions_are_recorded_for_reproducibility(self, runner):
        run = runner.run_artifact(make_artifact(), make_spec())

        assert run.execution.sandbox.pytest_version
        assert run.execution.sandbox.interpreter_version
        assert run.execution.limits.timeout_seconds > 0

    def test_plugin_autoloading_is_disabled_in_the_child(self, runner):
        spec = make_spec(
            "import os\n"
            "\n"
            "def test_autoload_is_off():\n"
            "    assert os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] == '1'\n"
        )

        assert runner.run_artifact(make_artifact(), spec).all_passed is True


class TestRunnerContract:
    def test_a_non_pytest_specification_is_refused(self, runner):
        spec = make_spec()
        spec.framework = "unittest"

        with pytest.raises(ValueError, match="pytest"):
            runner.run_artifact(make_artifact(), spec)

    def test_the_candidate_can_be_renamed_for_the_suite(self, runner):
        spec = make_spec("from renamed import add\n\ndef test_adds():\n    assert add(1, 1) == 2\n")

        run = runner.run_artifact(make_artifact(), spec, filename="renamed.py")

        assert run.all_passed is True

    def test_a_runner_defaults_to_its_own_sandbox(self):
        assert PytestRunner().sandbox is not None


class TestJunitParsing:
    def test_a_missing_report_is_not_an_error(self):
        counts, cases, parsed = _parse_junit(None)

        assert parsed is False
        assert cases == []
        assert counts["collected"] == 0

    def test_malformed_xml_degrades_instead_of_raising(self):
        counts, cases, parsed = _parse_junit("<testsuite><not-closed>")

        assert parsed is False
        assert cases == []

    def test_counts_are_derived_from_the_cases(self):
        report = (
            '<testsuites><testsuite name="pytest" tests="4">'
            '<testcase classname="t" name="ok" time="0.01"/>'
            '<testcase classname="t" name="bad"><failure message="nope"/></testcase>'
            '<testcase classname="t" name="boom"><error message="raised"/></testcase>'
            '<testcase classname="t" name="skip"><skipped message="later"/></testcase>'
            "</testsuite></testsuites>"
        )

        counts, cases, parsed = _parse_junit(report)

        assert parsed is True
        assert counts == {
            "passed": 1,
            "failed": 1,
            "errors": 1,
            "skipped": 1,
            "collected": 4,
        }
        assert [case.outcome for case in cases] == [
            "passed",
            "failed",
            "error",
            "skipped",
        ]

    def test_case_timings_are_converted_to_milliseconds(self):
        report = '<testsuite tests="1"><testcase name="x" time="0.25"/></testsuite>'

        _, cases, _ = _parse_junit(report)

        assert cases[0].duration_ms == 250.0


class TestInterpretation:
    """Classification decisions, without spawning a process for each one."""

    def _execution(self, **overrides) -> ExecutionResult:
        fields = {
            "execution_id": "e",
            "status": ExecutionStatus.FAILURE,
            "exit_code": 1,
            "failure_kind": ExecutionFailureKind.NONZERO_EXIT,
        }
        fields.update(overrides)
        return ExecutionResult(**fields)

    def test_an_internal_pytest_error_is_an_error(self, runner):
        run = runner.interpret(self._execution(exit_code=3))

        assert run.test_status is TestStatus.ERROR

    def test_a_usage_error_is_a_collection_error(self, runner):
        run = runner.interpret(self._execution(exit_code=4))

        assert run.test_status is TestStatus.COLLECTION_ERROR

    def test_a_failed_launch_means_the_suite_never_ran(self, runner):
        run = runner.interpret(
            self._execution(
                status=ExecutionStatus.ERROR,
                exit_code=None,
                failure_kind=ExecutionFailureKind.INTERPRETER_MISSING,
            )
        )

        assert run.test_status is TestStatus.NOT_RUN
        assert run.all_passed is False

    def test_exit_zero_without_a_report_is_still_a_pass(self, runner):
        run = runner.interpret(
            self._execution(status=ExecutionStatus.SUCCESS, exit_code=0)
        )

        assert run.test_status is TestStatus.PASSED
        assert run.report_parsed is False

    def test_a_timeout_wins_over_the_exit_code(self, runner):
        run = runner.interpret(
            self._execution(
                status=ExecutionStatus.TIMEOUT,
                timed_out=True,
                exit_code=0,
                failure_kind=ExecutionFailureKind.TIMEOUT,
            )
        )

        assert run.test_status is TestStatus.TIMEOUT
