"""Gateway request construction, fallback, caching, cost and observability."""

from __future__ import annotations

import io
import json

import pytest
from fakes import FakeProvider, RecordingSleep

from devagent.llm.cache import ResponseCache
from devagent.llm.errors import (
    AllProvidersFailedError,
    AuthenticationError,
    InvalidRequestError,
    ProviderNotRegisteredError,
    TransientProviderError,
)
from devagent.llm.gateway import LLMGateway
from devagent.llm.retry import RetryPolicy
from devagent.logging_setup import configure_logging
from devagent.schemas import LLMCallRecord, TokenUsage

SECRET = "sk-ant-super-secret-value-0123456789"


@pytest.fixture
def stream() -> io.StringIO:
    return io.StringIO()


def records(stream: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


def build(make_settings, *, primary=None, fallback=None, cache=None, **overrides):
    """Construct a gateway with test doubles and no real sleeping."""
    settings = make_settings(**overrides)
    return LLMGateway(
        settings,
        primary=primary if primary is not None else FakeProvider("gemini"),
        fallback=fallback,
        cache=cache if cache is not None else ResponseCache(),
        retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
    )


class TestRequestConstruction:
    def test_defaults_come_from_configuration(self, make_settings):
        gateway = build(make_settings)

        request = gateway.build_request("write a test")

        assert request.provider == "gemini"
        assert request.model_name == "gemini-3.8-flash"
        assert request.model_snapshot == "gemini-3.8-flash"
        assert request.temperature == pytest.approx(0.2)
        assert request.max_tokens == 1024
        assert request.prompt == "write a test"

    def test_model_identity_is_explicit_not_hidden(self, make_settings):
        """Reproducibility: a request must name the model it will run on."""
        request = build(make_settings).build_request("x")

        for field in ("provider", "model_name", "model_snapshot"):
            assert getattr(request, field)

    def test_request_ids_are_unique_and_sortable(self, make_settings):
        gateway = build(make_settings)

        first = gateway.build_request("a").request_id
        second = gateway.build_request("b").request_id

        assert first != second
        assert first.startswith("req_")
        assert first < second

    def test_explicit_arguments_override_configuration(self, make_settings):
        gateway = build(make_settings)

        request = gateway.build_request(
            "x",
            system="be terse",
            temperature=0.9,
            max_tokens=32,
            model_name="gemini-3.5-flash",
            stop_sequences=["END"],
            run_id="run-explicit",
        )

        assert request.system == "be terse"
        assert request.temperature == pytest.approx(0.9)
        assert request.max_tokens == 32
        assert request.model_name == "gemini-3.5-flash"
        assert request.stop_sequences == ["END"]
        assert request.run_id == "run-explicit"

    def test_temperature_can_be_explicitly_unset(self, make_settings):
        assert build(make_settings).build_request("x", temperature=None).temperature is None

    def test_run_id_binds_to_the_active_logging_run(self, make_settings, stream):
        configure_logging(run_id="run_bound", stream=stream, write_run_file=False)

        assert build(make_settings).build_request("x").run_id == "run_bound"

    def test_prompt_whitespace_is_preserved(self, make_settings):
        prompt = "def f():\n    return 1\n"

        assert build(make_settings).build_request(prompt).prompt == prompt

    def test_request_reaches_the_provider_unchanged(self, make_settings):
        provider = FakeProvider("gemini")
        gateway = build(make_settings, primary=provider)

        gateway.complete("the prompt", system="the system", use_cache=False)

        assert provider.requests[0].prompt == "the prompt"
        assert provider.requests[0].system == "the system"


class TestSuccessPath:
    def test_returns_the_provider_completion(self, make_settings):
        gateway = build(make_settings, primary=FakeProvider(script=["the answer"]))

        assert gateway.complete("x", use_cache=False).text == "the answer"

    def test_response_carries_full_model_identity(self, make_settings):
        response = build(make_settings).complete("x", use_cache=False)

        assert response.provider == "gemini"
        assert response.model_name == "gemini-3.8-flash"
        assert response.model_snapshot == "gemini-3.8-flash"
        assert response.reported_model == "gemini-3.8-flash"

    def test_latency_is_measured(self, make_settings):
        assert build(make_settings).complete("x", use_cache=False).latency_ms >= 0.0

    def test_single_attempt_is_reported(self, make_settings):
        assert build(make_settings).complete("x", use_cache=False).attempts == 1

    def test_record_counts_attempts_across_the_whole_invocation(self, make_settings):
        """A fallback success still reports the primary's exhausted retries."""
        primary = FakeProvider("gemini", script=[TransientProviderError("503")] * 5)
        secondary = FakeProvider("secondary", script=["from fallback"])
        gateway = build(make_settings, primary=primary, fallback=secondary, DEVAGENT_MAX_RETRIES=2)

        response = gateway.complete("x", use_cache=False)

        assert response.attempts == 1  # the fallback succeeded first try
        assert gateway.last_record.retry_count == 3  # 3 primary + 1 fallback - 1


class TestFallback:
    def test_missing_fallback_does_not_break_construction(self, make_settings):
        gateway = build(make_settings)

        assert gateway.has_fallback is False
        assert gateway.complete("x", use_cache=False).used_fallback is False

    def test_gateway_builds_with_no_fallback_configured(self, make_settings):
        """A fallback is optional; startup must not require one."""
        settings = make_settings()
        gateway = LLMGateway(settings, primary=FakeProvider(), cache=ResponseCache())

        assert gateway.fallback is None

    def test_fallback_used_when_primary_fails_recoverably(self, make_settings):
        primary = FakeProvider("gemini", script=[AuthenticationError("401")])
        secondary = FakeProvider("secondary", script=["fallback answer"])
        gateway = build(make_settings, primary=primary, fallback=secondary)

        response = gateway.complete("x", use_cache=False)

        assert response.text == "fallback answer"
        assert response.used_fallback is True
        assert secondary.call_count == 1

    def test_fallback_is_skipped_for_a_bad_request(self, make_settings):
        """A malformed request would fail identically on any provider."""
        primary = FakeProvider("gemini", script=[InvalidRequestError("bad")])
        secondary = FakeProvider("secondary")
        gateway = build(make_settings, primary=primary, fallback=secondary)

        with pytest.raises(InvalidRequestError):
            gateway.complete("x", use_cache=False)

        assert secondary.call_count == 0

    def test_fallback_is_only_tried_after_the_primary_exhausts_retries(self, make_settings):
        primary = FakeProvider("gemini", script=[TransientProviderError("503")] * 5)
        secondary = FakeProvider("secondary", script=["from fallback"])
        gateway = build(make_settings, primary=primary, fallback=secondary, DEVAGENT_MAX_RETRIES=2)

        assert gateway.complete("x", use_cache=False).text == "from fallback"
        assert primary.call_count == 3
        assert secondary.call_count == 1

    def test_both_failing_raises_an_aggregate_error(self, make_settings):
        primary = FakeProvider("gemini", script=[AuthenticationError("401")])
        secondary = FakeProvider("secondary", script=[AuthenticationError("403")])
        gateway = build(make_settings, primary=primary, fallback=secondary)

        with pytest.raises(AllProvidersFailedError) as excinfo:
            gateway.complete("x", use_cache=False)

        assert len(excinfo.value.failures) == 2
        assert [type(f).__name__ for f in excinfo.value.failures] == [
            "AuthenticationError",
            "AuthenticationError",
        ]
        assert "AuthenticationError" in str(excinfo.value)

    def test_single_provider_failure_preserves_the_specific_error(self, make_settings):
        gateway = build(make_settings, primary=FakeProvider(script=[AuthenticationError("401")]))

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

    def test_fallback_request_carries_the_fallback_model_identity(self, make_settings):
        primary = FakeProvider("gemini", script=[AuthenticationError("401")])
        secondary = FakeProvider("secondary")
        gateway = build(
            make_settings,
            primary=primary,
            fallback=secondary,
            DEVAGENT_FALLBACK_PROVIDER="secondary",
            DEVAGENT_FALLBACK_MODEL_NAME="gemini-3.5-flash",
            DEVAGENT_FALLBACK_MODEL_SNAPSHOT="gemini-3.5-flash",
        )

        gateway.complete("x", use_cache=False)

        assert secondary.requests[0].model_name == "gemini-3.5-flash"
        assert gateway.last_record.model_name == "gemini-3.5-flash"

    def test_fallback_named_without_a_key_is_disabled_not_fatal(self, make_settings):
        settings = make_settings(DEVAGENT_FALLBACK_PROVIDER="anthropic")
        gateway = LLMGateway(settings, primary=FakeProvider(), cache=ResponseCache())

        assert gateway.fallback is None

    def test_unknown_fallback_provider_is_reported(self, make_settings):
        settings = make_settings(
            DEVAGENT_FALLBACK_PROVIDER="not-a-real-provider",
            DEVAGENT_FALLBACK_PROVIDER_API_KEY="another-test-key",
        )

        with pytest.raises(ProviderNotRegisteredError):
            LLMGateway(settings, primary=FakeProvider(), cache=ResponseCache())


class TestCacheIntegration:
    def test_second_identical_call_is_a_cache_hit(self, make_settings):
        provider = FakeProvider(script=["first", "second"])
        gateway = build(make_settings, primary=provider)

        first = gateway.complete("same prompt")
        second = gateway.complete("same prompt")

        assert first.cached is False
        assert second.cached is True
        assert second.text == "first"
        assert provider.call_count == 1

    def test_changed_temperature_is_a_cache_miss(self, make_settings):
        provider = FakeProvider(script=["a", "b"])
        gateway = build(make_settings, primary=provider)

        gateway.complete("p", temperature=0.1)
        gateway.complete("p", temperature=0.9)

        assert provider.call_count == 2

    def test_changed_model_is_a_cache_miss(self, make_settings):
        provider = FakeProvider(script=["a", "b"])
        gateway = build(make_settings, primary=provider)

        gateway.complete("p")
        gateway.complete("p", model_name="gemini-3.5-flash")

        assert provider.call_count == 2

    def test_use_cache_false_always_calls_the_provider(self, make_settings):
        provider = FakeProvider()
        gateway = build(make_settings, primary=provider)

        gateway.complete("p", use_cache=False)
        gateway.complete("p", use_cache=False)

        assert provider.call_count == 2

    def test_disabled_cache_always_calls_the_provider(self, make_settings):
        provider = FakeProvider()
        settings = make_settings(DEVAGENT_CACHE_ENABLED="false")
        gateway = LLMGateway(settings, primary=provider, fallback=None)

        gateway.complete("p")
        gateway.complete("p")

        assert provider.call_count == 2

    def test_cache_hit_is_attributed_to_the_new_request(self, make_settings):
        """A hit must be traceable to the call that asked for it."""
        gateway = build(make_settings)
        first = gateway.complete("p")

        second = gateway.complete("p")

        assert second.cached is True
        assert second.request_id != first.request_id
        assert second.text == first.text

    def test_cache_hit_is_recorded(self, make_settings):
        gateway = build(make_settings)
        gateway.complete("p")
        gateway.complete("p")

        assert gateway.last_record.cached is True
        assert gateway.last_record.success is True


class TestTokenUsageNormalisation:
    def test_reported_usage_is_normalised(self, make_settings):
        usage = TokenUsage(input_tokens=120, output_tokens=45)
        gateway = build(make_settings, primary=FakeProvider(usage=usage))

        response = gateway.complete("x", use_cache=False)

        assert response.usage.input_tokens == 120
        assert response.usage.output_tokens == 45
        assert response.usage.total_tokens == 165

    def test_unreported_usage_is_not_invented(self, make_settings):
        gateway = build(make_settings, primary=FakeProvider(usage=TokenUsage()))

        response = gateway.complete("x", use_cache=False)

        assert response.usage.input_tokens is None
        assert response.usage.total_tokens is None
        assert response.usage.is_reported is False

    def test_partial_usage_yields_no_total(self, make_settings):
        gateway = build(make_settings, primary=FakeProvider(usage=TokenUsage(input_tokens=10)))

        assert gateway.complete("x", use_cache=False).usage.total_tokens is None


class TestCost:
    def test_no_cost_without_pricing_configuration(self, make_settings):
        assert build(make_settings).complete("x", use_cache=False).cost_usd is None

    def test_cost_computed_when_pricing_is_configured(self, make_settings):
        gateway = build(
            make_settings,
            primary=FakeProvider(usage=TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000)),
            DEVAGENT_INPUT_TOKEN_COST_PER_MILLION="5.0",
            DEVAGENT_OUTPUT_TOKEN_COST_PER_MILLION="25.0",
        )

        assert gateway.complete("x", use_cache=False).cost_usd == pytest.approx(30.0)

    def test_half_configured_pricing_yields_no_cost(self, make_settings):
        gateway = build(make_settings, DEVAGENT_INPUT_TOKEN_COST_PER_MILLION="5.0")

        assert gateway.complete("x", use_cache=False).cost_usd is None

    def test_no_cost_when_usage_is_unreported(self, make_settings):
        gateway = build(
            make_settings,
            primary=FakeProvider(usage=TokenUsage()),
            DEVAGENT_INPUT_TOKEN_COST_PER_MILLION="5.0",
            DEVAGENT_OUTPUT_TOKEN_COST_PER_MILLION="25.0",
        )

        assert gateway.complete("x", use_cache=False).cost_usd is None


