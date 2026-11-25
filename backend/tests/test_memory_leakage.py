"""Leakage protection for stored and retrieved memory.

Milestone 4 stopped evaluator material from reaching a prompt. Memory opens a
second route: an episode is written now, retrieved later, and rendered into a
prompt then. These tests cover that route -- at the point of writing, at the
point of storing, and at the point of injection.
"""

from __future__ import annotations

import pytest

from devagent.evaluation.leakage import LeakageError, build_episode
from devagent.memory.corpus import MemoryCorpus, index_episodes
from devagent.memory.episodes import episode_document, episode_from_generation
from devagent.memory.errors import HoldoutViolationError
from devagent.memory.store import InMemoryEpisodeStore, episode_metadata
from devagent.schemas import AgentRole, Episode, EpisodeSplit, RetrievalScope

SECRETS = (
    "DEVAGENT_PROVIDER_API_KEY=sk-not-a-real-credential",
    "GEMINI_API_KEY=AIzaNotARealKey",
    "-----BEGIN OPENSSH PRIVATE KEY-----",
)


class TestWritingAnEpisode:
    def test_a_reference_solution_is_refused(self, sample_task):
        with pytest.raises(LeakageError) as excinfo:
            build_episode(
                sample_task,
                role=AgentRole.CODE_GENERATOR,
                run_id="r",
                prompt="",
                response=sample_task.evaluation.reference_solution,
            )

        assert "episode" in str(excinfo.value)

    def test_a_hidden_test_is_refused(self, sample_task):
        with pytest.raises(LeakageError):
            build_episode(
                sample_task,
                role=AgentRole.DEBUGGER,
                run_id="r",
                prompt=sample_task.evaluation.hidden_tests[0].source,
                response="",
            )

    def test_an_evaluator_only_expectation_is_refused(self, sample_task):
        note = sample_task.evaluation.notes

        with pytest.raises(LeakageError):
            build_episode(
                sample_task,
                role=AgentRole.DEBUGGER,
                run_id="r",
                prompt="",
                response="",
                outcome_summary=note,
            )

    def test_a_leak_in_metadata_is_refused(self, sample_task):
        with pytest.raises(LeakageError):
            build_episode(
                sample_task,
                role=AgentRole.DEBUGGER,
                run_id="r",
                prompt="",
                response="",
                metadata={"hint": sample_task.evaluation.reference_solution},
            )

    def test_a_leak_in_a_tag_is_refused(self, sample_task):
        with pytest.raises(LeakageError):
            build_episode(
                sample_task,
                role=AgentRole.DEBUGGER,
                run_id="r",
                prompt="",
                response="",
                tags=[sample_task.evaluation.hidden_tests[0].source],
            )

    def test_a_clean_episode_is_allowed(self, sample_task):
        episode = build_episode(
            sample_task,
            role=AgentRole.CODE_GENERATOR,
            run_id="r",
            prompt="Implement the function described above.",
            response="I wrote a loop with an accumulator.",
            input_summary="sum values above a threshold",
        )

        assert episode.metadata["task_material"] == "public_only"

    def test_captured_output_never_reaches_an_episode(self, sample_task):
        from devagent.schemas import ExecutionResult, ExecutionStatus

        execution = ExecutionResult(
            execution_id="x",
            status=ExecutionStatus.FAILURE,
            run_id="r",
            stdout="assert total_above([10, 11], 10) == 11",
            stderr="the hidden test's traceback",
        )

        episode = build_episode(
            sample_task,
            role=AgentRole.DEBUGGER,
            run_id="r",
            prompt="",
            response="",
            execution=execution,
        )

        assert episode.execution.stdout == ""
        assert episode.execution.stderr == ""


class TestSecrets:
    @pytest.mark.parametrize("secret", SECRETS)
    def test_a_credential_shaped_string_is_not_placed_in_an_episode_by_the_builders(
        self, sample_task, secret
    ):
        # Nothing in the deterministic builders reads the environment, so a
        # credential has no path into an episode in the first place.
        episode = episode_from_generation(
            sample_task,
            _generation(),
            run_id="r",
        )

        for field in (
            episode.input_summary,
            episode.action_summary,
            episode.outcome_summary,
            episode.prompt,
            episode.response,
        ):
            assert secret not in field

    def test_no_environment_variable_is_read_while_building_an_episode(
        self, sample_task, monkeypatch
    ):
        import os

        def fail(*args, **kwargs):
            raise AssertionError("episode construction must not read the environment")

        monkeypatch.setattr(os, "environ", _ExplodingMapping())

        episode = episode_from_generation(sample_task, _generation(), run_id="r")

        assert episode.episode_id

    def test_the_episode_document_contains_only_summary_fields(self, sample_episodes):
        document = episode_document(sample_episodes[0])
        keys = {line.split(":", 1)[0] for line in document.splitlines()}

        assert keys == {
            "role",
            "task_type",
            "language",
            "task",
            "action",
            "outcome",
            "error_class",
            "success",
        }

    def test_stored_metadata_exposes_no_free_text_beyond_identifiers(
        self, sample_episodes
    ):
        metadata = episode_metadata(sample_episodes[0])

        assert "input_summary" not in metadata
        assert "prompt" not in metadata
        assert "response" not in metadata


