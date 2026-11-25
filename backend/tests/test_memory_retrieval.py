"""The fixed retrieval policy: ranking, thresholds, abstention, and its record."""

from __future__ import annotations

from pathlib import Path

import pytest

from devagent.memory.errors import ScopeViolationError, StoreError
from devagent.memory.retrieval import MemoryRetriever, build_query, eligible_roles
from devagent.memory.store import StoreHit
from devagent.schemas import AgentRole, EpisodeSplit, RetrievalScope, TaskType

ALL_SCOPES = tuple(RetrievalScope)
MEMORY_SCOPES = tuple(scope for scope in RetrievalScope if scope.retrieves)


class TestQueryConstruction:
    def test_the_query_is_built_from_public_material(self):
        query = build_query(
            role=AgentRole.CODE_GENERATOR,
            task_type=TaskType.CODE_GENERATION,
            title="Sum above a limit",
            statement="Add the values greater than the limit.",
        )

        assert "role: code_generator" in query
        assert "Sum above a limit" in query

    def test_the_query_is_deterministic(self):
        kwargs = dict(
            role=AgentRole.DEBUGGER,
            task_type=TaskType.DEBUGGING,
            title="T",
            statement="S",
        )

        assert build_query(**kwargs) == build_query(**kwargs)

    def test_whitespace_is_normalised(self):
        query = build_query(
            role=AgentRole.DEBUGGER,
            task_type=None,
            title="T",
            statement="a\n\n   b",
        )

        assert "a b" in query

    def test_a_long_query_is_clipped(self):
        query = build_query(
            role=AgentRole.DEBUGGER,
            task_type=None,
            title="T",
            statement="x" * 5_000,
            max_chars=200,
        )

        assert len(query) <= 200

    def test_the_query_does_not_depend_on_the_scope(self, pipeline, heldout_task):
        queries = {
            pipeline.context_for(
                heldout_task, role=AgentRole.CODE_GENERATOR, scope=scope
            ).retrieval.query
            for scope in MEMORY_SCOPES
        }

        # One query text across every condition: the scope changes eligibility,
        # never what is asked for.
        assert len(queries) == 1


class TestRanking:
    def test_results_are_ordered_by_similarity(self, retriever):
        result = retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
        )

        assert result.scores == sorted(result.scores, reverse=True)

    def test_ranks_are_one_based_and_contiguous(self, retriever):
        result = retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
        )

        assert [match.rank for match in result.matches] == list(
            range(1, result.returned_count + 1)
        )

    def test_top_k_bounds_the_result(self, retriever, memory_config):
        result = retriever.retrieve(
            "threshold", role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.ALL_ROLES
        )

        assert result.returned_count <= memory_config.top_k

    def test_ordering_is_reproducible(self, retriever):
        def ids():
            return [
                match.episode_id
                for match in retriever.retrieve(
                    "sum the values above a threshold",
                    role=AgentRole.DEBUGGER,
                    scope=RetrievalScope.ALL_ROLES,
                ).matches
            ]

        assert ids() == ids()

    def test_ties_are_broken_by_episode_id(self, retriever, monkeypatch, frozen_store):
        episodes = [
            frozen_store.get(episode_id) for episode_id in frozen_store.episode_ids()
        ][:3]
        monkeypatch.setattr(
            frozen_store,
            "query",
            lambda vector, *, k, where=None: [
                StoreHit(episode=episode, score=0.5, document="", distance=0.5)
                for episode in reversed(episodes)
            ],
        )

        result = retriever.retrieve(
            "anything", role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.ALL_ROLES
        )

        assert [match.episode_id for match in result.matches] == sorted(
            match.episode_id for match in result.matches
        )


class TestThresholdAndAbstention:
    def test_a_high_threshold_produces_abstention(
        self, frozen_store, memory_embedder, memory_config
    ):
        strict = MemoryRetriever(
            frozen_store,
            memory_embedder,
            memory_config.model_copy(update={"similarity_threshold": 0.99}),
        )

        result = strict.retrieve(
            "an entirely unrelated topic",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
        )

        assert result.abstained is True
        assert result.returned_count == 0

    def test_abstention_is_a_result_not_an_error(
        self, frozen_store, memory_embedder, memory_config
    ):
        strict = MemoryRetriever(
            frozen_store,
            memory_embedder,
            memory_config.model_copy(update={"similarity_threshold": 1.0}),
        )

        result = strict.retrieve(
            "nothing like the corpus",
            role=AgentRole.DEBUGGER,
            scope=RetrievalScope.ALL_ROLES,
        )

        # It still records what it looked at, which is what makes an
        # abstention rate measurable rather than an absence of data.
        assert result.candidate_count > 0
        assert result.matches == []

    def test_every_returned_match_clears_the_threshold(self, retriever, memory_config):
        result = retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
        )

        assert all(
            match.score >= memory_config.similarity_threshold for match in result.matches
        )

    def test_the_threshold_is_not_adapted_to_the_result(
        self, retriever, memory_config
    ):
        first = retriever.retrieve(
            "threshold", role=AgentRole.DEBUGGER, scope=RetrievalScope.ALL_ROLES
        )
        second = retriever.retrieve(
            "something else entirely",
            role=AgentRole.DEBUGGER,
            scope=RetrievalScope.ALL_ROLES,
        )

        assert first.similarity_threshold == second.similarity_threshold
        assert first.top_k == second.top_k == memory_config.top_k


