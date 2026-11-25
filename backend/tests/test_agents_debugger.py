"""DebuggerAgent: prompt construction and role-specific behaviour."""

from __future__ import annotations

import pytest

from devagent.agents import DebuggerAgent
from devagent.llm.gateway import LLMGateway
from devagent.schemas import AgentRole, TaskItem, TaskType

from fakes import FakeProvider

FIXED = "```python\ndef total(xs):\n    return sum(xs)\n```"
BUGGY = "def total(xs):\n    return 0"
FAILING_TEST = "def test_total():\n    assert total([1, 2, 3]) == 6"
FAILURE = "AssertionError: assert 0 == 6"


def task(**overrides) -> TaskItem:
    fields = {
        "task_id": "t9",
        "title": "Sum a list of numbers",
        "description": "total(xs) must return the sum of xs.",
        "language": "python",
    }
    fields.update(overrides)
    return TaskItem(**fields)


@pytest.fixture
def agent(make_settings) -> DebuggerAgent:
    gw = LLMGateway(
        make_settings(), primary=FakeProvider("fake", script=[FIXED] * 4), fallback=None
    )
    return DebuggerAgent(gw)


def repair_request(agent, **overrides):
    fields = {
        "run_id": "r",
        "source_code": BUGGY,
        "failing_test": FAILING_TEST,
        "failure_output": FAILURE,
    }
    fields.update(overrides)
    return agent.build_request(task(), **fields)


class TestIdentity:
    def test_role_and_task_type(self):
        assert DebuggerAgent.role is AgentRole.DEBUGGER
        assert DebuggerAgent.task_type is TaskType.DEBUGGING

    def test_uses_the_debugger_prompt(self, agent):
        assert agent.prompt.prompt_id == "debugger.system"


class TestUserPrompt:
    def test_includes_the_buggy_source_fenced(self, agent):
        prompt = agent.build_user_prompt(repair_request(agent))

        assert "Source code that fails:" in prompt
        assert f"```python\n{BUGGY}\n```" in prompt

    def test_includes_the_failing_test(self, agent):
        prompt = agent.build_user_prompt(repair_request(agent))

        assert "Failing test" in prompt
        assert "assert total([1, 2, 3]) == 6" in prompt

    def test_tells_the_model_not_to_modify_the_test(self, agent):
        prompt = agent.build_user_prompt(repair_request(agent))

        assert "do NOT modify it" in prompt

    def test_includes_the_observed_failure(self, agent):
        prompt = agent.build_user_prompt(repair_request(agent))

        assert "Observed failure:" in prompt
        assert "assert 0 == 6" in prompt

    def test_includes_the_task_specification(self, agent):
        prompt = agent.build_user_prompt(repair_request(agent))

        assert "must return the sum of xs" in prompt

    def test_missing_failure_output_is_stated_not_omitted(self, agent):
        """A silently vanished section changes model behaviour invisibly."""
        prompt = agent.build_user_prompt(repair_request(agent, failure_output=None))

        assert "no failure output was captured" in prompt

    def test_missing_source_is_stated_not_omitted(self, agent):
        prompt = agent.build_user_prompt(repair_request(agent, source_code=None))

        assert "none supplied" in prompt

    def test_failing_test_section_is_omitted_when_absent(self, agent):
        prompt = agent.build_user_prompt(repair_request(agent, failing_test=None))

        assert "Failing test" not in prompt

    def test_asks_for_the_complete_corrected_source(self, agent):
        prompt = agent.build_user_prompt(repair_request(agent))

        assert "COMPLETE corrected" in prompt
        assert "exactly one fenced code block" in prompt

    def test_the_same_inputs_always_yield_the_same_prompt(self, agent):
        first = agent.build_user_prompt(repair_request(agent))
        second = agent.build_user_prompt(repair_request(agent))

        assert first == second


class TestSystemPrompt:
    def test_forbids_modifying_the_failing_test(self, agent):
        system = agent.system_prompt()

        assert "Do NOT modify the failing test" in system
        assert "special-cases the" in system

    def test_requires_preserving_intended_behaviour(self, agent):
        assert "Preserve the intended behaviour" in agent.system_prompt()

    def test_requires_a_complete_file_not_a_diff(self, agent):
        system = agent.system_prompt()

        assert "not a diff" in system
        assert "COMPLETE corrected source file" in system

    def test_requires_diagnosing_the_cause(self, agent):
        assert "Diagnose the actual cause" in agent.system_prompt()

    def test_requires_a_minimal_change(self, agent):
        assert "Change as little as possible" in agent.system_prompt()


class TestExecution:
    def test_produces_a_corrected_candidate(self, agent):
        response = agent.run(repair_request(agent))

        assert response.code == "def total(xs):\n    return sum(xs)"
        assert response.role is AgentRole.DEBUGGER
        assert response.task_type is TaskType.DEBUGGING
        assert response.succeeded is True

    def test_result_shape_matches_the_code_generator(self, agent, make_settings):
        """Both roles return the same structured record."""
        from devagent.agents import CodeGeneratorAgent

        generator = CodeGeneratorAgent(
            LLMGateway(make_settings(), primary=FakeProvider("fake", script=[FIXED]), fallback=None)
        )

        debug_response = agent.run(repair_request(agent))
        generate_response = generator.run(generator.build_request(task(), run_id="r"))

        assert set(debug_response.model_dump()) == set(generate_response.model_dump())

    def test_does_not_execute_anything(self, agent):
        """The sandbox belongs to a later milestone."""
        assert not hasattr(agent, "execute")
        assert not hasattr(agent, "run_tests")
        assert not hasattr(agent, "sandbox")

    def test_makes_exactly_one_model_call(self, agent):
        agent.run(repair_request(agent))

        assert agent.gateway.primary.call_count == 1

    def test_works_with_only_a_failure_description(self, agent):
        response = agent.run(
            repair_request(agent, failing_test=None, failure_output="returns 0 for any input")
        )

        assert response.succeeded is True
