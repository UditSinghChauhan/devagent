"""Gemini adapter -- DevAgent's primary provider (generateContent REST).

Every test serves responses through ``httpx.MockTransport`` (see
``fakes.GeminiTransport``), so no request leaves the process. The autouse
fixtures in ``conftest.py`` additionally raise on socket creation and strip
``GEMINI_API_KEY`` / ``GOOGLE_API_KEY`` from the environment.
"""

from __future__ import annotations

import io
import json

import httpx
import pytest
from fakes import GeminiTransport, RecordingSleep, gemini_body, gemini_error

from devagent.llm.errors import (
    AuthenticationError,
    InfrastructureError,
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
    DEFAULT_BASE_URL,
    RECOMMENDED_TEMPERATURE,
    GeminiProvider,
)
from devagent.llm.retry import RetryPolicy
from devagent.logging_setup import configure_logging
from devagent.schemas import ConversationTurn, LLMRequest, ToolResult, ToolSpec

SECRET = "AIzaSy-fake-gemini-key-not-a-real-credential-000"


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


def provider(*steps, api_key: str = "test-key", **kwargs) -> tuple[GeminiProvider, GeminiTransport]:
    transport = GeminiTransport(*steps)
    return GeminiProvider(api_key=api_key, client=transport.client(), **kwargs), transport


# ---------------------------------------------------------------------------


class TestRequestConstruction:
    def test_core_fields_are_sent(self):
        adapter, transport = provider()

        adapter.complete(request())

        sent = transport.requests[0]
        payload = transport.payloads[0]
        assert sent.method == "POST"
        assert sent.url.path == "/v1beta/models/gemini-3.8-flash:generateContent"
        assert payload["contents"] == [{"role": "user", "parts": [{"text": "hello"}]}]
        assert payload["generationConfig"]["maxOutputTokens"] == 512

    def test_a_models_prefix_is_not_doubled(self):
        adapter, transport = provider()

        adapter.complete(request(model_name="models/gemini-3.8-flash"))

        assert transport.requests[0].url.path == "/v1beta/models/gemini-3.8-flash:generateContent"

    def test_system_instruction_is_omitted_when_empty(self):
        adapter, transport = provider()

        adapter.complete(request(system=""))

        assert "systemInstruction" not in transport.payloads[0]

    def test_system_instruction_is_sent_when_present(self):
        adapter, transport = provider()

        adapter.complete(request(system="be terse"))

        assert transport.payloads[0]["systemInstruction"] == {"parts": [{"text": "be terse"}]}

    def test_stop_sequences_are_forwarded(self):
        adapter, transport = provider()

        adapter.complete(request(stop_sequences=["END"]))

        assert transport.payloads[0]["generationConfig"]["stopSequences"] == ["END"]

    def test_prompt_is_sent_verbatim(self):
        adapter, transport = provider()
        prompt = "def f():\n    return 1\n"

        adapter.complete(request(prompt=prompt))

        assert transport.payloads[0]["contents"][0]["parts"][0]["text"] == prompt

    def test_timeout_is_passed_in_seconds(self):
        adapter, transport = provider(timeout_seconds=7.5)

        adapter.complete(request())

        timeouts = transport.requests[0].extensions["timeout"]
        assert set(timeouts.values()) == {7.5}

    def test_key_travels_in_a_header_never_in_the_url(self):
        adapter, transport = provider(api_key=SECRET)

        adapter.complete(request())

        sent = transport.requests[0]
        assert sent.headers["x-goog-api-key"] == SECRET
        assert SECRET not in str(sent.url)

    def test_no_tools_key_for_a_plain_request(self):
        adapter, transport = provider()

        adapter.complete(request())

        assert "tools" not in transport.payloads[0]


