"""Provider-agnostic error taxonomy for the LLM gateway.

Two orthogonal properties drive the gateway's control flow, and every error
class declares both explicitly rather than leaving the gateway to guess from a
status code it may not have:

``retryable``
    Whether repeating the *same* request against the *same* provider could
    plausibly succeed. Transient conditions (rate limits, overload, timeouts,
    connection resets) are retryable; a malformed request is not.

``allows_fallback``
    Whether a *different* provider should be tried. An expired credential or a
    model the primary provider does not serve is worth failing over; a request
    the model rejected as invalid would fail identically everywhere, so it is
    not.

A single flag would conflate the two: an authentication failure must not be
retried against the same provider, but is exactly the case fallback exists for.
"""

from __future__ import annotations

from typing import Optional

__all__ = [
    "LLMError",
    "ProviderError",
    "TransientProviderError",
    "RateLimitError",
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


class LLMError(RuntimeError):
    """Base class for every failure surfaced by the LLM gateway."""

    #: Repeating the identical call against the same provider may succeed.
    retryable: bool = False
    #: A different provider should be attempted.
    allows_fallback: bool = False

    def __init__(
        self,
        message: str,
        *,
        provider: Optional[str] = None,
        model_name: Optional[str] = None,
        status_code: Optional[int] = None,
        retry_after_seconds: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.model_name = model_name
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds

    @property
    def error_type(self) -> str:
        """Stable name used in structured logs and call records."""
        return type(self).__name__

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"{self.error_type}(provider={self.provider!r}, "
            f"status_code={self.status_code!r}, message={self.message!r})"
        )


# ---------------------------------------------------------------------------
# Retryable: the same call may succeed if repeated
# ---------------------------------------------------------------------------


class ProviderError(LLMError):
    """An unclassified provider-side failure. Conservatively retryable."""

    retryable = True
    allows_fallback = True


class TransientProviderError(ProviderError):
    """A 5xx or otherwise temporary server-side fault."""


class RateLimitError(ProviderError):
    """The provider is throttling. Honours ``retry_after_seconds`` when given."""


class ProviderOverloadedError(ProviderError):
    """The provider reported it is at capacity (HTTP 529 on Anthropic)."""


class ProviderTimeoutError(ProviderError):
    """The request exceeded the configured per-attempt timeout."""


class ProviderConnectionError(ProviderError):
    """The request never reached the provider (DNS, TLS, socket)."""


# ---------------------------------------------------------------------------
# Non-retryable: repeating the identical call cannot help
# ---------------------------------------------------------------------------


class AuthenticationError(LLMError):
    """Credential rejected (401/403).

    Not retryable -- the same key will be rejected again -- but fallback is
    worthwhile, because the secondary provider uses a different credential.
    """

    retryable = False
    allows_fallback = True


class ModelNotFoundError(LLMError):
    """The provider does not serve the requested model (404)."""

    retryable = False
    allows_fallback = True


class InvalidRequestError(LLMError):
    """The request itself is malformed or violates a provider constraint (4xx).

    Neither retryable nor fallback-eligible: a different provider would reject
    the same payload, so failing over only wastes a second call.
    """

    retryable = False
    allows_fallback = False


class ProviderNotAvailableError(LLMError):
    """The adapter's client library or transport is not installed."""

    retryable = False
    allows_fallback = True


class ProviderNotRegisteredError(LLMError):
    """Configuration names a provider that has no adapter.

    A configuration mistake, so it is raised loudly rather than falling back.
    """

    retryable = False
    allows_fallback = False


class AllProvidersFailedError(LLMError):
    """Every configured provider failed. Carries the individual failures."""

    retryable = False
    allows_fallback = False

    def __init__(self, message: str, failures: "list[LLMError]") -> None:
        super().__init__(message)
        self.failures = list(failures)

    @property
    def primary_failure(self) -> Optional[LLMError]:
        return self.failures[0] if self.failures else None
