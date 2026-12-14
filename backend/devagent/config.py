"""Typed application configuration for DevAgent.

Configuration is resolved once, from the process environment (optionally
seeded by a ``.env`` file), into an immutable :class:`Settings` object.

Design rules enforced here:

* Secrets are read from the environment only -- never from source, never from
  a committed file. ``.env`` is git-ignored; ``.env.example`` carries names and
  placeholder comments only.
* Placeholder values shipped in ``.env.example`` are explicitly rejected, so a
  developer who copies the template without filling it in gets a clear error
  instead of an authentication failure at the first provider call.
* A missing or invalid required setting raises :class:`ConfigurationError`,
  a named error with an actionable message -- never a bare ``KeyError``.
* Importing :mod:`devagent` does **not** load configuration. Settings are
  resolved lazily via :func:`get_settings`, so tooling and tests can import the
  package without credentials present.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from pydantic import (
    AliasChoices,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from devagent.schemas import RunConfig

__all__ = [
    "ConfigurationError",
    "MissingConfigurationError",
    "InvalidConfigurationError",
    "Settings",
    "get_settings",
    "load_settings",
    "reset_settings_cache",
    "PROJECT_ROOT",
    "ENV_PREFIX",
    "REDACTED",
]

#: Repository root: ``<root>/backend/devagent/config.py`` -> ``<root>``.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

#: Environment variables are namespaced to avoid collisions with other tools.
ENV_PREFIX = "DEVAGENT_"

#: Values copied verbatim from ``.env.example`` (repository root).
#: Treated as "not configured".
_PLACEHOLDER_SECRETS = frozenset(
    {
        "",
        "changeme",
        "change-me",
        "placeholder",
        "todo",
        "none",
        "null",
        "your-api-key",
        "your-api-key-here",
        "your_api_key_here",
        "sk-xxx",
        "sk-your-key-here",
        "<your-api-key>",
    }
)

#: Marker embedded in placeholder-rejection errors so they are reported as
#: "not configured" rather than "misconfigured".
_PLACEHOLDER_MARKER = "unfilled placeholder"

#: Placeholder written wherever a secret would otherwise appear.
REDACTED = "***redacted***"

#: Settings holding credentials. Kept in one place so redaction cannot
#: fall out of sync with the model when a provider is added.
_SECRET_FIELDS = ("provider_api_key", "fallback_provider_api_key")

_VALID_LOG_LEVELS = ("CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET")


class ConfigurationError(RuntimeError):
    """Base class for every configuration failure raised by DevAgent."""


class MissingConfigurationError(ConfigurationError):
    """A required setting was absent, empty, or left as a template placeholder."""


class InvalidConfigurationError(ConfigurationError):
    """A setting was supplied but failed validation (wrong type or out of range)."""


class Settings(BaseSettings):
    """All runtime configuration for a DevAgent process.

    Populate via environment variables prefixed with ``DEVAGENT_``
    (e.g. ``DEVAGENT_TEMPERATURE=0.1``), or a ``.env`` file at the repo root.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        # Allow load_settings(provider_api_key=...) as well as the environment
        # alias, so the documented keyword-override contract holds for every
        # field -- including the ones that carry provider-native aliases.
        populate_by_name=True,
        extra="ignore",
        frozen=True,
        protected_namespaces=(),
    )

    # ---- Provider credentials (required) ----------------------------------
    provider_api_key: SecretStr = Field(
        description="API key for the configured LLM provider. Environment only.",
        validation_alias=AliasChoices(
            "DEVAGENT_PROVIDER_API_KEY",
            # Provider-native names, so an existing shell already set up for a
            # vendor SDK works without duplicating the variable.
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "ANTHROPIC_API_KEY",
        ),
    )

    # ---- Provider / model selection ---------------------------------------
    provider: str = Field(
        default="gemini",
        description="LLM provider name; must be registered in devagent.llm.providers.",
    )
    model_name: str = Field(default="gemini-3.8-flash", description="Model to call.")
    model_snapshot: str = Field(
        default="gemini-3.8-flash",
        description=(
            "Exact pinned model version recorded with every run, so results "
            "remain attributable after the provider rotates its aliases."
        ),
    )

    # ---- Generation parameters --------------------------------------------
    temperature: float = Field(
        default=1.0,
        ge=0.0,
        le=2.0,
        description=(
            "Sampling temperature. The default follows the primary provider's "
            "guidance: Google recommends 1.0 for all Gemini 3 models and warns "
            "that lower values can cause looping or degraded reasoning. A "
            "different value is sent unchanged, with an advisory recorded."
        ),
    )

    # ---- Retrieval parameters (contracts for a later milestone) -----------
    top_k: NonNegativeInt = Field(
        default=5, description="Number of memory items to retrieve per query."
    )
    similarity_threshold: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        description="Minimum similarity score for a retrieved item to be used.",
    )

    # ---- Memory budgets ----------------------------------------------------
    max_episode_chars: NonNegativeInt = Field(
        default=8_000, description="Character cap applied when persisting an episode."
    )
    max_memory_tokens: NonNegativeInt = Field(
        default=4_000, description="Token budget for memory injected into a prompt."
    )

    # ---- Filesystem locations ---------------------------------------------
    cache_dir: Path = Field(default=PROJECT_ROOT / ".cache" / "devagent")
    state_dir: Path = Field(
        default=PROJECT_ROOT / "state" / "devagent",
        description=(
            "Durable state that deleting cache_dir must not touch: the rate-limit "
            "ledger. Never inside cache_dir."
        ),
    )
    run_dir: Path = Field(default=PROJECT_ROOT / "runs")

    # ---- Generation limits (Milestone 2) -----------------------------------
    max_tokens: PositiveInt = Field(
        default=16_000,
        description=(
            "Default output-token ceiling for a model call. Kept generous: "
            "hitting the cap truncates a completion mid-thought."
        ),
    )
    request_timeout_seconds: PositiveFloat = Field(
        default=120.0, description="Per-attempt HTTP timeout for a provider call."
    )
    provider_base_url: Optional[str] = Field(
        default=None,
        description="Override the provider endpoint (proxy or gateway). Optional.",
    )

    # ---- Fallback provider (Milestone 2; entirely optional) ----------------
    fallback_provider: Optional[str] = Field(
        default=None,
        description=(
            "Secondary provider name. When unset there is no fallback, and "
            "that is a supported configuration -- startup must not require it."
        ),
    )
    fallback_provider_api_key: Optional[SecretStr] = Field(
        default=None,
        description="Credential for the fallback provider. Environment only.",
    )
    fallback_model_name: Optional[str] = None
    fallback_model_snapshot: Optional[str] = None

    # ---- Retry policy (Milestone 2) ----------------------------------------
    max_retries: NonNegativeInt = Field(
        default=3,
        description=(
            "Retries *after* the initial attempt. 0 disables retrying. The "
            "count is bounded, so a provider outage cannot loop forever."
        ),
    )
    retry_initial_backoff_seconds: NonNegativeFloat = Field(default=0.5)
    retry_max_backoff_seconds: NonNegativeFloat = Field(default=8.0)
    retry_backoff_multiplier: float = Field(default=2.0, ge=1.0)
    retry_jitter: bool = Field(
        default=True,
        description="Randomise backoff to avoid synchronised retry storms.",
    )

    # ---- Response cache (Milestone 2) --------------------------------------
    cache_enabled: bool = Field(default=True)
    cache_persist: bool = Field(
        default=True,
        description="Also write cache entries under cache_dir, not just memory.",
    )

    # ---- Client-side rate limiting (v1 W1) --------------------------------
    rate_limit_enabled: bool = Field(
        default=True,
        description=(
            "Meter real provider calls against per-model RPM/TPM/RPD limits and "
            "budgets, with a persistent daily ledger under state_dir/ratelimit."
        ),
    )
    rate_limits_file: Path = Field(
        default=PROJECT_ROOT / "config" / "rate_limits.json",
        description="Per-model limits and request budgets (JSON).",
    )

    # ---- Pricing (optional; enables the provider-independent cost field) ---
    input_token_cost_per_million: Optional[NonNegativeFloat] = Field(
        default=None,
        description=(
            "USD per million input tokens. Cost is reported only when both "
            "price settings are supplied -- it is never guessed from a "
            "built-in table that would silently go stale."
        ),
    )
    output_token_cost_per_million: Optional[NonNegativeFloat] = Field(
        default=None, description="USD per million output tokens."
    )

    # ---- Observability -----------------------------------------------------
    log_level: str = Field(default="INFO")
    log_prompts: bool = Field(
        default=False,
        description=(
            "Include prompt and completion text in LLM log records. OFF by "
            "default: prompts may carry proprietary source code."
        ),
    )
    log_prompt_max_chars: NonNegativeInt = Field(
        default=2_000,
        description="Truncation applied to logged prompt text when enabled.",
    )

    # ---- Validators --------------------------------------------------------
    @field_validator("provider_api_key")
    @classmethod
    def _reject_placeholder_secret(cls, value: SecretStr) -> SecretStr:
        raw = (value.get_secret_value() or "").strip()
        if raw.lower() in _PLACEHOLDER_SECRETS:
            raise ValueError(
                f"looks like an {_PLACEHOLDER_MARKER} from .env.example; "
                "set a real credential in your environment"
            )
        return SecretStr(raw)

    @field_validator("fallback_provider_api_key")
    @classmethod
    def _reject_placeholder_fallback_secret(cls, value: Optional[SecretStr]) -> Optional[SecretStr]:
        if value is None:
            return None
        raw = (value.get_secret_value() or "").strip()
        if raw.lower() in _PLACEHOLDER_SECRETS:
            # An unfilled fallback placeholder means "no fallback configured",
            # which is a supported state -- so drop it rather than failing.
            return None
        return SecretStr(raw)

    @field_validator("provider", "model_name", "model_snapshot")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped

    @field_validator(
        "fallback_provider",
        "fallback_model_name",
        "fallback_model_snapshot",
        "provider_base_url",
    )
    @classmethod
    def _blank_optional_to_none(cls, value: Optional[str]) -> Optional[str]:
        """Treat an empty environment variable as "not set"."""
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _check_retry_bounds(self) -> "Settings":
        if self.retry_max_backoff_seconds < self.retry_initial_backoff_seconds:
            raise ValueError("retry_max_backoff_seconds must be >= retry_initial_backoff_seconds")
        return self

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in _VALID_LOG_LEVELS:
            raise ValueError(f"must be one of {', '.join(_VALID_LOG_LEVELS)}")
        return level

    @field_validator("cache_dir", "state_dir", "run_dir", "rate_limits_file")
    @classmethod
    def _absolutise(cls, value: Path) -> Path:
        return value if value.is_absolute() else (PROJECT_ROOT / value).resolve()

    @model_validator(mode="after")
    def _state_outside_cache(self) -> "Settings":
        # Deleting the cache must never delete the ledger with it.
        state, cache = self.state_dir.resolve(), self.cache_dir.resolve()
        if state == cache or cache in state.parents:
            raise ValueError(f"state_dir ({state}) must not be inside cache_dir ({cache})")
        return self

    # ---- Helpers -----------------------------------------------------------
    def to_run_config(self, run_id: str, **overrides: Any) -> RunConfig:
        """Build the secret-free reproducibility snapshot for a run."""
        fields: dict[str, Any] = {
            "run_id": run_id,
            "provider": self.provider,
            "model_name": self.model_name,
            "model_snapshot": self.model_snapshot,
            "temperature": self.temperature,
            "top_k": self.top_k,
            "similarity_threshold": self.similarity_threshold,
            "max_episode_chars": self.max_episode_chars,
            "max_memory_tokens": self.max_memory_tokens,
            "log_level": self.log_level,
            "max_tokens": self.max_tokens,
            "fallback_provider": self.fallback_provider,
            "fallback_model_snapshot": self.fallback_model_snapshot,
        }
        fields.update(overrides)
        return RunConfig(**fields)

    def redacted(self) -> dict[str, Any]:
        """Settings as a plain dict, safe to log or serialise (secrets masked)."""
        data = self.model_dump(mode="json")
        for field in _SECRET_FIELDS:
            if data.get(field) is not None:
                data[field] = REDACTED
        return data

    def secret_values(self) -> tuple[str, ...]:
        """Every configured secret, for scrubbing before anything is logged."""
        secrets = []
        for field in _SECRET_FIELDS:
            value = getattr(self, field, None)
            if value is not None:
                raw = value.get_secret_value()
                if raw:
                    secrets.append(raw)
        return tuple(secrets)

    def has_fallback(self) -> bool:
        """True when a secondary provider is configured. Never required."""
        return self.fallback_provider is not None


