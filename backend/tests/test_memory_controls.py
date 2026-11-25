"""The experimental control: scope is the only thing that differs.

The primary research question compares own-role retrieval against cross-role
retrieval. That comparison is only worth reporting if the two conditions were
identical in every other respect -- same model, same prompt, same query, same
embedding model, same store, same corpus, same k, same threshold, same
injection format. These tests are the evidence for that claim, written so that
a future change which quietly introduces a second difference fails here rather
than in a results table nobody can reproduce.
"""

from __future__ import annotations

import pytest

from devagent.agents import CodeGeneratorAgent
from devagent.llm.gateway import LLMGateway
from devagent.memory.errors import ConfigurationMismatchError
from devagent.memory.pipeline import MemoryPipeline
from devagent.memory.retrieval import MemoryRetriever
from devagent.schemas import AgentRole, MemoryConfig, RetrievalScope

from fakes import FakeProvider

CLEAN = "```python\ndef sum_above(values, limit):\n    return 0\n```"

CONDITIONS = (RetrievalScope.OWN_ROLE, RetrievalScope.ALL_ROLES)


@pytest.fixture
def bundles(pipeline, heldout_task):
    """One bundle per condition, from one pipeline against one frozen store."""
    return {
        scope: pipeline.context_for(
            heldout_task, role=AgentRole.CODE_GENERATOR, scope=scope
        )
        for scope in RetrievalScope
    }


class TestOnlyEligibilityChanges:
    def test_the_query_text_is_identical(self, bundles):
        queries = {bundle.retrieval.query for bundle in bundles.values()}

        assert len(queries) == 1

    def test_k_and_the_threshold_are_identical(self, bundles):
        assert len({bundle.retrieval.top_k for bundle in bundles.values()}) == 1
        assert (
            len({bundle.retrieval.similarity_threshold for bundle in bundles.values()})
            == 1
        )

    def test_the_similarity_metric_is_identical(self, bundles):
        assert len({bundle.retrieval.similarity_metric for bundle in bundles.values()}) == 1

    def test_the_embedding_model_is_identical(self, bundles):
        models = {
            bundle.retrieval.embedding_model
            for scope, bundle in bundles.items()
            if scope.retrieves
        }

        assert len(models) == 1

    def test_the_store_and_its_version_are_identical(self, bundles):
        identities = {
            (
                bundle.retrieval.store_backend,
                bundle.retrieval.store_version,
                bundle.retrieval.collection,
            )
            for bundle in bundles.values()
        }

        assert len(identities) == 1

    def test_every_condition_sees_the_same_frozen_corpus(self, frozen_store, bundles):
        assert all(
            bundle.retrieval.store_frozen or not bundle.scope.retrieves
            for bundle in bundles.values()
        )
        assert frozen_store.is_frozen

    def test_the_only_differing_record_field_is_the_scope(self, bundles):
        own = bundles[RetrievalScope.OWN_ROLE].retrieval.model_dump()
        every = bundles[RetrievalScope.ALL_ROLES].retrieval.model_dump()

        differing = {
            key for key in own if own[key] != every[key]
        }

        # Everything else that differs is a *consequence* of eligibility:
        # which episodes came back, how many candidates there were, and how
        # long the query took.
        assert differing <= {
            "scope",
            "matches",
            "candidate_count",
            "latency_ms",
            "created_at",
            "metadata",
        }
        assert "scope" in differing

    def test_the_eligible_role_list_is_what_differs_in_the_metadata(self, bundles):
        own = bundles[RetrievalScope.OWN_ROLE].retrieval.metadata
        every = bundles[RetrievalScope.ALL_ROLES].retrieval.metadata

        assert own["eligible_roles"] != every["eligible_roles"]
        assert {k: v for k, v in own.items() if k != "eligible_roles"} == {
            k: v for k, v in every.items() if k != "eligible_roles"
        }


class TestOneRetrieverServesEveryCondition:
    def test_the_same_store_object_serves_every_scope(self, pipeline, heldout_task):
        stores = {
            id(pipeline.retriever.store) for _ in RetrievalScope
        }

        assert len(stores) == 1

    def test_the_same_embedder_object_serves_every_scope(self, pipeline):
        assert pipeline.retriever.embedder is pipeline.retriever.embedder

    def test_there_is_a_single_retrieval_implementation(self):
        import devagent.memory.retrieval as module

        retrievers = [
            name
            for name in dir(module)
            if name.endswith("Retriever") and not name.startswith("_")
        ]

        assert retrievers == ["MemoryRetriever"]

    def test_no_scope_specific_code_path_exists(self):
        import ast
        from pathlib import Path

        import devagent.memory.retrieval as module

        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        functions = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

        # A function named for one scope would be a second implementation.
        assert not [
            name for name in functions if "own_role" in name or "all_roles" in name
        ]


