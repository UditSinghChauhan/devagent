"""Episode stores: writes, filters, persistence, and the freeze protocol.

Both backends are exercised through the same tests. That is the point of the
protocol: a corpus built in memory for a test and a corpus built in ChromaDB
for a run must answer the same eligibility filters, or the tests are about a
store nobody uses.
"""

from __future__ import annotations

import pytest

from devagent.memory.errors import FrozenStoreError, StoreError
from devagent.memory.snapshot import StoreSnapshot
from devagent.memory.store import (
    STORE_SCHEMA_VERSION,
    ChromaEpisodeStore,
    EpisodeStore,
    InMemoryEpisodeStore,
    StoredEpisode,
    cosine_similarity,
    episode_metadata,
)

chromadb = pytest.importorskip("chromadb", reason="ChromaDB backend not installed")


@pytest.fixture(params=["memory", "chroma"])
def store(request, tmp_path):
    if request.param == "memory":
        return InMemoryEpisodeStore(collection="test_episodes", store_version="test-v1")
    return ChromaEpisodeStore(
        persist_directory=str(tmp_path / "chroma"),
        collection="test_episodes",
        store_version="test-v1",
    )


@pytest.fixture
def entries(sample_episodes, memory_embedder):
    from devagent.memory.episodes import episode_document

    documents = [episode_document(episode) for episode in sample_episodes]
    vectors = memory_embedder.embed_documents(documents)
    return [
        StoredEpisode(episode=episode, document=document, vector=vector)
        for episode, document, vector in zip(sample_episodes, documents, vectors)
    ]


class TestProtocol:
    def test_both_backends_satisfy_the_protocol(self, store):
        assert isinstance(store, EpisodeStore)

    def test_the_backend_names_itself(self, store):
        assert store.backend_name in ("memory", "chroma")

    def test_the_metadata_schema_is_versioned(self, sample_episodes):
        metadata = episode_metadata(sample_episodes[0])

        assert metadata["schema_version"] == STORE_SCHEMA_VERSION

    def test_metadata_holds_only_scalars(self, sample_episodes):
        # Chroma rejects anything else, and a filter over a nested object
        # would not be reviewable anyway.
        for value in episode_metadata(sample_episodes[0]).values():
            assert isinstance(value, (str, int, float, bool))


class TestWriteAndRead:
    def test_episodes_can_be_written_and_counted(self, store, entries):
        store.add(entries)

        assert store.count() == len(entries)

    def test_an_episode_round_trips_through_the_store(self, store, entries):
        store.add(entries)

        restored = store.get(entries[0].episode.episode_id)

        assert restored is not None
        assert restored.episode_hash == entries[0].episode.episode_hash
        assert restored.input_summary == entries[0].episode.input_summary

    def test_an_absent_episode_returns_none(self, store, entries):
        store.add(entries)

        assert store.get("no-such-episode") is None

    def test_writing_nothing_is_harmless(self, store):
        store.add([])

        assert store.count() == 0

    def test_a_write_is_idempotent_by_episode_id(self, store, entries):
        store.add(entries)
        store.add(entries)

        assert store.count() == len(entries)


class TestQuery:
    def test_a_query_returns_scored_hits(self, store, entries, memory_embedder):
        store.add(entries)

        hits = store.query(
            memory_embedder.embed_query("sum the values above a threshold"), k=3
        )

        assert len(hits) == 3
        assert all(-1.0 <= hit.score <= 1.0 for hit in hits)

    def test_hits_come_back_ordered_by_score(self, store, entries, memory_embedder):
        store.add(entries)

        hits = store.query(
            memory_embedder.embed_query("sum the values above a threshold"), k=5
        )

        assert [hit.score for hit in hits] == sorted(
            (hit.score for hit in hits), reverse=True
        )

    def test_k_bounds_the_result(self, store, entries, memory_embedder):
        store.add(entries)

        hits = store.query(memory_embedder.embed_query("anything"), k=2)

        assert len(hits) <= 2

    def test_a_non_positive_k_returns_nothing(self, store, entries, memory_embedder):
        store.add(entries)

        assert store.query(memory_embedder.embed_query("anything"), k=0) == []

    def test_querying_an_empty_store_returns_nothing(self, store, memory_embedder):
        assert store.query(memory_embedder.embed_query("anything"), k=5) == []

    def test_ordering_is_reproducible(self, store, entries, memory_embedder):
        store.add(entries)
        vector = memory_embedder.embed_query("sum the values above a threshold")

        first = [hit.episode.episode_id for hit in store.query(vector, k=5)]
        second = [hit.episode.episode_id for hit in store.query(vector, k=5)]

        assert first == second


