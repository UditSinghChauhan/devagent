"""Provider-agnostic LLM gateway (Milestone 2).

Agent code calls :class:`LLMGateway` and speaks the shared
:class:`~devagent.schemas.LLMRequest` / ``LLMResponse`` contracts. No module
outside :mod:`devagent.llm.providers` imports a vendor SDK.
"""

from __future__ import annotations

from devagent.llm.base import LLMProvider, ProviderCapabilities
from devagent.llm.cache import (
    CACHE_KEY_FIELDS,
    CACHE_SCHEMA_VERSION,
    NullCache,
    ResponseCache,
    cache_key_payload,
    compute_cache_key,
)
from devagent.llm.errors import (
    AllProvidersFailedError,
    AuthenticationError,
    InfrastructureError,
    InvalidRequestError,
    LLMError,
    ModelNotFoundError,
    ProviderConnectionError,
    ProviderError,
    ProviderNotAvailableError,
    ProviderNotRegisteredError,
    ProviderOverloadedError,
    ProviderTimeoutError,
    QuotaExhausted,
    RateLimitError,
    ServerQuotaExhausted,
    TransientProviderError,
)
from devagent.llm.gateway import LLMGateway, RecordSink
from devagent.llm.pricing import Pricing, estimate_cost_usd
from devagent.llm.providers import (
    AnthropicProvider,
    GeminiProvider,
    available_providers,
    create_provider,
    register_provider,
)
from devagent.llm.ratelimit import ModelLimits, RateLimitConfig, RateLimiter, RequestBudget
from devagent.llm.redaction import SecretRedactor, redact
from devagent.llm.retry import RetryPolicy

__all__ = [
    # gateway
    "LLMGateway",
    "RecordSink",
    # provider interface
    "LLMProvider",
    "ProviderCapabilities",
    "available_providers",
    "create_provider",
    "register_provider",
    "GeminiProvider",
    "AnthropicProvider",
    # retry
    "RetryPolicy",
    # cache
    "ResponseCache",
    "NullCache",
    "compute_cache_key",
    "cache_key_payload",
    "CACHE_KEY_FIELDS",
    "CACHE_SCHEMA_VERSION",
    # cost
    "Pricing",
    "estimate_cost_usd",
    # redaction
    "redact",
    "SecretRedactor",
    # rate limiting
    "RateLimiter",
    "RateLimitConfig",
    "ModelLimits",
    "RequestBudget",
    # errors
    "LLMError",
    "InfrastructureError",
    "QuotaExhausted",
    "ProviderError",
    "TransientProviderError",
    "RateLimitError",
    "ServerQuotaExhausted",
    "ProviderOverloadedError",
    "ProviderTimeoutError",
    "ProviderConnectionError",
    "AuthenticationError",
    "InvalidRequestError",
    "ModelNotFoundError",
    "ProviderNotAvailableError",
    "ProviderNotRegisteredError",
    "AllProvidersFailedError",
]
