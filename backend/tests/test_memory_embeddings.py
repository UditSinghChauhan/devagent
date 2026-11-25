"""The embedding model: fixed, local, identified, and never silently swapped."""

from __future__ import annotations

import math

import pytest

from devagent.memory.embeddings import (
    BACKENDS,
    HASHING_MODEL_NAME,
    MINILM_DIMENSION,
    MINILM_MODEL_NAME,
    Embedder,
    EmbeddingInfo,
    HashingEmbedder,
    MiniLMEmbedder,
    resolve_embedder,
)
from devagent.memory.errors import EmbeddingBackendUnavailableError, EmbeddingError


class TestContract:
    def test_the_hashing_embedder_satisfies_the_protocol(self, memory_embedder):
        assert isinstance(memory_embedder, Embedder)

    def test_the_minilm_embedder_satisfies_the_protocol(self):
        # Checked structurally, so it holds without downloading any weights.
        assert isinstance(MiniLMEmbedder, type)
        for name in ("info", "embed_documents", "embed_query"):
            assert hasattr(MiniLMEmbedder, name)

    def test_the_planned_model_is_named_and_sized(self):
        assert MINILM_MODEL_NAME == "all-MiniLM-L6-v2"
        assert MINILM_DIMENSION == 384


class TestIdentity:
    def test_the_embedder_reports_its_model(self, memory_embedder):
        info = memory_embedder.info

        assert isinstance(info, EmbeddingInfo)
        assert info.model == HASHING_MODEL_NAME
        assert info.dimension == MINILM_DIMENSION
        assert info.backend == "hashing"
        assert info.version

    def test_the_offline_model_does_not_impersonate_minilm(self, memory_embedder):
        # A stand-in that reported itself as MiniLM would make a fallback
        # invisible in the results, which is the one thing it must not do.
        assert memory_embedder.info.model != MINILM_MODEL_NAME

    def test_identity_serialises_into_metadata(self, memory_embedder):
        metadata = memory_embedder.info.as_metadata()

        assert metadata["embedding_model"] == HASHING_MODEL_NAME
        assert metadata["embedding_dim"] == MINILM_DIMENSION


class TestDeterminism:
    def test_the_same_text_gives_the_same_vector(self, memory_embedder):
        first = memory_embedder.embed_query("sum values above a threshold")
        second = memory_embedder.embed_query("sum values above a threshold")

        assert first == second

    def test_determinism_survives_a_new_instance(self):
        first = HashingEmbedder().embed_query("fix the boundary comparison")
        second = HashingEmbedder().embed_query("fix the boundary comparison")

        assert first == second

    def test_documents_and_queries_agree(self, memory_embedder):
        text = "write boundary tests"

        assert memory_embedder.embed_documents([text])[0] == memory_embedder.embed_query(
            text
        )

    def test_vectors_are_unit_length(self, memory_embedder):
        vector = memory_embedder.embed_query("parse a configuration file")

        assert math.isclose(sum(v * v for v in vector), 1.0, rel_tol=1e-9)

    def test_the_dimension_is_fixed(self, memory_embedder):
        vectors = memory_embedder.embed_documents(["one", "two", "three"])

        assert {len(vector) for vector in vectors} == {MINILM_DIMENSION}

    def test_an_empty_batch_is_not_an_error(self, memory_embedder):
        assert memory_embedder.embed_documents([]) == []


class TestSimilarityIsUsable:
    @staticmethod
    def similarity(embedder, left, right):
        a = embedder.embed_query(left)
        b = embedder.embed_query(right)
        return sum(x * y for x, y in zip(a, b))

    def test_related_texts_score_above_unrelated_ones(self, memory_embedder):
        related = self.similarity(
            memory_embedder,
            "sum the values above a threshold",
            "add up numbers greater than a threshold",
        )
        unrelated = self.similarity(
            memory_embedder,
            "sum the values above a threshold",
            "render an HTML template",
        )

        assert related > unrelated

    def test_identical_text_scores_one(self, memory_embedder):
        score = self.similarity(memory_embedder, "identical", "identical")

        assert math.isclose(score, 1.0, rel_tol=1e-9)


class TestResolution:
    def test_a_pinned_hashing_backend_is_honoured(self):
        embedder = resolve_embedder("hashing")

        assert embedder.info.backend == "hashing"

    def test_an_unknown_backend_is_refused(self):
        with pytest.raises(EmbeddingError):
            resolve_embedder("word2vec")

    def test_the_backend_names_are_the_documented_set(self):
        assert BACKENDS == ("auto", "minilm", "hashing")

    def test_a_pinned_minilm_backend_raises_when_it_is_unavailable(self, monkeypatch):
        def unavailable(prefer):
            raise EmbeddingBackendUnavailableError("minilm", detail="test double")

        monkeypatch.setattr(MiniLMEmbedder, "_resolve", staticmethod(unavailable))

        # A pin must fail loudly. Substituting another model here would change
        # the vector space halfway through an experiment.
        with pytest.raises(EmbeddingBackendUnavailableError):
            resolve_embedder("minilm")

    def test_auto_falls_back_to_hashing_when_minilm_is_unavailable(self, monkeypatch):
        def unavailable(prefer):
            raise EmbeddingBackendUnavailableError("minilm", detail="test double")

        monkeypatch.setattr(MiniLMEmbedder, "_resolve", staticmethod(unavailable))

        embedder = resolve_embedder("auto")

        # The fallback is allowed, but it renames itself, and that name is
        # written onto every retrieval record.
        assert embedder.info.backend == "hashing"
        assert embedder.info.model == HASHING_MODEL_NAME

    def test_a_zero_dimension_is_refused(self):
        with pytest.raises(EmbeddingError):
            HashingEmbedder(0)


class TestNoNetwork:
    def test_embedding_opens_no_socket(self, memory_embedder):
        # The autouse `no_network` fixture makes socket creation raise, so this
        # passing is the proof that embedding is a local computation.
        assert memory_embedder.embed_query("no network needed")

    def test_no_embedding_api_client_is_imported(self):
        import devagent.memory.embeddings as module

        source = module.__file__
        with open(source, encoding="utf-8") as handle:
            text = handle.read()

        for forbidden in ("openai", "cohere", "voyage", "requests.post", "httpx"):
            assert forbidden not in text
