"""Google Gemini provider adapter -- DevAgent's primary provider.

Like every adapter, this is one of only two modules permitted to import a
vendor SDK. Everything above it speaks :class:`~devagent.schemas.LLMRequest` /
``LLMResponse`` and the :mod:`devagent.llm.errors` taxonomy, so switching the
primary provider was a configuration change plus this file -- the gateway,
cache, retry, fallback and logging code was not touched.

It uses the **Interactions API** (``client.interactions.create``), which is the
surface Google's current text-generation documentation targets for the Gemini 3
family.

Three provider-specific facts are handled here and nowhere else:

1. **Temperature guidance.** Google states that for *all* Gemini 3 models the
   temperature should stay at its default of 1.0, and that lowering it "may
   lead to unexpected behavior, such as looping or degraded performance,
   particularly in complex mathematical or reasoning tasks". This adapter
   therefore **sends whatever temperature the caller asked for** -- silently
   clamping an experiment parameter would invalidate the run -- but warns when
   the value departs from Google's recommendation and records both the request
   and what was applied.
2. **Timeout units.** ``HttpOptions.timeout`` is milliseconds, while the
   per-request ``timeout`` argument is seconds. DevAgent configures seconds;
   the conversion happens here.
3. **Usage shape.** Gemini reports ``total_input_tokens`` / ``total_output_tokens``
   and a separate thought-token count, rather than Anthropic's field names.
"""

from __future__ import annotations

import re
import time
from typing import Any, Optional

from devagent.llm.base import ProviderCapabilities
from devagent.llm.errors import (
    AuthenticationError,
    InvalidRequestError,
    LLMError,
    ModelNotFoundError,
    ProviderConnectionError,
    ProviderError,
    ProviderNotAvailableError,
    ProviderOverloadedError,
    ProviderTimeoutError,
    RateLimitError,
    TransientProviderError,
)
from devagent.schemas import LLMRequest, LLMResponse, TokenUsage

__all__ = [
    "GeminiProvider",
    "PROVIDER_NAME",
    "RECOMMENDED_TEMPERATURE",
    "TEMPERATURE_PINNED_PREFIXES",
]

PROVIDER_NAME = "gemini"

#: Google's documented default and recommendation for the Gemini 3 family.
RECOMMENDED_TEMPERATURE = 1.0

#: Model families for which Google recommends leaving temperature at 1.0.
#: Matched as prefixes so point releases and previews are covered.
TEMPERATURE_PINNED_PREFIXES: tuple[str, ...] = ("gemini-3",)

#: HTTP statuses that justify repeating the identical request.
_RETRYABLE_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504})

#: Interaction statuses that are a completed call, not a failure.
_TERMINAL_OK_STATUSES = frozenset(
    {"completed", "incomplete", "budget_exceeded", "cancelled"}
)

#: ``"23s"`` / ``"1.5s"`` in a google.rpc.RetryInfo payload.
_RETRY_DELAY_PATTERN = re.compile(r"^([0-9]+(?:\.[0-9]+)?)s$")


def _temperature_is_pinned(model_name: str) -> bool:
    """True when Google recommends leaving temperature at its default."""
    return (model_name or "").strip().lower().startswith(TEMPERATURE_PINNED_PREFIXES)