class TestTheCorpusHoldout:
    def test_an_episode_about_an_evaluation_item_is_refused(
        self, sample_episodes, memory_embedder
    ):
        corpus = MemoryCorpus(
            store=InMemoryEpisodeStore(),
            embedder=memory_embedder,
            held_out_task_ids={sample_episodes[0].task_id},
        )

        with pytest.raises(HoldoutViolationError):
            corpus.add(sample_episodes)

    def test_an_evaluation_split_episode_is_refused(
        self, sample_episodes, memory_embedder
    ):
        corpus = MemoryCorpus(store=InMemoryEpisodeStore(), embedder=memory_embedder)
        tainted = [
            sample_episodes[0].model_copy(update={"split": EpisodeSplit.EVALUATION})
        ]

        with pytest.raises(HoldoutViolationError):
            corpus.add(tainted)

    def test_a_pre_populated_store_is_caught_by_the_check(
        self, sample_episodes, memory_embedder
    ):
        store = InMemoryEpisodeStore()
        index_episodes(store, memory_embedder, sample_episodes)
        corpus = MemoryCorpus(
            store=store,
            embedder=memory_embedder,
            held_out_task_ids={sample_episodes[0].task_id},
        )

        with pytest.raises(HoldoutViolationError):
            corpus.assert_holdout_clean()

    def test_a_clean_corpus_passes_the_check(self, frozen_store, memory_embedder):
        corpus = MemoryCorpus(
            store=frozen_store,
            embedder=memory_embedder,
            held_out_task_ids={"task-heldout"},
        )

        corpus.assert_holdout_clean()


class TestInjection:
    def test_retrieved_context_passes_through_the_leakage_choke_point(
        self, pipeline, heldout_task
    ):
        request, bundle = pipeline.build_request(
            heldout_task,
            role=AgentRole.CODE_GENERATOR,
            run_id="r",
            scope=RetrievalScope.ALL_ROLES,
        )

        assert request.context == bundle.context

    def test_a_poisoned_episode_is_stopped_at_injection(
        self, pipeline, heldout_task, frozen_store, monkeypatch
    ):
        from devagent.memory.store import StoreHit

        poisoned = Episode(
            episode_id="ep-poison",
            run_id="r",
            role=AgentRole.CODE_GENERATOR,
            task_id="task-other",
            input_summary=heldout_task.evaluation.hidden_tests[0].source,
            action_summary="",
            outcome_summary="",
        )
        monkeypatch.setattr(
            frozen_store,
            "query",
            lambda vector, *, k, where=None: [
                StoreHit(episode=poisoned, score=0.9, document="", distance=0.1)
            ],
        )

        # Even if an episode got past the writer -- a hand-edited store, an
        # older corpus -- it does not reach a provider.
        with pytest.raises(LeakageError):
            pipeline.build_request(
                heldout_task,
                role=AgentRole.CODE_GENERATOR,
                run_id="r",
                scope=RetrievalScope.ALL_ROLES,
            )

    def test_the_baseline_injects_nothing_to_leak(self, pipeline, heldout_task):
        request, bundle = pipeline.build_request(
            heldout_task,
            role=AgentRole.CODE_GENERATOR,
            run_id="r",
            scope=RetrievalScope.NONE,
        )

        assert bundle.context is None
        assert request.context == []


class _ExplodingMapping(dict):
    def __getitem__(self, key):
        raise AssertionError("episode construction must not read the environment")

    def get(self, *args, **kwargs):
        raise AssertionError("episode construction must not read the environment")


def _generation():
    from devagent.schemas import GenerationEvaluation, TestStatus

    return GenerationEvaluation(
        evaluation_id="eval-1",
        task_id="task-total-above",
        task_success=True,
        test_status=TestStatus.PASSED,
    )
