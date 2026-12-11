"""Tests for devagent.config -- covers acceptance criteria A and B."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from devagent.config import (
    ConfigurationError,
    InvalidConfigurationError,
    MissingConfigurationError,
    Settings,
    get_settings,
    load_settings,
    reset_settings_cache,
)


class TestValidConfiguration:
    def test_loads_from_environment(self, valid_env):
        settings = load_settings()

        assert (
            settings.provider_api_key.get_secret_value() == valid_env["DEVAGENT_PROVIDER_API_KEY"]
        )
        assert settings.provider == "anthropic"
        assert settings.model_name == "claude-opus-5"
        assert settings.model_snapshot == "claude-opus-5"
        assert settings.temperature == pytest.approx(0.3)
        assert settings.top_k == 7
        assert settings.similarity_threshold == pytest.approx(0.8)
        assert settings.max_episode_chars == 1234
        assert settings.max_memory_tokens == 555

    def test_defaults_applied_when_only_the_key_is_set(self, monkeypatch):
        monkeypatch.setenv("DEVAGENT_PROVIDER_API_KEY", "test-key-not-a-real-credential")

        settings = load_settings()

        # Defaults track the primary provider: Google recommends temperature
        # 1.0 for every Gemini 3 model.
        assert settings.provider == "gemini"
        assert settings.model_name == "gemini-3.8-flash"
        assert settings.model_snapshot == "gemini-3.8-flash"
        assert settings.temperature == pytest.approx(1.0)
        assert settings.top_k == 5
        assert settings.similarity_threshold == pytest.approx(0.75)
        assert settings.max_episode_chars == 8_000
        assert settings.max_memory_tokens == 4_000
        assert settings.log_level == "INFO"

    def test_log_level_is_normalised(self, valid_env):
        assert load_settings().log_level == "DEBUG"

    def test_directories_are_absolute(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DEVAGENT_PROVIDER_API_KEY", "test-key-not-a-real-credential")
        monkeypatch.setenv("DEVAGENT_RUN_DIR", "custom_runs")
        monkeypatch.setenv("DEVAGENT_CACHE_DIR", str(tmp_path / "cache"))

        settings = load_settings()

        assert settings.run_dir.is_absolute()
        assert settings.run_dir.name == "custom_runs"
        assert settings.cache_dir == tmp_path / "cache"

    @pytest.mark.parametrize("variable", ["GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY"])
    def test_accepts_provider_native_key_names(self, monkeypatch, variable):
        monkeypatch.setenv(variable, "test-key-not-a-real-credential")

        assert load_settings().provider_api_key.get_secret_value() == (
            "test-key-not-a-real-credential"
        )

    def test_devagent_variable_wins_over_a_native_one(self, monkeypatch):
        monkeypatch.setenv("DEVAGENT_PROVIDER_API_KEY", "explicit-devagent-key")
        monkeypatch.setenv("GEMINI_API_KEY", "native-key")

        assert load_settings().provider_api_key.get_secret_value() == ("explicit-devagent-key")


class TestMissingConfiguration:
    def test_missing_api_key_raises_named_error(self):
        with pytest.raises(MissingConfigurationError) as excinfo:
            load_settings()

        message = str(excinfo.value)
        assert "provider_api_key" in message
        assert "DEVAGENT_PROVIDER_API_KEY" in message

    def test_missing_configuration_is_not_a_key_error(self):
        """Acceptance criterion 3: a clear named error, never a bare KeyError."""
        with pytest.raises(ConfigurationError) as excinfo:
            load_settings()

        assert not isinstance(excinfo.value, KeyError)
        assert isinstance(excinfo.value, MissingConfigurationError)

    @pytest.mark.parametrize(
        "placeholder",
        ["", "   ", "changeme", "your-api-key-here", "PLACEHOLDER", "<your-api-key>"],
    )
    def test_placeholder_secret_is_not_a_valid_credential(self, monkeypatch, placeholder):
        monkeypatch.setenv("DEVAGENT_PROVIDER_API_KEY", placeholder)

        with pytest.raises(MissingConfigurationError) as excinfo:
            load_settings()

        assert "placeholder" in str(excinfo.value).lower()


class TestInvalidConfiguration:
    @pytest.mark.parametrize(
        ("variable", "value"),
        [
            ("DEVAGENT_TEMPERATURE", "5.0"),
            ("DEVAGENT_TEMPERATURE", "not-a-number"),
            ("DEVAGENT_SIMILARITY_THRESHOLD", "1.5"),
            ("DEVAGENT_TOP_K", "-1"),
            ("DEVAGENT_MAX_MEMORY_TOKENS", "-10"),
            ("DEVAGENT_LOG_LEVEL", "VERBOSE"),
        ],
    )
    def test_out_of_range_values_raise_invalid_configuration(self, monkeypatch, variable, value):
        monkeypatch.setenv("DEVAGENT_PROVIDER_API_KEY", "test-key-not-a-real-credential")
        monkeypatch.setenv(variable, value)

        with pytest.raises(InvalidConfigurationError) as excinfo:
            load_settings()

        assert variable in str(excinfo.value)


class TestSecretHandling:
    def test_repr_does_not_leak_the_key(self, valid_env):
        settings = load_settings()

        assert valid_env["DEVAGENT_PROVIDER_API_KEY"] not in repr(settings)

    def test_redacted_masks_the_key(self, valid_env):
        redacted = load_settings().redacted()

        assert redacted["provider_api_key"] == "***redacted***"
        assert valid_env["DEVAGENT_PROVIDER_API_KEY"] not in str(redacted)

    def test_run_config_snapshot_contains_no_secret(self, valid_env):
        run_config = load_settings().to_run_config("run_20260907T000000000000Z_abcdef12")

        serialised = run_config.model_dump_json()
        assert valid_env["DEVAGENT_PROVIDER_API_KEY"] not in serialised
        assert run_config.model_snapshot == "claude-opus-5"
        assert run_config.top_k == 7


class TestSettingsCache:
    def test_get_settings_is_cached(self, valid_env):
        assert get_settings() is get_settings()

    def test_reset_clears_the_cache(self, valid_env):
        first = get_settings()
        reset_settings_cache()

        assert get_settings() is not first

    def test_settings_are_immutable(self, valid_env):
        settings = load_settings()

        with pytest.raises(ValidationError):
            settings.temperature = 1.0


def test_package_imports_without_configuration():
    """Acceptance criterion 2: importing must not require credentials."""
    import importlib

    module = importlib.import_module("devagent")

    assert module.__version__
    assert issubclass(module.MissingConfigurationError, module.ConfigurationError)


def test_env_example_lists_every_setting():
    """The template must stay in sync with the Settings model."""
    example = Path(__file__).resolve().parents[2] / ".env.example"
    content = example.read_text(encoding="utf-8")

    for name in Settings.model_fields:
        assert f"DEVAGENT_{name.upper()}" in content, f"{name} missing from .env.example"
