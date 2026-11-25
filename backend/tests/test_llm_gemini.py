"""Gemini adapter -- DevAgent's primary provider.

Every test injects a stand-in client, so no request leaves the process. The
autouse fixtures in ``conftest.py`` additionally raise on socket creation and
strip ``GEMINI_API_KEY`` / ``GOOGLE_API_KEY`` from the environment.
"""

from __future__ import annotations

import io
import json

import pytest

from devagent.llm.errors import (
    AuthenticationError,
    InvalidRequestError,
    ModelNotFoundError,
    ProviderConnectionError,
    ProviderError,
    ProviderNotAvailableError,
    ProviderOverloadedError,
    ProviderTimeoutError,
    RateLimitError,
    TransientProviderError,
)
from devagent.llm.gateway import LLMGateway
from devagent.llm.providers import available_providers, create_provider
from devagent.llm.providers.gemini import (
    RECOMMENDED_TEMPERATURE,
    GeminiProvider,
)
from devagent.llm.retry import RetryPolicy
from devagent.logging_setup import configure_logging
from devagent.schemas import LLMRequest

from fakes import FakeGeminiError, FakeGeminiUsage, FakeInteraction, RecordingSleep

SECRET = "AIzaSy-fake-gemini-key-not-a-real-credential-000"


class StubInteractions:
    """Stands in for ``client.interactions``; records the payload it received."""

    def __init__(self, result=None):
        self.result = result if result is not None else FakeInteraction()
        self.payloads: list[dict] = []

    def create(self, **payload):
        self.payloads.append(payload)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class StubClient:
    def __init__(self, result=None):
        self.interactions = StubInteractions(result)


def request(**overrides) -> LLMRequest:
    fields = {
        "request_id": "req-1",
        "run_id": "run-1",
        "provider": "gemini",
        "model_name": "gemini-3.8-flash",
        "model_snapshot": "gemini-3.8-flash",
        "prompt": "hello",
        "system": "",
        "temperature": 1.0,
        "max_tokens": 512,
    }
    fields.update(overrides)
    return LLMRequest(**fields)


def provider(result=None, **kwargs) -> tuple[GeminiProvider, StubClient]:
    client = StubClient(result)
    return GeminiProvider(api_key="test-key", client=client, **kwargs), client


def api_error(code: int, status: str, *, retry_delay: str | None = None):
    """Build a real ``google.genai`` API error, offline."""
    from google.genai import errors

    details: list[dict] = []
    if retry_delay is not None:
        details.append(
            {
                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                "retryDelay": retry_delay,
            }
        )
    payload = {"error": {"message": f"{status} happened", "status": status}}
    if details:
        payload["error"]["details"] = details
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, payload)


# ---------------------------------------------------------------------------


class TestRequestConstruction:
    def test_core_fields_are_sent(self):
        adapter, client = provider()

        adapter.complete(request())

        payload = client.interactions.payloads[0]
        assert payload["model"] == "gemini-3.8-flash"
        assert payload["input"] == "hello"
        assert payload["generation_config"]["max_output_tokens"] == 512

    def test_system_instruction_is_omitted_when_empty(self):
        adapter, client = provider()

        adapter.complete(request(system=""))

        assert "system_instruction" not in client.interactions.payloads[0]

    def test_system_instruction_is_sent_when_present(self):
        adapter, client = provider()

        adapter.complete(request(system="be terse"))

        assert client.interactions.payloads[0]["system_instruction"] == "be terse"

    def test_stop_sequences_are_forwarded(self):
        adapter, client = provider()

        adapter.complete(request(stop_sequences=["END"]))

        assert client.interactions.payloads[0]["generation_config"]["stop_sequences"] == ["END"]

    def test_prompt_is_sent_verbatim(self):
        adapter, client = provider()
        prompt = "def f():\n    return 1\n"

        adapter.complete(request(prompt=prompt))

        assert client.interactions.payloads[0]["input"] == prompt

    def test_timeout_is_passed_in_seconds(self):
        """The per-request argument is seconds; HttpOptions.timeout is millis."""
        adapter, client = provider(timeout_seconds=7.5)

        adapter.complete(request())

        assert client.interactions.payloads[0]["timeout"] == 7.5