class TestTemperature:
    def test_requested_temperature_is_sent_unchanged(self):
        adapter, transport = provider()

        adapter.complete(request(temperature=0.2))

        assert transport.payloads[0]["generationConfig"]["temperature"] == 0.2

    def test_temperature_is_never_clamped_to_the_recommendation(self):
        """An experiment parameter must not be silently mutated."""
        adapter, transport = provider()

        response = adapter.complete(request(temperature=0.0))

        assert transport.payloads[0]["generationConfig"]["temperature"] == 0.0
        assert response.metadata["temperature_requested"] == 0.0
        assert response.metadata["temperature_applied"] is True

    def test_the_thinking_level_is_sent_and_recorded(self):
        adapter, transport = provider()

        response = adapter.complete(request(thinking_level="high"))

        config = transport.payloads[0]["generationConfig"]
        assert config["thinkingConfig"] == {"thinkingLevel": "HIGH"}
        assert response.metadata["thinking_level_applied"] is True

    def test_no_thinking_level_sends_no_thinking_config(self):
        adapter, transport = provider()

        response = adapter.complete(request())

        assert "thinkingConfig" not in transport.payloads[0]["generationConfig"]
        assert response.metadata["thinking_level_applied"] is False

    def test_omitted_temperature_is_not_sent(self):
        adapter, transport = provider()

        response = adapter.complete(request(temperature=None))

        assert "temperature" not in transport.payloads[0]["generationConfig"]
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

    def test_capabilities_report_temperature_and_tool_support(self):
        adapter, _ = provider()

        capabilities = adapter.capabilities("gemini-3.8-flash")
        assert capabilities.supports_temperature is True
        assert capabilities.supports_tools is True

    def test_advisory_helper_returns_none_when_nothing_to_say(self):
        adapter, _ = provider()

        assert adapter.temperature_advisory(request(temperature=1.0)) is None
        assert adapter.temperature_advisory(request(temperature=None)) is None


