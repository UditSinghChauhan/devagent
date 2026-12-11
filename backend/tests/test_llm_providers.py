"""Anthropic adapter and provider registry.

Anthropic is DevAgent's *secondary* provider; its SDK is an optional extra, so
the SDK-specific tests skip when it is not installed. The Gemini adapter (the
primary provider) is covered in ``test_llm_gemini.py``.

Every test injects a stand-in client; no request leaves the process.
"""

from __future__ import annotations

import pytest
from fakes import FakeMessage, FakeProvider, FakeUsage

from devagent.llm.errors import (
    AuthenticationError,
    InvalidRequestError,
    ModelNotFoundError,
    ProviderConnectionError,
    ProviderError,
    ProviderNotAvailableError,
    ProviderNotRegisteredError,
    ProviderOverloadedError,
    ProviderTimeoutError,
    RateLimitError,
    TransientProviderError,
)
from devagent.llm.providers import (
    available_providers,
    create_provider,
    register_provider,
    unregister_provider,
)
from devagent.llm.providers.anthropic import AnthropicProvider
from devagent.schemas import LLMRequest


class StubMessages:
    """Stands in for ``client.messages``; records the payload it was given."""

    def __init__(self, result=None):
        self.result = result if result is not None else FakeMessage()
        self.payloads: list[dict] = []

    def create(self, **payload):
        self.payloads.append(payload)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class StubClient:
    def __init__(self, result=None):
        self.messages = StubMessages(result)


def request(**overrides) -> LLMRequest:
    fields = {
        "request_id": "req-1",
        "run_id": "run-1",
        "provider": "anthropic",
        "model_name": "claude-opus-5",
        "model_snapshot": "claude-opus-5",
        "prompt": "hello",
        "system": "",
        "temperature": 0.2,
        "max_tokens": 512,
    }
    fields.update(overrides)
    return LLMRequest(**fields)


def provider(result=None) -> tuple[AnthropicProvider, StubClient]:
    client = StubClient(result)
    return AnthropicProvider(api_key="test-key", client=client), client


class TestPayloadConstruction:
    def test_core_fields_are_sent(self):
        adapter, client = provider()

        adapter.complete(request())

        payload = client.messages.payloads[0]
        assert payload["model"] == "claude-opus-5"
        assert payload["max_tokens"] == 512
        assert payload["messages"] == [{"role": "user", "content": "hello"}]

    def test_system_prompt_is_omitted_when_empty(self):
        adapter, client = provider()

        adapter.complete(request(system=""))

        assert "system" not in client.messages.payloads[0]

    def test_system_prompt_is_sent_when_present(self):
        adapter, client = provider()

        adapter.complete(request(system="be terse"))

        assert client.messages.payloads[0]["system"] == "be terse"

    def test_stop_sequences_are_forwarded(self):
        adapter, client = provider()

        adapter.complete(request(stop_sequences=["END"]))

        assert client.messages.payloads[0]["stop_sequences"] == ["END"]

    def test_temperature_is_omitted_for_models_that_reject_it(self):
        """Sending temperature to these models is a 400."""
        adapter, client = provider()

        adapter.complete(request(model_name="claude-opus-5", temperature=0.5))

        assert "temperature" not in client.messages.payloads[0]

    def test_temperature_is_sent_for_models_that_accept_it(self):
        adapter, client = provider()

        adapter.complete(request(model_name="claude-haiku-4-5", temperature=0.5))

        assert client.messages.payloads[0]["temperature"] == 0.5

    def test_dropped_temperature_is_reported_not_hidden(self):
        adapter, _ = provider()

        response = adapter.complete(request(model_name="claude-opus-5", temperature=0.5))

        assert response.metadata["temperature_applied"] is False
        assert response.metadata["temperature_requested"] == 0.5

    def test_capabilities_describe_sampling_support(self):
        adapter, _ = provider()

        assert adapter.capabilities("claude-opus-5").supports_temperature is False
        assert adapter.capabilities("claude-haiku-4-5").supports_temperature is True