class TestTemperature:
    def test_requested_temperature_is_sent_unchanged(self):
        adapter, client = provider()

        adapter.complete(request(temperature=0.2))

        assert client.interactions.payloads[0]["generation_config"]["temperature"] == 0.2

    def test_temperature_is_never_clamped_to_the_recommendation(self):
        """An experiment parameter must not be silently mutated."""
        adapter, client = provider()

        response = adapter.complete(request(temperature=0.0))

        assert client.interactions.payloads[0]["generation_config"]["temperature"] == 0.0
        assert response.metadata["temperature_requested"] == 0.0
        assert response.metadata["temperature_applied"] is True

    def test_omitted_temperature_is_not_sent(self):
        adapter, client = provider()

        response = adapter.complete(request(temperature=None))

        assert "temperature" not in client.interactions.payloads[0]["generation_config"]
        assert response.metadata["temperature_applied"] is False

    def test_advisory_when_below_the_gemini_3_recommendation(self):
        adapter, _ = provider()

        response = adapter.complete(request(model_name="gemini-3.8-flash", temperature=0.2))

        advisory = response.metadata["provider_advisory"]
        assert "1.0" in advisory
        assert "Gemini 3" in advisory

    def test_no_advisory_at_the_recommended_value(self):
        adapter, _ = provider()

        response = adapter.complete(request(temperature=RECOMMENDED_TEMPERATURE))

        assert "provider_advisory" not in response.metadata

    def test_no_advisory_for_a_non_gemini_3_model(self):
        adapter, _ = provider()

        response = adapter.complete(request(model_name="gemini-2.5-flash", temperature=0.2))

        assert "provider_advisory" not in response.metadata

    def test_capabilities_report_temperature_support(self):
        adapter, _ = provider()

        assert adapter.capabilities("gemini-3.8-flash").supports_temperature is True

    def test_advisory_helper_returns_none_when_nothing_to_say(self):
        adapter, _ = provider()

        assert adapter.temperature_advisory(request(temperature=1.0)) is None
        assert adapter.temperature_advisory(request(temperature=None)) is None


class TestResponseNormalisation:
    def test_output_text_becomes_the_response_text(self):
        adapter, _ = provider(FakeInteraction(output_text="the answer"))

        assert adapter.complete(request()).text == "the answer"

    def test_absent_output_text_becomes_an_empty_string(self):
        adapter, _ = provider(FakeInteraction(output_text=None))

        assert adapter.complete(request()).text == ""

    def test_status_becomes_the_stop_reason(self):
        adapter, _ = provider(FakeInteraction(status="incomplete"))

        assert adapter.complete(request()).stop_reason == "incomplete"

    @pytest.mark.parametrize("status", ["completed", "incomplete", "budget_exceeded", "cancelled"])
    def test_terminal_statuses_are_returned_not_raised(self, status):
        adapter, _ = provider(FakeInteraction(status=status))

        assert adapter.complete(request()).stop_reason == status

    def test_failed_status_raises_rather_than_returning_empty_text(self):
        """HTTP 200 with status='failed' is a provider fault, not a completion."""
        adapter, _ = provider(
            FakeInteraction(status="failed", errors=[FakeGeminiError("500", "upstream died")])
        )

        with pytest.raises(ProviderError) as excinfo:
            adapter.complete(request())

        assert "failed" in str(excinfo.value)
        assert "upstream died" in str(excinfo.value)

    def test_in_progress_status_raises(self):
        adapter, _ = provider(FakeInteraction(status="in_progress"))

        with pytest.raises(ProviderError):
            adapter.complete(request())

    def test_model_identity_is_carried_through(self):
        adapter, _ = provider()

        response = adapter.complete(request())

        assert response.provider == "gemini"
        assert response.model_name == "gemini-3.8-flash"
        assert response.model_snapshot == "gemini-3.8-flash"

    def test_interaction_id_is_recorded(self):
        adapter, _ = provider(FakeInteraction(interaction_id="int_abc"))

        assert adapter.complete(request()).metadata["provider_interaction_id"] == "int_abc"

    def test_latency_is_measured(self):
        adapter, _ = provider()

        assert adapter.complete(request()).latency_ms >= 0.0


