"""The resolved experiment configuration, and what it refuses to leave vague."""

from __future__ import annotations

import json

import pytest

from devagent.experiment.config import (
    CONFIG_FILENAME,
    build_experiment_config,
    git_revision,
    prompt_identities,
    write_config,
)
from devagent.schemas import (
    AgentRole,
    ExperimentConfig,
    MemoryConfig,
    RetrievalScope,
    TaskType,
)


class TestResolution:
    def test_it_records_the_model_identity(self, pilot_config):
        assert pilot_config.provider
        assert pilot_config.model_name
        assert pilot_config.model_snapshot

    def test_it_records_the_task_material_identity(self, pilot_config, tiny_manifest):
        assert pilot_config.manifest_version == tiny_manifest.version
        assert pilot_config.manifest_hash == tiny_manifest.manifest_hash
        assert pilot_config.manifest_item_count == len(tiny_manifest.items)

    def test_it_records_the_warm_up_material_separately(self, pilot_config):
        assert pilot_config.warmup_manifest_hash
        assert pilot_config.warmup_manifest_hash != pilot_config.manifest_hash

    def test_it_records_the_embedding_pin_and_the_implementation(self, pilot_config):
        # The pin is what the run required; the implementation is what provided
        # it. Recording one without the other loses a fact worth having.
        assert pilot_config.embedding_backend == "minilm"
        assert pilot_config.embedding_implementation == "chroma-onnx"
        assert pilot_config.embedding_model == "all-MiniLM-L6-v2"
        assert pilot_config.embedding_dim == 384

    def test_it_records_the_store_snapshot(self, pilot_config):
        assert pilot_config.store_version
        assert pilot_config.store_identity
        assert pilot_config.store_frozen is True

    def test_it_records_the_exact_item_order(self, pilot_config, tiny_manifest):
        assert pilot_config.item_order == [item.item_id for item in tiny_manifest.items]

    def test_it_records_the_execution_environment(self, pilot_config):
        assert pilot_config.python_version
        assert pilot_config.platform
        assert pilot_config.devagent_version

    def test_it_records_prompt_fingerprints(self, pilot_config):
        assert pilot_config.prompts
        for prompt in pilot_config.prompts:
            assert prompt.fingerprint

    def test_prompts_are_resolved_from_the_registry(self):
        from devagent.agents.prompts import get_prompt
        from devagent.agents.registry import get_agent_class

        identities = prompt_identities([AgentRole.CODE_GENERATOR])

        template = get_prompt(get_agent_class(AgentRole.CODE_GENERATOR).prompt_id)
        assert identities[0].fingerprint == template.fingerprint
        assert identities[0].version == template.version

    def test_prompt_lookup_by_role(self, pilot_config):
        assert pilot_config.prompt_for(AgentRole.DEBUGGER) is not None

    def test_the_git_revision_is_optional_but_typed(self):
        revision, dirty = git_revision()

        assert revision is None or isinstance(revision, str)
        assert dirty is None or isinstance(dirty, bool)


class TestNoSecrets:
    def test_the_configuration_has_no_credential_field(self):
        fields = set(ExperimentConfig.model_fields)

        assert not [name for name in fields if "key" in name or "secret" in name]

    def test_a_serialised_configuration_contains_no_credential(self, pilot_config):
        payload = pilot_config.model_dump_json()

        assert "test-key-not-a-real-credential" not in payload
        for marker in ("api_key", "API_KEY", "provider_api_key"):
            assert marker not in payload


class TestValidation:
    def _fields(self, **overrides):
        fields = dict(
            experiment_id="e",
            run_id="r",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.CODE_GENERATION],
            manifest_version="v",
            manifest_hash="sha256:abc",
            provider="gemini",
            model_name="m",
            model_snapshot="m",
            temperature=1.0,
            memory=MemoryConfig(),
            embedding_backend="minilm",
            embedding_model="all-MiniLM-L6-v2",
            embedding_dim=384,
            store_backend="chroma",
            store_collection="c",
            store_version="v1",
        )
        fields.update(overrides)
        return fields

    def test_at_least_one_condition_is_required(self):
        with pytest.raises(Exception):
            ExperimentConfig(**self._fields(conditions=[]))

    def test_at_least_one_task_type_is_required(self):
        with pytest.raises(Exception):
            ExperimentConfig(**self._fields(task_types=[]))

    def test_a_memory_condition_requires_a_store(self):
        with pytest.raises(Exception):
            ExperimentConfig(
                **self._fields(
                    conditions=[RetrievalScope.ALL_ROLES], store_version=""
                )
            )

    def test_unknown_fields_are_refused(self):
        with pytest.raises(Exception):
            ExperimentConfig(**self._fields(fudge_factor=1.5))

    def test_planned_cells_cover_the_matrix(self):
        config = ExperimentConfig(
            **self._fields(
                conditions=[RetrievalScope.NONE, RetrievalScope.OWN_ROLE],
                task_types=[TaskType.CODE_GENERATION, TaskType.DEBUGGING],
            )
        )

        assert len(config.planned_cells) == 4
        assert config.condition_labels == ["S0", "S1"]


class TestPersistence:
    def test_it_round_trips_through_json(self, pilot_config):
        restored = ExperimentConfig.model_validate_json(pilot_config.model_dump_json())

        assert restored == pilot_config

    def test_writing_produces_readable_json(self, pilot_config, tmp_path):
        path = write_config(pilot_config, tmp_path)

        payload = json.loads(path.read_text())
        assert path.name == CONFIG_FILENAME
        assert payload["experiment_id"] == pilot_config.experiment_id

    def test_an_existing_configuration_is_never_overwritten(self, pilot_config, tmp_path):
        write_config(pilot_config, tmp_path)

        # Overwriting would erase the record of what a previous run in this
        # directory actually executed under.
        with pytest.raises(FileExistsError):
            write_config(pilot_config, tmp_path)
