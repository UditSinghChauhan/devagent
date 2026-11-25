"""The frozen-store protocol: build, index, freeze, then evaluate."""

from __future__ import annotations

import pytest

from devagent.memory.corpus import MemoryCorpus, index_episodes
from devagent.memory.errors import FrozenStoreError, HoldoutViolationError, StoreError
from devagent.memory.retrieval import MemoryRetriever
from devagent.memory.snapshot import StoreSnapshot, snapshot_of
from devagent.memory.store import InMemoryEpisodeStore
from devagent.schemas import AgentRole, RetrievalScope


@pytest.fixture
def corpus(memory_embedder):
    return MemoryCorpus(
        store=InMemoryEpisodeStore(collection="protocol", store_version="p1"),
        embedder=memory_embedder,
        held_out_task_ids={"task-heldout"},
    )


class TestIndexing:
    def test_indexing_stamps_the_embedding_identity(
        self, corpus, sample_episodes, memory_embedder
    ):
        entries = corpus.add(sample_episodes)

        for entry in entries:
            assert entry.episode.embedding_model == memory_embedder.info.model
            assert entry.episode.embedding_dim == memory_embedder.info.dimension
            assert entry.episode.embedding_version == memory_embedder.info.version

    def test_the_stamped_episode_is_what_gets_stored(self, corpus, sample_episodes):
        corpus.add(sample_episodes)

        stored = corpus.store.get(sample_episodes[0].episode_id)

        assert stored.embedding_model

    def test_the_vector_matches_the_document(
        self, corpus, sample_episodes, memory_embedder
    ):
        entries = corpus.add(sample_episodes)

        for entry in entries:
            assert entry.vector == memory_embedder.embed_query(entry.document)

    def test_indexing_nothing_is_harmless(self, corpus):
        assert corpus.add([]) == []
        assert index_episodes(corpus.store, corpus.embedder, []) == []

    def test_the_corpus_tracks_what_it_indexed(self, corpus, sample_episodes):
        corpus.add(sample_episodes)

        assert len(corpus.indexed_episode_ids) == len(sample_episodes)


class TestProtocolOrder:
    def test_a_corpus_starts_unfrozen(self, corpus):
        assert corpus.is_frozen is False

    def test_freezing_returns_the_snapshot(self, corpus, sample_episodes):
        corpus.add(sample_episodes)

        snapshot = corpus.freeze()

        assert isinstance(snapshot, StoreSnapshot)
        assert snapshot.episode_count == len(sample_episodes)
        assert corpus.is_frozen is True

    def test_no_episode_may_be_added_after_the_freeze(self, corpus, sample_episodes):
        corpus.add(sample_episodes)
        corpus.freeze()

        with pytest.raises(FrozenStoreError):
            corpus.add(sample_episodes)

    def test_evaluation_cannot_start_before_the_freeze(
        self, corpus, sample_episodes, memory_embedder, memory_config
    ):
        corpus.add(sample_episodes)
        retriever = MemoryRetriever(corpus.store, memory_embedder, memory_config)

        with pytest.raises(StoreError):
            retriever.retrieve(
                "anything", role=AgentRole.DEBUGGER, scope=RetrievalScope.ALL_ROLES
            )

    def test_evaluation_works_after_the_freeze(
        self, corpus, sample_episodes, memory_embedder, memory_config
    ):
        corpus.add(sample_episodes)
        corpus.freeze()
        retriever = MemoryRetriever(corpus.store, memory_embedder, memory_config)

        result = retriever.retrieve(
            "sum the values above a threshold",
            role=AgentRole.DEBUGGER,
            scope=RetrievalScope.ALL_ROLES,
        )

        assert result.store_frozen is True

    def test_held_out_items_can_be_declared_before_indexing(
        self, corpus, sample_episodes
    ):
        corpus.hold_out({sample_episodes[0].task_id})

        with pytest.raises(HoldoutViolationError):
            corpus.add(sample_episodes)


class TestSnapshotIdentity:
    def test_a_snapshot_records_the_store_and_the_schema(self, corpus, sample_episodes):
        corpus.add(sample_episodes)

        snapshot = corpus.freeze()

        assert snapshot.collection == "protocol"
        assert snapshot.store_version == "p1"
        assert snapshot.store_backend == "memory"
        assert snapshot.schema_version

    def test_the_identity_string_is_short_and_specific(self, corpus, sample_episodes):
        corpus.add(sample_episodes)

        identity = corpus.freeze().identity

        assert identity.startswith("p1@")

    def test_two_different_corpora_do_not_claim_the_same_identity(
        self, memory_embedder, sample_episodes
    ):
        first = MemoryCorpus(store=InMemoryEpisodeStore(), embedder=memory_embedder)
        second = MemoryCorpus(store=InMemoryEpisodeStore(), embedder=memory_embedder)
        first.add(sample_episodes)
        second.add(sample_episodes[:2])

        assert not first.freeze().describes_same_corpus(second.freeze())

    def test_the_same_corpus_claims_the_same_identity(
        self, memory_embedder, sample_episodes
    ):
        first = MemoryCorpus(store=InMemoryEpisodeStore(), embedder=memory_embedder)
        second = MemoryCorpus(store=InMemoryEpisodeStore(), embedder=memory_embedder)
        first.add(sample_episodes)
        second.add(sample_episodes)

        assert first.freeze().describes_same_corpus(second.freeze())

    def test_a_snapshot_serialises(self, corpus, sample_episodes):
        corpus.add(sample_episodes)

        snapshot = corpus.freeze()

        assert StoreSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot

    def test_snapshotting_does_not_freeze(self, corpus, sample_episodes):
        corpus.add(sample_episodes)

        snapshot = snapshot_of(corpus.store)

        assert snapshot.frozen is False
        assert corpus.is_frozen is False


class TestEveryRetrievalCarriesTheStoreVersion:
    def test_the_store_version_is_on_every_record(self, pipeline, heldout_task):
        for scope in RetrievalScope:
            bundle = pipeline.context_for(
                heldout_task, role=AgentRole.DEBUGGER, scope=scope
            )

            assert bundle.retrieval.store_version == "test-v1"
            assert bundle.retrieval.collection == "test_episodes"

    def test_the_frozen_flag_is_on_every_record(self, pipeline, heldout_task):
        for scope in RetrievalScope:
            bundle = pipeline.context_for(
                heldout_task, role=AgentRole.DEBUGGER, scope=scope
            )

            assert bundle.retrieval.store_frozen is True
