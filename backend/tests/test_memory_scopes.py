"""The retrieval scopes S0-S3: eligibility, and nothing but eligibility."""

from __future__ import annotations

import pytest

from devagent.memory.context import build_memory_context
from devagent.memory.retrieval import eligible_roles, scope_filter
from devagent.schemas import AgentRole, EpisodeSplit, RetrievalScope

ROLES = tuple(AgentRole)


class TestScopeVocabulary:
    def test_the_four_scopes_are_labelled_as_the_study_names_them(self):
        assert RetrievalScope.NONE.label == "S0"
        assert RetrievalScope.OWN_ROLE.label == "S1"
        assert RetrievalScope.ALL_ROLES.label == "S2"
        assert RetrievalScope.OTHER_ROLES.label == "S3"

    def test_only_the_baseline_does_not_retrieve(self):
        assert RetrievalScope.NONE.retrieves is False
        assert all(
            scope.retrieves for scope in RetrievalScope if scope is not RetrievalScope.NONE
        )


class TestEligibility:
    @pytest.mark.parametrize("role", ROLES)
    def test_s0_admits_nothing(self, role):
        assert eligible_roles(RetrievalScope.NONE, role) == ()

    @pytest.mark.parametrize("role", ROLES)
    def test_s1_admits_only_the_requesting_role(self, role):
        assert eligible_roles(RetrievalScope.OWN_ROLE, role) == (role,)

    @pytest.mark.parametrize("role", ROLES)
    def test_s2_admits_every_role(self, role):
        assert set(eligible_roles(RetrievalScope.ALL_ROLES, role)) == set(ROLES)

    @pytest.mark.parametrize("role", ROLES)
    def test_s3_admits_every_role_except_the_requesting_one(self, role):
        admitted = set(eligible_roles(RetrievalScope.OTHER_ROLES, role))

        assert role not in admitted
        assert admitted == set(ROLES) - {role}

    @pytest.mark.parametrize("role", ROLES)
    def test_s1_and_s3_partition_s2(self, role):
        own = set(eligible_roles(RetrievalScope.OWN_ROLE, role))
        other = set(eligible_roles(RetrievalScope.OTHER_ROLES, role))

        assert own | other == set(eligible_roles(RetrievalScope.ALL_ROLES, role))
        assert own & other == set()


class TestScopeFilter:
    def test_the_filter_constrains_the_role(self):
        where = scope_filter(RetrievalScope.OWN_ROLE, AgentRole.DEBUGGER, split=None)

        assert where == {"role": {"$in": ["debugger"]}}

    def test_the_split_constraint_is_scope_independent(self):
        clauses = {
            str(scope_filter(scope, AgentRole.DEBUGGER)).count("'split': 'warmup'")
            for scope in RetrievalScope
            if scope.retrieves
        }

        assert clauses == {1}

    def test_exclusions_are_scope_independent(self):
        for scope in (RetrievalScope.OWN_ROLE, RetrievalScope.ALL_ROLES):
            where = scope_filter(
                scope, AgentRole.CODE_GENERATOR, exclude_task_ids=["task-heldout"]
            )

            assert {"task_id": {"$nin": ["task-heldout"]}} in where["$and"]