def _env_var_index() -> dict[str, tuple[str, str]]:
    """Map every accepted config key to ``(field_name, primary_env_var)``.

    A field may be reachable through several environment variables (the API key
    accepts provider-native names such as ``ANTHROPIC_API_KEY``). Pydantic
    reports errors under whichever key it looked for, so both the canonical
    field names and their aliases must resolve back to a readable pair.
    """
    index: dict[str, tuple[str, str]] = {}
    for name, field in Settings.model_fields.items():
        alias = field.validation_alias
        choices = list(getattr(alias, "choices", [])) if alias is not None else []
        keys = [str(choice) for choice in choices if isinstance(choice, str)]
        primary = keys[0] if keys else f"{ENV_PREFIX}{name.upper()}"
        for key in [name, *keys]:
            index[key.lower()] = (name, primary)
    return index


def _format_validation_error(error: ValidationError) -> tuple[str, bool]:
    """Render a pydantic error as an actionable message.

    Returns the message plus a flag indicating whether *every* problem was a
    missing required value, which selects the concrete exception subclass.
    """
    index = _env_var_index()
    lines: list[str] = []
    all_missing = True
    for item in error.errors():
        if not item["loc"]:
            # A cross-field (whole-model) rule; no single variable to name.
            all_missing = False
            lines.append(f"  - {item['msg']}")
            continue
        head = str(item["loc"][0])
        field, env_var = index.get(head.lower(), (head, f"{ENV_PREFIX}{head.upper()}"))
        if item["type"] == "missing":
            lines.append(f"  - {field}: required but not set (expected ${env_var})")
        elif _PLACEHOLDER_MARKER in item["msg"]:
            # Still "not configured", so it must not downgrade to invalid.
            lines.append(f"  - {field}: not configured -- ${env_var} still holds a placeholder")
        else:
            all_missing = False
            lines.append(f"  - {field}: {item['msg']} (from ${env_var})")
    body = "\n".join(lines)
    header = "DevAgent configuration is invalid:"
    hint = (
        "\nCopy .env.example to .env at the repository root and fill in "
        "real values, or export the variables in your shell."
    )
    return f"{header}\n{body}{hint}", all_missing


def load_settings(**overrides: Any) -> Settings:
    """Resolve settings from the environment, uncached.

    Raises:
        MissingConfigurationError: A required setting is absent or a placeholder.
        InvalidConfigurationError: A supplied setting failed validation.
    """
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        message, all_missing = _format_validation_error(exc)
        error_cls = MissingConfigurationError if all_missing else InvalidConfigurationError
        raise error_cls(message) from exc


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, resolving them on first use.

    Call :func:`reset_settings_cache` after mutating the environment (tests do).
    """
    return load_settings()


def reset_settings_cache() -> None:
    """Drop the cached :func:`get_settings` value."""
    get_settings.cache_clear()


def env_snapshot() -> dict[str, str]:
    """Names of DevAgent environment variables currently set, with values masked.

    Useful for debugging a misconfigured shell without leaking credentials.
    """
    return {
        key: (REDACTED if "KEY" in key or "SECRET" in key or "TOKEN" in key else value)
        for key, value in sorted(os.environ.items())
        if key.startswith(ENV_PREFIX) or key.endswith("_API_KEY")
    }