class TestResponseNormalisation:
    def test_part_text_becomes_the_response_text(self):
        adapter, _ = provider(gemini_body(text="the answer"))

        assert adapter.complete(request()).text == "the answer"

    def test_text_parts_are_concatenated_in_order(self):
        adapter, _ = provider(gemini_body(parts=[{"text": "a"}, {"text": "b"}]))

        assert adapter.complete(request()).text == "ab"

    def test_thought_summaries_are_not_answer_text(self):
        parts = [{"text": "thinking...", "thought": True}, {"text": "answer"}]
        adapter, _ = provider(gemini_body(parts=parts))

        assert adapter.complete(request()).text == "answer"

    def test_absent_parts_become_an_empty_string(self):
        adapter, _ = provider(gemini_body(text=None))

        assert adapter.complete(request()).text == ""

    def test_finish_reason_becomes_the_stop_reason(self):
        adapter, _ = provider(gemini_body(finish_reason="MAX_TOKENS"))

        response = adapter.complete(request())
        assert response.stop_reason == "max_tokens"
        assert response.metadata["provider_finish_reason"] == "MAX_TOKENS"

    @pytest.mark.parametrize("reason", ["SAFETY", "RECITATION", "PROHIBITED_CONTENT"])
    def test_safety_finishes_are_refusals(self, reason):
        adapter, _ = provider(gemini_body(text=None, finish_reason=reason))

        assert adapter.complete(request()).is_refusal is True

    def test_a_blocked_prompt_is_returned_as_a_refusal(self):
        body = {"promptFeedback": {"blockReason": "SAFETY"}, "modelVersion": "m-1"}
        adapter, _ = provider(body)

        response = adapter.complete(request())

        assert response.is_refusal is True
        assert response.text == ""
        assert response.metadata["provider_block_reason"] == "SAFETY"
        assert response.reported_model == "m-1"

    def test_no_candidates_and_no_block_reason_raises(self):
        """An empty success body is a provider fault, not a completion."""
        adapter, _ = provider({"modelVersion": "m-1"})

        with pytest.raises(ProviderError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is True

    def test_non_json_success_body_raises(self):
        adapter, _ = provider(httpx.Response(200, text="<html>proxy</html>"))

        with pytest.raises(ProviderError):
            adapter.complete(request())

    def test_model_identity_is_carried_through(self):
        adapter, _ = provider()

        response = adapter.complete(request())

        assert response.provider == "gemini"
        assert response.model_name == "gemini-3.8-flash"
        assert response.model_snapshot == "gemini-3.8-flash"

    def test_response_id_is_recorded(self):
        adapter, _ = provider(gemini_body(response_id="resp_abc"))

        assert adapter.complete(request()).metadata["provider_response_id"] == "resp_abc"

    def test_latency_is_measured(self):
        adapter, _ = provider()

        assert adapter.complete(request()).latency_ms >= 0.0

    def test_a_plain_response_carries_its_parts(self):
        adapter, _ = provider(gemini_body(text="x"))

        response = adapter.complete(request())

        assert response.parts == [{"text": "x"}]
        assert response.tool_calls == []


class TestReportedModel:
    def test_model_version_is_preserved(self):
        adapter, _ = provider(gemini_body(model_version="gemini-3.8-flash"))

        assert adapter.complete(request()).reported_model == "gemini-3.8-flash"

    def test_model_version_may_differ_from_the_requested_alias(self):
        """Reproducibility: record what actually served the request."""
        adapter, _ = provider(gemini_body(model_version="gemini-3.8-flash-001"))

        response = adapter.complete(request(model_name="gemini-3.8-flash"))

        assert response.model_name == "gemini-3.8-flash"
        assert response.reported_model == "gemini-3.8-flash-001"

    def test_absent_model_version_is_none(self):
        adapter, _ = provider(gemini_body(model_version=None))

        assert adapter.complete(request()).reported_model is None

    def test_non_string_model_version_is_coerced(self):
        adapter, _ = provider(gemini_body(model_version=3))

        assert adapter.complete(request()).reported_model == "3"


class TestTokenUsageNormalisation:
    def test_reported_usage_is_normalised(self):
        usage = {
            "promptTokenCount": 120,
            "candidatesTokenCount": 45,
            "cachedContentTokenCount": 10,
            "totalTokenCount": 175,
        }
        adapter, _ = provider(gemini_body(usage=usage))

        result = adapter.complete(request()).usage
        assert result.input_tokens == 120
        assert result.output_tokens == 45
        assert result.cache_read_input_tokens == 10
        assert result.total_tokens == 165  # input + output, per the shared contract

    def test_absent_usage_is_not_invented(self):
        adapter, _ = provider(gemini_body(usage=None))

        result = adapter.complete(request()).usage
        assert result.is_reported is False
        assert result.input_tokens is None
        assert result.output_tokens is None
        assert result.total_tokens is None

    def test_partial_usage_leaves_missing_fields_none(self):
        adapter, _ = provider(gemini_body(usage={"promptTokenCount": 7}))

        result = adapter.complete(request()).usage
        assert result.input_tokens == 7
        assert result.output_tokens is None
        assert result.total_tokens is None

    @pytest.mark.parametrize("bad", ["lots", 1.5, True])
    def test_non_integer_counts_are_ignored_rather_than_coerced(self, bad):
        adapter, _ = provider(gemini_body(usage={"promptTokenCount": bad}))

        assert adapter.complete(request()).usage.input_tokens is None

    def test_cache_creation_is_none_gemini_does_not_report_it(self):
        adapter, _ = provider(gemini_body(usage={"cachedContentTokenCount": 5}))

        assert adapter.complete(request()).usage.cache_creation_input_tokens is None

    def test_gemini_only_counts_go_to_metadata_not_into_shared_fields(self):
        usage = {
            "promptTokenCount": 100,
            "candidatesTokenCount": 20,
            "thoughtsTokenCount": 300,
            "toolUsePromptTokenCount": 5,
            "totalTokenCount": 425,
        }
        adapter, _ = provider(gemini_body(usage=usage))

        response = adapter.complete(request())

        assert response.usage.input_tokens == 100
        assert response.usage.output_tokens == 20
        assert response.metadata["provider_thought_tokens"] == 300
        assert response.metadata["provider_tool_use_tokens"] == 5
        assert response.metadata["provider_total_tokens"] == 425

    def test_no_metadata_keys_when_gemini_reports_no_extras(self):
        usage = {"promptTokenCount": 1, "candidatesTokenCount": 1}
        adapter, _ = provider(gemini_body(usage=usage))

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
    def test_api_errors_map_to_the_taxonomy(self, code, status, expected, retryable, fallback):
        adapter, _ = provider(gemini_error(code, status))

        with pytest.raises(expected) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is retryable
        assert excinfo.value.allows_fallback is fallback
        assert excinfo.value.provider == "gemini"
        assert excinfo.value.model_name == "gemini-3.8-flash"
        assert excinfo.value.status_code == code

    @pytest.mark.parametrize("code", [429, 500, 503, 504])
    def test_transient_errors_are_infrastructure(self, code):
        adapter, _ = provider(gemini_error(code, "X"))

        with pytest.raises(InfrastructureError):
            adapter.complete(request())

    def test_retry_after_is_read_from_google_rpc_retryinfo(self):
        adapter, _ = provider(gemini_error(429, "RESOURCE_EXHAUSTED", retry_delay="23s"))

        with pytest.raises(RateLimitError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retry_after_seconds == 23.0

    def test_fractional_retry_delay_is_parsed(self):
        adapter, _ = provider(gemini_error(429, "RESOURCE_EXHAUSTED", retry_delay="1.5s"))

        with pytest.raises(RateLimitError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retry_after_seconds == 1.5

    def test_missing_retry_info_leaves_retry_after_unset(self):
        adapter, _ = provider(gemini_error(429, "RESOURCE_EXHAUSTED"))

        with pytest.raises(RateLimitError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retry_after_seconds is None

    @staticmethod
    def _quota_429(quota_id: str) -> httpx.Response:
        error = {
            "code": 429,
            "message": "quota exceeded",
            "status": "RESOURCE_EXHAUSTED",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [{"quotaId": quota_id}],
                },
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "40s"},
            ],
        }
        return httpx.Response(429, json={"error": error})

    def test_a_per_day_quota_429_is_server_quota_exhausted_and_not_retried(self):
        from devagent.llm.errors import ServerQuotaExhausted

        adapter, _ = provider(self._quota_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier"))

        with pytest.raises(ServerQuotaExhausted) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is False
        assert excinfo.value.allows_fallback is False
        assert isinstance(excinfo.value, InfrastructureError)

    def test_a_per_minute_quota_429_stays_a_retryable_rate_limit(self):
        from devagent.llm.errors import ServerQuotaExhausted

        adapter, _ = provider(
            self._quota_429("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
        )

        with pytest.raises(RateLimitError) as excinfo:
            adapter.complete(request())

        assert not isinstance(excinfo.value, ServerQuotaExhausted)
        assert excinfo.value.retryable is True

    def test_non_json_error_body_still_maps_by_status(self):
        adapter, _ = provider(httpx.Response(502, text="<html>bad gateway</html>"))

        with pytest.raises(TransientProviderError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.status_code == 502

    @pytest.mark.parametrize(
        ("exc", "expected"),
        [
            (httpx.ConnectTimeout("t"), ProviderTimeoutError),
            (httpx.ReadTimeout("t"), ProviderTimeoutError),
            (httpx.ConnectError("c"), ProviderConnectionError),
            (httpx.RemoteProtocolError("p"), ProviderConnectionError),
        ],
    )
    def test_httpx_transport_failures_map_to_the_taxonomy(self, exc, expected):
        adapter, _ = provider(exc)

        with pytest.raises(expected) as excinfo:
            adapter.complete(request())

        assert excinfo.value.retryable is True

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
        """A wrapped or vendored transport exception is still classified."""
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
        adapter, _ = provider(gemini_error(401, "UNAUTHENTICATED"))

        with pytest.raises(AuthenticationError) as excinfo:
            adapter.complete(request())

        assert excinfo.value.error_type == "AuthenticationError"


class TestToolCalling:
    ADD = ToolSpec(
        name="add",
        description="Add two integers.",
        parameters={
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
            "required": ["a", "b"],
        },
    )
    #: Shaped like a real Gemini 3 function-call turn: the signature rides on
    #: the functionCall part, and a thought part precedes it.
    CALL_PARTS = [
        {"text": "Let me add.", "thought": True, "thoughtSignature": "c2lnLXRob3VnaHQ="},
        {
            "functionCall": {"name": "add", "args": {"a": 2, "b": 3}, "id": "call_1"},
            "thoughtSignature": "c2lnLWNhbGwtMDAx/+==",
        },
    ]

    def test_tools_are_sent_as_function_declarations(self):
        adapter, transport = provider()

        adapter.complete(request(tools=[self.ADD, ToolSpec(name="noop")]))

        assert transport.payloads[0]["tools"] == [
            {
                "functionDeclarations": [
                    {
                        "name": "add",
                        "description": "Add two integers.",
                        "parameters": self.ADD.parameters,
                    },
                    {"name": "noop"},
                ]
            }
        ]

    def test_function_calls_are_returned_as_tool_calls(self):
        adapter, _ = provider(gemini_body(parts=self.CALL_PARTS))

        response = adapter.complete(request(tools=[self.ADD]))

        assert [(c.name, c.arguments, c.call_id) for c in response.tool_calls] == [
            ("add", {"a": 2, "b": 3}, "call_1")
        ]
        assert response.metadata["provider_thought_signatures"] == 2
        assert response.text == ""  # the thought part is not answer text

    def test_response_parts_are_kept_exactly_as_returned(self):
        adapter, _ = provider(gemini_body(parts=self.CALL_PARTS))

        response = adapter.complete(request(tools=[self.ADD]))

        # Order-, key-order- and value-exact: a dropped, reordered or
        # rewritten part (or signature) fails this comparison.
        assert json.dumps(response.parts) == json.dumps(self.CALL_PARTS)

    def test_model_turn_parts_are_sent_back_unchanged(self):
        """Regression lock: fails if any part is dropped, reordered or altered."""
        first, _ = provider(gemini_body(parts=self.CALL_PARTS))
        turn_one = first.complete(request(tools=[self.ADD]))
        adapter, transport = provider()
        history = [
            turn_one.as_turn(),
            ConversationTurn(
                role="tool",
                tool_results=[ToolResult(name="add", response={"result": 5}, call_id="call_1")],
            ),
        ]

        adapter.complete(request(tools=[self.ADD], history=history))

        contents = transport.payloads[0]["contents"]
        assert [c["role"] for c in contents] == ["user", "model", "user"]
        assert json.dumps(contents[1]["parts"]) == json.dumps(self.CALL_PARTS)
        assert contents[2]["parts"] == [
            {"functionResponse": {"name": "add", "response": {"result": 5}, "id": "call_1"}}
        ]

    def test_a_tool_result_without_an_id_omits_it(self):
        adapter, transport = provider()
        turn = ConversationTurn(role="tool", tool_results=[ToolResult(name="add", response={})])

        adapter.complete(request(history=[turn]))

        assert transport.payloads[0]["contents"][1]["parts"] == [
            {"functionResponse": {"name": "add", "response": {}}}
        ]

    def test_a_user_turn_in_history_is_sent_as_text(self):
        adapter, transport = provider()

        adapter.complete(request(history=[ConversationTurn(role="user", text="and then?")]))

        assert transport.payloads[0]["contents"][1] == {
            "role": "user",
            "parts": [{"text": "and then?"}],
        }

    def test_another_providers_model_turn_is_refused(self):
        adapter, transport = provider()
        foreign = ConversationTurn(role="model", raw_parts=[{"text": "x"}], provider="anthropic")

        with pytest.raises(InvalidRequestError):
            adapter.complete(request(history=[foreign]))

        assert transport.requests == []

    def test_malformed_function_calls_are_skipped(self):
        parts = [{"functionCall": {"args": {}}}, {"functionCall": {"name": "f", "args": "x"}}]
        adapter, _ = provider(gemini_body(parts=parts))

        calls = adapter.complete(request()).tool_calls

        assert [(c.name, c.arguments, c.call_id) for c in calls] == [("f", {}, None)]


class TestListModels:
    def test_pages_are_followed(self):
        adapter, transport = provider(
            {"models": [{"name": "models/a"}], "nextPageToken": "p2"},
            {"models": [{"name": "models/b"}]},
        )

        models = adapter.list_models()

        assert [m["name"] for m in models] == ["models/a", "models/b"]
        assert transport.requests[0].method == "GET"
        assert transport.requests[1].url.params["pageToken"] == "p2"

    def test_errors_map_to_the_taxonomy(self):
        adapter, _ = provider(gemini_error(403, "PERMISSION_DENIED"))

        with pytest.raises(AuthenticationError):
            adapter.list_models()


class TestRetryClassificationThroughTheGateway:
    def gateway(self, make_settings, adapter, **overrides):
        sleeper = RecordingSleep()
        settings = make_settings(**overrides)
        return (
            LLMGateway(
                settings,
                primary=adapter,
                fallback=None,
                retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=sleeper),
            ),
            sleeper,
        )

    def test_rate_limit_is_retried(self, make_settings):
        adapter, transport = provider(gemini_error(429, "RESOURCE_EXHAUSTED"))
        gateway, sleeper = self.gateway(make_settings, adapter, DEVAGENT_MAX_RETRIES=2)

        with pytest.raises(RateLimitError) as excinfo:
            gateway.complete("x", use_cache=False)

        assert len(transport.requests) == 3
        assert len(sleeper.delays) == 2
        assert excinfo.value.retries_exhausted is True
        assert isinstance(excinfo.value, InfrastructureError)

    def test_overload_that_outlives_retries_is_infrastructure(self, make_settings):
        adapter, transport = provider(gemini_error(503, "UNAVAILABLE"))
        gateway, _ = self.gateway(make_settings, adapter, DEVAGENT_MAX_RETRIES=1)

        with pytest.raises(InfrastructureError) as excinfo:
            gateway.complete("x", use_cache=False)

        assert isinstance(excinfo.value, ProviderOverloadedError)
        assert excinfo.value.retries_exhausted is True
        assert len(transport.requests) == 2

    def test_invalid_argument_is_not_retried(self, make_settings):
        adapter, transport = provider(gemini_error(400, "INVALID_ARGUMENT"))
        gateway, sleeper = self.gateway(make_settings, adapter, DEVAGENT_MAX_RETRIES=3)

        with pytest.raises(InvalidRequestError) as excinfo:
            gateway.complete("x", use_cache=False)

        assert len(transport.requests) == 1
        assert sleeper.delays == []
        assert excinfo.value.retries_exhausted is False
        assert not isinstance(excinfo.value, InfrastructureError)

    def test_authentication_failure_is_not_retried(self, make_settings):
        adapter, transport = provider(gemini_error(403, "PERMISSION_DENIED"))
        gateway, _ = self.gateway(make_settings, adapter)

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        assert len(transport.requests) == 1

    def test_retry_after_drives_the_backoff(self, make_settings):
        adapter, _ = provider(gemini_error(429, "RESOURCE_EXHAUSTED", retry_delay="3s"))
        gateway, sleeper = self.gateway(
            make_settings,
            adapter,
            DEVAGENT_MAX_RETRIES=1,
            DEVAGENT_RETRY_MAX_BACKOFF_SECONDS=8.0,
        )

        with pytest.raises(RateLimitError):
            gateway.complete("x", use_cache=False)

        assert sleeper.delays == [3.0]

    def test_a_503_then_success_recovers(self, make_settings):
        adapter, transport = provider(gemini_error(503, "UNAVAILABLE"), gemini_body(text="ok"))
        gateway, _ = self.gateway(make_settings, adapter, DEVAGENT_MAX_RETRIES=2)

        response = gateway.complete("x", use_cache=False)

        assert response.text == "ok"
        assert len(transport.requests) == 2
        assert gateway.last_record.retry_count == 1


class TestGatewayIntegration:
    def build(self, make_settings, *steps, **overrides):
        settings = make_settings(**overrides)
        adapter, transport = provider(*steps)
        gateway = LLMGateway(
            settings,
            primary=adapter,
            fallback=None,
            retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
        )
        return gateway, transport

    def test_gemini_is_the_default_provider_for_the_gateway(self, make_settings):
        gateway, _ = self.build(make_settings)

        assert gateway.build_request("x").provider == "gemini"

    def test_response_flows_through_the_generic_gateway(self, make_settings):
        usage = {"promptTokenCount": 100, "candidatesTokenCount": 20}
        gateway, _ = self.build(
            make_settings,
            gemini_body(text="normalised", usage=usage),
            DEVAGENT_INPUT_TOKEN_COST_PER_MILLION="1.0",
            DEVAGENT_OUTPUT_TOKEN_COST_PER_MILLION="10.0",
        )

        response = gateway.complete("x", use_cache=False)

        assert response.text == "normalised"
        assert response.usage.total_tokens == 120
        assert response.cost_usd == pytest.approx(100 / 1e6 + 20 * 10 / 1e6)

    def test_call_record_pins_the_full_model_identity(self, make_settings):
        gateway, _ = self.build(make_settings, gemini_body(model_version="gemini-3.8-flash-001"))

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
        usage = {"promptTokenCount": 1, "candidatesTokenCount": 1, "thoughtsTokenCount": 500}
        gateway, _ = self.build(make_settings, gemini_body(usage=usage))

        gateway.complete("x", use_cache=False)

        assert gateway.last_record.metadata["provider_thought_tokens"] == 500

    def test_temperature_advisory_is_logged_by_the_gateway(self, make_settings):
        stream = io.StringIO()
        configure_logging(run_id="run_g", level="DEBUG", stream=stream, write_run_file=False)
        gateway, _ = self.build(make_settings, DEVAGENT_TEMPERATURE="0.2")

        gateway.complete("x", use_cache=False)

        events = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
        advisories = [e for e in events if e["event"] == "llm.provider.advisory"]
        assert len(advisories) == 1
        assert advisories[0]["provider"] == "gemini"
        assert "1.0" in advisories[0]["detail"]

    def test_no_advisory_logged_at_the_recommended_temperature(self, make_settings):
        stream = io.StringIO()
        configure_logging(run_id="run_g", level="DEBUG", stream=stream, write_run_file=False)
        gateway, _ = self.build(make_settings, DEVAGENT_TEMPERATURE="1.0")

        gateway.complete("x", use_cache=False)

        assert "llm.provider.advisory" not in stream.getvalue()

    def test_caching_is_deterministic_for_gemini(self, make_settings):
        gateway, transport = self.build(make_settings)

        first = gateway.complete("same prompt")
        second = gateway.complete("same prompt")

        assert first.cached is False
        assert second.cached is True
        assert len(transport.requests) == 1

    def test_changing_the_gemini_model_is_a_cache_miss(self, make_settings):
        gateway, transport = self.build(make_settings)

        gateway.complete("p")
        gateway.complete("p", model_name="gemini-3.5-flash")

        assert len(transport.requests) == 2


class TestSecretRedaction:
    def build(self, make_settings, *steps, **overrides):
        settings = make_settings(DEVAGENT_PROVIDER_API_KEY=SECRET, **overrides)
        adapter, _ = provider(*steps, api_key=SECRET)
        return LLMGateway(
            settings,
            primary=adapter,
            fallback=None,
            retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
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
        leaky = gemini_error(403, f"PERMISSION_DENIED for key {SECRET}")
        gateway = self.build(make_settings, leaky, DEVAGENT_MAX_RETRIES=0)

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        output = stream.getvalue()
        assert SECRET not in output
        assert "***redacted***" in output

    def test_error_message_on_the_record_is_scrubbed(self, make_settings):
        gateway = self.build(
            make_settings,
            gemini_error(401, f"UNAUTHENTICATED key={SECRET}"),
            DEVAGENT_MAX_RETRIES=0,
        )

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        assert SECRET not in gateway.last_record.error_message

    def test_adapter_does_not_expose_the_key(self):
        adapter, _ = provider(api_key=SECRET)

        assert SECRET not in repr(adapter)


class TestAdapterConstruction:
    def test_empty_api_key_is_rejected(self):
        with pytest.raises(ProviderNotAvailableError) as excinfo:
            GeminiProvider(api_key="")

        assert "DEVAGENT_PROVIDER_API_KEY" in str(excinfo.value)

    def test_client_is_not_built_until_used(self):
        adapter = GeminiProvider(api_key="test-key")

        assert adapter._client is None

    def test_client_targets_the_public_endpoint_by_default(self):
        client = GeminiProvider(api_key="test-key", timeout_seconds=7.5).client

        assert str(client.base_url).rstrip("/") == DEFAULT_BASE_URL
        assert client.timeout.read == 7.5
        assert "x-goog-api-key" not in client.headers  # sent per request only

    def test_base_url_override_is_honoured(self):
        client = GeminiProvider(api_key="k", base_url="https://proxy.example/").client

        assert str(client.base_url).rstrip("/") == "https://proxy.example"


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
