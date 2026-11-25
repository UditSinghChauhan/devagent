"""CodeGeneratorAgent: prompt construction and role-specific behaviour."""

from __future__ import annotations

import pytest

from devagent.agents import CodeGeneratorAgent
from devagent.llm.gateway import LLMGateway
from devagent.schemas import AgentRole, TaskItem, TaskType

from fakes import FakeProvider

CLEAN = "```python\ndef add(a, b):\n    return a + b\n```"


def task(**overrides) -> TaskItem:
    fields = {
        "task_id": "t1",
        "title": "Add two numbers",
        "description": "Write add(a, b) returning the sum of a and b.",
        "language": "python",
    }
    fields.update(overrides)
    return TaskItem(**fields)


@pytest.fixture
def agent(make_settings) -> CodeGeneratorAgent:
    gw = LLMGateway(
        make_settings(), primary=FakeProvider("fake", script=[CLEAN] * 4), fallback=None
    )
    return CodeGeneratorAgent(gw)


class TestIdentity:
    def test_role_and_task_type(self):
        assert CodeGeneratorAgent.role is AgentRole.CODE_GENERATOR
        assert CodeGeneratorAgent.task_type is TaskType.CODE_GENERATION

    def test_uses_the_code_generator_prompt(self, agent):
        assert agent.prompt.prompt_id == "code_generator.system"

    def test_name_matches_the_role(self, agent):
        assert agent.name == "code_generator"


class TestUserPrompt:
    def test_states_the_language(self, agent):
        prompt = agent.build_user_prompt(agent.build_request(task(), run_id="r"))

        assert "Language: python" in prompt

    def test_includes_title_and_specification(self, agent):
        prompt = agent.build_user_prompt(agent.build_request(task(), run_id="r"))

        assert "Add two numbers" in prompt
        assert "returning the sum of a and b" in prompt

    def test_omits_an_empty_specification(self, agent):
        prompt = agent.build_user_prompt(
            agent.build_request(task(description=""), run_id="r")
        )

        assert "Specification:" not in prompt

    def test_includes_tags_when_present(self, agent):
        prompt = agent.build_user_prompt(
            agent.build_request(task(tags=["math", "easy"]), run_id="r")
        )

        assert "Tags: math, easy" in prompt

    def test_omits_tags_when_absent(self, agent):
        assert "Tags:" not in agent.build_user_prompt(agent.build_request(task(), run_id="r"))

    def test_existing_code_is_fenced_when_supplied(self, agent):
        request = agent.build_request(task(), run_id="r", source_code="def old(): pass")

        prompt = agent.build_user_prompt(request)

        assert "Existing code to build on:" in prompt
        assert "```python\ndef old(): pass\n```" in prompt

    def test_no_existing_code_section_by_default(self, agent):
        assert "Existing code" not in agent.build_user_prompt(
            agent.build_request(task(), run_id="r")
        )

    def test_restates_the_output_contract(self, agent):
        prompt = agent.build_user_prompt(agent.build_request(task(), run_id="r"))

        assert "exactly one fenced code block" in prompt

    def test_the_same_task_always_yields_the_same_prompt(self, agent):
        """Determinism is what makes the response cache and A/B runs valid."""
        first = agent.build_user_prompt(agent.build_request(task(), run_id="r1"))
        second = agent.build_user_prompt(agent.build_request(task(), run_id="r2"))

        assert first == second


class TestSystemPrompt:
    def test_forbids_explanatory_prose(self, agent):
        assert "Do not explain your reasoning" in agent.system_prompt()

    def test_forbids_inventing_requirements(self, agent):
        assert "Do not invent additional" in agent.system_prompt()

    def test_forbids_placeholders(self, agent):
        system = agent.system_prompt()

        assert "No placeholders" in system
        assert "TODO" in system

    def test_is_identical_across_calls(self, agent):
        assert agent.system_prompt() == agent.system_prompt()


class TestExecution:
    def test_produces_a_structured_result(self, agent):
        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.code == "def add(a, b):\n    return a + b"
        assert response.role is AgentRole.CODE_GENERATOR
        assert response.task_type is TaskType.CODE_GENERATION
        assert response.succeeded is True

    def test_does_not_evaluate_or_execute_the_code(self, agent):
        """M3 generates only; execution and scoring belong to later milestones."""
        response = agent.run(agent.build_request(task(), run_id="r"))

        assert not hasattr(response, "execution")
        assert not hasattr(response, "score")
        assert not hasattr(agent, "execute")

    def test_makes_exactly_one_model_call(self, agent):
        agent.run(agent.build_request(task(), run_id="r"))

        assert agent.gateway.primary.call_count == 1

    def test_the_system_prompt_reaches_the_provider(self, agent):
        agent.run(agent.build_request(task(), run_id="r"))

        assert agent.gateway.primary.requests[0].system == agent.system_prompt()
