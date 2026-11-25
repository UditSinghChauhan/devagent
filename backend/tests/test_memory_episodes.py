"""Episode construction: deterministic, typed, and free of evaluator material."""

from __future__ import annotations

import pytest

from devagent.evaluation.leakage import LeakageError, build_episode
from devagent.memory.episodes import (
    KNOWN_EXCEPTIONS,
    classify_error,
    episode_document,
    episode_from_debugging,
    episode_from_generation,
    summarise_action,
    summarise_input,
    summarise_outcome,
)
from devagent.schemas import (
    AgentRole,
    DebuggingEvaluation,
    Episode,
    EpisodeSplit,
    ExecutionFailureKind,
    ExecutionResult,
    ExecutionStatus,
    GeneratedArtifact,
    GenerationEvaluation,
    TaskType,
    TestCaseResult,
    TestRunResult,
    TestStatus,
)


def make_execution(**overrides) -> ExecutionResult:
    fields = {
        "execution_id": "exec-1",
        "status": ExecutionStatus.SUCCESS,
        "run_id": "run-1",
        "exit_code": 0,
        "duration_ms": 120.0,
    }
    fields.update(overrides)
    return ExecutionResult(**fields)


def make_run(**overrides) -> TestRunResult:
    fields = {
        "execution": make_execution(),
        "test_status": TestStatus.PASSED,
        "passed": 2,
        "collected": 2,
    }
    fields.update(overrides)
    return TestRunResult(**fields)


def make_generation(**overrides) -> GenerationEvaluation:
    fields = {
        "evaluation_id": "eval-1",
        "task_id": "task-total-above",
        "task_success": True,
        "test_passed": 2,
        "test_collected": 2,
        "test_status": TestStatus.PASSED,
        "test_run": make_run(),
    }
    fields.update(overrides)
    return GenerationEvaluation(**fields)


class TestSchema:
    def test_an_episode_carries_the_research_fields(self):
        episode = Episode(
            episode_id="ep-1",
            run_id="run-1",
            role=AgentRole.DEBUGGER,
            task_id="task-1",
            task_type=TaskType.DEBUGGING,
            task_family_id="fam-1",
            input_summary="a failing boundary check",
            action_summary="rewrote the comparison",
            outcome_summary="tests passed",
            error_class="assertion_error",
            source_artifact_hash="sha256:abc",
            embedding_model="all-MiniLM-L6-v2",
            embedding_dim=384,
            prompt_version="v1",
            model_snapshot="gemini-3.8-flash",
        )

        assert episode.task_family_id == "fam-1"
        assert episode.split is EpisodeSplit.WARMUP
        assert episode.embedding_dim == 384

    def test_family_falls_back_to_the_task(self):
        episode = Episode(
            episode_id="ep", run_id="r", role=AgentRole.CODE_GENERATOR, task_id="task-9"
        )

        assert episode.family == "task-9"

    def test_json_round_trip_preserves_everything(self, sample_episodes):
        original = sample_episodes[0]

        restored = Episode.model_validate_json(original.model_dump_json())

        assert restored == original

    def test_unknown_fields_are_refused(self):
        with pytest.raises(Exception):
            Episode(
                episode_id="ep",
                run_id="r",
                role=AgentRole.DEBUGGER,
                task_id="t",
                secret_answer="42",
            )

    def test_there_is_no_field_for_a_reference_solution(self):
        # The type is the first line of defence: an answer key has nowhere to go.
        assert "reference_solution" not in Episode.model_fields
        assert "hidden_tests" not in Episode.model_fields
        assert "expected_labels" not in Episode.model_fields


class TestDeterminism:
    def test_the_same_attempt_produces_the_same_hash(self, sample_task):
        first = episode_from_generation(
            sample_task, make_generation(), run_id="run-a"
        )
        second = episode_from_generation(
            sample_task, make_generation(), run_id="run-b"
        )

        assert first.episode_hash == second.episode_hash

    def test_the_episode_id_is_derived_from_the_content(self, sample_task):
        first = episode_from_generation(sample_task, make_generation(), run_id="run-a")
        second = episode_from_generation(sample_task, make_generation(), run_id="run-b")

        assert first.episode_id == second.episode_id
        assert first.episode_id.startswith("ep_")

    def test_a_different_outcome_produces_a_different_hash(self, sample_task):
        passed = episode_from_generation(sample_task, make_generation(), run_id="r")
        failed = episode_from_generation(
            sample_task,
            make_generation(
                task_success=False,
                test_status=TestStatus.FAILED,
                test_run=make_run(test_status=TestStatus.FAILED, passed=1, failed=1),
            ),
            run_id="r",
        )

        assert passed.episode_hash != failed.episode_hash

    def test_the_hash_ignores_the_identifier_and_the_clock(self, sample_episodes):
        episode = sample_episodes[0]

        renamed = episode.model_copy(update={"episode_id": "something-else"})

        assert renamed.episode_hash == episode.episode_hash

    def test_no_model_is_asked_to_summarise(self, sample_task):
        # Episode construction must not touch the gateway. Nothing here is
        # given one, so a call would fail loudly rather than silently cost.
        episode = episode_from_generation(sample_task, make_generation(), run_id="r")

        assert episode.input_summary
        assert episode.outcome_summary

    def test_the_document_layout_is_stable(self, sample_episodes):
        document = episode_document(sample_episodes[0])

        assert document.splitlines()[0].startswith("role: ")
        assert "action: " in document
        assert document == episode_document(sample_episodes[0])


