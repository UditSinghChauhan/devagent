"""The pre-specified difficulty protocol, and the task set screened by it."""

from __future__ import annotations

import pytest

from devagent.experiment.difficulty import (
    DIFFICULTY_PROTOCOL_VERSION,
    MIN_BRANCH_POINTS,
    MIN_DEFINITIONS,
    MIN_HIDDEN_CASES,
    MIN_REFERENCE_LINES,
    analyse_source,
    assess_code_generation,
    describe_criteria,
)
from devagent.experiment.pilot_tasks_v2 import (
    MANIFEST_VERSION_V2,
    PROBLEMS_V2,
    problems_for_v2,
)

TRIVIAL = "def add(a, b):\n    return a + b\n"

SUBSTANTIAL = (
    "def _check(value):\n"
    "    if value < 0:\n"
    "        raise ValueError('negative')\n"
    "    return value\n"
    "\n"
    "\n"
    "def tally(items, limit):\n"
    "    counts = {}\n"
    "    for item in items:\n"
    "        _check(item)\n"
    "        if item > limit or item == limit:\n"
    "            counts[item] = counts.get(item, 0) + 1\n"
    "    for key in list(counts):\n"
    "        if counts[key] == 0:\n"
    "            del counts[key]\n"
    "    return counts\n"
)


def screen(reference, *, hidden=4, boundary=1, error=1):
    return assess_code_generation(
        problem_id="p",
        kind="code_generation",
        reference=reference,
        hidden_cases=[None] * hidden,
        boundary_cases=boundary,
        error_cases=error,
    )


class TestShapeAnalysis:
    def test_it_counts_definitions_and_lines(self):
        shape = analyse_source(SUBSTANTIAL)

        assert shape.definitions == 2
        assert shape.lines >= MIN_REFERENCE_LINES

    def test_it_finds_calls_between_definitions(self):
        assert analyse_source(SUBSTANTIAL).internal_calls == ("_check",)

    def test_it_counts_branch_points_including_boolean_operators(self):
        assert analyse_source(SUBSTANTIAL).branch_points >= MIN_BRANCH_POINTS

    def test_it_sees_a_dict_literal(self):
        assert analyse_source(SUBSTANTIAL).uses_dict is True

    def test_it_sees_constructor_calls_not_only_literals(self):
        # The v1.1 correction: `set()` is a set as much as `{1, 2}` is.
        shape = analyse_source("def f():\n    seen = set()\n    return seen\n")

        assert shape.uses_set is True

    def test_it_sees_a_class_as_a_data_structure(self):
        shape = analyse_source("class Box:\n    def get(self):\n        return 1\n")

        assert shape.has_data_structure is True

    def test_it_notices_raising(self):
        assert analyse_source(SUBSTANTIAL).raises is True

    def test_a_class_of_several_methods_counts_as_interaction(self):
        shape = analyse_source(
            "class Box:\n"
            "    def put(self):\n        return 1\n"
            "    def get(self):\n        return 2\n"
        )

        assert shape.has_interaction is True