class TestResponseParsing:
    def test_text_blocks_are_concatenated(self):
        message = FakeMessage(
            blocks=[FakeMessage.block("text", "part one "), FakeMessage.block("text", "part two")]
        )
        adapter, _ = provider(message)

        assert adapter.complete(request()).text == "part one part two"

    def test_non_text_blocks_are_skipped(self):
        message = FakeMessage(
            blocks=[FakeMessage.block("thinking"), FakeMessage.block("text", "answer")]
        )
        adapter, _ = provider(message)

        assert adapter.complete(request()).text == "answer"

    def test_usage_is_normalised(self):
        message = FakeMessage(
            usage=FakeUsage(
                input_tokens=100,
                output_tokens=20,
                cache_read_input_tokens=5,
                cache_creation_input_tokens=0,
            )
        )
        adapter, _ = provider(message)

        usage = adapter.complete(request()).usage
        assert usage.input_tokens == 100
        assert usage.output_tokens == 20
        assert usage.cache_read_input_tokens == 5
        assert usage.total_tokens == 120

    def test_absent_usage_is_not_invented(self):
        adapter, _ = provider(FakeMessage(usage=None))

        assert adapter.complete(request()).usage.is_reported is False

    def test_partial_usage_leaves_missing_fields_none(self):
        adapter, _ = provider(FakeMessage(usage=FakeUsage(input_tokens=7)))

        usage = adapter.complete(request()).usage
        assert usage.input_tokens == 7
        assert usage.output_tokens is None

    def test_reported_model_is_preserved(self):
        adapter, _ = provider(FakeMessage(model="claude-opus-5"))

        assert adapter.complete(request()).reported_model == "claude-opus-5"

    def test_stop_reason_is_preserved(self):
        adapter, _ = provider(FakeMessage(stop_reason="max_tokens"))

        assert adapter.complete(request()).stop_reason == "max_tokens"

    def test_refusal_is_surfaced_not_swallowed(self):
        adapter, _ = provider(FakeMessage(stop_reason="refusal", blocks=[]))

        response = adapter.complete(request())

        assert response.is_refusal is True

    def test_latency_is_measured(self):
        adapter, _ = provider()

        assert adapter.complete(request()).latency_ms >= 0.0


