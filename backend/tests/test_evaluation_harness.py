"""Tests for the evaluation harness: generation, debugging and mutant checking.

These execute real code in the sandbox, which is what makes them worth having:
the harness's job is to turn "the program ran" into a metric, and a mocked
execution would test only the arithmetic.
"""

from __future__ import annotations

import pytest

from devagent.evaluation.harness import (
    EvaluationHarness,
    build_specification,
    execution_failed,
)
from devagent.evaluation.mutation import apply_mutation, generate_mutants
from devagent.schemas import (
    AgentRole,
    ExecutionFailureKind,
    GeneratedArtifact,
    ResourceLimits,
    TestStatus,
)

RUN_ID = "run_20260907T120000000000Z_a1b2c3d4"


class TestSpecificationAssembly:
    def test_scoring_uses_both_visible_and_hidden_tests(self, sample_task):
        spec = build_specification(sample_task)

        assert len(spec.tests) == 2
        assert spec.contains_hidden_tests is True

    def test_a_visible_only_suite_can_be_requested(self, sample_task):
        spec = build_specification(sample_task, include_hidden=False)

        assert spec.contains_hidden_tests is False
        assert len(spec.tests) == 1

    def test_the_suite_hash_is_stable(self, sample_task):
        assert build_specification(sample_task).test_hash == (
            build_specification(sample_task).test_hash
        )

    def test_suites_with_different_membership_hash_differently(self, sample_task):
        assert (
            build_specification(sample_task).test_hash
            != build_specification(sample_task, include_hidden=False).test_hash
        )


class TestGenerationEvaluation:
    def test_a_correct_candidate_succeeds(self, harness, sample_task, correct_artifact):
        result = harness.evaluate_generation(
            sample_task, correct_artifact, run_id=RUN_ID
        )

        assert result.task_success is True
        assert result.test_passed == 3
        assert result.test_failed == 0
        assert result.test_status is TestStatus.PASSED
        assert result.execution_failed is False
        assert result.timed_out is False

    def test_a_wrong_candidate_fails_on_the_hidden_test(
        self, harness, sample_task, wrong_artifact
    ):
        result = harness.evaluate_generation(sample_task, wrong_artifact, run_id=RUN_ID)

        assert result.task_success is False
        assert result.test_failed >= 1
        assert result.test_status is TestStatus.FAILED
        assert result.failure_kind is ExecutionFailureKind.TEST_FAILURE

    def test_the_visible_test_alone_would_have_passed_the_wrong_candidate(
        self, harness, sample_task, wrong_artifact
    ):
        """Why hidden tests exist: the public suite does not discriminate here."""
        visible_only = build_specification(sample_task, include_hidden=False)

        result = harness.evaluate_generation(
            sample_task, wrong_artifact, specification=visible_only, run_id=RUN_ID
        )

        assert result.task_success is True

    def test_metrics_carry_their_provenance(self, harness, sample_task, correct_artifact):
        result = harness.evaluate_generation(
            sample_task, correct_artifact, run_id=RUN_ID
        )

        assert result.run_id == RUN_ID
        assert result.task_id == sample_task.task_id
        assert result.artifact_id == correct_artifact.artifact_id
        assert result.artifact_hash == correct_artifact.source_hash
        assert result.test_hash
        assert result.evaluation_id.startswith("eval_")
        assert result.role is AgentRole.CODE_GENERATOR

    def test_the_full_run_is_attached_for_inspection(
        self, harness, sample_task, correct_artifact
    ):
        result = harness.evaluate_generation(
            sample_task, correct_artifact, run_id=RUN_ID
        )

        assert result.test_run is not None
        assert result.test_run.execution.sandbox is not None
        assert result.duration_ms > 0

    def test_a_crashing_candidate_is_an_execution_failure_not_a_test_failure(
        self, harness, sample_task
    ):
        broken = GeneratedArtifact(
            artifact_id="broken",
            task_id=sample_task.task_id,
            source="def total_above(items, threshold)\n    return 0\n",
        )

        result = harness.evaluate_generation(sample_task, broken, run_id=RUN_ID)

        assert result.task_success is False
        assert result.execution_failed is True
        assert result.test_status is TestStatus.COLLECTION_ERROR

    def test_a_hanging_candidate_times_out(self, sample_task, runner):
        harness = EvaluationHarness(
            runner=runner, limits=ResourceLimits(timeout_seconds=1.0)
        )
        hanging = GeneratedArtifact(
            artifact_id="hanging",
            task_id=sample_task.task_id,
            source="import time\n\ndef total_above(items, threshold):\n    time.sleep(30)\n",
        )

        result = harness.evaluate_generation(sample_task, hanging, run_id=RUN_ID)

        assert result.timed_out is True
        assert result.task_success is False
        assert result.execution_failed is True

    def test_the_candidate_is_written_under_the_suite_s_module_name(
        self, harness, sample_task, correct_artifact
    ):
        """The suite imports `solution`; an artifact named otherwise must still be tested."""
        renamed = correct_artifact.model_copy(update={"filename": "candidate.py"})

        result = harness.evaluate_generation(sample_task, renamed, run_id=RUN_ID)

        assert result.task_success is True

    def test_results_are_reproducible(self, harness, sample_task, correct_artifact):
        first = harness.evaluate_generation(sample_task, correct_artifact, run_id=RUN_ID)
        second = harness.evaluate_generation(sample_task, correct_artifact, run_id=RUN_ID)

        assert first.task_success == second.task_success
        assert first.test_passed == second.test_passed
        assert first.artifact_hash == second.artifact_hash
        assert first.test_hash == second.test_hash


