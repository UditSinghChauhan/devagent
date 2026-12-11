"""Provider registry.

Configuration names a provider as a string; this registry turns that string
into an adapter. Keeping the mapping in one place means the gateway never
imports a vendor SDK, and a new provider is one module plus one registration.

Only real providers belong here. Test doubles live in the test suite, so that
no code path in the shipped package can return a fabricated completion.
"""

from __future__ import annotations

from typing import Callable, Optional

from devagent.llm.base import LLMProvider
from devagent.llm.errors import ProviderNotRegisteredError
from devagent.llm.providers.anthropic import PROVIDER_NAME as ANTHROPIC
from devagent.llm.providers.anthropic import AnthropicProvider
from devagent.llm.providers.gemini import PROVIDER_NAME as GEMINI
from devagent.llm.providers.gemini import GeminiProvider

__all__ = [
    "ProviderFactory",
    "register_provider",
    "unregister_provider",
    "available_providers",
    "create_provider",
    "GeminiProvider",
    "AnthropicProvider",
]

#: ``(api_key, base_url, timeout_seconds) -> LLMProvider``
ProviderFactory = Callable[..., LLMProvider]

_REGISTRY: dict[str, ProviderFactory] = {}


def register_provider(name: str, factory: ProviderFactory) -> None:
    """Register ``factory`` under ``name`` (case-insensitive)."""
    _REGISTRY[name.strip().lower()] = factory


def unregister_provider(name: str) -> None:
    """Remove a registration. Used by tests to restore the default registry."""
    _REGISTRY.pop(name.strip().lower(), None)


def available_providers() -> tuple[str, ...]:
    """Names that :func:`create_provider` can build, sorted."""
    return tuple(sorted(_REGISTRY))


def create_provider(
    name: str,
    *,
    api_key: str,
    base_url: Optional[str] = None,
    timeout_seconds: float = 120.0,
) -> LLMProvider:
    """Build the adapter registered under ``name``.

    Raises:
        ProviderNotRegisteredError: ``name`` has no adapter. This is a
            configuration mistake, so it is raised loudly rather than being
            quietly skipped.
    """
    key = (name or "").strip().lower()
    factory = _REGISTRY.get(key)
    if factory is None:
        known = ", ".join(available_providers()) or "(none registered)"
        raise ProviderNotRegisteredError(
            f"Unknown LLM provider {name!r}. Registered providers: {known}. "
            f"Set $DEVAGENT_PROVIDER to one of them.",
            provider=name,
        )
    return factory(api_key=api_key, base_url=base_url, timeout_seconds=timeout_seconds)


# Both adapters import their vendor SDK lazily, so registering them costs
# nothing and neither package is required for DevAgent to start.
register_provider(GEMINI, GeminiProvider)
register_provider(ANTHROPIC, AnthropicProvider)
