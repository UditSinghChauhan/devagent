"""The refusals: what stops a run whose numbers could not be published."""

from __future__ import annotations

import pytest

from devagent.experiment.errors import PreconditionError
from devagent.experiment.preconditions import (
    REQUIRED_EMBEDDING_BACKEND,
    REQUIRED_EMBEDDING_MODEL,
    assert_ready,
    check_preconditions,
)
from devagent.memory.corpus import MemoryCorpus
from devagent.memory.embeddings import EmbeddingInfo
from devagent.memory.store import InMemoryEpisodeStore
from devagent.schemas import RetrievalScope


class _Embedder:
    """A stand-in that reports whatever identity a test needs it to."""

    def __init__(self, **overrides):
        fields = dict(
            model=REQUIRED_EMBEDDING_MODEL,
            dimension=384,
            backend="chroma-onnx",
            version="onnxruntime-test",
        )
        fields.update(overrides)
        self.info = EmbeddingInfo(**fields)


class TestReadyConfiguration:
    def test_a_complete_configuration_passes(self, pilot_config):
        assert check_preconditions(pilot_config, embedder=_Embedder()) == []

    def test_assert_ready_is_silent_when_ready(self, pilot_config):
        assert_ready(pilot_config, embedder=_Embedder())


class TestEmbeddingEnforcement:
    def test_a_hashing_backend_is_refused(self, pilot_config):
        config = pilot_config.model_copy(update={"embedding_backend": "hashing"})

        failures = check_preconditions(config, embedder=_Embedder())

        assert any(REQUIRED_EMBEDDING_BACKEND in failure for failure in failures)

    def test_another_embedding_model_is_refused(self, pilot_config):
        config = pilot_config.model_copy(update={"embedding_model": "text-embedding-3"})

        failures = check_preconditions(config, embedder=_Embedder())

        assert any("embedding_model" in failure for failure in failures)

    def test_a_wrong_dimension_is_refused(self, pilot_config):
        config = pilot_config.model_copy(update={"embedding_dim": 768})

        assert any("embedding_dim" in f for f in check_preconditions(config))

    def test_a_live_hashing_embedder_is_refused(self, pilot_config, memory_embedder):
        # The pin can say "minilm" while the object in hand is something else.
        # The live check is what catches that.
        failures = check_preconditions(pilot_config, embedder=memory_embedder)

        assert any("not a local MiniLM build" in failure for failure in failures)

    def test_a_live_embedder_of_the_wrong_dimension_is_refused(self, pilot_config):
        failures = check_preconditions(pilot_config, embedder=_Embedder(dimension=256))

        assert any("dimensions" in failure for failure in failures)

    def test_the_memory_config_must_pin_minilm_too(self, pilot_config):
        config = pilot_config.model_copy(
            update={"memory": pilot_config.memory.model_copy(
                update={"embedding_backend": "auto"}
            )}
        )

        failures = check_preconditions(config, embedder=_Embedder())

        assert any("does not pin the MiniLM backend" in f for f in failures)

    def test_the_recorded_implementation_must_be_a_local_build(self, pilot_config):
        config = pilot_config.model_copy(update={"embedding_implementation": "hashing"})

        failures = check_preconditions(config, embedder=_Embedder())

        assert any("implementation" in failure for failure in failures)


class TestFrozenStore:
    def test_an_unfrozen_configuration_is_refused(self, pilot_config):
        config = pilot_config.model_copy(update={"store_frozen": False})

        assert any("frozen" in f for f in check_preconditions(config, embedder=_Embedder()))

    def test_a_live_unfrozen_store_is_refused(self, pilot_config, memory_embedder):
        store = InMemoryEpisodeStore(collection="unfrozen")

        failures = check_preconditions(
            pilot_config, embedder=_Embedder(), store=store
        )

        assert any("is not frozen" in failure for failure in failures)

    def test_an_empty_store_is_refused(self, pilot_config):
        config = pilot_config.model_copy(update={"store_episode_count": 0})

        assert any("no episodes" in f for f in check_preconditions(config, embedder=_Embedder()))

    def test_a_missing_store_version_is_refused(self, pilot_config):
        config = pilot_config.model_copy(
            update={"store_version": "", "conditions": [RetrievalScope.NONE]}
        )

        failures = check_preconditions(
            config, embedder=_Embedder(), require_memory=True
        )

        assert any("version" in failure for failure in failures)