class TestReportedModel:
    def test_reported_model_is_preserved(self):
        adapter, _ = provider(FakeInteraction(model="gemini-3.8-flash"))

        assert adapter.complete(request()).reported_model == "gemini-3.8-flash"

    def test_reported_model_may_differ_from_the_requested_alias(self):
        """Reproducibility: record what actually served the request."""
        adapter, _ = provider(FakeInteraction(model="gemini-3.8-flash-001"))

        response = adapter.complete(request(model_name="gemini-3.8-flash"))

        assert response.model_name == "gemini-3.8-flash"
        assert response.reported_model == "gemini-3.8-flash-001"

    def test_absent_reported_model_is_none(self):
        adapter, _ = provider(FakeInteraction(model=None))

        assert adapter.complete(request()).reported_model is None

    def test_non_string_reported_model_is_coerced(self):
        class ModelEnum:
            def __str__(self):
                return "gemini-3.8-flash"

        adapter, _ = provider(FakeInteraction(model=ModelEnum()))

        assert adapter.complete(request()).reported_model == "gemini-3.8-flash"


class TestTokenUsageNormalisation:
    def test_reported_usage_is_normalised(self):
        usage = FakeGeminiUsage(
            total_input_tokens=120,
            total_output_tokens=45,
            total_cached_tokens=10,
            total_tokens=175,
        )
        adapter, _ = provider(FakeInteraction(usage=usage))

        result = adapter.complete(request()).usage
        assert result.input_tokens == 120
        assert result.output_tokens == 45
        assert result.cache_read_input_tokens == 10
        assert result.total_tokens == 165  # input + output, per the shared contract

    def test_absent_usage_is_not_invented(self):
        adapter, _ = provider(FakeInteraction(usage=None))

        result = adapter.complete(request()).usage
        assert result.is_reported is False
        assert result.input_tokens is None
        assert result.output_tokens is None
        assert result.total_tokens is None

    def test_partial_usage_leaves_missing_fields_none(self):
        adapter, _ = provider(
            FakeInteraction(usage=FakeGeminiUsage(total_input_tokens=7))
        )

        result = adapter.complete(request()).usage
        assert result.input_tokens == 7
        assert result.output_tokens is None
        assert result.total_tokens is None

    def test_non_integer_counts_are_ignored_rather_than_coerced(self):
        adapter, _ = provider(
            FakeInteraction(usage=FakeGeminiUsage(total_input_tokens="lots"))
        )

        assert adapter.complete(request()).usage.input_tokens is None

    def test_cache_creation_is_none_gemini_does_not_report_it(self):
        adapter, _ = provider(
            FakeInteraction(usage=FakeGeminiUsage(total_cached_tokens=5))
        )

        assert adapter.complete(request()).usage.cache_creation_input_tokens is None

    def test_gemini_only_counts_go_to_metadata_not_into_shared_fields(self):
        usage = FakeGeminiUsage(
            total_input_tokens=100,
            total_output_tokens=20,
            total_thought_tokens=300,
            total_tool_use_tokens=5,
            total_tokens=425,
        )
        adapter, _ = provider(FakeInteraction(usage=usage))

        response = adapter.complete(request())

        assert response.usage.input_tokens == 100
        assert response.usage.output_tokens == 20
        assert response.metadata["provider_thought_tokens"] == 300
        assert response.metadata["provider_tool_use_tokens"] == 5
        assert response.metadata["provider_total_tokens"] == 425

    def test_no_metadata_keys_when_gemini_reports_no_extras(self):
        adapter, _ = provider(
            FakeInteraction(usage=FakeGeminiUsage(total_input_tokens=1, total_output_tokens=1))
        )

        response = adapter.complete(request())

        assert "provider_thought_tokens" not in response.metadata
        assert "provider_total_tokens" not in response.metadata


