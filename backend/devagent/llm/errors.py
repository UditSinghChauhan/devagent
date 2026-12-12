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

A third axis matters to an experiment runner: whether a failure says anything
about the *task*. :class:`InfrastructureError` marks the ones that do not --
transient provider faults that outlived the retry budget, and a local quota
that ran out. A runner pauses and resumes on those and reports them as a
reliability metric; it never scores them as a task failure.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

__all__ = [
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
        #: Set by the gateway when it stopped because the attempt limit was
        #: reached, as opposed to the error being non-retryable.
        self.retries_exhausted = False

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
# Infrastructure: says nothing about the task
# ---------------------------------------------------------------------------


class InfrastructureError(LLMError):
    """A failure of the infrastructure, not of the attempt.

    Every transient provider error (429, 503, timeouts, resets) derives from
    this, so once the gateway's retries are exhausted the error a caller sees
    is still an ``InfrastructureError``. A campaign runner pauses and resumes
    from its checkpoint, and counts the event as reliability, not as a failed
    task.
    """


class QuotaExhausted(InfrastructureError):
    """A local rate-limit ledger refused the call before it was sent.

    Raised for the daily request limit and for any fixed request budget. Not
    retryable (waiting seconds cannot help) and not a reason to fall over to a
    different provider (that would silently change the model under test).
    ``resets_at`` says when the call may be tried again.
    """

    retryable = False
    allows_fallback = False

    def __init__(
        self,
        message: str,
        *,
        model_name: str,
        limit: str,
        used: int,
        allowed: int,
        resets_at: Optional[datetime] = None,
    ) -> None:
        super().__init__(message, model_name=model_name)
        self.limit = limit
        self.used = used
        self.allowed = allowed
        self.resets_at = resets_at


# ---------------------------------------------------------------------------
# Retryable: the same call may succeed if repeated
# ---------------------------------------------------------------------------


class ProviderError(InfrastructureError):
    """An unclassified provider-side failure. Conservatively retryable."""

    retryable = True
    allows_fallback = True


class TransientProviderError(ProviderError):
    """A 5xx or otherwise temporary server-side fault."""


class RateLimitError(ProviderError):
    """The provider is throttling. Honours ``retry_after_seconds`` when given."""


class ServerQuotaExhausted(RateLimitError):
    """The provider's own daily quota is spent (a 429 naming a per-day quota).

    Unlike a per-minute 429, retrying within the day cannot help, so it is not
    retried and never falls over to another model. It is still an
    :class:`InfrastructureError`: an attempt it interrupts is re-run, never
    scored. The local ledger normally stops calls first (:class:`QuotaExhausted`);
    this is the case where the provider's count and ours disagree.
    """

    retryable = False
    allows_fallback = False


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
