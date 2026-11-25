"""Tests for the separation of public task material from evaluator-only material.

This is the research-critical boundary. If a reference solution or a hidden
test can reach a prompt -- or a stored episode that a later milestone retrieves
into a prompt -- then the retrieval-scope comparison measures recall of the
answer key instead of the effect of retrieval, and the study is void.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from devagent.evaluation.leakage import (
    LeakageError,
    assert_no_leakage,
    build_agent_request,
    build_episode,
    find_leaks,
    protected_fragments,
    public_texts,
    redacted_execution,
)
from devagent.schemas import (
    AgentRole,
    EvaluationOnlyMaterial,
    EvaluationTask,
    ExecutionResult,
    ExecutionStatus,
    PublicTaskMaterial,
    TestArtifact,
    TestVisibility,
)

RUN_ID = "run_20260907T120000000000Z_a1b2c3d4"


class TestTypeLevelSeparation:
    def test_public_material_cannot_hold_a_hidden_test(self):
        hidden = TestArtifact(
            test_id="h", filename="test_hidden.py", source="x", visibility=TestVisibility.HIDDEN
        )

        with pytest.raises(ValidationError, match="evaluation-only"):
            PublicTaskMaterial(task_id="t", title="T", visible_tests=[hidden])

    def test_evaluation_material_cannot_hold_a_visible_test(self):
        visible = TestArtifact(
            test_id="v", filename="test_v.py", source="x", visibility=TestVisibility.PUBLIC
        )

        with pytest.raises(ValidationError, match="HIDDEN"):
            EvaluationOnlyMaterial(task_id="t", hidden_tests=[visible])

    def test_public_material_has_no_field_for_an_answer(self):
        forbidden = {"reference_solution", "hidden_tests", "expected_outputs", "expected_labels"}

        assert not forbidden & set(PublicTaskMaterial.model_fields)

    def test_the_two_halves_must_describe_the_same_task(self, sample_task):
        with pytest.raises(ValidationError, match="same task_id"):
            EvaluationTask(
                task_id="other",
                public=sample_task.public,
                evaluation=sample_task.evaluation,
            )

    def test_evaluation_material_redacts_its_repr(self, sample_task):
        rendered = repr(sample_task.evaluation)

        assert "<redacted>" in rendered
        assert "total_above" not in rendered

    def test_emptiness_is_reported(self):
        assert EvaluationOnlyMaterial(task_id="t").is_empty is True


class TestPublicView:
    def test_the_task_item_carries_the_problem_statement(self, sample_task):
        item = sample_task.to_task_item()

        assert sample_task.public.problem_statement in item.description

    def test_the_task_item_carries_the_visible_test(self, sample_task):
        item = sample_task.to_task_item()

        assert "test_sums_values_above_the_threshold" in item.description

    def test_the_task_item_carries_no_hidden_test(self, sample_task):
        item = sample_task.to_task_item()

        assert "test_boundary_is_exclusive" not in item.description
        assert "test_empty_input" not in item.description

    def test_the_task_item_carries_no_reference_solution(self, sample_task):
        dumped = sample_task.to_task_item().model_dump_json()

        assert "total = total + item" not in dumped

    def test_the_public_payload_excludes_evaluator_material(self, sample_task):
        payload = str(sample_task.public_payload())

        assert "reference_solution" not in payload
        assert "test_boundary_is_exclusive" not in payload
        assert "aggregation" not in payload


class TestScanner:
    def test_protected_fragments_cover_every_evaluator_field(self, sample_task):
        fragments = " ".join(protected_fragments(sample_task.evaluation))

        assert "total = total + item" in fragments
        assert "test_boundary_is_exclusive" in fragments
        assert "discriminating" in fragments

    def test_a_clean_text_has_no_leaks(self, sample_task):
        assert find_leaks(["Write a function."], sample_task.evaluation) == []

    def test_a_pasted_reference_solution_is_found(self, sample_task):
        leaks = find_leaks(
            [sample_task.evaluation.reference_solution], sample_task.evaluation
        )

        assert leaks

    def test_a_single_hidden_assertion_is_found(self, sample_task):
        leaks = find_leaks(
            ["Here is a hint: assert total_above([10, 11], 10) == 11"],
            sample_task.evaluation,
        )

        assert leaks

    def test_reindented_copies_are_still_found(self, sample_task):
        reindented = "        " + sample_task.evaluation.reference_solution.replace(
            "\n", "\n        "
        )

        assert find_leaks([reindented], sample_task.evaluation)

    def test_shared_boilerplate_is_not_a_leak(self, sample_task):
        """The import line appears in the visible test too; flagging it is noise."""
        leaks = find_leaks(
            ["from solution import total_above"],
            sample_task.evaluation,
            allowed=public_texts(sample_task),
        )

        assert leaks == []

    def test_short_fragments_are_not_scanned_for(self):
        material = EvaluationOnlyMaterial(task_id="t", reference_solution="pass")

        assert find_leaks(["pass"], material) == []

    def test_assert_no_leakage_raises_with_a_location(self, sample_task):
        with pytest.raises(LeakageError, match="a prompt") as excinfo:
            assert_no_leakage(
                [sample_task.evaluation.reference_solution],
                sample_task.evaluation,
                where="a prompt",
            )

        assert excinfo.value.fragments


class TestAgentRequestConstruction:
    def test_a_clean_request_is_built(self, sample_task):
        request = build_agent_request(
            sample_task, role=AgentRole.CODE_GENERATOR, run_id=RUN_ID
        )

        assert request.role is AgentRole.CODE_GENERATOR
        assert request.task.task_id == sample_task.task_id

    def test_no_evaluator_material_survives_serialisation(self, sample_task):
        request = build_agent_request(
            sample_task, role=AgentRole.CODE_GENERATOR, run_id=RUN_ID
        )
        dumped = request.model_dump_json()

        assert "test_boundary_is_exclusive" not in dumped
        assert "total = total + item" not in dumped
        assert "discriminating" not in dumped

    def test_a_reference_solution_in_the_context_is_refused(self, sample_task):
        with pytest.raises(LeakageError, match="an agent request"):
            build_agent_request(
                sample_task,
                role=AgentRole.CODE_GENERATOR,
                run_id=RUN_ID,
                context=[sample_task.evaluation.reference_solution],
            )

    def test_a_hidden_test_in_the_context_is_refused(self, sample_task):
        hidden_source = sample_task.evaluation.hidden_tests[0].source

        with pytest.raises(LeakageError):
            build_agent_request(
                sample_task,
                role=AgentRole.DEBUGGER,
                run_id=RUN_ID,
                context=[f"Previously: {hidden_source}"],
            )

    def test_a_hidden_test_smuggled_as_a_failing_test_is_refused(self, sample_task):
        with pytest.raises(LeakageError):
            build_agent_request(
                sample_task,
                role=AgentRole.DEBUGGER,
                run_id=RUN_ID,
                failing_test=sample_task.evaluation.hidden_tests[0].source,
            )

    def test_an_expected_label_in_the_instruction_is_refused(self):
        public = PublicTaskMaterial(task_id="t", title="T", problem_statement="Do it.")
        evaluation = EvaluationOnlyMaterial(
            task_id="t", expected_labels={"answer": "the expected classification label"}
        )
        task = EvaluationTask(task_id="t", public=public, evaluation=evaluation)

        with pytest.raises(LeakageError):
            build_agent_request(
                task,
                role=AgentRole.CODE_GENERATOR,
                run_id=RUN_ID,
                instruction="Hint: the expected classification label",
            )

    def test_ordinary_retrieved_context_is_allowed(self, sample_task):
        request = build_agent_request(
            sample_task,
            role=AgentRole.CODE_GENERATOR,
            run_id=RUN_ID,
            context=["A previous task used a running total."],
        )

        assert request.has_memory_context is True


class TestEpisodeConstruction:
    def test_a_clean_episode_is_built(self, sample_task):
        episode = build_episode(
            sample_task,
            role=AgentRole.CODE_GENERATOR,
            run_id=RUN_ID,
            prompt="Write total_above.",
            response="def total_above(...): ...",
        )

        assert episode.task_id == sample_task.task_id
        assert episode.metadata["task_material"] == "public_only"

    def test_a_reference_solution_cannot_be_stored(self, sample_task):
        with pytest.raises(LeakageError, match="an episode payload"):
            build_episode(
                sample_task,
                role=AgentRole.CODE_GENERATOR,
                run_id=RUN_ID,
                prompt="Write it.",
                response=sample_task.evaluation.reference_solution,
            )

    def test_a_hidden_test_cannot_be_stored_in_the_prompt(self, sample_task):
        with pytest.raises(LeakageError):
            build_episode(
                sample_task,
                role=AgentRole.DEBUGGER,
                run_id=RUN_ID,
                prompt=sample_task.evaluation.hidden_tests[0].source,
                response="fixed",
            )

    def test_captured_output_is_dropped_from_a_stored_episode(self, sample_task):
        """A traceback from a hidden test quotes that test verbatim."""
        execution = ExecutionResult(
            execution_id="e",
            status=ExecutionStatus.FAILURE,
            exit_code=1,
            stdout="assert total_above([10, 11], 10) == 11\nE  AssertionError",
            stderr="test_boundary_is_exclusive failed",
        )

        episode = build_episode(
            sample_task,
            role=AgentRole.DEBUGGER,
            run_id=RUN_ID,
            prompt="Fix it.",
            response="done",
            execution=execution,
        )

        assert episode.execution.stdout == ""
        assert episode.execution.stderr == ""
        assert episode.execution.metadata["output_redacted"] is True
        assert "test_boundary_is_exclusive" not in episode.model_dump_json()

    def test_redaction_keeps_the_facts(self):
        execution = ExecutionResult(
            execution_id="e",
            status=ExecutionStatus.FAILURE,
            exit_code=2,
            duration_ms=44.0,
            stdout="secret",
        )

        redacted = redacted_execution(execution)

        assert redacted.exit_code == 2
        assert redacted.duration_ms == 44.0
        assert redacted.status is ExecutionStatus.FAILURE
        assert redacted.stdout == ""


class TestApiSurface:
    def test_no_prompt_builder_accepts_evaluator_material_directly(self):
        """The only route into a prompt takes the whole task, and reads its public half."""
        import typing

        hints = typing.get_type_hints(build_agent_request)

        assert EvaluationOnlyMaterial not in hints.values()
        assert hints["task"] is EvaluationTask
