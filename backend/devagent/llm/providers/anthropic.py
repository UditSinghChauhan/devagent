"""Anthropic provider adapter.

The only module in DevAgent that imports a vendor SDK. Everything above it
speaks :class:`~devagent.schemas.LLMRequest` / ``LLMResponse`` and the
:mod:`devagent.llm.errors` taxonomy, so adding a second provider means adding a
sibling of this file and registering it -- no change to agents or the gateway.

Two responsibilities that must not leak upward:

1. **Error translation.** SDK exceptions become DevAgent errors carrying
   ``retryable`` / ``allows_fallback``, which is what drives the gateway.
2. **Capability differences.** Several current Anthropic models reject sampling
   parameters outright; sending ``temperature`` to one is a 400. The adapter
   omits it for those models and reports that it did so, so a run never claims
   a temperature the model did not use.

The SDK's own retry loop is switched off (``max_retries=0``): the gateway owns
retry policy so that attempts are counted, backed off and logged in one place.
"""

from __future__ import annotations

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

__all__ = ["AnthropicProvider", "PROVIDER_NAME"]

PROVIDER_NAME = "anthropic"

#: Model families that reject ``temperature`` / ``top_p`` / ``top_k`` with a
#: 400. Matched as prefixes so dated snapshots of the same family are covered.
#: Models absent from this list are assumed to accept sampling parameters.
SAMPLING_UNSUPPORTED_PREFIXES: tuple[str, ...] = (
    "claude-opus-5",
    "claude-opus-4-7",
    "claude-opus-4-8",
    "claude-sonnet-5",
    "claude-fable-5",
    "claude-mythos-5",
)

#: HTTP statuses that justify repeating the identical request.
_RETRYABLE_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504, 529})


def _model_supports_sampling(model_name: str) -> bool:
    normalised = (model_name or "").strip().lower()
    return not normalised.startswith(SAMPLING_UNSUPPORTED_PREFIXES)


