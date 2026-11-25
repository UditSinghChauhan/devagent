"""Deterministic role routing."""

from __future__ import annotations

import pytest

from devagent.agents.router import (
    ROLE_TO_TASK_TYPE,
    TASK_TYPE_TO_ROLE,
    Router,
    RoutingDecision,
    UnknownTaskTypeError,
    role_for_task_type,
)
from devagent.schemas import AgentRole, TaskItem, TaskType


def task(**overrides) -> TaskItem:
    fields = {"task_id": "t1", "title": "Implement a helper", "description": ""}
    fields.update(overrides)
    return TaskItem(**fields)


@pytest.fixture
def router() -> Router:
    return Router()


class TestMapping:
    def test_every_task_type_maps_to_a_role(self):
        assert set(TASK_TYPE_TO_ROLE) == set(TaskType)

    def test_every_role_maps_back_to_a_task_type(self):
        assert set(ROLE_TO_TASK_TYPE) == set(AgentRole)

    def test_the_mapping_is_one_to_one(self):
        assert len(set(TASK_TYPE_TO_ROLE.values())) == len(TASK_TYPE_TO_ROLE)


class TestExplicitDeclaration:
    @pytest.mark.parametrize("declared", list(TaskType))
    def test_explicit_task_type_is_authoritative(self, router, declared):
        decision = router.route(task(task_type=declared))

        assert decision.task_type is declared
        assert decision.role is TASK_TYPE_TO_ROLE[declared]
        assert decision.rule == "explicit_task_type"

    def test_explicit_type_beats_contradicting_prose(self, router):
        declared = task(
            title="Fix the broken parser, it raises a TypeError",
            task_type=TaskType.CODE_GENERATION,
        )

        decision = router.route(declared, source_code="x", failure_output="TypeError")

        assert decision.role is AgentRole.CODE_GENERATOR
        assert decision.rule == "explicit_task_type"


class TestTagRouting:
    @pytest.mark.parametrize(
        ("tag", "expected"),
        [
            ("debug", TaskType.DEBUGGING),
            ("bugfix", TaskType.DEBUGGING),
            ("repair", TaskType.DEBUGGING),
            ("tests", TaskType.TEST_GENERATION),
            ("test-generation", TaskType.TEST_GENERATION),
            ("codegen", TaskType.CODE_GENERATION),
        ],
    )
    def test_tags_route(self, router, tag, expected):
        decision = router.route(task(tags=[tag]))

        assert decision.task_type is expected
        assert decision.rule == "tag_match"

    def test_tag_matching_is_case_insensitive(self, router):
        assert router.route(task(tags=["DEBUG"])).task_type is TaskType.DEBUGGING

    def test_unknown_tags_are_ignored(self, router):
        decision = router.route(task(tags=["urgent", "backend"]))

        assert decision.rule == "default"

    def test_first_matching_tag_wins(self, router):
        decision = router.route(task(tags=["unknown", "debug", "tests"]))

        assert decision.task_type is TaskType.DEBUGGING


class TestFailureEvidence:
    def test_code_plus_failure_output_routes_to_the_debugger(self, router):
        decision = router.route(
            task(title="Sum a list"),
            source_code="def total(xs): return 0",
            failure_output="AssertionError: 0 != 6",
        )

        assert decision.role is AgentRole.DEBUGGER
        assert decision.rule == "failure_evidence"

    def test_code_plus_failing_test_routes_to_the_debugger(self, router):
        decision = router.route(
            task(title="Sum a list"),
            source_code="def total(xs): return 0",
            failing_test="def test_total(): assert total([1,2,3]) == 6",
        )

        assert decision.role is AgentRole.DEBUGGER

    def test_code_alone_is_not_a_repair_job(self, router):
        decision = router.route(task(title="Extend this module"), source_code="x = 1")

        assert decision.role is AgentRole.CODE_GENERATOR

    def test_failure_output_alone_is_not_a_repair_job(self, router):
        decision = router.route(task(title="Build a parser"), failure_output="")

        assert decision.role is AgentRole.CODE_GENERATOR

    def test_whitespace_evidence_does_not_count(self, router):
        decision = router.route(
            task(title="Build a parser"), source_code="   ", failure_output="  \n "
        )

        assert decision.role is AgentRole.CODE_GENERATOR