class TestErrorMapping:
    @pytest.mark.parametrize(
        ("code", "status", "expected", "retryable", "fallback"),
        [
            (429, "RESOURCE_EXHAUSTED", RateLimitError, True, True),
            (503, "UNAVAILABLE", ProviderOverloadedError, True, True),
            (500, "INTERNAL", TransientProviderError, True, True),
            (504, "DEADLINE_EXCEEDED", ProviderTimeoutError, True, True),
            (401, "UNAUTHENTICATED", AuthenticationError, False, True),
            (403, "PERMISSION_DENIED", AuthenticationError, False, True),
            (404, "NOT_FOUND", ModelNotFoundError, False, True),
            (400, "INVALID_ARGUMENT", InvalidRequestError, False, False),
            (422, "FAILED_PRECONDITION", InvalidRequestError, False, False),
        ],
    )
    def test_api_errors_map_to_the_taxonomy(
        self, code, status, expected, retryable, fallback
    ):
        adapter, _ = provider(api_error(code, status))

        with pytest.raises(expected) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is retryable
        assert excinfo.value.allows_fallback is fallback
        assert excinfo.value.provider == "gemini"
        assert excinfo.value.model_name == "gemini-3.8-flash"
        assert excinfo.value.status_code == code

    def test_retry_after_is_read_from_google_rpc_retryinfo(self):
        adapter, _ = provider(api_error(429, "RESOURCE_EXHAUSTED", retry_delay="23s"))

        with pytest.raises(RateLimitError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retry_after_seconds == 23.0

    def test_fractional_retry_delay_is_parsed(self):
        adapter, _ = provider(api_error(429, "RESOURCE_EXHAUSTED", retry_delay="1.5s"))

        with pytest.raises(RateLimitError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retry_after_seconds == 1.5

    def test_missing_retry_info_leaves_retry_after_unset(self):
        adapter, _ = provider(api_error(429, "RESOURCE_EXHAUSTED"))

        with pytest.raises(RateLimitError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retry_after_seconds is None

    @pytest.mark.parametrize(
        ("exc_name", "expected"),
        [
            ("ConnectTimeout", ProviderTimeoutError),
            ("ReadTimeout", ProviderTimeoutError),
            ("ConnectError", ProviderConnectionError),
            ("NetworkError", ProviderConnectionError),
        ],
    )
    def test_transport_failures_map_by_exception_name(self, exc_name, expected):
        """The SDK vendors more than one httpx distribution, so match by name."""
        exc = type(exc_name, (Exception,), {})("transport failed")
        adapter, _ = provider(exc)

        with pytest.raises(expected) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is True

    def test_os_error_is_a_connection_failure(self):
        adapter, _ = provider(OSError("socket closed"))

        with pytest.raises(ProviderConnectionError):
            adapter.complete(request())

    def test_unknown_exception_becomes_a_retryable_provider_error(self):
        adapter, _ = provider(RuntimeError("something odd"))

        with pytest.raises(ProviderError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is True

    def test_error_carries_a_stable_type_name(self):
        adapter, _ = provider(api_error(401, "UNAUTHENTICATED"))

        with pytest.raises(AuthenticationError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.error_type == "AuthenticationError"


class TestRetryClassificationThroughTheGateway:
    def gateway(self, make_settings, adapter, **overrides):
        sleeper = RecordingSleep()
        settings = make_settings(**overrides)
        return (
            LLMGateway(
                settings,
                primary=adapter,
                fallback=None,
                retry_policy=RetryPolicy.from_settings(
                    settings, jitter=False, sleep=sleeper
                ),
            ),
            sleeper,
        )

    def test_rate_limit_is_retried(self, make_settings):
        client = StubClient(api_error(429, "RESOURCE_EXHAUSTED"))
        adapter = GeminiProvider(api_key="k", client=client)
        gateway, sleeper = self.gateway(make_settings, adapter, DEVAGENT_MAX_RETRIES=2)

        with pytest.raises(RateLimitError):
            gateway.complete("x", use_cache=False)

        assert len(client.interactions.payloads) == 3
        assert len(sleeper.delays) == 2

    def test_invalid_argument_is_not_retried(self, make_settings):
        client = StubClient(api_error(400, "INVALID_ARGUMENT"))
        adapter = GeminiProvider(api_key="k", client=client)
        gateway, sleeper = self.gateway(make_settings, adapter, DEVAGENT_MAX_RETRIES=3)

        with pytest.raises(InvalidRequestError):
            gateway.complete("x", use_cache=False)

        assert len(client.interactions.payloads) == 1
        assert sleeper.delays == []

    def test_authentication_failure_is_not_retried(self, make_settings):
        client = StubClient(api_error(403, "PERMISSION_DENIED"))
        adapter = GeminiProvider(api_key="k", client=client)
        gateway, _ = self.gateway(make_settings, adapter)

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        assert len(client.interactions.payloads) == 1

    def test_retry_after_drives_the_backoff(self, make_settings):
        client = StubClient(api_error(429, "RESOURCE_EXHAUSTED", retry_delay="3s"))
        adapter = GeminiProvider(api_key="k", client=client)
        gateway, sleeper = self.gateway(
            make_settings,
            adapter,
            DEVAGENT_MAX_RETRIES=1,
            DEVAGENT_RETRY_MAX_BACKOFF_SECONDS=8.0,
        )

        with pytest.raises(RateLimitError):
            gateway.complete("x", use_cache=False)

        assert sleeper.delays == [3.0]


class TestGatewayIntegration:
    def build(self, make_settings, result=None, **overrides):
        settings = make_settings(**overrides)
        adapter = GeminiProvider(api_key="k", client=StubClient(result))
        return LLMGateway(
            settings,
            primary=adapter,
            fallback=None,
            retry_policy=RetryPolicy.from_settings(
                settings, jitter=False, sleep=RecordingSleep()
            ),
        )

    def test_gemini_is_the_default_provider_for_the_gateway(self, make_settings):
        gateway = self.build(make_settings)

        assert gateway.build_request("x").provider == "gemini"

    def test_response_flows_through_the_generic_gateway(self, make_settings):
        usage = FakeGeminiUsage(total_input_tokens=100, total_output_tokens=20)
        gateway = self.build(
            make_settings,
            FakeInteraction(output_text="normalised", usage=usage),
            DEVAGENT_INPUT_TOKEN_COST_PER_MILLION="1.0",
            DEVAGENT_OUTPUT_TOKEN_COST_PER_MILLION="10.0",
        )

        response = gateway.complete("x", use_cache=False)

        assert response.text == "normalised"
        assert response.usage.total_tokens == 120
        assert response.cost_usd == pytest.approx(100 / 1e6 + 20 * 10 / 1e6)

    def test_call_record_pins_the_full_model_identity(self, make_settings):
        gateway = self.build(make_settings, FakeInteraction(model="gemini-3.8-flash-001"))

        gateway.complete("x", use_cache=False)

        record = gateway.last_record
        assert record.provider == "gemini"
        assert record.model_name == "gemini-3.8-flash"
        assert record.model_snapshot == "gemini-3.8-flash"
        assert record.reported_model == "gemini-3.8-flash-001"
        assert record.temperature == pytest.approx(0.2)
        assert record.temperature_applied is True
        assert record.max_tokens == 1024

    def test_provider_extras_reach_the_call_record(self, make_settings):
        usage = FakeGeminiUsage(
            total_input_tokens=1, total_output_tokens=1, total_thought_tokens=500
        )
        gateway = self.build(make_settings, FakeInteraction(usage=usage))

        gateway.complete("x", use_cache=False)

        assert gateway.last_record.metadata["provider_thought_tokens"] == 500

    def test_temperature_advisory_is_logged_by_the_gateway(self, make_settings):
        stream = io.StringIO()
        configure_logging(run_id="run_g", level="DEBUG", stream=stream, write_run_file=False)
        gateway = self.build(make_settings, DEVAGENT_TEMPERATURE="0.2")

        gateway.complete("x", use_cache=False)

        events = [
            json.loads(line)
            for line in stream.getvalue().splitlines()
            if line.strip()
        ]
        advisories = [e for e in events if e["event"] == "llm.provider.advisory"]
        assert len(advisories) == 1
        assert advisories[0]["provider"] == "gemini"
        assert "1.0" in advisories[0]["detail"]

    def test_no_advisory_logged_at_the_recommended_temperature(self, make_settings):
        stream = io.StringIO()
        configure_logging(run_id="run_g", level="DEBUG", stream=stream, write_run_file=False)
        gateway = self.build(make_settings, DEVAGENT_TEMPERATURE="1.0")

        gateway.complete("x", use_cache=False)

        assert "llm.provider.advisory" not in stream.getvalue()

    def test_caching_is_deterministic_for_gemini(self, make_settings):
        gateway = self.build(make_settings)

        first = gateway.complete("same prompt")
        second = gateway.complete("same prompt")

        assert first.cached is False
        assert second.cached is True
        assert len(gateway.primary._client.interactions.payloads) == 1

    def test_changing_the_gemini_model_is_a_cache_miss(self, make_settings):
        gateway = self.build(make_settings)

        gateway.complete("p")
        gateway.complete("p", model_name="gemini-3.5-flash")

        assert len(gateway.primary._client.interactions.payloads) == 2


class TestSecretRedaction:
    def build(self, make_settings, result=None, **overrides):
        settings = make_settings(DEVAGENT_PROVIDER_API_KEY=SECRET, **overrides)
        adapter = GeminiProvider(api_key=SECRET, client=StubClient(result))
        return LLMGateway(
            settings,
            primary=adapter,
            fallback=None,
            retry_policy=RetryPolicy.from_settings(
                settings, jitter=False, sleep=RecordingSleep()
            ),
        )

    def test_key_never_appears_in_logs_on_success(self, make_settings):
        stream = io.StringIO()
        configure_logging(run_id="run_r", level="DEBUG", stream=stream, write_run_file=False)
        gateway = self.build(make_settings)

        gateway.complete("x", use_cache=False)

        assert SECRET not in stream.getvalue()

    def test_key_echoed_in_a_provider_error_is_scrubbed(self, make_settings):
        stream = io.StringIO()
        configure_logging(run_id="run_r", stream=stream, write_run_file=False)
        leaky = api_error(403, f"PERMISSION_DENIED for key {SECRET}")
        gateway = self.build(make_settings, leaky, DEVAGENT_MAX_RETRIES=0)

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        output = stream.getvalue()
        assert SECRET not in output
        assert "***redacted***" in output

    def test_error_message_on_the_record_is_scrubbed(self, make_settings):
        gateway = self.build(
            make_settings, api_error(401, f"UNAUTHENTICATED key={SECRET}"), DEVAGENT_MAX_RETRIES=0
        )

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        assert SECRET not in gateway.last_record.error_message

    def test_adapter_does_not_expose_the_key(self):
        adapter, _ = provider()

        assert SECRET not in repr(adapter)


class TestAdapterConstruction:
    def test_empty_api_key_is_rejected(self):
        with pytest.raises(ProviderNotAvailableError) as excinfo:
            GeminiProvider(api_key="")

        assert "DEVAGENT_PROVIDER_API_KEY" in str(excinfo.value)

    def test_client_is_not_built_until_used(self):
        adapter = GeminiProvider(api_key="test-key")

        assert adapter._client is None

    def test_client_is_built_with_the_api_key(self, monkeypatch):
        captured = {}

        class StubGenaiClient:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        import devagent.llm.providers.gemini as module

        monkeypatch.setattr(
            module.GeminiProvider,
            "_sdk",
            staticmethod(lambda: type("m", (), {"Client": StubGenaiClient})),
        )
        GeminiProvider(api_key="test-key").client

        assert captured == {"api_key": "test-key"}

    def test_base_url_override_sends_millisecond_timeout(self, monkeypatch):
        """HttpOptions.timeout is documented in milliseconds."""
        captured = {}

        class StubGenaiClient:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        import devagent.llm.providers.gemini as module

        monkeypatch.setattr(
            module.GeminiProvider,
            "_sdk",
            staticmethod(lambda: type("m", (), {"Client": StubGenaiClient})),
        )
        GeminiProvider(
            api_key="k", base_url="https://proxy.example", timeout_seconds=7.5
        ).client

        assert captured["http_options"]["base_url"] == "https://proxy.example"
        assert captured["http_options"]["timeout"] == 7500


class TestRegistry:
    def test_gemini_is_registered(self):
        assert "gemini" in available_providers()

    def test_create_returns_the_gemini_adapter(self):
        assert isinstance(create_provider("gemini", api_key="k"), GeminiProvider)

    def test_lookup_is_case_insensitive(self):
        assert isinstance(create_provider("Gemini", api_key="k"), GeminiProvider)

    def test_gateway_builds_a_gemini_primary_from_configuration(self, make_settings):
        gateway = LLMGateway(make_settings())

        assert isinstance(gateway.primary, GeminiProvider)
        assert gateway.primary.name == "gemini"
        assert gateway.has_fallback is False