class TestDebuggingEvaluation:
    def test_a_real_repair_is_recorded_as_fixed(
        self, harness, sample_task, correct_artifact, wrong_artifact
    ):
        result = harness.evaluate_debugging(
            sample_task, wrong_artifact, correct_artifact, run_id=RUN_ID
        )

        assert result.before_fix_passed is False
        assert result.after_fix_passed is True
        assert result.fixed_successfully is True
        assert result.reproduced_failure is True
        assert result.task_success is True

    def test_a_failed_repair_is_not_a_fix(self, harness, sample_task, wrong_artifact):
        still_wrong = wrong_artifact.model_copy(
            update={"artifact_id": "still-wrong"}
        )

        result = harness.evaluate_debugging(
            sample_task, wrong_artifact, still_wrong, run_id=RUN_ID
        )

        assert result.before_fix_passed is False
        assert result.after_fix_passed is False
        assert result.fixed_successfully is False

    def test_repairing_code_that_already_passed_is_not_a_fix(
        self, harness, sample_task, correct_artifact
    ):
        """The precondition matters: nothing was broken, so nothing was fixed."""
        result = harness.evaluate_debugging(
            sample_task, correct_artifact, correct_artifact, run_id=RUN_ID
        )

        assert result.before_fix_passed is True
        assert result.after_fix_passed is True
        assert result.fixed_successfully is False
        assert result.reproduced_failure is False

    def test_both_runs_are_retained(
        self, harness, sample_task, correct_artifact, wrong_artifact
    ):
        result = harness.evaluate_debugging(
            sample_task, wrong_artifact, correct_artifact, run_id=RUN_ID
        )

        assert result.before_run is not None
        assert result.after_run is not None
        assert result.duration_ms >= result.after_run.duration_ms

    def test_a_precomputed_before_run_is_reused(
        self, harness, sample_task, correct_artifact, wrong_artifact
    ):
        before = harness.run_tests(sample_task, wrong_artifact, run_id=RUN_ID)

        result = harness.evaluate_debugging(
            sample_task,
            wrong_artifact,
            correct_artifact,
            before_run=before,
            run_id=RUN_ID,
        )

        assert result.before_run is before
        assert result.fixed_successfully is True

    def test_a_mutant_repair_carries_the_mutation_id(
        self, harness, sample_task, correct_artifact
    ):
        mutant = apply_mutation(correct_artifact, "comparison_operator_replacement", 0)

        result = harness.evaluate_debugging(
            sample_task, mutant.artifact, correct_artifact, run_id=RUN_ID
        )

        assert result.mutation_id == mutant.mutation_id
        assert result.fixed_successfully is True


class TestMutantVerification:
    def test_a_detected_mutant_is_reported_as_detected(
        self, harness, sample_task, correct_artifact
    ):
        mutant = apply_mutation(correct_artifact, "comparison_operator_replacement", 0)

        result = harness.evaluate_mutant(sample_task, mutant, run_id=RUN_ID)

        assert result.detected is True
        assert result.test_status is TestStatus.FAILED
        assert result.mutation_id == mutant.mutation_id
        assert result.operator_id == "comparison_operator_replacement"

    def test_an_undetected_mutant_is_reported_as_undetected(
        self, harness, sample_task, correct_artifact
    ):
        """A mutant no test can see is not a usable debugging stimulus."""
        equivalent = GeneratedArtifact(
            artifact_id="equivalent",
            task_id=sample_task.task_id,
            source=(
                "def total_above(items, threshold):\n"
                "    total = 0\n"
                "    for item in items:\n"
                "        if item > threshold:\n"
                "            total = total + item\n"
                "    unused = 1\n"
                "    return total\n"
            ),
        )
        mutant = apply_mutation(equivalent, "constant_perturbation", 1)

        result = harness.evaluate_mutant(sample_task, mutant, run_id=RUN_ID)

        assert result.detected is False
        assert result.test_status is TestStatus.PASSED

    def test_every_mutant_of_the_reference_can_be_screened(
        self, harness, sample_task, correct_artifact
    ):
        mutants = generate_mutants(correct_artifact, limit=3)

        results = [
            harness.evaluate_mutant(sample_task, mutant, run_id=RUN_ID)
            for mutant in mutants
        ]

        assert len(results) == 3
        assert all(result.mutation_id for result in results)
        assert any(result.detected for result in results)


class TestExecutionFailureHelper:
    def test_a_test_failure_is_not_an_execution_failure(
        self, harness, sample_task, wrong_artifact
    ):
        run = harness.run_tests(sample_task, wrong_artifact, run_id=RUN_ID)

        assert execution_failed(run) is False

    def test_a_passing_run_is_not_an_execution_failure(
        self, harness, sample_task, correct_artifact
    ):
        run = harness.run_tests(sample_task, correct_artifact, run_id=RUN_ID)

        assert execution_failed(run) is False


class TestHarnessConstruction:
    def test_a_default_harness_builds_its_own_sandbox(self):
        harness = EvaluationHarness()

        assert harness.sandbox is not None
        assert harness.runner.sandbox is harness.sandbox

    def test_a_supplied_runner_keeps_its_own_sandbox(self, runner):
        harness = EvaluationHarness(runner=runner)

        assert harness.sandbox is runner.sandbox

    def test_agents_are_absent_from_the_evaluation_path(self):
        """Agents must not execute code; evaluation calls the sandbox explicitly."""
        import inspect

        import devagent.evaluation.harness as module

        source = inspect.getsource(module)

        assert "build_agent" not in source
        assert "LLMGateway" not in source

    def test_no_agent_module_can_reach_the_sandbox(self):
        """Execution concerns stay out of agent code, structurally."""
        import pathlib

        import devagent.agents as agents

        for path in pathlib.Path(agents.__file__).parent.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "devagent.execution" not in text, path.name
            assert "subprocess" not in text, path.name
