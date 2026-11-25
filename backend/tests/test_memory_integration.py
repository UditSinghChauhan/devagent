"""Memory reaches an agent only as ``memory_context``, and only from outside it.

Two properties are asserted here structurally rather than behaviourally,
because behaviour can be right by accident: the agent package must not import
the memory package at all, and the memory package must not import an agent.
The one permitted connection is a list of strings handed to
``agent.run(task, memory_context=...)``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from devagent.agents import CodeGeneratorAgent, DebuggerAgent
from devagent.agents.base import CONTEXT_FOOTER, CONTEXT_HEADER, BaseAgent
from devagent.llm.gateway import LLMGateway
from devagent.memory.records import compare_outcomes, pair_outcomes, record_outcome
from devagent.schemas import (
    AgentRole,
    OutcomeChange,
    RetrievalScope,
    ScopedOutcome,
)

from fakes import FakeProvider

CLEAN = "```python\ndef sum_above(values, limit):\n    return 0\n```"

AGENT_PACKAGE = Path(CodeGeneratorAgent.__module__.replace(".", "/")).parent
FORBIDDEN_IN_AGENTS = ("devagent.memory", "chromadb", "sentence_transformers")


def module_paths(package: str) -> list[Path]:
    import importlib

    module = importlib.import_module(package)
    root = Path(module.__file__).parent
    return sorted(root.glob("*.py"))


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


class TestAgentsNeverQueryMemory:
    @pytest.mark.parametrize("path", module_paths("devagent.agents"), ids=lambda p: p.name)
    def test_no_agent_module_imports_the_memory_subsystem(self, path):
        imports = imported_modules(path)

        for forbidden in FORBIDDEN_IN_AGENTS:
            assert not [name for name in imports if name.startswith(forbidden)], (
                f"{path.name} imports {forbidden}"
            )

    @pytest.mark.parametrize("path", module_paths("devagent.agents"), ids=lambda p: p.name)
    def test_no_agent_module_embeds_or_retrieves(self, path):
        source = ast.parse(path.read_text(encoding="utf-8"))
        called = {
            node.func.attr
            for node in ast.walk(source)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }

        assert not called & {"retrieve", "embed_query", "embed_documents", "query"}

    def test_an_agent_has_no_store_or_embedder_attribute(self, make_settings):
        gateway = LLMGateway(
            make_settings(), primary=FakeProvider("fake", script=[CLEAN]), fallback=None
        )
        agent = CodeGeneratorAgent(gateway)

        for attribute in ("store", "embedder", "retriever", "memory", "scope"):
            assert not hasattr(agent, attribute)

    def test_the_memory_subsystem_does_not_import_agents(self):
        for path in module_paths("devagent.memory"):
            imports = imported_modules(path)

            assert not [name for name in imports if name.startswith("devagent.agents")]

    def test_the_base_agent_takes_no_scope_argument(self):
        import inspect

        signature = inspect.signature(BaseAgent.build_request)

        assert "scope" not in signature.parameters
        assert "memory_context" in signature.parameters


class TestTheSingleInjectionPoint:
    @pytest.fixture
    def agent(self, make_settings):
        gateway = LLMGateway(
            make_settings(),
            primary=FakeProvider("fake", script=[CLEAN] * 6),
            fallback=None,
        )
        return CodeGeneratorAgent(gateway)

    def test_context_and_memory_context_are_one_field(self, agent, heldout_task):
        request = agent.build_request(
            heldout_task.to_task_item(), run_id="r", memory_context=["one", "two"]
        )

        assert request.context == ["one", "two"]
        assert request.memory_context == request.context

    def test_retrieved_context_is_rendered_verbatim_in_a_fenced_block(
        self, agent, pipeline, heldout_task
    ):
        request, bundle = pipeline.build_request(
            heldout_task,
            role=AgentRole.CODE_GENERATOR,
            run_id="r",
            scope=RetrievalScope.ALL_ROLES,
        )

        prompt = agent.compose_prompt(request)

        assert CONTEXT_HEADER in prompt and CONTEXT_FOOTER in prompt
        for entry in bundle.context:
            assert entry in prompt

    def test_the_agent_does_not_rewrite_what_it_was_given(
        self, agent, pipeline, heldout_task
    ):
        request, bundle = pipeline.build_request(
            heldout_task,
            role=AgentRole.CODE_GENERATOR,
            run_id="r",
            scope=RetrievalScope.OWN_ROLE,
        )

        assert request.context == bundle.context

    def test_the_baseline_prompt_is_the_pre_memory_prompt(
        self, agent, pipeline, heldout_task
    ):
        with_pipeline, _ = pipeline.build_request(
            heldout_task,
            role=AgentRole.CODE_GENERATOR,
            run_id="r",
            scope=RetrievalScope.NONE,
        )
        without_memory = agent.build_request(heldout_task.to_task_item(), run_id="r")

        # Byte-identical: S0 is the same pipeline with nothing to inject, not a
        # second agent and not a second prompt path.
        assert agent.compose_prompt(with_pipeline) == agent.compose_prompt(
            without_memory
        )

    def test_both_agents_accept_memory_the_same_way(self, make_settings, heldout_task):
        gateway = LLMGateway(
            make_settings(),
            primary=FakeProvider("fake", script=[CLEAN] * 4),
            fallback=None,
        )
        for agent_class in (CodeGeneratorAgent, DebuggerAgent):
            agent = agent_class(gateway)

            request = agent.build_request(
                heldout_task.to_task_item(), run_id="r", memory_context=["recalled"]
            )

            assert "recalled" in agent.compose_prompt(request)

    def test_the_pipeline_builds_the_context_not_the_agent(self, pipeline, heldout_task):
        bundle = pipeline.context_for(
            heldout_task, role=AgentRole.DEBUGGER, scope=RetrievalScope.ALL_ROLES
        )

        assert bundle.injected == len(bundle.context or [])
        assert bundle.scope is RetrievalScope.ALL_ROLES


class TestOutcomeRecords:
    def _outcome(self, scope, success, **overrides):
        from devagent.schemas import MemoryConfig

        fields = dict(
            item_id="task-heldout",
            run_id="run-1",
            role=AgentRole.CODE_GENERATOR,
            config=MemoryConfig(scope=scope),
            success=success,
        )
        fields.update(overrides)
        return record_outcome(**fields)

    def test_an_outcome_records_the_resolved_configuration(self):
        outcome = self._outcome(RetrievalScope.ALL_ROLES, True)

        assert outcome.memory_config is not None
        assert outcome.memory_config.top_k == 5
        assert outcome.condition == "S2"

    def test_a_baseline_outcome_has_no_retrieval(self):
        outcome = self._outcome(RetrievalScope.NONE, True)

        assert outcome.retrieval is None
        assert outcome.used_memory is False

    def test_used_memory_reflects_whether_anything_was_injected(
        self, retriever, heldout_task
    ):
        result = retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
        )

        outcome = self._outcome(RetrievalScope.ALL_ROLES, True, retrieval=result)

        assert outcome.used_memory is True

    def test_a_harmful_item_is_identifiable(self):
        comparison = compare_outcomes(
            self._outcome(RetrievalScope.NONE, True),
            self._outcome(RetrievalScope.ALL_ROLES, False),
        )

        assert comparison.classification is OutcomeChange.HARMFUL
        assert comparison.harmful is True

    def test_a_rescued_item_is_identifiable(self):
        comparison = compare_outcomes(
            self._outcome(RetrievalScope.NONE, False),
            self._outcome(RetrievalScope.OWN_ROLE, True),
        )

        assert comparison.classification is OutcomeChange.RESCUED
        assert comparison.rescued is True

    def test_unchanged_items_are_labelled_too(self):
        both_pass = compare_outcomes(
            self._outcome(RetrievalScope.NONE, True),
            self._outcome(RetrievalScope.OWN_ROLE, True),
        )
        both_fail = compare_outcomes(
            self._outcome(RetrievalScope.NONE, False),
            self._outcome(RetrievalScope.OWN_ROLE, False),
        )

        assert both_pass.classification is OutcomeChange.UNCHANGED_PASS
        assert both_fail.classification is OutcomeChange.UNCHANGED_FAIL

    def test_pairing_different_items_is_refused(self):
        with pytest.raises(ValueError):
            compare_outcomes(
                self._outcome(RetrievalScope.NONE, True),
                self._outcome(RetrievalScope.ALL_ROLES, False, item_id="another"),
            )

    def test_a_non_baseline_cannot_be_the_baseline(self):
        with pytest.raises(ValueError):
            compare_outcomes(
                self._outcome(RetrievalScope.OWN_ROLE, True),
                self._outcome(RetrievalScope.ALL_ROLES, False),
            )

    def test_pairing_drops_items_without_a_baseline(self):
        baselines = [self._outcome(RetrievalScope.NONE, True)]
        memories = [
            self._outcome(RetrievalScope.ALL_ROLES, False),
            self._outcome(RetrievalScope.ALL_ROLES, False, item_id="unpaired"),
        ]

        pairs = pair_outcomes(baselines, memories)

        assert [pair.item_id for pair in pairs] == ["task-heldout"]

    def test_no_aggregate_is_computed_here(self):
        import devagent.memory.records as module

        names = [name for name in dir(module) if not name.startswith("_")]

        # M5 prepares the rows; the experiment milestone aggregates them.
        assert not [
            name for name in names if name in ("rate", "summarise", "aggregate", "mean")
        ]

    def test_an_outcome_serialises_for_a_results_file(self):
        outcome = self._outcome(RetrievalScope.ALL_ROLES, True)

        restored = ScopedOutcome.model_validate_json(outcome.model_dump_json())

        assert restored == outcome
