"""Google Gemini provider adapter -- DevAgent's primary provider.

Like every adapter, this is the only kind of module that knows a vendor's wire
format. Everything above it speaks :class:`~devagent.schemas.LLMRequest` /
``LLMResponse`` and the :mod:`devagent.llm.errors` taxonomy.

It calls the **generateContent REST endpoint** directly over ``httpx``
(``POST /v1beta/models/{model}:generateContent``). An earlier version used the
SDK's Interactions API; see ``docs/DECISIONS.md`` (2026-12-11) for why it was
replaced. In short: a multi-turn function-calling conversation must send the
model's previous response parts back *unchanged* -- including the opaque
``thoughtSignature`` values Gemini 3 validates on the next turn -- and must be
replayable from DevAgent's own cache. Raw JSON parts, stored as received and
resent as stored, are the only representation that guarantees both. A typed
SDK object re-serialises parts and drops any field it does not model.

Provider-specific facts handled here and nowhere else:

1. **Temperature guidance.** Google states that for *all* Gemini 3 models the
   temperature should stay at its default of 1.0, and that lowering it "may
   lead to unexpected behavior, such as looping or degraded performance,
   particularly in complex mathematical or reasoning tasks". This adapter
   **sends whatever temperature the caller asked for** -- silently clamping an
   experiment parameter would invalidate the run -- but warns when the value
   departs from the recommendation and records both request and application.
2. **Thought signatures.** Response parts are kept verbatim on
   ``LLMResponse.parts`` and replayed verbatim from ``ConversationTurn.raw_parts``.
3. **Model version.** ``modelVersion`` from every response is recorded as
   ``reported_model``, so a result is attributed to what actually served it.
4. **Usage shape.** ``usageMetadata`` counts map onto the shared contract;
   thought, tool-prompt and total counts go to metadata, never invented.
5. **Credentials** travel in the ``x-goog-api-key`` header, never in the URL,
   so a logged URL or transport error cannot carry the key.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Optional

import httpx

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
    ServerQuotaExhausted,
    TransientProviderError,
)
from devagent.schemas import (
    ConversationTurn,
    LLMRequest,
    LLMResponse,
    TokenUsage,
    ToolCall,
    ToolSpec,
)

__all__ = [
    "API_VERSION",
    "DEFAULT_BASE_URL",
    "GeminiProvider",
    "PROVIDER_NAME",
    "RECOMMENDED_TEMPERATURE",
    "TEMPERATURE_PINNED_PREFIXES",
]

PROVIDER_NAME = "gemini"
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com"
API_VERSION = "v1beta"

#: Google's documented default and recommendation for the Gemini 3 family.
RECOMMENDED_TEMPERATURE = 1.0

#: Model families for which Google recommends leaving temperature at 1.0.
#: Matched as prefixes so point releases and previews are covered.
TEMPERATURE_PINNED_PREFIXES: tuple[str, ...] = ("gemini-3",)

#: HTTP statuses that justify repeating the identical request.
_RETRYABLE_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504})

#: finishReason values meaning the model declined, reported as "refusal".
_REFUSAL_FINISH_REASONS = frozenset(
    {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY"}
)

#: ``"23s"`` / ``"1.5s"`` in a google.rpc.RetryInfo payload.
_RETRY_DELAY_PATTERN = re.compile(r"^([0-9]+(?:\.[0-9]+)?)s$")


def _temperature_is_pinned(model_name: str) -> bool:
    """True when Google recommends leaving temperature at its default."""
    return (model_name or "").strip().lower().startswith(TEMPERATURE_PINNED_PREFIXES)


def _model_path(model_name: str) -> str:
    name = model_name.strip()
    return name if name.startswith("models/") else f"models/{name}"


class GeminiProvider:
    """Calls the Gemini generateContent REST endpoint for one credential.

    Args:
        api_key: Provider credential, supplied by configuration. Never read
            from source and never defaulted.
        base_url: Optional endpoint override (proxy or gateway).
        timeout_seconds: Per-attempt request timeout, in seconds.
        client: Pre-built ``httpx.Client``. Injected by tests (usually around
            an ``httpx.MockTransport``) so requests never leave the process.
    """

    name = PROVIDER_NAME

    def __init__(
        self,
        *,
        api_key: str,
        base_url: Optional[str] = None,
        timeout_seconds: float = 120.0,
        client: Optional[httpx.Client] = None,
    ) -> None:
        if not api_key:
            raise ProviderNotAvailableError(
                "Gemini provider requires an API key. Set $DEVAGENT_PROVIDER_API_KEY "
                "(or $GEMINI_API_KEY).",
                provider=PROVIDER_NAME,
            )
        self._api_key = api_key
        self._base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._client = client

    def __repr__(self) -> str:
        return f"GeminiProvider(base_url={self._base_url!r})"

    # ---- transport -------------------------------------------------------
    @property
    def client(self) -> httpx.Client:
        """The HTTP client, built on first use."""
        if self._client is None:
            self._client = httpx.Client(base_url=self._base_url, timeout=self._timeout_seconds)
        return self._client

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}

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
            supports_tools=True,
        )

    # ---- request construction -------------------------------------------
    def endpoint(self, request: LLMRequest) -> str:
        return f"/{API_VERSION}/{_model_path(request.model_name)}:generateContent"

    def build_payload(self, request: LLMRequest) -> dict[str, Any]:
        """Translate an :class:`LLMRequest` into a generateContent body.

        Split out from :meth:`complete` so the offline suite can assert on the
        exact wire payload. Model turns are inserted as the very list objects
        the caller stored, so their parts reach the wire unchanged.
        """
        generation_config: dict[str, Any] = {"maxOutputTokens": request.max_tokens}
        if request.temperature is not None:
            generation_config["temperature"] = request.temperature
        if request.stop_sequences:
            generation_config["stopSequences"] = list(request.stop_sequences)
        if request.thinking_level is not None:
            generation_config["thinkingConfig"] = {"thinkingLevel": request.thinking_level.upper()}

        contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": request.prompt}]}]
        contents.extend(self._turn_content(turn) for turn in request.history)

        payload: dict[str, Any] = {"contents": contents, "generationConfig": generation_config}
        if request.system:
            payload["systemInstruction"] = {"parts": [{"text": request.system}]}
        if request.tools:
            payload["tools"] = [
                {"functionDeclarations": [_function_declaration(tool) for tool in request.tools]}
            ]
        return payload

    def _turn_content(self, turn: ConversationTurn) -> dict[str, Any]:
        if turn.role == "model":
            if turn.provider not in (None, PROVIDER_NAME):
                raise InvalidRequestError(
                    f"cannot replay a {turn.provider!r} model turn to Gemini: "
                    "provider parts are not portable",
                    provider=PROVIDER_NAME,
                )
            return {"role": "model", "parts": turn.raw_parts}
        if turn.role == "tool":
            return {
                "role": "user",
                "parts": [
                    {
                        "functionResponse": {
                            "name": result.name,
                            "response": result.response,
                            **({"id": result.call_id} if result.call_id else {}),
                        }
                    }
                    for result in turn.tool_results
                ],
            }
        return {"role": "user", "parts": [{"text": turn.text}]}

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
        """Perform exactly one generateContent call."""
        payload = self.build_payload(request)
        advisory = self.temperature_advisory(request)
        common = {"provider": self.name, "model_name": request.model_name}

        started = time.perf_counter()
        body = self._post(self.endpoint(request), payload, common)
        latency_ms = (time.perf_counter() - started) * 1000.0

        usage, usage_extra = _extract_usage(body.get("usageMetadata"))
        candidates = body.get("candidates") or []
        if not candidates:
            return self._blocked_response(request, body, usage, usage_extra, latency_ms, advisory)

        candidate = candidates[0]
        content = candidate.get("content") or {}
        parts = content.get("parts")
        if not isinstance(parts, list):
            parts = []
        finish_reason = candidate.get("finishReason")

        return LLMResponse(
            request_id=request.request_id,
            run_id=request.run_id,
            provider=self.name,
            model_name=request.model_name,
            model_snapshot=request.model_snapshot,
            text=_visible_text(parts),
            stop_reason=_stop_reason(finish_reason),
            usage=usage,
            latency_ms=latency_ms,
            reported_model=_as_str(body.get("modelVersion")),
            tool_calls=_tool_calls(parts),
            parts=parts,
            metadata={
                # `temperature_applied` is what the gateway records. It is True
                # whenever the value actually reached the wire, regardless of
                # the advisory -- the advisory is guidance, not a mutation.
                "temperature_applied": "temperature" in payload["generationConfig"],
                "thinking_level_applied": "thinkingConfig" in payload["generationConfig"],
                "temperature_requested": request.temperature,
                **({"provider_advisory": advisory} if advisory else {}),
                "provider_response_id": body.get("responseId"),
                "provider_finish_reason": finish_reason,
                "provider_thought_signatures": sum(
                    1 for part in parts if isinstance(part, dict) and "thoughtSignature" in part
                ),
                **usage_extra,
            },
        )

    def list_models(self) -> list[dict[str, Any]]:
        """Every model the credential can see, as the API describes them."""
        common: dict[str, Any] = {"provider": self.name, "model_name": None}
        models: list[dict[str, Any]] = []
        page_token: Optional[str] = None
        while True:
            params = {"pageSize": "1000", **({"pageToken": page_token} if page_token else {})}
            body = self._send("GET", f"/{API_VERSION}/models", common, params=params)
            models.extend(body.get("models") or [])
            page_token = body.get("nextPageToken")
            if not page_token:
                return models

    # ---- HTTP -------------------------------------------------------------
    def _post(self, path: str, payload: dict[str, Any], common: dict[str, Any]) -> dict[str, Any]:
        return self._send("POST", path, common, json_body=payload)

    def _send(
        self,
        method: str,
        path: str,
        common: dict[str, Any],
        *,
        json_body: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        try:
            response = self.client.request(
                method,
                path,
                json=json_body,
                params=params,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            )
        except Exception as exc:
            raise _translate_transport_error(exc, common) from exc

        body = _json_or_none(response)
        if response.status_code != 200:
            raise _translate_http_error(response.status_code, body, common)
        if not isinstance(body, dict):
            raise ProviderError("Gemini returned a non-JSON success body", **common)
        return body

    def _blocked_response(
        self,
        request: LLMRequest,
        body: dict[str, Any],
        usage: TokenUsage,
        usage_extra: dict[str, Any],
        latency_ms: float,
        advisory: Optional[str],
    ) -> LLMResponse:
        """No candidates: a refusal if the prompt was blocked, else a fault.

        A blocked prompt is a legitimate HTTP 200 outcome and is returned as a
        refusal. An empty candidate list with no block reason is a provider
        fault and is raised (retryable), never handed back as empty text.
        """
        block_reason = (body.get("promptFeedback") or {}).get("blockReason")
        if not block_reason:
            raise ProviderError(
                "Gemini returned no candidates and no block reason",
                provider=self.name,
                model_name=request.model_name,
            )
        return LLMResponse(
            request_id=request.request_id,
            run_id=request.run_id,
            provider=self.name,
            model_name=request.model_name,
            model_snapshot=request.model_snapshot,
            stop_reason="refusal",
            usage=usage,
            latency_ms=latency_ms,
            reported_model=_as_str(body.get("modelVersion")),
            metadata={
                "temperature_applied": request.temperature is not None,
                "thinking_level_applied": request.thinking_level is not None,
                "temperature_requested": request.temperature,
                **({"provider_advisory": advisory} if advisory else {}),
                "provider_response_id": body.get("responseId"),
                "provider_block_reason": block_reason,
                **usage_extra,
            },
        )


# ---------------------------------------------------------------------------
# Wire translation helpers
# ---------------------------------------------------------------------------


def _function_declaration(tool: ToolSpec) -> dict[str, Any]:
    declaration: dict[str, Any] = {"name": tool.name}
    if tool.description:
        declaration["description"] = tool.description
    if tool.parameters:
        declaration["parameters"] = tool.parameters
    return declaration


def _visible_text(parts: list[Any]) -> str:
    """Concatenate answer text, excluding thought-summary parts."""
    return "".join(
        part["text"]
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str) and not part.get("thought")
    )


def _tool_calls(parts: list[Any]) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for part in parts:
        call = part.get("functionCall") if isinstance(part, dict) else None
        if not isinstance(call, dict) or not call.get("name"):
            continue
        args = call.get("args")
        calls.append(
            ToolCall(
                name=call["name"],
                arguments=args if isinstance(args, dict) else {},
                call_id=call.get("id"),
            )
        )
    return calls


def _stop_reason(finish_reason: Any) -> Optional[str]:
    if not isinstance(finish_reason, str):
        return None
    if finish_reason in _REFUSAL_FINISH_REASONS:
        return "refusal"
    return finish_reason.lower()


def _as_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value if isinstance(value, str) else str(value)


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except (json.JSONDecodeError, ValueError):
        return None


def _translate_transport_error(exc: Exception, common: dict[str, Any]) -> LLMError:
    """Map a transport-level exception onto the DevAgent taxonomy."""
    if isinstance(exc, LLMError):
        return exc
    message = f"{type(exc).__name__}: {exc}"
    # Matched by name as well as type, so a wrapped or vendored transport
    # exception is still classified.
    name = type(exc).__name__
    if isinstance(exc, httpx.TimeoutException) or "Timeout" in name or "Deadline" in name:
        return ProviderTimeoutError(message, **common)
    if (
        isinstance(exc, httpx.TransportError)
        or "Connect" in name
        or "Network" in name
        or isinstance(exc, (ConnectionError, OSError))
    ):
        return ProviderConnectionError(message, **common)
    # Unrecognised: treat as a provider fault. Conservatively retryable,
    # and still bounded by the retry policy's attempt limit.
    return ProviderError(message, **common)


def _translate_http_error(code: int, body: Any, common: dict[str, Any]) -> LLMError:
    """Classify a non-200 response by HTTP status and google.rpc status."""
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    status = str(error.get("status") or "").upper()
    message = f"HTTP {code} {status or 'error'}: {error.get('message') or 'no message'}"
    retry_after = _retry_after_seconds(error)

    if code == 429 or status == "RESOURCE_EXHAUSTED":
        if _daily_quota(error):
            return ServerQuotaExhausted(
                message, status_code=code, retry_after_seconds=retry_after, **common
            )
        return RateLimitError(message, status_code=code, retry_after_seconds=retry_after, **common)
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
            message, status_code=code, retry_after_seconds=retry_after, **common
        )
    if code in _RETRYABLE_STATUSES or code >= 500:
        return TransientProviderError(
            message, status_code=code, retry_after_seconds=retry_after, **common
        )
    return InvalidRequestError(message, status_code=code, **common)


def _daily_quota(error: dict[str, Any]) -> bool:
    """Whether a 429 names a per-day quota (``google.rpc.QuotaFailure``).

    Gemini's free tier reports, for example,
    ``quotaId: "GenerateRequestsPerDayPerProjectPerModel-FreeTier"``.
    """
    entries = error.get("details")
    if not isinstance(entries, list):
        return False
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if not str(entry.get("@type", "")).endswith("google.rpc.QuotaFailure"):
            continue
        for violation in entry.get("violations") or []:
            if isinstance(violation, dict) and "PerDay" in str(violation.get("quotaId", "")):
                return True
    return False


def _retry_after_seconds(error: dict[str, Any]) -> Optional[float]:
    """Read a ``google.rpc.RetryInfo`` delay off an error body, if present.

    Gemini returns quota errors with a structured retry delay such as
    ``{"@type": ".../google.rpc.RetryInfo", "retryDelay": "23s"}``. Honouring
    it beats guessing a backoff, and the retry policy still caps it.
    """
    entries = error.get("details")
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


def _extract_usage(usage: Any) -> tuple[TokenUsage, dict[str, Any]]:
    """Normalise ``usageMetadata`` into :class:`TokenUsage`.

    Absent counts stay ``None`` -- never invented. Gemini-only figures that do
    not map onto the shared contract (thought tokens, tool-prompt tokens, and
    the provider's own total) are returned separately for the call record's
    metadata rather than being folded into a field that means something else.
    """
    if not isinstance(usage, dict):
        return TokenUsage(), {}

    def field(name: str) -> Optional[int]:
        value = usage.get(name)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    normalised = TokenUsage(
        input_tokens=field("promptTokenCount"),
        output_tokens=field("candidatesTokenCount"),
        cache_read_input_tokens=field("cachedContentTokenCount"),
        # Gemini does not report a separate cache-write count on this surface.
        cache_creation_input_tokens=None,
    )

    extra: dict[str, Any] = {}
    for source, key in (
        ("thoughtsTokenCount", "provider_thought_tokens"),
        ("toolUsePromptTokenCount", "provider_tool_use_tokens"),
        ("totalTokenCount", "provider_total_tokens"),
    ):
        value = field(source)
        if value is not None:
            extra[key] = value
    return normalised, extra
