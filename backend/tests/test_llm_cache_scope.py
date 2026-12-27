"""Campaign-scoped cache keys: (campaign id, request hash, occurrence within the attempt)."""

from __future__ import annotations

import pytest
from fakes import FakeProvider, RecordingSleep

from devagent.llm.cache import (
    CacheScope,
    ResponseCache,
    compute_cache_key,
    scoped_cache_key,
)
from devagent.llm.errors import TransientProviderError
from devagent.llm.gateway import LLMGateway
from devagent.llm.retry import RetryPolicy


def gateway(make_settings, provider, cache):
    settings = make_settings()
    return LLMGateway(
        settings,
        primary=provider,
        fallback=None,
        cache=cache,
        rate_limiter=None,
        retry_policy=RetryPolicy.from_settings(
            settings, jitter=False, sleep=RecordingSleep(), max_retries=0
        ),
    )


def ask(gw, prompt="same question"):
    return gw.complete(prompt, model_name="m")


def test_a_repeated_identical_request_within_an_attempt_is_a_fresh_sample(make_settings):
    provider = FakeProvider(script=["first", "second"])
    gw = gateway(make_settings, provider, ResponseCache())
    gw.cache_scope = CacheScope("campaign-a")

    one, two = ask(gw), ask(gw)

    assert (one.text, one.cached) == ("first", False)
    assert (two.text, two.cached) == ("second", False)
    assert provider.call_count == 2


def test_a_later_attempt_of_the_same_campaign_replays_each_occurrence_in_order(make_settings):
    cache = ResponseCache()
    provider = FakeProvider(script=["first", "second"])
    gw = gateway(make_settings, provider, cache)
    gw.cache_scope = CacheScope("campaign-a")
    ask(gw), ask(gw)

    gw.cache_scope = CacheScope("campaign-a")  # a re-run or a replay: counting restarts
    again = [ask(gw), ask(gw)]

    assert [(r.text, r.cached) for r in again] == [("first", True), ("second", True)]
    assert provider.call_count == 2


def test_a_new_campaign_never_reads_another_campaigns_entries(make_settings):
    cache = ResponseCache()
    provider = FakeProvider(script=["from a", "from b"])
    gw = gateway(make_settings, provider, cache)
    gw.cache_scope = CacheScope("campaign-a")
    ask(gw)

    gw.cache_scope = CacheScope("campaign-b")
    other = ask(gw)

    assert (other.text, other.cached) == ("from b", False)
    assert provider.call_count == 2


def test_a_failed_request_does_not_use_up_an_occurrence(make_settings):
    cache = ResponseCache()
    provider = FakeProvider(script=[TransientProviderError("503", status_code=503), "answer"])
    gw = gateway(make_settings, provider, cache)
    scope = gw.cache_scope = CacheScope("campaign-a")

    with pytest.raises(TransientProviderError):
        ask(gw)
    assert scope.counts == {}
    ask(gw)

    gw.cache_scope = CacheScope("campaign-a")
    assert ask(gw).cached is True  # the answer sits at occurrence 1


def test_a_resumed_attempt_continues_its_numbering(make_settings):
    cache = ResponseCache()
    provider = FakeProvider(script=["first", "second"])
    gw = gateway(make_settings, provider, cache)
    scope = gw.cache_scope = CacheScope("campaign-a")
    ask(gw)
    saved = dict(scope.counts)  # what the checkpoint keeps

    gw.cache_scope = CacheScope("campaign-a", saved)
    second = ask(gw)

    assert (second.text, second.cached) == ("second", False)


def test_without_a_scope_the_key_is_the_request_hash(make_settings):
    cache = ResponseCache()
    provider = FakeProvider(script=["only"])
    gw = gateway(make_settings, provider, cache)

    one, two = ask(gw), ask(gw)

    assert two.cached is True and one.text == two.text == "only"
    assert len(cache) == 1


def test_scoped_keys_differ_by_campaign_request_and_occurrence():
    keys = {
        scoped_cache_key("a", "h", 1),
        scoped_cache_key("b", "h", 1),
        scoped_cache_key("a", "g", 1),
        scoped_cache_key("a", "h", 2),
        "h",
    }
    assert len(keys) == 5
    with pytest.raises(ValueError):
        CacheScope("")


def test_the_request_hash_is_unchanged_so_earlier_entries_stay_readable(make_settings):
    gw = gateway(make_settings, FakeProvider(), ResponseCache())
    request = gw.build_request("q", model_name="m")
    assert compute_cache_key(request) == compute_cache_key(request.model_copy())