class TestMetadataFilters:
    def test_a_role_filter_restricts_the_result(self, store, entries, memory_embedder):
        store.add(entries)

        hits = store.query(
            memory_embedder.embed_query("threshold"),
            k=10,
            where={"role": {"$in": ["debugger"]}},
        )

        assert hits
        assert {hit.episode.role.value for hit in hits} == {"debugger"}

    def test_a_family_filter_restricts_the_result(self, store, entries, memory_embedder):
        store.add(entries)

        hits = store.query(
            memory_embedder.embed_query("threshold"),
            k=10,
            where={"task_family_id": "fam-config"},
        )

        assert {hit.episode.family for hit in hits} == {"fam-config"}

    def test_an_exclusion_filter_removes_a_task(self, store, entries, memory_embedder):
        store.add(entries)

        hits = store.query(
            memory_embedder.embed_query("threshold"),
            k=10,
            where={"task_id": {"$nin": ["task-sum"]}},
        )

        assert "task-sum" not in {hit.episode.task_id for hit in hits}

    def test_counting_honours_the_filter(self, store, entries):
        store.add(entries)

        assert store.count({"role": {"$in": ["test_generator"]}}) == 2

    def test_a_filter_matching_nothing_returns_nothing(
        self, store, entries, memory_embedder
    ):
        store.add(entries)

        hits = store.query(
            memory_embedder.embed_query("threshold"), k=5, where={"role": "architect"}
        )

        assert hits == []


class TestFreeze:
    def test_a_fresh_store_is_not_frozen(self, store):
        assert store.is_frozen is False

    def test_freezing_returns_a_snapshot(self, store, entries):
        store.add(entries)

        snapshot = store.freeze()

        assert isinstance(snapshot, StoreSnapshot)
        assert snapshot.frozen is True
        assert snapshot.episode_count == len(entries)
        assert snapshot.schema_version == STORE_SCHEMA_VERSION

    def test_a_frozen_store_refuses_writes(self, store, entries):
        store.add(entries)
        store.freeze()

        with pytest.raises(FrozenStoreError):
            store.add(entries)

    def test_a_frozen_store_still_serves_queries(self, store, entries, memory_embedder):
        store.add(entries)
        store.freeze()

        hits = store.query(memory_embedder.embed_query("threshold"), k=3)

        assert hits

    def test_writes_can_be_allowed_explicitly(self, tmp_path, entries):
        store = InMemoryEpisodeStore(allow_writes_when_frozen=True)
        store.add(entries)
        store.freeze()

        store.add(entries)  # the deliberately-online case

        assert store.count() == len(entries)

    def test_the_snapshot_fingerprints_the_corpus(self, store, entries):
        store.add(entries[:3])
        first = store.snapshot()

        store.add(entries[3:])
        second = store.snapshot()

        assert first.episode_ids_hash != second.episode_ids_hash
        assert first.describes_same_corpus(second) is False

    def test_the_same_corpus_fingerprints_identically(self, entries, tmp_path):
        left = InMemoryEpisodeStore(collection="paired_corpus", store_version="v1")
        right = ChromaEpisodeStore(
            persist_directory=str(tmp_path / "paired"),
            collection="paired_corpus",
            store_version="v1",
        )
        left.add(entries)
        right.add(entries)

        # The backends are interchangeable for the experiment only if they
        # agree on what corpus they hold.
        assert left.snapshot().describes_same_corpus(right.snapshot())


class TestPersistence:
    def test_a_persistent_store_survives_a_new_client(self, tmp_path, entries):
        path = str(tmp_path / "chroma")
        first = ChromaEpisodeStore(persist_directory=path, collection="episodes")
        first.add(entries)

        second = ChromaEpisodeStore(persist_directory=path, collection="episodes")

        assert second.count() == len(entries)
        assert second.get(entries[0].episode.episode_id) is not None

    def test_a_reopened_store_is_not_frozen_by_accident(self, tmp_path, entries):
        path = str(tmp_path / "chroma")
        first = ChromaEpisodeStore(persist_directory=path, collection="episodes")
        first.add(entries)
        first.freeze()

        second = ChromaEpisodeStore(persist_directory=path, collection="episodes")

        # The freeze is a property of a session, not of the files. Retrieval
        # re-checks it, so a reopened store must be frozen again deliberately.
        assert second.is_frozen is False

    def test_an_ephemeral_store_needs_no_directory(self, entries):
        store = ChromaEpisodeStore(collection="ephemeral")
        store.add(entries)

        assert store.count() == len(entries)
        assert store.persist_directory is None


class TestSimilarityHelper:
    def test_identical_vectors_score_one(self):
        assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)

    def test_orthogonal_vectors_score_zero(self):
        assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)

    def test_a_zero_vector_scores_zero_rather_than_dividing_by_zero(self):
        assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0

    def test_mismatched_dimensions_raise(self):
        with pytest.raises(StoreError):
            cosine_similarity([1.0, 0.0], [1.0, 0.0, 0.0])


class TestBackendsAgree:
    def test_both_backends_rank_the_same_query_the_same_way(
        self, entries, memory_embedder, tmp_path
    ):
        memory = InMemoryEpisodeStore()
        chroma = ChromaEpisodeStore(persist_directory=str(tmp_path / "c"))
        memory.add(entries)
        chroma.add(entries)
        vector = memory_embedder.embed_query("sum the values above a threshold")

        left = memory.query(vector, k=4, where={"split": "warmup"})
        right = chroma.query(vector, k=4, where={"split": "warmup"})

        assert [hit.episode.episode_id for hit in left] == [
            hit.episode.episode_id for hit in right
        ]
        for a, b in zip(left, right):
            assert a.score == pytest.approx(b.score, abs=1e-6)