class TestObservability:
    def emit(self, make_settings, stream, **kwargs):
        configure_logging(run_id="run_obs", level="DEBUG", stream=stream, write_run_file=False)
        gateway = build(make_settings, **kwargs)
        gateway.complete("the prompt", system="the system", use_cache=False)
        return gateway

    def test_success_emits_one_structured_record(self, make_settings, stream):
        self.emit(make_settings, stream)

        events = [r for r in records(stream) if r["event"] == "llm.request.succeeded"]
        assert len(events) == 1

    def test_record_contains_every_required_field(self, make_settings, stream):
        self.emit(make_settings, stream)

        event = next(r for r in records(stream) if r["event"] == "llm.request.succeeded")
        for field in (
            "run_id",
            "request_id",
            "provider",
            "model_name",
            "model_snapshot",
            "timestamp",
            "latency_ms",
            "success",
            "retry_count",
        ):
            assert field in event, f"{field} missing from the log record"
        assert event["success"] is True
        assert event["run_id"] == "run_obs"

    def test_token_usage_appears_in_the_record(self, make_settings, stream):
        self.emit(
            make_settings,
            stream,
            primary=FakeProvider(usage=TokenUsage(input_tokens=9, output_tokens=3)),
        )

        event = next(r for r in records(stream) if r["event"] == "llm.request.succeeded")
        assert event["usage"]["input_tokens"] == 9
        assert event["usage"]["output_tokens"] == 3

    def test_failure_is_recorded_with_the_error_type(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        gateway = build(make_settings, primary=FakeProvider(script=[AuthenticationError("401")]))

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        event = next(r for r in records(stream) if r["event"] == "llm.request.failed")
        assert event["success"] is False
        assert event["error_type"] == "AuthenticationError"

    def test_retry_is_logged(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        gateway = build(
            make_settings, primary=FakeProvider(script=[TransientProviderError("503"), "ok"])
        )

        gateway.complete("x", use_cache=False)

        retries = [r for r in records(stream) if r["event"] == "llm.request.retry"]
        assert len(retries) == 1
        assert retries[0]["attempt"] == 1
        assert "backoff_seconds" in retries[0]

    def test_record_is_returned_as_a_typed_object(self, make_settings, stream):
        gateway = self.emit(make_settings, stream)

        assert isinstance(gateway.last_record, LLMCallRecord)
        assert gateway.last_record.model_snapshot == "gemini-3.8-flash"

    def test_record_sink_receives_every_call(self, make_settings):
        seen: list[LLMCallRecord] = []
        settings = make_settings()
        gateway = LLMGateway(
            settings, primary=FakeProvider(), fallback=None, record_sink=seen.append
        )

        gateway.complete("a", use_cache=False)
        gateway.complete("b", use_cache=False)

        assert len(seen) == 2

    def test_attempt_sink_sees_every_failed_attempt_including_absorbed_ones(self, make_settings):
        failed: list[Exception] = []
        gateway = build(
            make_settings,
            primary=FakeProvider(
                script=[TransientProviderError("503"), TransientProviderError("429"), "ok"]
            ),
        )
        gateway.attempt_sink = failed.append

        response = gateway.complete("x", use_cache=False)

        assert response.text == "ok"
        assert [str(e) for e in failed] == ["503", "429"]

    def test_no_attempt_sink_call_on_success(self, make_settings):
        failed: list[Exception] = []
        settings = make_settings()
        gateway = LLMGateway(
            settings, primary=FakeProvider(), fallback=None, attempt_sink=failed.append
        )

        gateway.complete("a", use_cache=False)

        assert failed == []

    def test_temperature_applied_is_recorded(self, make_settings, stream):
        gateway = self.emit(make_settings, stream)

        assert gateway.last_record.temperature == pytest.approx(0.2)
        assert gateway.last_record.temperature_applied is True


class TestPromptLogging:
    def emit(self, make_settings, stream, **overrides):
        configure_logging(run_id="run_p", stream=stream, write_run_file=False)
        gateway = build(make_settings, **overrides)
        gateway.complete("SECRET PROMPT BODY", system="SYSTEM BODY", use_cache=False)
        return gateway

    def test_prompts_are_not_logged_by_default(self, make_settings, stream):
        self.emit(make_settings, stream)

        assert "SECRET PROMPT BODY" not in stream.getvalue()
        assert "SYSTEM BODY" not in stream.getvalue()

    def test_default_is_off_in_configuration(self, make_settings):
        assert make_settings().log_prompts is False

    def test_prompts_are_logged_when_enabled(self, make_settings, stream):
        self.emit(make_settings, stream, DEVAGENT_LOG_PROMPTS="true")

        event = next(r for r in records(stream) if r["event"] == "llm.request.succeeded")
        assert event["user_prompt"] == "SECRET PROMPT BODY"
        assert event["system_prompt"] == "SYSTEM BODY"

    def test_logged_prompts_are_truncated(self, make_settings, stream):
        configure_logging(run_id="run_p", stream=stream, write_run_file=False)
        gateway = build(
            make_settings, DEVAGENT_LOG_PROMPTS="true", DEVAGENT_LOG_PROMPT_MAX_CHARS="10"
        )

        gateway.complete("x" * 500, use_cache=False)

        assert "truncated 490 chars" in gateway.last_record.user_prompt


class TestSecretRedaction:
    def test_api_key_never_appears_in_logs(self, make_settings, stream):
        configure_logging(run_id="run_s", level="DEBUG", stream=stream, write_run_file=False)
        gateway = build(make_settings, DEVAGENT_PROVIDER_API_KEY=SECRET)

        gateway.complete("x", use_cache=False)

        assert SECRET not in stream.getvalue()

    def test_key_echoed_in_a_provider_error_is_scrubbed(self, make_settings, stream):
        configure_logging(run_id="run_s", stream=stream, write_run_file=False)
        leaky = TransientProviderError(f"upstream rejected x-api-key: {SECRET}")
        gateway = build(
            make_settings,
            primary=FakeProvider(script=[leaky] * 5),
            DEVAGENT_PROVIDER_API_KEY=SECRET,
            DEVAGENT_MAX_RETRIES=1,
        )

        with pytest.raises(TransientProviderError):
            gateway.complete("x", use_cache=False)

        output = stream.getvalue()
        assert SECRET not in output
        assert "***redacted***" in output

    def test_error_message_in_the_record_is_scrubbed(self, make_settings):
        gateway = build(
            make_settings,
            primary=FakeProvider(script=[AuthenticationError(f"bad key {SECRET}")]),
            DEVAGENT_PROVIDER_API_KEY=SECRET,
        )

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        assert SECRET not in gateway.last_record.error_message

    def test_unconfigured_key_shaped_value_is_still_scrubbed(self, make_settings, stream):
        """Defence in depth: a key from another account, echoed by a provider."""
        configure_logging(run_id="run_s", stream=stream, write_run_file=False)
        other = "sk-ant-someone-elses-key-abcdefghijklmnop"
        gateway = build(
            make_settings, primary=FakeProvider(script=[AuthenticationError(f"got {other}")])
        )

        with pytest.raises(AuthenticationError):
            gateway.complete("x", use_cache=False)

        assert other not in stream.getvalue()

    def test_settings_redaction_covers_the_fallback_key(self, make_settings):
        settings = make_settings(
            DEVAGENT_FALLBACK_PROVIDER="anthropic",
            DEVAGENT_FALLBACK_PROVIDER_API_KEY="fallback-secret-value",
        )

        assert settings.redacted()["fallback_provider_api_key"] == "***redacted***"
        assert "fallback-secret-value" not in str(settings.redacted())

    def test_secret_values_lists_configured_secrets(self, make_settings):
        settings = make_settings(
            DEVAGENT_PROVIDER_API_KEY="primary-secret-value",
            DEVAGENT_FALLBACK_PROVIDER="anthropic",
            DEVAGENT_FALLBACK_PROVIDER_API_KEY="fallback-secret-value",
        )

        assert set(settings.secret_values()) == {
            "primary-secret-value",
            "fallback-secret-value",
        }


class TestConfigurationSurface:
    def test_settings_can_be_overridden_by_field_name(self, make_settings):
        """`load_settings(**overrides)` must work for aliased fields too."""
        from devagent.config import load_settings

        settings = load_settings(
            provider_api_key="explicit-test-key", log_prompts=True, max_retries=0
        )

        assert settings.provider_api_key.get_secret_value() == "explicit-test-key"
        assert settings.log_prompts is True
        assert settings.max_retries == 0

    def test_run_config_records_the_reproducibility_fields(self, make_settings):
        """Every experiment must be able to state how it was configured."""
        settings = make_settings(
            DEVAGENT_FALLBACK_PROVIDER="anthropic",
            DEVAGENT_FALLBACK_MODEL_SNAPSHOT="gemini-3.5-flash",
        )

        run_config = settings.to_run_config("run_repro")

        assert run_config.provider == "gemini"
        assert run_config.model_name == "gemini-3.8-flash"
        assert run_config.model_snapshot == "gemini-3.8-flash"
        assert run_config.temperature == pytest.approx(0.2)
        assert run_config.max_tokens == 1024
        assert run_config.fallback_provider == "anthropic"  # cross-provider fallback
        assert run_config.fallback_model_snapshot == "gemini-3.5-flash"
        assert run_config.run_id == "run_repro"

    def test_run_config_carries_no_secret(self, make_settings):
        settings = make_settings(DEVAGENT_PROVIDER_API_KEY=SECRET)

        assert SECRET not in settings.to_run_config("run_x").model_dump_json()


class TestSmokeTestIsolation:
    """The real-provider smoke test must never run inside the offline suite."""

    def script(self):
        from pathlib import Path

        return Path(__file__).resolve().parents[2] / "scripts" / "smoke_llm.py"

    def test_the_script_exists(self):
        assert self.script().is_file()

    def test_it_lives_outside_the_test_directory(self):
        tests_dir = self.script().parents[1] / "backend" / "tests"

        assert tests_dir not in self.script().parents

    def test_its_name_does_not_match_the_test_glob(self):
        name = self.script().name

        assert not name.startswith("test_")
        assert not name.endswith("_test.py")

    def test_nothing_runs_at_import_time(self):
        """Its network call sits behind a __main__ guard, not at module scope."""
        source = self.script().read_text(encoding="utf-8")

        assert 'if __name__ == "__main__":' in source
        assert source.rstrip().endswith("raise SystemExit(main())")