class TestTextSignals:
    @pytest.mark.parametrize(
        "title",
        [
            "Write unit tests for the parser",
            "Add tests covering the edge cases",
            "Generate a test suite for utils.py",
            "Create integration tests",
        ],
    )
    def test_test_requests_route_to_test_generation(self, router, title):
        decision = router.route(task(title=title))

        assert decision.task_type is TaskType.TEST_GENERATION
        assert decision.rule == "text_signal_tests"

    def test_test_signal_outranks_debug_signal(self, router):
        decision = router.route(task(title="Write tests that reproduce the bug"))

        assert decision.task_type is TaskType.TEST_GENERATION

    @pytest.mark.parametrize(
        "title",
        [
            "Fix the failing sort function",
            "Debug the traceback in loader.py",
            "Repair the regression in the parser",
            "Resolve the exception thrown on empty input",
        ],
    )
    def test_debug_prose_with_material_routes_to_the_debugger(self, router, title):
        decision = router.route(task(title=title), source_code="def f(): pass")

        assert decision.role is AgentRole.DEBUGGER
        assert decision.rule == "text_signal_debug"

    def test_debug_prose_without_material_falls_back_to_generation(self, router):
        """There is nothing to repair, so this is a fresh build."""
        decision = router.route(task(title="Fix the broken sort function"))

        assert decision.role is AgentRole.CODE_GENERATOR
        assert decision.rule == "debug_text_without_material"

    def test_description_is_searched_as_well_as_the_title(self, router):
        decision = router.route(
            task(title="Task 12", description="Please write unit tests for the module")
        )

        assert decision.task_type is TaskType.TEST_GENERATION

    def test_retesting_does_not_trigger_the_test_signal(self, router):
        """Word boundaries: 'retesting' is not a request to write tests."""
        decision = router.route(task(title="Speed up retesting of the pipeline"))

        assert decision.task_type is not TaskType.TEST_GENERATION


class TestDefaults:
    def test_plain_task_defaults_to_code_generation(self, router):
        decision = router.route(task(title="Implement a binary search"))

        assert decision.role is AgentRole.CODE_GENERATOR
        assert decision.rule == "default"

    def test_the_default_is_configurable(self):
        router = Router(default_task_type=TaskType.TEST_GENERATION)

        assert router.route(task()).task_type is TaskType.TEST_GENERATION


class TestDeterminism:
    @pytest.mark.parametrize(
        "case",
        [
            {"task": task(title="Implement quicksort")},
            {"task": task(title="Fix the crash"), "source_code": "x = 1", "failure_output": "boom"},
            {"task": task(tags=["debug"])},
            {"task": task(task_type=TaskType.TEST_GENERATION)},
            {"task": task(title="Write tests for utils")},
        ],
    )
    def test_repeated_routing_is_identical(self, router, case):
        payload = {k: v for k, v in case.items() if k != "task"}

        first = router.route(case["task"], **payload)
        second = router.route(case["task"], **payload)

        assert first == second

    def test_routing_makes_no_model_call(self, router):
        """The router is pure logic: it holds no gateway and calls nothing."""
        assert not hasattr(router, "gateway")

        decision = router.route(task(title="anything at all"))

        assert isinstance(decision, RoutingDecision)


class TestAuditability:
    def test_every_decision_names_its_rule_and_reason(self, router):
        for case in (
            task(task_type=TaskType.DEBUGGING),
            task(tags=["tests"]),
            task(title="Write unit tests"),
            task(title="Implement a stack"),
        ):
            decision = router.route(case)

            assert decision.rule
            assert decision.reason

    def test_metadata_is_flat_and_serialisable(self, router):
        metadata = router.route(task(tags=["debug"])).as_metadata()

        assert metadata["routed_role"] == "debugger"
        assert metadata["routed_task_type"] == "debugging"
        assert metadata["routing_rule"] == "tag_match"
        assert all(isinstance(value, str) for value in metadata.values())


class TestUnknownTaskType:
    """Section 6: an unroutable task type fails loudly.

    Defaulting would file the result under a role that never ran it, and role
    is the label the whole study is organised by.
    """

    def test_a_known_task_type_resolves_to_its_role(self):
        assert role_for_task_type(TaskType.DEBUGGING) is AgentRole.DEBUGGER

    def test_the_string_form_of_a_real_task_type_is_accepted(self):
        """TaskType is a str enum, so its wire value routes identically."""
        assert role_for_task_type("debugging") is AgentRole.DEBUGGER

    @pytest.mark.parametrize("bogus", ["nonsense", "", 42, None, object(), ["debugging"]])
    def test_an_unrecognised_value_raises_a_clear_error(self, bogus):
        with pytest.raises(UnknownTaskTypeError):
            role_for_task_type(bogus)

    def test_the_error_names_what_is_routable(self):
        with pytest.raises(UnknownTaskTypeError) as excinfo:
            role_for_task_type("bogus")

        message = str(excinfo.value)
        assert "code_generation" in message and "debugging" in message

    def test_an_unroutable_type_added_to_the_enum_is_caught(self, monkeypatch):
        """Guards the real risk: a new TaskType member with no role mapping."""
        monkeypatch.delitem(TASK_TYPE_TO_ROLE, TaskType.TEST_GENERATION)

        with pytest.raises(UnknownTaskTypeError, match="test_generation"):
            role_for_task_type(TaskType.TEST_GENERATION)

    def test_routing_an_unmappable_type_raises_rather_than_defaulting(self, monkeypatch):
        monkeypatch.delitem(TASK_TYPE_TO_ROLE, TaskType.DEBUGGING)
        router = Router()

        with pytest.raises(UnknownTaskTypeError):
            router.route(task(task_type=TaskType.DEBUGGING))

    def test_a_misconfigured_default_fails_at_construction_not_mid_run(self):
        """A bad default must not lie dormant until the first unclassified task."""
        with pytest.raises(UnknownTaskTypeError):
            Router(default_task_type="not_a_task_type")

    def test_the_error_is_a_valueerror_so_callers_can_catch_it_broadly(self):
        assert issubclass(UnknownTaskTypeError, ValueError)