class TestTheRecord:
    @pytest.fixture
    def result(self, retriever):
        return retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
            task_id="task-heldout",
            task_family_id="fam-threshold",
        )

    def test_it_records_the_query_and_the_scope(self, result):
        assert result.query
        assert result.scope is RetrievalScope.ALL_ROLES
        assert result.requested_role is AgentRole.CODE_GENERATOR

    def test_it_records_the_policy_parameters(self, result, memory_config):
        assert result.top_k == memory_config.top_k
        assert result.similarity_threshold == memory_config.similarity_threshold
        assert result.similarity_metric == "cosine"

    def test_it_records_the_embedding_model(self, result, memory_embedder):
        assert result.embedding_model == memory_embedder.info.model
        assert result.embedding_dim == memory_embedder.info.dimension

    def test_it_records_the_store_identity(self, result, frozen_store):
        assert result.store_backend == frozen_store.backend_name
        assert result.store_version == frozen_store.store_version
        assert result.collection == frozen_store.collection
        assert result.store_frozen is True

    def test_it_records_counts_and_latency(self, result):
        assert result.candidate_count >= result.returned_count
        assert result.returned_count == len(result.matches)
        assert result.latency_ms > 0.0

    def test_it_records_role_composition(self, result):
        assert sum(result.role_composition.values()) == result.returned_count

    def test_it_records_family_matches_without_calling_them_precision(self, result):
        assert result.family_match_count <= result.returned_count
        assert not hasattr(result, "precision")

    def test_matches_carry_their_eligibility_attributes(self, result):
        for match in result.matches:
            assert match.role is not None
            assert match.task_id
            assert match.split is EpisodeSplit.WARMUP
            assert match.episode is not None

    def test_the_record_serialises_and_restores(self, result):
        from devagent.schemas import RetrievalResult

        restored = RetrievalResult.model_validate_json(result.model_dump_json())

        assert restored == result

    def test_requested_role_is_an_accepted_input_name(self):
        from devagent.schemas import RetrievalResult

        result = RetrievalResult(query="q", requested_role=AgentRole.DEBUGGER)

        assert result.requested_role is AgentRole.DEBUGGER
        assert result.role is AgentRole.DEBUGGER


class TestGuards:
    def test_retrieval_requires_a_frozen_store(
        self, sample_episodes, memory_embedder, memory_config
    ):
        from devagent.memory.corpus import index_episodes
        from devagent.memory.store import InMemoryEpisodeStore

        store = InMemoryEpisodeStore()
        index_episodes(store, memory_embedder, sample_episodes)
        retriever = MemoryRetriever(store, memory_embedder, memory_config)

        with pytest.raises(StoreError):
            retriever.retrieve(
                "threshold", role=AgentRole.DEBUGGER, scope=RetrievalScope.ALL_ROLES
            )

    def test_the_freeze_requirement_can_be_lifted_deliberately(
        self, sample_episodes, memory_embedder, memory_config
    ):
        from devagent.memory.corpus import index_episodes
        from devagent.memory.store import InMemoryEpisodeStore

        store = InMemoryEpisodeStore()
        index_episodes(store, memory_embedder, sample_episodes)
        retriever = MemoryRetriever(
            store,
            memory_embedder,
            memory_config.model_copy(update={"require_frozen_store": False}),
        )

        result = retriever.retrieve(
            "threshold", role=AgentRole.DEBUGGER, scope=RetrievalScope.ALL_ROLES
        )

        assert result.store_frozen is False

    def test_an_ineligible_hit_stops_the_run(self, retriever, frozen_store, monkeypatch):
        wrong_role = next(
            frozen_store.get(episode_id)
            for episode_id in frozen_store.episode_ids()
            if frozen_store.get(episode_id).role is AgentRole.DEBUGGER
        )
        monkeypatch.setattr(
            frozen_store,
            "query",
            lambda vector, *, k, where=None: [
                StoreHit(episode=wrong_role, score=0.9, document="", distance=0.1)
            ],
        )

        # A store that ignores the filter would silently destroy the only
        # variable the experiment manipulates.
        with pytest.raises(ScopeViolationError):
            retriever.retrieve(
                "threshold",
                role=AgentRole.CODE_GENERATOR,
                scope=RetrievalScope.OWN_ROLE,
            )

    def test_an_unhandled_scope_is_refused(self):
        with pytest.raises(ValueError):
            eligible_roles("not_a_scope", AgentRole.DEBUGGER)  # type: ignore[arg-type]


class TestNoAdaptiveBehaviour:
    def test_the_module_defines_no_reranking_or_adaptive_step(self):
        import ast

        import devagent.memory.retrieval as module

        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        names = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }

        # Prose may discuss what is excluded; the code may not implement it.
        assert not [name for name in names if "rerank" in name or "adapt" in name]

    def test_the_module_imports_no_model_gateway(self):
        import ast

        import devagent.memory.retrieval as module

        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)

        assert not [name for name in imported if name.startswith("devagent.llm")]
        assert not [name for name in imported if name.startswith("devagent.agents")]

    def test_retrieval_never_calls_a_model_gateway(self, retriever):
        # The retriever holds a store and an embedder. Nothing else.
        assert set(vars(retriever)) == {"store", "embedder", "config", "log"}