class GeminiProvider:
    """Calls the Gemini Interactions API for one configured credential.

    Args:
        api_key: Provider credential, supplied by configuration. Never read
            from source and never defaulted.
        base_url: Optional endpoint override (proxy or gateway).
        timeout_seconds: Per-attempt request timeout, in seconds.
        client: Pre-built SDK client. Injected by tests so request
            construction can be verified without a network call.
    """

    name = PROVIDER_NAME

    def __init__(
        self,
        *,
        api_key: str,
        base_url: Optional[str] = None,
        timeout_seconds: float = 120.0,
        client: Any = None,
    ) -> None:
        if not api_key:
            raise ProviderNotAvailableError(
                "Gemini provider requires an API key. Set $DEVAGENT_PROVIDER_API_KEY "
                "(or $GEMINI_API_KEY).",
                provider=PROVIDER_NAME,
            )
        self._api_key = api_key
        self._base_url = base_url
        self._timeout_seconds = timeout_seconds
        self._client = client

    # ---- SDK plumbing ----------------------------------------------------
    @staticmethod
    def _sdk():
        """Import the vendor SDK lazily.

        Keeps ``import devagent`` working (and the offline suite runnable) on a
        machine where the provider SDK is not installed.
        """
        try:
            from google import genai
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise ProviderNotAvailableError(
                "The 'google-genai' package is not installed. "
                'Install it with: pip install -e ".[dev]"',
                provider=PROVIDER_NAME,
            ) from exc
        return genai

    @property
    def client(self) -> Any:
        """The SDK client, built on first use."""
        if self._client is None:
            genai = self._sdk()
            kwargs: dict[str, Any] = {"api_key": self._api_key}
            if self._base_url:
                # HttpOptions.timeout is documented in MILLISECONDS, unlike the
                # per-request `timeout` argument, which is seconds.
                kwargs["http_options"] = {
                    "base_url": self._base_url,
                    "timeout": int(self._timeout_seconds * 1000),
                }
            self._client = genai.Client(**kwargs)
        return self._client

    # ---- capabilities ----------------------------------------------------
    def capabilities(self, model_name: str) -> ProviderCapabilities:
        # Gemini accepts temperature on every text model; the Gemini 3 guidance
        # is a recommendation, not an API constraint, so the capability stays
        # True and the advisory is surfaced as a warning instead.
        return ProviderCapabilities(
            supports_temperature=True,
            supports_system_prompt=True,
            supports_stop_sequences=True,
            reports_token_usage=True,
        )

    # ---- request construction -------------------------------------------
    def build_payload(self, request: LLMRequest) -> dict[str, Any]:
        """Translate an :class:`LLMRequest` into Interactions API arguments.

        Split out from :meth:`complete` so the offline suite can assert on the
        exact wire payload without touching the network.
        """
        generation_config: dict[str, Any] = {"max_output_tokens": request.max_tokens}
        if request.temperature is not None:
            generation_config["temperature"] = request.temperature
        if request.stop_sequences:
            generation_config["stop_sequences"] = list(request.stop_sequences)

        payload: dict[str, Any] = {
            "model": request.model_name,
            "input": request.prompt,
            "generation_config": generation_config,
        }
        if request.system:
            payload["system_instruction"] = request.system
        return payload

    def temperature_advisory(self, request: LLMRequest) -> Optional[str]:
        """Return a warning when the temperature departs from Google's guidance.

        Returns None when there is nothing to say. The request is *not*
        modified: an experiment parameter the caller set is sent as given.
        """
        if request.temperature is None:
            return None
        if not _temperature_is_pinned(request.model_name):
            return None
        if request.temperature == RECOMMENDED_TEMPERATURE:
            return None
        return (
            f"Google recommends temperature={RECOMMENDED_TEMPERATURE} for all "
            f"Gemini 3 models; {request.temperature} was requested and is being "
            "sent unchanged. Lower values may cause looping or degraded "
            "reasoning performance."
        )

    # ---- the call --------------------------------------------------------
    def complete(self, request: LLMRequest) -> LLMResponse:
        """Perform exactly one Interactions API call."""
        payload = self.build_payload(request)
        advisory = self.temperature_advisory(request)

        started = time.perf_counter()
        try:
            interaction = self.client.interactions.create(
                timeout=self._timeout_seconds, **payload
            )
        except Exception as exc:
            raise self._translate_error(exc, request) from exc
        latency_ms = (time.perf_counter() - started) * 1000.0

        status = getattr(interaction, "status", None)
        if status is not None and status not in _TERMINAL_OK_STATUSES:
            raise self._failed_interaction_error(interaction, request, status)

        usage, usage_extra = _extract_usage(interaction)
        return LLMResponse(
            request_id=request.request_id,
            run_id=request.run_id,
            provider=self.name,
            model_name=request.model_name,
            model_snapshot=request.model_snapshot,
            text=getattr(interaction, "output_text", None) or "",
            stop_reason=status,
            usage=usage,
            latency_ms=latency_ms,
            reported_model=_reported_model(interaction),
            metadata={
                # `temperature_applied` is what the gateway records. It is True
                # whenever the value actually reached the wire, regardless of
                # the advisory -- the advisory is guidance, not a mutation.
                "temperature_applied": "temperature" in payload["generation_config"],
                "temperature_requested": request.temperature,
                # `provider_advisory` is the generic channel any adapter may
                # use to surface a non-fatal note; the gateway logs it and
                # stores it on the call record.
                **({"provider_advisory": advisory} if advisory else {}),
                "provider_interaction_id": getattr(interaction, "id", None),
                **usage_extra,
            },
        )

    # ---- error translation ----------------------------------------------
    def _failed_interaction_error(
        self, interaction: Any, request: LLMRequest, status: str
    ) -> LLMError:
        """Turn a non-terminal interaction status into a typed error.

        The Interactions API can return HTTP 200 with ``status='failed'``. That
        is a provider-side fault, so it is treated as retryable rather than
        being handed back as an empty completion.
        """
        errors = getattr(interaction, "errors", None) or []
        details = "; ".join(
            f"{getattr(e, 'code', None)}: {getattr(e, 'message', None)}" for e in errors
        )
        message = f"Gemini interaction ended with status={status!r}"
        if details:
            message = f"{message} ({details})"
        return ProviderError(
            message, provider=self.name, model_name=request.model_name
        )

    def _translate_error(self, exc: Exception, request: LLMRequest) -> LLMError:
        """Map an SDK exception onto the DevAgent error taxonomy."""
        if isinstance(exc, LLMError):
            return exc

        genai = self._sdk()
        common = {"provider": self.name, "model_name": request.model_name}
        message = f"{type(exc).__name__}: {exc}"

        api_error = getattr(genai, "errors", None)
        if api_error is not None and isinstance(exc, api_error.APIError):
            return self._translate_api_error(exc, message, common)

        # httpx failures reach us untyped. The SDK vendors more than one httpx
        # distribution, so match on the exception's name rather than binding to
        # a specific package's class objects.
        name = type(exc).__name__
        if "Timeout" in name or "Deadline" in name:
            return ProviderTimeoutError(message, **common)
        if "Connect" in name or "Network" in name or isinstance(exc, (ConnectionError, OSError)):
            return ProviderConnectionError(message, **common)

        # Unrecognised: treat as a provider fault. Conservatively retryable,
        # and still bounded by the retry policy's attempt limit.
        return ProviderError(message, **common)

    def _translate_api_error(
        self, exc: Exception, message: str, common: dict[str, Any]
    ) -> LLMError:
        """Classify a ``google.genai.errors.APIError`` by status code."""
        code = getattr(exc, "code", None)
        status = (getattr(exc, "status", None) or "").upper()
        retry_after = _retry_after_seconds(exc)

        if code == 429 or status == "RESOURCE_EXHAUSTED":
            return RateLimitError(
                message, status_code=code or 429, retry_after_seconds=retry_after, **common
            )
        if code in (401, 403) or status in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
            return AuthenticationError(message, status_code=code, **common)
        if code == 404 or status == "NOT_FOUND":
            return ModelNotFoundError(message, status_code=code, **common)
        if code == 408 or status == "DEADLINE_EXCEEDED":
            return ProviderTimeoutError(
                message, status_code=code, retry_after_seconds=retry_after, **common
            )
        if code == 503 or status == "UNAVAILABLE":
            return ProviderOverloadedError(
                message, status_code=code or 503, retry_after_seconds=retry_after, **common
            )
        if code is not None:
            if code in _RETRYABLE_STATUSES or code >= 500:
                return TransientProviderError(
                    message, status_code=code, retry_after_seconds=retry_after, **common
                )
            return InvalidRequestError(message, status_code=code, **common)
        return ProviderError(message, **common)


