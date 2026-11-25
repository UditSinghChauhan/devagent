"""Retry policy and the gateway's bounded retry behaviour."""

from __future__ import annotations

import pytest

from devagent.llm.errors import (
    AuthenticationError,
    InvalidRequestError,
    ProviderOverloadedError,
    RateLimitError,
    TransientProviderError,
)
from devagent.llm.gateway import LLMGateway
from devagent.llm.retry import MAX_ATTEMPTS_HARD_LIMIT, RetryPolicy

from fakes import FakeProvider, RecordingSleep


def policy(**overrides) -> RetryPolicy:
    fields = {
        "max_retries": 3,
        "initial_backoff_seconds": 1.0,
        "max_backoff_seconds": 8.0,
        "multiplier": 2.0,
        "jitter": False,
        "sleep": RecordingSleep(),
    }
    fields.update(overrides)
    return RetryPolicy(**fields)


class TestRetryPolicy:
    def test_attempts_include_the_first_try(self):
        assert policy(max_retries=3).max_attempts == 4

    def test_zero_retries_means_a_single_attempt(self):
        assert policy(max_retries=0).max_attempts == 1

    def test_attempts_are_hard_capped(self):
        assert policy(max_retries=10_000).max_attempts == MAX_ATTEMPTS_HARD_LIMIT

    def test_backoff_grows_exponentially(self):
        p = policy()

        assert [p.backoff_for(n) for n in (1, 2, 3)] == [1.0, 2.0, 4.0]

    def test_backoff_is_capped(self):
        assert policy().backoff_for(10) == 8.0

    def test_jitter_stays_within_half_the_delay(self):
        p = policy(jitter=True, random_fn=lambda: 0.0)

        assert p.backoff_for(1) == 0.5

    def test_retry_after_header_overrides_the_computed_delay(self):
        error = RateLimitError("slow down", retry_after_seconds=3.5)

        assert policy().backoff_for(1, error) == 3.5

    def test_retry_after_is_still_capped(self):
        error = RateLimitError("slow down", retry_after_seconds=9_999.0)

        assert policy().backoff_for(1, error) == 8.0

    def test_retryable_error_is_retried_while_attempts_remain(self):
        p = policy(max_retries=2)
        error = TransientProviderError("boom")

        assert p.should_retry(error, attempt=1) is True
        assert p.should_retry(error, attempt=3) is False

    def test_non_retryable_error_is_never_retried(self):
        assert policy().should_retry(InvalidRequestError("bad"), attempt=1) is False

    def test_wait_sleeps_and_reports_the_delay(self):
        sleeper = RecordingSleep()
        p = policy(sleep=sleeper)

        delay = p.wait(1)

        assert delay == 1.0
        assert sleeper.delays == [1.0]

    def test_invalid_configuration_is_rejected(self):
        with pytest.raises(ValueError):
            RetryPolicy(max_retries=-1)
        with pytest.raises(ValueError):
            RetryPolicy(multiplier=0.5)

    def test_built_from_settings(self, make_settings):
        settings = make_settings(
            DEVAGENT_MAX_RETRIES=5,
            DEVAGENT_RETRY_INITIAL_BACKOFF_SECONDS=0.25,
            DEVAGENT_RETRY_MAX_BACKOFF_SECONDS=4.0,
            DEVAGENT_RETRY_JITTER="false",
        )

        p = RetryPolicy.from_settings(settings)

        assert p.max_retries == 5
        assert p.initial_backoff_seconds == 0.25
        assert p.jitter is False


class TestGatewayRetry:
    def gateway(self, make_settings, provider, **settings_overrides):
        sleeper = RecordingSleep()
        settings = make_settings(**settings_overrides)
        return (
            LLMGateway(
                settings,
                primary=provider,
                fallback=None,
                retry_policy=RetryPolicy.from_settings(
                    settings, jitter=False, sleep=sleeper
                ),
            ),
            sleeper,
        )

    def test_transient_failure_is_retried_then_succeeds(self, make_settings):
        provider = FakeProvider(script=[TransientProviderError("503"), "recovered"])
        gateway, sleeper = self.gateway(make_settings, provider)

        response = gateway.complete("hello", use_cache=False)

        assert response.text == "recovered"
        assert provider.call_count == 2
        assert response.attempts == 2
        assert len(sleeper.delays) == 1

    def test_retries_are_bounded(self, make_settings):
        provider = FakeProvider(script=[ProviderOverloadedError("529")] * 20)
        gateway, sleeper = self.gateway(make_settings, provider, DEVAGENT_MAX_RETRIES=2)

        with pytest.raises(ProviderOverloadedError):
            gateway.complete("hello", use_cache=False)

        assert provider.call_count == 3  # 1 initial + 2 retries
        assert len(sleeper.delays) == 2

    def test_zero_retries_means_one_attempt(self, make_settings):
        provider = FakeProvider(script=[TransientProviderError("503")] * 5)
        gateway, sleeper = self.gateway(make_settings, provider, DEVAGENT_MAX_RETRIES=0)

        with pytest.raises(TransientProviderError):
            gateway.complete("hello", use_cache=False)

        assert provider.call_count == 1
        assert sleeper.delays == []

    def test_non_retryable_failure_is_not_retried(self, make_settings):
        provider = FakeProvider(script=[InvalidRequestError("max_tokens too large")])
        gateway, sleeper = self.gateway(make_settings, provider)

        with pytest.raises(InvalidRequestError):
            gateway.complete("hello", use_cache=False)

        assert provider.call_count == 1
        assert sleeper.delays == []

    def test_authentication_failure_is_not_retried(self, make_settings):
        provider = FakeProvider(script=[AuthenticationError("401")] * 3)
        gateway, _ = self.gateway(make_settings, provider)

        with pytest.raises(AuthenticationError):
            gateway.complete("hello", use_cache=False)

        assert provider.call_count == 1

    def test_retry_count_is_recorded(self, make_settings):
        provider = FakeProvider(script=[TransientProviderError("503"), "ok"])
        gateway, _ = self.gateway(make_settings, provider)

        gateway.complete("hello", use_cache=False)

        assert gateway.last_record.retry_count == 1

    def test_failed_call_records_the_retry_count(self, make_settings):
        provider = FakeProvider(script=[TransientProviderError("503")] * 5)
        gateway, _ = self.gateway(make_settings, provider, DEVAGENT_MAX_RETRIES=2)

        with pytest.raises(TransientProviderError):
            gateway.complete("hello", use_cache=False)

        assert gateway.last_record.retry_count == 2
        assert gateway.last_record.success is False