class TestErrorTranslation:
    """Mapping SDK exceptions onto the taxonomy needs the optional SDK."""

    @pytest.fixture(autouse=True)
    def _requires_anthropic_sdk(self):
        pytest.importorskip("anthropic")

    def sdk_error(self, cls_name: str, **attrs):
        """Build a real SDK exception instance without invoking its __init__."""
        anthropic = pytest.importorskip("anthropic")

        cls = getattr(anthropic, cls_name)
        exc = cls.__new__(cls)
        Exception.__init__(exc, attrs.pop("message", cls_name))
        for key, value in attrs.items():
            setattr(exc, key, value)
        return exc

    @pytest.mark.parametrize(
        ("sdk_class", "expected", "retryable", "fallback"),
        [
            ("APITimeoutError", ProviderTimeoutError, True, True),
            ("APIConnectionError", ProviderConnectionError, True, True),
            ("RateLimitError", RateLimitError, True, True),
            ("OverloadedError", ProviderOverloadedError, True, True),
            ("AuthenticationError", AuthenticationError, False, True),
            ("PermissionDeniedError", AuthenticationError, False, True),
            ("NotFoundError", ModelNotFoundError, False, True),
            ("BadRequestError", InvalidRequestError, False, False),
            ("UnprocessableEntityError", InvalidRequestError, False, False),
        ],
    )
    def test_sdk_errors_map_to_the_taxonomy(self, sdk_class, expected, retryable, fallback):
        adapter, _ = provider(self.sdk_error(sdk_class))

        with pytest.raises(expected) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is retryable
        assert excinfo.value.allows_fallback is fallback
        assert excinfo.value.provider == "anthropic"
        assert excinfo.value.model_name == "claude-opus-5"

    def test_server_status_is_retryable(self):
        adapter, _ = provider(self.sdk_error("APIStatusError", status_code=503))

        with pytest.raises(TransientProviderError):
            adapter.complete(request())

    def test_client_status_is_not_retryable(self):
        adapter, _ = provider(self.sdk_error("APIStatusError", status_code=411))

        with pytest.raises(InvalidRequestError):
            adapter.complete(request())

    def test_unknown_exception_becomes_a_provider_error(self):
        adapter, _ = provider(RuntimeError("something odd"))

        with pytest.raises(ProviderError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is True

    def test_retry_after_header_is_captured(self):
        class Headers(dict):
            pass

        class Response:
            headers = Headers({"retry-after": "12"})

        adapter, _ = provider(self.sdk_error("RateLimitError", response=Response()))

        with pytest.raises(RateLimitError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retry_after_seconds == 12.0

    def test_error_carries_a_stable_type_name(self):
        adapter, _ = provider(self.sdk_error("AuthenticationError"))

        with pytest.raises(AuthenticationError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.error_type == "AuthenticationError"


class TestAdapterConstruction:
    def test_empty_api_key_is_rejected(self):
        with pytest.raises(ProviderNotAvailableError):
            AnthropicProvider(api_key="")

    def test_client_is_not_built_until_used(self):
        adapter = AnthropicProvider(api_key="test-key")

        assert adapter._client is None

    def test_sdk_retries_are_disabled(self, monkeypatch):
        """The gateway owns retry; a hidden second loop would corrupt counts."""
        captured = {}

        class StubAnthropic:
            def __init__(self, **kwargs):
                captured.update(kwargs)
                self.messages = StubMessages()

        import devagent.llm.providers.anthropic as module

        monkeypatch.setattr(
            module.AnthropicProvider,
            "_sdk",
            staticmethod(lambda: type("m", (), {"Anthropic": StubAnthropic})),
        )
        _ = AnthropicProvider(api_key="test-key", timeout_seconds=7.5).client

        assert captured["max_retries"] == 0
        assert captured["timeout"] == 7.5
        assert captured["api_key"] == "test-key"

    def test_base_url_is_forwarded_only_when_set(self, monkeypatch):
        captured = {}

        class StubAnthropic:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        import devagent.llm.providers.anthropic as module

        monkeypatch.setattr(
            module.AnthropicProvider,
            "_sdk",
            staticmethod(lambda: type("m", (), {"Anthropic": StubAnthropic})),
        )
        _ = AnthropicProvider(api_key="k").client

        assert "base_url" not in captured


class TestRegistry:
    def test_anthropic_is_registered(self):
        assert "anthropic" in available_providers()

    def test_create_returns_the_adapter(self):
        adapter = create_provider("anthropic", api_key="test-key")

        assert isinstance(adapter, AnthropicProvider)

    def test_lookup_is_case_insensitive(self):
        assert isinstance(create_provider("Anthropic", api_key="k"), AnthropicProvider)

    def test_unknown_provider_raises_a_clear_error(self):
        with pytest.raises(ProviderNotRegisteredError) as excinfo:
            create_provider("gpt-imaginary", api_key="k")

        message = str(excinfo.value)
        assert "gpt-imaginary" in message
        assert "anthropic" in message
        assert "DEVAGENT_PROVIDER" in message

    def test_a_provider_can_be_registered_and_removed(self):
        register_provider("temp", lambda **kwargs: FakeProvider("temp"))
        try:
            assert "temp" in available_providers()
            assert create_provider("temp", api_key="k").name == "temp"
        finally:
            unregister_provider("temp")

        assert "temp" not in available_providers()

    def test_gemini_is_registered_as_the_primary_provider(self):
        assert "gemini" in available_providers()

    def test_no_fake_provider_ships_in_the_package(self):
        """Fakes are test-only; production must not be able to invent output."""
        assert available_providers() == ("anthropic", "gemini")