class TestHeldOutSeparation:
    def test_a_contaminated_corpus_is_refused(
        self, pilot_config, memory_embedder, sample_episodes
    ):
        store = InMemoryEpisodeStore(collection="contaminated")
        corpus = MemoryCorpus(store=store, embedder=memory_embedder)
        corpus.add(sample_episodes)
        corpus.freeze()

        failures = check_preconditions(
            pilot_config,
            embedder=_Embedder(),
            store=store,
            held_out_task_ids=[sample_episodes[0].task_id],
        )

        assert any("held-out items have episodes" in failure for failure in failures)

    def test_a_clean_corpus_passes(self, pilot_config, memory_embedder, sample_episodes):
        store = InMemoryEpisodeStore(collection="clean")
        corpus = MemoryCorpus(store=store, embedder=memory_embedder)
        corpus.add(sample_episodes)
        corpus.freeze()

        failures = check_preconditions(
            pilot_config,
            embedder=_Embedder(),
            store=store,
            held_out_task_ids=["task-never-seen"],
        )

        assert failures == []

    def test_separation_cannot_be_asserted_without_a_store(self, pilot_config):
        failures = check_preconditions(
            pilot_config, embedder=_Embedder(), held_out_task_ids=["x"]
        )

        assert any("could not be verified" in failure for failure in failures)


class TestIdentityRequirements:
    def test_a_missing_snapshot_is_refused(self, pilot_config):
        config = pilot_config.model_copy(update={"model_snapshot": ""})

        assert any("model_snapshot" in f for f in check_preconditions(config, embedder=_Embedder()))

    def test_missing_prompts_are_refused(self, pilot_config):
        config = pilot_config.model_copy(update={"prompts": []})

        assert any("prompt identities" in f for f in check_preconditions(config, embedder=_Embedder()))

    def test_a_missing_prompt_fingerprint_is_refused(self, pilot_config):
        prompts = [pilot_config.prompts[0].model_copy(update={"fingerprint": ""})]
        config = pilot_config.model_copy(update={"prompts": prompts})

        assert any("fingerprint" in f for f in check_preconditions(config, embedder=_Embedder()))

    def test_an_empty_manifest_is_refused(self, pilot_config):
        config = pilot_config.model_copy(
            update={"manifest_item_count": 0, "item_order": []}
        )

        assert any("manifest is empty" in f for f in check_preconditions(config, embedder=_Embedder()))

    def test_an_incomplete_item_order_is_refused(self, pilot_config):
        config = pilot_config.model_copy(update={"item_order": []})

        assert any("item order" in f for f in check_preconditions(config, embedder=_Embedder()))


class TestBaselineOnlyCampaigns:
    def test_an_s0_only_campaign_needs_no_store(self, pilot_config):
        config = pilot_config.model_copy(
            update={
                "conditions": [RetrievalScope.NONE],
                "store_frozen": False,
                "store_episode_count": 0,
                "embedding_backend": "hashing",
            }
        )

        # Demanding a frozen corpus from a run that never retrieves would be a
        # check that teaches nobody anything.
        assert check_preconditions(config) == []


class TestFailureReporting:
    def test_every_failure_is_reported_not_just_the_first(self, pilot_config):
        config = pilot_config.model_copy(
            update={"embedding_backend": "hashing", "store_frozen": False, "prompts": []}
        )

        failures = check_preconditions(config, embedder=_Embedder())

        assert len(failures) >= 3

    def test_the_error_carries_the_failures(self, pilot_config):
        config = pilot_config.model_copy(update={"embedding_backend": "hashing"})

        with pytest.raises(PreconditionError) as excinfo:
            assert_ready(config, embedder=_Embedder())

        assert excinfo.value.failures
        assert "refuses to start" in str(excinfo.value)
