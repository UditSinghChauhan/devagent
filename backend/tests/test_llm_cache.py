"""Cache determinism and configuration-sensitivity."""

from __future__ import annotations

import json

import pytest
from fakes import make_response

from devagent.llm.cache import (
    CACHE_KEY_FIELDS,
    CACHE_SCHEMA_VERSION,
    NullCache,
    ResponseCache,
    cache_key_payload,
    compute_cache_key,
)
from devagent.schemas import LLMRequest


def request(**overrides) -> LLMRequest:
    fields = {
        "request_id": "req-1",
        "run_id": "run-1",
        "provider": "anthropic",
        "model_name": "claude-opus-5",
        "model_snapshot": "claude-opus-5",
        "prompt": "Write a binary search.",
        "system": "You are a code generator.",
        "temperature": 0.2,
        "max_tokens": 1024,
        "stop_sequences": [],
    }
    fields.update(overrides)
    return LLMRequest(**fields)


class TestKeyDeterminism:
    def test_same_request_yields_same_key(self):
        assert compute_cache_key(request()) == compute_cache_key(request())

    def test_key_is_a_sha256_hex_digest(self):
        key = compute_cache_key(request())

        assert len(key) == 64
        assert all(char in "0123456789abcdef" for char in key)

    def test_key_ignores_identifiers_and_timestamps(self):
        """Two runs of one experiment must share cache entries."""
        a = request(request_id="req-1", run_id="run-a")
        b = request(request_id="req-2", run_id="run-b")

        assert compute_cache_key(a) == compute_cache_key(b)

    def test_key_survives_field_ordering(self):
        payload = cache_key_payload(request())

        assert json.dumps(payload, sort_keys=True) == json.dumps(
            dict(reversed(list(payload.items()))), sort_keys=True
        )

    def test_schema_version_is_part_of_the_key(self):
        assert cache_key_payload(request())["_v"] == CACHE_SCHEMA_VERSION


class TestKeySensitivity:
    """Every parameter that can change the output must change the key."""

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("provider", "some-other-provider"),
            ("model_name", "claude-sonnet-5"),
            ("model_snapshot", "claude-opus-5-different-snapshot"),
            ("system", "You are a debugger."),
            ("prompt", "Write a linear search."),
            ("temperature", 0.9),
            ("max_tokens", 2048),
            ("stop_sequences", ["END"]),
        ],
    )
    def test_changing_a_parameter_changes_the_key(self, field, value):
        assert compute_cache_key(request()) != compute_cache_key(request(**{field: value}))

    def test_every_required_parameter_is_in_the_key(self):
        required = {
            "provider",
            "model_name",
            "model_snapshot",
            "system",
            "prompt",
            "temperature",
            "max_tokens",
        }

        assert required <= set(CACHE_KEY_FIELDS)

    def test_a_thinking_level_changes_the_key_and_none_keeps_the_old_one(self):
        # The golden key was computed before the field existed: stored entries stay valid.
        plain = LLMRequest(
            request_id="r",
            run_id="r",
            provider="gemini",
            model_name="m",
            model_snapshot="m",
            prompt="p",
            max_tokens=16000,
        )
        assert compute_cache_key(plain) == (
            "2a2883bf01c45926b0506b270b3e570b5b7fdea55ca748ab3820e25ddaa4d0ce"
        )
        keys = {
            compute_cache_key(plain.model_copy(update={"thinking_level": level}))
            for level in (None, "minimal", "low", "medium", "high")
        }
        assert len(keys) == 5

    def test_none_temperature_differs_from_zero(self):
        assert compute_cache_key(request(temperature=None)) != compute_cache_key(
            request(temperature=0.0)
        )


class TestCacheBehaviour:
    def test_miss_then_hit(self):
        cache = ResponseCache()
        req = request()
        key = compute_cache_key(req)

        assert cache.get(key) is None
        cache.set(key, make_response(req, text="cached text"))
        hit = cache.get(key)

        assert hit is not None
        assert hit.text == "cached text"
        assert cache.hits == 1
        assert cache.misses == 1

    def test_hit_is_flagged_as_cached(self):
        cache = ResponseCache()
        req = request()
        key = compute_cache_key(req)
        cache.set(key, make_response(req))

        assert cache.get(key).cached is True

    def test_stored_entry_is_not_mutated_by_a_hit(self):
        cache = ResponseCache()
        req = request()
        key = compute_cache_key(req)
        cache.set(key, make_response(req))
        cache.get(key)

        assert cache._memory[key].cached is False

    def test_different_model_does_not_return_the_other_entry(self):
        """The rule the cache exists to enforce."""
        cache = ResponseCache()
        opus = request(model_name="claude-opus-5")
        sonnet = request(model_name="claude-sonnet-5")
        cache.set(compute_cache_key(opus), make_response(opus, text="from opus"))

        assert cache.get(compute_cache_key(sonnet)) is None

    def test_disabled_cache_never_stores(self):
        cache = ResponseCache(enabled=False)
        key = compute_cache_key(request())
        cache.set(key, make_response(request()))

        assert cache.get(key) is None
        assert len(cache) == 0

    def test_null_cache_is_disabled(self):
        assert NullCache().enabled is False

    def test_clear_empties_the_cache(self):
        cache = ResponseCache()
        key = compute_cache_key(request())
        cache.set(key, make_response(request()))
        cache.clear()

        assert len(cache) == 0


class TestPersistence:
    def test_entry_survives_a_new_cache_instance(self, tmp_path):
        req = request()
        key = compute_cache_key(req)
        ResponseCache(tmp_path).set(key, make_response(req, text="persisted"))

        reopened = ResponseCache(tmp_path)

        assert reopened.get(key).text == "persisted"

    def test_entry_is_written_as_one_json_file(self, tmp_path):
        req = request()
        ResponseCache(tmp_path).set(compute_cache_key(req), make_response(req))

        files = list(tmp_path.glob("*.json"))
        assert len(files) == 1
        assert json.loads(files[0].read_text())["provider"] == "anthropic"

    def test_corrupt_entry_is_a_miss_not_a_crash(self, tmp_path):
        req = request()
        key = compute_cache_key(req)
        (tmp_path / f"{key}.json").write_text("{not valid json")

        assert ResponseCache(tmp_path).get(key) is None

    def test_unwritable_directory_does_not_raise(self, tmp_path):
        blocked = tmp_path / "file-not-a-dir"
        blocked.write_text("x")
        cache = ResponseCache(blocked / "sub")
        req = request()

        cache.set(compute_cache_key(req), make_response(req))  # must not raise

        assert cache.get(compute_cache_key(req)) is not None  # still in memory

    def test_no_temp_files_are_left_behind(self, tmp_path):
        req = request()
        ResponseCache(tmp_path).set(compute_cache_key(req), make_response(req))

        assert list(tmp_path.glob("*.tmp")) == []