class TestScopesAgainstACorpus:
    def test_s0_retrieves_nothing_and_injects_nothing(self, pipeline, heldout_task):
        bundle = pipeline.context_for(
            heldout_task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.NONE
        )

        assert bundle.context is None
        assert bundle.retrieval.returned_count == 0
        assert bundle.retrieval.metadata["retrieval_performed"] is False

    def test_s0_does_not_touch_the_store(
        self, pipeline, heldout_task, frozen_store, monkeypatch
    ):
        def fail(*args, **kwargs):
            raise AssertionError("S0 must not query the store")

        monkeypatch.setattr(frozen_store, "query", fail)
        monkeypatch.setattr(frozen_store, "count", fail)

        bundle = pipeline.context_for(
            heldout_task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.NONE
        )

        assert bundle.context is None

    def test_s0_does_not_embed_anything(
        self, pipeline, heldout_task, memory_embedder, monkeypatch
    ):
        def fail(*args, **kwargs):
            raise AssertionError("S0 must not compute an embedding")

        monkeypatch.setattr(memory_embedder, "embed_query", fail)

        # The baseline must not share the query path's failure modes, or it is
        # not a baseline for it.
        assert (
            pipeline.context_for(
                heldout_task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.NONE
            ).context
            is None
        )

    def test_s1_returns_only_own_role_episodes(self, pipeline, heldout_task):
        for role in ROLES:
            bundle = pipeline.context_for(
                heldout_task, role=role, scope=RetrievalScope.OWN_ROLE
            )

            assert {match.role for match in bundle.retrieval.matches} <= {role}

    def test_s1_actually_returns_something(self, pipeline, heldout_task):
        bundle = pipeline.context_for(
            heldout_task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.OWN_ROLE
        )

        assert bundle.retrieval.returned_count > 0

    def test_s2_can_return_other_roles(self, pipeline, heldout_task):
        bundle = pipeline.context_for(
            heldout_task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.ALL_ROLES
        )

        assert bundle.retrieval.returned_count > 0
        assert bundle.retrieval.candidate_count > 0

    def test_s3_excludes_the_requesting_role(self, pipeline, heldout_task):
        bundle = pipeline.context_for(
            heldout_task,
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.OTHER_ROLES,
        )

        assert AgentRole.CODE_GENERATOR not in {
            match.role for match in bundle.retrieval.matches
        }
        assert bundle.retrieval.returned_count > 0

    def test_s2_candidates_are_the_sum_of_s1_and_s3(self, pipeline, heldout_task):
        def candidates(scope):
            return pipeline.context_for(
                heldout_task, role=AgentRole.CODE_GENERATOR, scope=scope
            ).retrieval.candidate_count

        assert candidates(RetrievalScope.ALL_ROLES) == candidates(
            RetrievalScope.OWN_ROLE
        ) + candidates(RetrievalScope.OTHER_ROLES)

    def test_every_scope_records_its_eligible_roles(self, pipeline, heldout_task):
        for scope in RetrievalScope:
            bundle = pipeline.context_for(
                heldout_task, role=AgentRole.DEBUGGER, scope=scope
            )

            assert bundle.retrieval.metadata["eligible_roles"] == [
                role.value for role in eligible_roles(scope, AgentRole.DEBUGGER)
            ]

    def test_only_warmup_episodes_are_eligible(self, pipeline, heldout_task):
        bundle = pipeline.context_for(
            heldout_task, role=AgentRole.DEBUGGER, scope=RetrievalScope.ALL_ROLES
        )

        assert all(
            match.split is EpisodeSplit.WARMUP for match in bundle.retrieval.matches
        )

    def test_an_item_never_retrieves_an_episode_about_itself(
        self, pipeline, heldout_task
    ):
        bundle = pipeline.context_for(
            heldout_task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.ALL_ROLES
        )

        assert heldout_task.task_id not in {
            match.task_id for match in bundle.retrieval.matches
        }


class TestContextRendering:
    def test_s0_renders_no_context(self, memory_config, retriever, heldout_task):
        result = retriever.retrieve(
            "q", role=AgentRole.DEBUGGER, scope=RetrievalScope.NONE
        )

        assert build_memory_context(result, memory_config) is None

    def test_abstention_renders_an_empty_list_not_none(
        self, memory_config, frozen_store, memory_embedder
    ):
        from devagent.memory.retrieval import MemoryRetriever

        strict = MemoryRetriever(
            frozen_store,
            memory_embedder,
            memory_config.model_copy(update={"similarity_threshold": 1.0}),
        )
        result = strict.retrieve(
            "nothing similar at all",
            role=AgentRole.DEBUGGER,
            scope=RetrievalScope.ALL_ROLES,
        )

        # Same prompt as S0, different fact about the run.
        assert build_memory_context(result, memory_config) == []

    def test_entries_are_capped_independently_of_k(
        self, retriever, memory_config, heldout_task
    ):
        result = retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
        )

        context = build_memory_context(
            result, memory_config.model_copy(update={"max_context_entries": 1})
        )

        assert len(context) == 1

    def test_an_entry_shows_provenance_and_similarity(self, retriever):
        result = retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
        )
        from devagent.memory.context import format_match

        entry = format_match(result.matches[0], max_chars=8_000)

        assert "Past code_generator episode" in entry
        assert "similarity" in entry

    def test_an_entry_is_clipped_to_the_budget(self, retriever):
        result = retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.CODE_GENERATOR,
            scope=RetrievalScope.ALL_ROLES,
        )
        from devagent.memory.context import format_match

        entry = format_match(result.matches[0], max_chars=40)

        assert len(entry) <= 40

    def test_the_rendering_is_identical_across_scopes(
        self, pipeline, heldout_task, frozen_store
    ):
        # The same episode, retrieved under two scopes, must render the same
        # way -- otherwise a measured difference could be the formatting.
        own = pipeline.context_for(
            heldout_task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.OWN_ROLE
        )
        every = pipeline.context_for(
            heldout_task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.ALL_ROLES
        )
        shared = set(match.episode_id for match in own.retrieval.matches) & set(
            match.episode_id for match in every.retrieval.matches
        )
        assert shared

        def rendered(bundle):
            return {
                match.episode_id: entry
                for match, entry in zip(bundle.retrieval.matches, bundle.context)
            }

        for episode_id in shared:
            assert rendered(own)[episode_id] == rendered(every)[episode_id]