# ---------------------------------------------------------------------------
# Response normalisation
# ---------------------------------------------------------------------------


def _retry_after_seconds(exc: Exception) -> Optional[float]:
    """Read a ``google.rpc.RetryInfo`` delay off an API error, if present.

    Gemini returns quota errors with a structured retry delay such as
    ``{"@type": ".../google.rpc.RetryInfo", "retryDelay": "23s"}``. Honouring
    it beats guessing a backoff, and the retry policy still caps it.
    """
    details = getattr(exc, "details", None)
    if not isinstance(details, dict):
        return None
    error = details.get("error")
    entries = error.get("details") if isinstance(error, dict) else None
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if not str(entry.get("@type", "")).endswith("google.rpc.RetryInfo"):
            continue
        match = _RETRY_DELAY_PATTERN.match(str(entry.get("retryDelay", "")))
        if match:
            return float(match.group(1))
    return None


def _reported_model(interaction: Any) -> Optional[str]:
    """The model id the provider echoed back, as a plain string."""
    model = getattr(interaction, "model", None)
    if model is None:
        return None
    return model if isinstance(model, str) else str(model)


def _extract_usage(interaction: Any) -> tuple[TokenUsage, dict[str, Any]]:
    """Normalise Gemini usage into :class:`TokenUsage`.

    Absent counts stay ``None`` -- never invented. Gemini-only figures that do
    not map onto the shared contract (thought tokens, tool-use tokens, and the
    provider's own total) are returned separately for the call record's
    metadata rather than being folded into a field that means something else.
    """
    usage = getattr(interaction, "usage", None)
    if usage is None:
        return TokenUsage(), {}

    def field(name: str) -> Optional[int]:
        value = getattr(usage, name, None)
        return int(value) if isinstance(value, int) else None

    normalised = TokenUsage(
        input_tokens=field("total_input_tokens"),
        output_tokens=field("total_output_tokens"),
        cache_read_input_tokens=field("total_cached_tokens"),
        # Gemini does not report a separate cache-write count on this surface.
        cache_creation_input_tokens=None,
    )

    extra: dict[str, Any] = {}
    for source, key in (
        ("total_thought_tokens", "provider_thought_tokens"),
        ("total_tool_use_tokens", "provider_tool_use_tokens"),
        ("total_tokens", "provider_total_tokens"),
    ):
        value = field(source)
        if value is not None:
            extra[key] = value
    return normalised, extra