class AnthropicProvider:
    """Calls Anthropic's Messages API for one configured credential.

    Args:
        api_key: Provider credential. Supplied by configuration; never read
            from source or defaulted.
        base_url: Optional endpoint override (proxy or gateway).
        timeout_seconds: Per-attempt request timeout.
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
                "Anthropic provider requires an API key", provider=PROVIDER_NAME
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
            import anthropic
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise ProviderNotAvailableError(
                "The 'anthropic' package is not installed. "
                'Install it with: pip install -e ".[dev]"',
                provider=PROVIDER_NAME,
            ) from exc
        return anthropic

    @property
    def client(self) -> Any:
        """The SDK client, built on first use."""
        if self._client is None:
            anthropic = self._sdk()
            kwargs: dict[str, Any] = {
                "api_key": self._api_key,
                "timeout": self._timeout_seconds,
                # The gateway owns retry; a second, invisible loop inside the
                # SDK would corrupt the attempt count and the latency figure.
                "max_retries": 0,
            }
            if self._base_url:
                kwargs["base_url"] = self._base_url
            self._client = anthropic.Anthropic(**kwargs)
        return self._client

    # ---- capabilities ----------------------------------------------------
    def capabilities(self, model_name: str) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_temperature=_model_supports_sampling(model_name),
            supports_system_prompt=True,
            supports_stop_sequences=True,
            reports_token_usage=True,
        )

    # ---- request construction -------------------------------------------
    def build_payload(self, request: LLMRequest) -> dict[str, Any]:
        """Translate an :class:`LLMRequest` into Messages API arguments.

        Split out from :meth:`complete` so the offline suite can assert on the
        exact wire payload without touching the network.

        Tools and multi-turn history are not implemented for this adapter, so
        such a request is refused rather than silently sent as a plain prompt.
        """
        if request.tools or request.history:
            raise InvalidRequestError(
                "the Anthropic adapter does not support tools or conversation history",
                provider=PROVIDER_NAME,
                model_name=request.model_name,
            )
        payload: dict[str, Any] = {
            "model": request.model_name,
            "max_tokens": request.max_tokens,
            "messages": [{"role": "user", "content": request.prompt}],
        }
        if request.system:
            payload["system"] = request.system
        if request.stop_sequences:
            payload["stop_sequences"] = list(request.stop_sequences)
        if request.temperature is not None and _model_supports_sampling(request.model_name):
            payload["temperature"] = request.temperature
        return payload

    # ---- the call --------------------------------------------------------
    def complete(self, request: LLMRequest) -> LLMResponse:
        """Perform exactly one Messages API call."""
        payload = self.build_payload(request)
        temperature_applied = "temperature" in payload

        started = time.perf_counter()
        try:
            message = self.client.messages.create(**payload)
        except Exception as exc:
            raise self._translate_error(exc, request) from exc
        latency_ms = (time.perf_counter() - started) * 1000.0

        return LLMResponse(
            request_id=request.request_id,
            run_id=request.run_id,
            provider=self.name,
            model_name=request.model_name,
            model_snapshot=request.model_snapshot,
            text=_extract_text(message),
            stop_reason=getattr(message, "stop_reason", None),
            usage=_extract_usage(message),
            latency_ms=latency_ms,
            reported_model=getattr(message, "model", None),
            metadata={
                "temperature_applied": temperature_applied,
                "temperature_requested": request.temperature,
                "provider_message_id": getattr(message, "id", None),
            },
        )

    # ---- error translation ----------------------------------------------
    def _translate_error(self, exc: Exception, request: LLMRequest) -> LLMError:
        """Map an SDK exception onto the DevAgent error taxonomy."""
        if isinstance(exc, LLMError):
            return exc

        anthropic = self._sdk()
        common = {
            "provider": self.name,
            "model_name": request.model_name,
        }
        message = f"{type(exc).__name__}: {exc}"

        if isinstance(exc, anthropic.APITimeoutError):
            return ProviderTimeoutError(message, **common)
        if isinstance(exc, anthropic.APIConnectionError):
            return ProviderConnectionError(message, **common)

        status = getattr(exc, "status_code", None)
        retry_after = _retry_after_seconds(exc)

        if isinstance(exc, anthropic.RateLimitError):
            return RateLimitError(
                message, status_code=status or 429, retry_after_seconds=retry_after, **common
            )
        if isinstance(exc, anthropic.OverloadedError):
            return ProviderOverloadedError(
                message, status_code=status or 529, retry_after_seconds=retry_after, **common
            )
        if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
            return AuthenticationError(message, status_code=status, **common)
        if isinstance(exc, anthropic.NotFoundError):
            return ModelNotFoundError(message, status_code=status, **common)
        if isinstance(exc, (anthropic.BadRequestError, anthropic.UnprocessableEntityError)):
            return InvalidRequestError(message, status_code=status, **common)

        if status is not None:
            if status in _RETRYABLE_STATUSES or status >= 500:
                return TransientProviderError(
                    message,
                    status_code=status,
                    retry_after_seconds=retry_after,
                    **common,
                )
            return InvalidRequestError(message, status_code=status, **common)

        # Unrecognised: treat as a provider fault. Conservatively retryable,
        # and still bounded by the retry policy's attempt limit.
        return ProviderError(message, **common)


def _retry_after_seconds(exc: Exception) -> Optional[float]:
    """Read a ``retry-after`` header off an SDK exception, if present."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        raw = headers.get("retry-after")
    except AttributeError:  # pragma: no cover - unusual header container
        return None
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _extract_text(message: Any) -> str:
    """Concatenate the text blocks of a Messages API response.

    Non-text blocks (thinking, tool use) are skipped rather than stringified.
    """
    blocks = getattr(message, "content", None) or []
    parts: list[str] = []
    for block in blocks:
        if getattr(block, "type", None) == "text":
            parts.append(getattr(block, "text", "") or "")
    return "".join(parts)


def _extract_usage(message: Any) -> TokenUsage:
    """Normalise provider usage. Absent counts stay None -- never invented."""
    usage = getattr(message, "usage", None)
    if usage is None:
        return TokenUsage()

    def field(name: str) -> Optional[int]:
        value = getattr(usage, name, None)
        return int(value) if isinstance(value, int) else None

    return TokenUsage(
        input_tokens=field("input_tokens"),
        output_tokens=field("output_tokens"),
        cache_read_input_tokens=field("cache_read_input_tokens"),
        cache_creation_input_tokens=field("cache_creation_input_tokens"),
    )