class TestCriteria:
    def test_a_trivial_one_liner_is_rejected(self):
        report = screen(TRIVIAL)

        assert report.qualifies is False
        assert "substantial_implementation" in report.failures

    def test_a_substantial_program_qualifies(self):
        assert screen(SUBSTANTIAL).qualifies is True

    def test_too_few_evaluator_cases_is_rejected(self):
        report = screen(SUBSTANTIAL, hidden=MIN_HIDDEN_CASES - 1)

        assert "evaluator_cases" in report.failures

    def test_no_boundary_case_is_rejected(self):
        assert "evaluator_cases" in screen(SUBSTANTIAL, boundary=0).failures

    def test_no_invalid_input_case_is_rejected(self):
        assert "evaluator_cases" in screen(SUBSTANTIAL, error=0).failures

    def test_a_program_without_validation_is_rejected(self):
        reference = (
            "def helper(x):\n    return x + 1\n\n\n"
            "def run(items):\n"
            "    out = {}\n"
            "    for item in items:\n"
            "        if item > 0 or item < -5:\n"
            "            out[item] = helper(item)\n"
            "        elif item == 0:\n"
            "            out[item] = 0\n"
            "    for key in list(out):\n"
            "        if out[key] is None:\n"
            "            del out[key]\n"
            "    return out\n"
        )

        assert "validates_input" in screen(reference).failures

    def test_a_single_definition_is_rejected(self):
        reference = (
            "def run(items):\n"
            "    counts = {}\n"
            "    for item in items:\n"
            "        if item < 0:\n"
            "            raise ValueError('bad')\n"
            "        if item in counts or item == 0:\n"
            "            counts[item] = counts.get(item, 0) + 1\n"
            "        else:\n"
            "            counts[item] = 1\n"
            "    while len(counts) > 100:\n"
            "        counts.popitem()\n"
            "    return counts\n"
        )

        assert "interacting_definitions" in screen(reference).failures

    def test_the_report_serialises_as_evidence(self):
        metadata = screen(SUBSTANTIAL).as_metadata()

        assert metadata["protocol"] == DIFFICULTY_PROTOCOL_VERSION
        assert metadata["qualifies"] is True
        assert metadata["shape"]["branch_points"] >= MIN_BRANCH_POINTS
        assert metadata["criteria"]["data_structure"] is True

    def test_the_protocol_is_versioned_and_describable(self):
        described = describe_criteria()

        assert described["protocol"] == DIFFICULTY_PROTOCOL_VERSION
        assert described["outcome_blind"] is True
        assert "model outcomes" in described["explicitly_excluded"]

    def test_the_protocol_excludes_model_outcomes(self):
        import inspect

        import devagent.experiment.difficulty as module

        source = inspect.getsource(module)

        # Nothing in the screen may consult a result, a score or a completion.
        for forbidden in ("ItemResult", "success_rate", "LLMGateway", "AgentResponse"):
            assert forbidden not in source


class TestTheScreenedTaskSet:
    def test_the_set_is_versioned_separately_from_pilot_01(self):
        from devagent.experiment.pilot_tasks import MANIFEST_VERSION

        assert MANIFEST_VERSION_V2 != MANIFEST_VERSION

    def test_it_holds_twenty_four_held_out_items(self):
        assert len(problems_for_v2(split="evaluation")) == 24

    def test_the_two_task_types_are_balanced(self):
        assert len(problems_for_v2(split="evaluation", kind="code_generation")) == 12
        assert len(problems_for_v2(split="evaluation", kind="debugging")) == 12

    def test_warm_up_is_separate(self):
        evaluation = {p.problem_id for p in problems_for_v2(split="evaluation")}
        warmup = {p.problem_id for p in problems_for_v2(split="warmup")}

        assert evaluation & warmup == set()
        assert len(warmup) == 12

    def test_every_problem_passes_the_screen(self):
        for problem in PROBLEMS_V2:
            report = assess_code_generation(
                problem_id=problem.problem_id,
                kind=problem.kind,
                reference=problem.reference,
                hidden_cases=problem.hidden_cases,
                boundary_cases=problem.boundary_case_count,
                error_cases=problem.error_case_count,
            )

            assert report.qualifies, (problem.problem_id, report.failures)

    def test_ids_are_unique(self):
        ids = [p.problem_id for p in PROBLEMS_V2]

        assert len(set(ids)) == len(ids)

    def test_no_identifier_collides_with_pilot_01(self):
        from devagent.experiment.pilot_tasks import PROBLEMS

        assert {p.problem_id for p in PROBLEMS} & {
            p.problem_id for p in PROBLEMS_V2
        } == set()

    def test_families_are_shared_between_the_splits(self):
        evaluation = {p.family for p in problems_for_v2(split="evaluation")}
        warmup = {p.family for p in problems_for_v2(split="warmup")}

        assert evaluation == warmup

    def test_every_problem_declares_boundary_and_error_cases(self):
        for problem in PROBLEMS_V2:
            assert problem.boundary_case_count >= 1, problem.problem_id
            assert problem.error_case_count >= 1, problem.problem_id

    def test_error_cases_render_as_pytest_raises(self):
        problem = problems_for_v2(split="evaluation")[0]

        assert "pytest.raises" in problem.hidden_test()
        assert problem.hidden_test().startswith("import pytest")

    def test_rendering_is_deterministic(self):
        problem = problems_for_v2(split="evaluation")[0]

        assert problem.hidden_test() == problem.hidden_test()
