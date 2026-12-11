"""Offline test doubles.

These live in the test suite, never in :mod:`devagent`, so that no code path in
the shipped package can return a fabricated completion.
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from devagent.llm.base import ProviderCapabilities
from devagent.schemas import LLMRequest, LLMResponse, TokenUsage

__all__ = [
    "FakeProvider",
    "RecordingSleep",
    "make_response",
    "FakeMessage",
    "FakeUsage",
    "GeminiTransport",
    "gemini_body",
    "gemini_error",
]


def make_response(
    request: LLMRequest,
    *,
    text: str = "fake completion",
    provider: Optional[str] = None,
    usage: Optional[TokenUsage] = None,
    stop_reason: str = "end_turn",
    latency_ms: float = 1.0,
    temperature_applied: bool = True,
) -> LLMResponse:
    """Build a response consistent with ``request``."""
    return LLMResponse(
        request_id=request.request_id,
        run_id=request.run_id,
        provider=provider or request.provider,
        model_name=request.model_name,
        model_snapshot=request.model_snapshot,
        text=text,
        stop_reason=stop_reason,
        usage=usage if usage is not None else TokenUsage(input_tokens=11, output_tokens=7),
        latency_ms=latency_ms,
        reported_model=request.model_name,
        metadata={"temperature_applied": temperature_applied},
    )


class FakeProvider:
    """A scripted provider.

    ``script`` is consumed one entry per call: an exception instance is raised,
    anything else is returned (a callable is invoked with the request). Once
    exhausted, ``default_text`` is returned indefinitely.
    """

    def __init__(
        self,
        name: str = "fake",
        *,
        script: Sequence[Any] = (),
        default_text: str = "fake completion",
        usage: Optional[TokenUsage] = None,
        capabilities: Optional[ProviderCapabilities] = None,
    ) -> None:
        self.name = name
        self._script = list(script)
        self._default_text = default_text
        self._usage = usage
        self._capabilities = capabilities or ProviderCapabilities()
        self.requests: list[LLMRequest] = []

    @property
    def call_count(self) -> int:
        return len(self.requests)

    def capabilities(self, model_name: str) -> ProviderCapabilities:
        return self._capabilities

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._script:
            step = self._script.pop(0)
            if isinstance(step, BaseException):
                raise step
            if callable(step):
                return step(request)
            if isinstance(step, LLMResponse):
                return step
            if isinstance(step, str):
                return make_response(request, text=step, provider=self.name, usage=self._usage)
        return make_response(
            request, text=self._default_text, provider=self.name, usage=self._usage
        )


class RecordingSleep:
    """A ``sleep`` stand-in that records delays instead of waiting."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)

    @property
    def total(self) -> float:
        return sum(self.delays)


# ---------------------------------------------------------------------------
# Minimal stand-ins for the Anthropic SDK's response objects
# ---------------------------------------------------------------------------


class FakeUsage:
    def __init__(self, **fields: Any) -> None:
        for key, value in fields.items():
            setattr(self, key, value)


class _FakeBlock:
    def __init__(self, block_type: str, text: str = "") -> None:
        self.type = block_type
        self.text = text


class FakeMessage:
    """Shaped like an Anthropic ``Message`` for adapter tests."""

    def __init__(
        self,
        *,
        text: str = "hello",
        blocks: Optional[list[_FakeBlock]] = None,
        stop_reason: str = "end_turn",
        model: str = "claude-opus-5",
        usage: Any = None,
        message_id: str = "msg_test",
    ) -> None:
        self.content = blocks if blocks is not None else [_FakeBlock("text", text)]
        self.stop_reason = stop_reason
        self.model = model
        self.usage = usage
        self.id = message_id

    @staticmethod
    def block(block_type: str, text: str = "") -> _FakeBlock:
        return _FakeBlock(block_type, text)


# ---------------------------------------------------------------------------
# Gemini generateContent REST stand-ins (served through httpx.MockTransport,
# which never opens a socket)
# ---------------------------------------------------------------------------


def gemini_body(
    *,
    text: Optional[str] = "hello",
    parts: Optional[list[dict[str, Any]]] = None,
    finish_reason: Optional[str] = "STOP",
    usage: Optional[dict[str, Any]] = None,
    model_version: Any = "gemini-3.8-flash",
    response_id: str = "resp_test",
) -> dict[str, Any]:
    """A generateContent success body. ``parts`` overrides ``text``."""
    if parts is None:
        parts = [] if text is None else [{"text": text}]
    candidate: dict[str, Any] = {"content": {"role": "model", "parts": parts}}
    if finish_reason is not None:
        candidate["finishReason"] = finish_reason
    body: dict[str, Any] = {"candidates": [candidate], "responseId": response_id}
    if model_version is not None:
        body["modelVersion"] = model_version
    if usage is not None:
        body["usageMetadata"] = usage
    return body


def gemini_error(code: int, status: str, *, retry_delay: Optional[str] = None) -> Any:
    """A Google-style error response, as the REST endpoint returns it."""
    import httpx

    error: dict[str, Any] = {"code": code, "message": f"{status} happened", "status": status}
    if retry_delay is not None:
        error["details"] = [
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}
        ]
    return httpx.Response(code, json={"error": error})


class GeminiTransport:
    """A recording ``httpx.MockTransport`` handler.

    Each queued step is served once, in order; the last one repeats. A step is
    a body dict (served as 200 JSON), an ``httpx.Response``, an exception
    (raised as a transport failure), or a callable taking the request.
    """

    def __init__(self, *steps: Any) -> None:
        self.steps = list(steps) or [gemini_body()]
        self.requests: list[Any] = []

    def __call__(self, request: Any) -> Any:
        import httpx

        self.requests.append(request)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, BaseException):
            raise step
        if callable(step) and not isinstance(step, httpx.Response):
            step = step(request)
        if isinstance(step, httpx.Response):
            return step
        return httpx.Response(200, json=step)

    @property
    def payloads(self) -> list[dict[str, Any]]:
        import json

        return [json.loads(request.content) for request in self.requests]

    def client(self, base_url: str = "https://generativelanguage.googleapis.com") -> Any:
        import httpx

        return httpx.Client(base_url=base_url, transport=httpx.MockTransport(self))