class TestSummaries:
    def test_input_summary_uses_public_material_only(self, sample_task):
        summary = summarise_input(sample_task)

        assert sample_task.public.title in summary
        assert "total = total + item" not in summary

    def test_action_summary_records_shape_not_source(self, correct_artifact):
        summary = summarise_action(
            role=AgentRole.CODE_GENERATOR, artifact=correct_artifact
        )

        assert "solution.py" in summary
        assert "def total_above" not in summary

    def test_outcome_summary_records_counts_not_output(self):
        summary = summarise_outcome(make_run(passed=3, collected=4, failed=1))

        assert "3 passed" in summary
        assert "1 failed" in summary

    def test_outcome_summary_handles_a_run_that_never_happened(self):
        assert summarise_outcome(None) == "not executed"

    def test_summaries_are_clipped(self, sample_task):
        summary = summarise_input(sample_task, max_chars=20)

        assert len(summary) <= 20


class TestErrorClassification:
    def test_a_passing_run_has_no_error_class(self):
        assert classify_error(make_run()) == "none"

    def test_a_timeout_is_classified_from_the_sandbox_verdict(self):
        run = make_run(
            test_status=TestStatus.TIMEOUT,
            execution=make_execution(
                status=ExecutionStatus.TIMEOUT,
                failure_kind=ExecutionFailureKind.TIMEOUT,
                timed_out=True,
            ),
        )

        assert classify_error(run) == "timeout"

    def test_a_known_exception_name_is_lifted_from_the_message(self):
        run = make_run(
            test_status=TestStatus.FAILED,
            passed=0,
            failed=1,
            execution=make_execution(
                status=ExecutionStatus.FAILURE,
                failure_kind=ExecutionFailureKind.TEST_FAILURE,
                exit_code=1,
            ),
            test_cases=[
                TestCaseResult(
                    name="test_x", outcome="failed", message="ZeroDivisionError: division by zero"
                )
            ],
        )

        assert classify_error(run) == "zero_division_error"

    def test_an_unknown_exception_name_is_not_invented(self):
        run = make_run(
            test_status=TestStatus.FAILED,
            passed=0,
            failed=1,
            execution=make_execution(
                status=ExecutionStatus.FAILURE,
                failure_kind=ExecutionFailureKind.TEST_FAILURE,
                exit_code=1,
            ),
            test_cases=[
                TestCaseResult(
                    name="test_x", outcome="failed", message="CustomProjectError: nope"
                )
            ],
        )

        assert classify_error(run) == "test_failure"

    def test_the_allow_list_holds_only_builtin_names(self):
        for name in KNOWN_EXCEPTIONS:
            assert isinstance(getattr(__builtins__, name, None) or eval(name), type)

    def test_no_run_is_reported_as_not_run(self):
        assert classify_error(None) == "not_run"


class TestBuildersRefuseEvaluatorMaterial:
    def test_a_reference_solution_in_a_summary_raises(self, sample_task):
        with pytest.raises(LeakageError):
            build_episode(
                sample_task,
                role=AgentRole.CODE_GENERATOR,
                run_id="r",
                prompt="",
                response="",
                input_summary=sample_task.evaluation.reference_solution,
            )

    def test_a_hidden_test_in_an_action_summary_raises(self, sample_task):
        with pytest.raises(LeakageError):
            build_episode(
                sample_task,
                role=AgentRole.DEBUGGER,
                run_id="r",
                prompt="",
                response="",
                action_summary=sample_task.evaluation.hidden_tests[0].source,
            )

    def test_generation_episodes_drop_captured_output(self, sample_task):
        noisy = make_run(
            execution=make_execution(
                stdout="assert total_above([10, 11], 10) == 11",
                stderr="E   AssertionError",
            )
        )

        episode = episode_from_generation(
            sample_task, make_generation(test_run=noisy), run_id="r"
        )

        assert episode.execution is not None
        assert episode.execution.stdout == ""
        assert episode.execution.stderr == ""
        assert episode.execution.metadata["output_redacted"] is True


class TestDebuggingEpisodes:
    def test_a_repair_episode_records_the_mutation(self, sample_task):
        evaluation = DebuggingEvaluation(
            evaluation_id="eval-d",
            task_id="task-total-above",
            mutation_id="mut_arith_001_abcdef12",
            before_fix_passed=False,
            after_fix_passed=True,
            fixed_successfully=True,
            after_run=make_run(),
        )

        episode = episode_from_debugging(sample_task, evaluation, run_id="r")

        assert episode.role is AgentRole.DEBUGGER
        assert episode.task_type is TaskType.DEBUGGING
        assert episode.success is True
        assert "mutation:mut_arith_001_abcdef12" in episode.tags

    def test_an_unrepaired_defect_is_recorded_as_a_failure(self, sample_task):
        evaluation = DebuggingEvaluation(
            evaluation_id="eval-d",
            task_id="task-total-above",
            before_fix_passed=False,
            after_fix_passed=False,
            fixed_successfully=False,
            after_run=make_run(test_status=TestStatus.FAILED, passed=1, failed=1),
        )

        episode = episode_from_debugging(sample_task, evaluation, run_id="r")

        assert episode.success is False
        assert "did not fix" in episode.action_summary