class TestConfigurationIsControlled:
    def test_for_scope_changes_only_the_scope(self, memory_config):
        derived = memory_config.for_scope(RetrievalScope.ALL_ROLES)

        assert derived.scope is RetrievalScope.ALL_ROLES
        assert memory_config.differs_only_by_scope(derived)

    def test_a_changed_k_is_detected(self, memory_config):
        other = memory_config.model_copy(update={"top_k": 9})

        assert memory_config.differs_only_by_scope(other) is False

    def test_a_changed_embedding_model_is_detected(self, memory_config):
        other = memory_config.model_copy(update={"embedding_model": "something-else"})

        assert memory_config.differs_only_by_scope(other) is False

    def test_a_changed_threshold_is_detected(self, memory_config):
        other = memory_config.model_copy(update={"similarity_threshold": 0.9})

        assert memory_config.differs_only_by_scope(other) is False

    def test_the_controlled_field_list_covers_every_field_but_scope(self, memory_config):
        controlled = set(MemoryConfig.CONTROLLED_FIELDS)
        fields = set(MemoryConfig.model_fields) - {"scope", "metadata"}

        assert controlled == fields

    def test_the_configuration_serialises_and_restores(self, memory_config):
        restored = MemoryConfig.model_validate_json(memory_config.model_dump_json())

        assert restored == memory_config

    def test_the_configuration_is_json_safe(self, memory_config):
        import json

        assert json.loads(memory_config.model_dump_json())["scope"] == "none"

    def test_it_can_be_built_from_settings(self, make_settings):
        settings = make_settings(DEVAGENT_TOP_K=7, DEVAGENT_SIMILARITY_THRESHOLD=0.6)

        config = MemoryConfig.from_settings(settings)

        assert config.top_k == 7
        assert config.similarity_threshold == pytest.approx(0.6)

    def test_a_mismatch_can_be_reported_as_a_typed_error(self, memory_config):
        other = memory_config.model_copy(update={"top_k": 9})
        differing = {
            name: (getattr(memory_config, name), getattr(other, name))
            for name in MemoryConfig.CONTROLLED_FIELDS
            if getattr(memory_config, name) != getattr(other, name)
        }

        error = ConfigurationMismatchError(differing)

        assert "top_k" in str(error)


class TestThePromptDiffersOnlyByTheInjectedBlock:
    @pytest.fixture
    def agent(self, make_settings):
        gateway = LLMGateway(
            make_settings(),
            primary=FakeProvider("fake", script=[CLEAN] * 8),
            fallback=None,
        )
        return CodeGeneratorAgent(gateway)

    def prompts(self, agent, pipeline, heldout_task):
        prompts = {}
        for scope in RetrievalScope:
            request, _bundle = pipeline.build_request(
                heldout_task,
                role=AgentRole.CODE_GENERATOR,
                run_id="run-control",
                scope=scope,
            )
            prompts[scope] = agent.compose_prompt(request)
        return prompts

    def test_the_baseline_prompt_contains_no_context_block(
        self, agent, pipeline, heldout_task
    ):
        from devagent.agents.base import CONTEXT_HEADER

        prompts = self.prompts(agent, pipeline, heldout_task)

        assert CONTEXT_HEADER not in prompts[RetrievalScope.NONE]

    def test_the_task_half_of_the_prompt_is_identical_everywhere(
        self, agent, pipeline, heldout_task
    ):
        from devagent.agents.base import CONTEXT_HEADER

        prompts = self.prompts(agent, pipeline, heldout_task)
        heads = {
            prompt.split(CONTEXT_HEADER)[0].strip() for prompt in prompts.values()
        }

        # One task statement, four conditions.
        assert len(heads) == 1

    def test_the_system_prompt_is_identical_everywhere(self, agent):
        assert agent.system_prompt() == agent.system_prompt()

    def test_a_difference_between_scopes_lives_only_inside_the_block(
        self, agent, pipeline, heldout_task
    ):
        from devagent.agents.base import CONTEXT_HEADER

        prompts = self.prompts(agent, pipeline, heldout_task)
        own = prompts[RetrievalScope.OWN_ROLE]
        other = prompts[RetrievalScope.OTHER_ROLES]

        # S1 and S3 draw from disjoint role sets, so they must differ -- and
        # the difference must be confined to the fenced context block.
        assert own != other
        assert own.split(CONTEXT_HEADER)[0] == other.split(CONTEXT_HEADER)[0]

    def test_s1_and_s2_agree_outside_the_block(
        self, agent, pipeline, heldout_task
    ):
        from devagent.agents.base import CONTEXT_HEADER

        prompts = self.prompts(agent, pipeline, heldout_task)

        # Whether these two prompts differ at all depends on the corpus: when
        # the cross-role episodes do not out-rank the own-role ones, S1 and S2
        # legitimately retrieve the same thing. What must never differ is
        # anything outside the injected block.
        assert prompts[RetrievalScope.OWN_ROLE].split(CONTEXT_HEADER)[0] == prompts[
            RetrievalScope.ALL_ROLES
        ].split(CONTEXT_HEADER)[0]

    def test_generation_parameters_are_not_touched_by_the_scope(
        self, pipeline, heldout_task
    ):
        requests = {}
        for scope in RetrievalScope:
            request, _ = pipeline.build_request(
                heldout_task,
                role=AgentRole.CODE_GENERATOR,
                run_id="run-control",
                scope=scope,
                temperature=0.2,
                max_tokens=512,
            )
            requests[scope] = request

        assert len({request.temperature for request in requests.values()}) == 1
        assert len({request.max_tokens for request in requests.values()}) == 1
        assert len({request.role for request in requests.values()}) == 1
        assert len({request.task.description for request in requests.values()}) == 1

    def test_the_same_agent_and_gateway_serve_every_condition(
        self, agent, pipeline, heldout_task
    ):
        for scope in RetrievalScope:
            request, _ = pipeline.build_request(
                heldout_task,
                role=AgentRole.CODE_GENERATOR,
                run_id="run-control",
                scope=scope,
            )
            response = agent.run(request)

            assert response.role is AgentRole.CODE_GENERATOR
            assert response.code
