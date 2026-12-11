"""Multi-turn tool conversations: schema, cache key and exact replay.

All offline: Gemini responses are served through ``httpx.MockTransport``.
"""

from __future__ import annotations

import json

import pytest
from fakes import FakeProvider, GeminiTransport, RecordingSleep, gemini_body
from pydantic import ValidationError

from devagent.llm.cache import ResponseCache, cache_key_payload, compute_cache_key
from devagent.llm.errors import InvalidRequestError
from devagent.llm.gateway import LLMGateway
from devagent.llm.providers.anthropic import AnthropicProvider
from devagent.llm.providers.gemini import GeminiProvider
from devagent.llm.retry import RetryPolicy
from devagent.schemas import ConversationTurn, LLMRequest, ToolResult, ToolSpec

EVAL_MODEL = "gemini-3.5-flash-lite"
DEV_MODEL = "gemini-3.1-flash-lite"

ADD = ToolSpec(
    name="add",
    description="Add two integers.",
    parameters={
        "type": "object",
        "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
        "required": ["a", "b"],
    },
)
CALL_PARTS = [
    {"text": "Adding.", "thought": True, "thoughtSignature": "dGhvdWdodC1zaWc="},
    {
        "functionCall": {"name": "add", "args": {"a": 2, "b": 3}, "id": "call_1"},
        "thoughtSignature": "Y2FsbC1zaWctMDAx+/==",
    },
]
FINAL_PARTS = [{"text": "2 + 3 = 5", "thoughtSignature": "ZmluYWwtc2ln"}]


def request(**overrides) -> LLMRequest:
    fields = {
        "request_id": "r",
        "run_id": "u",
        "provider": "gemini",
        "model_name": DEV_MODEL,
        "model_snapshot": DEV_MODEL,
        "prompt": "def f():\n    return 1\n",
        "system": "be terse",
        "temperature": 1.0,
        "max_tokens": 512,
        "stop_sequences": ["END"],
    }
    fields.update(overrides)
    return LLMRequest(**fields)


def tool_turn(result: int = 5, call_id: str = "call_1") -> ConversationTurn:
    return ConversationTurn(
        role="tool",
        tool_results=[ToolResult(name="add", response={"result": result}, call_id=call_id)],
    )


def model_turn(parts=None) -> ConversationTurn:
    return ConversationTurn(role="model", raw_parts=parts or CALL_PARTS, provider="gemini")


# ---------------------------------------------------------------------------


class TestConversationTurnSchema:
    def test_a_model_turn_needs_raw_parts(self):
        with pytest.raises(ValidationError):
            ConversationTurn(role="model")

    def test_a_tool_turn_needs_results(self):
        with pytest.raises(ValidationError):
            ConversationTurn(role="tool")

    def test_only_a_model_turn_carries_raw_parts(self):
        with pytest.raises(ValidationError):
            ConversationTurn(role="user", text="x", raw_parts=[{"text": "x"}])

    def test_as_turn_needs_parts(self, make_settings):
        gateway = LLMGateway(make_settings(), primary=FakeProvider(), fallback=None)

        response = gateway.complete("x")

        with pytest.raises(ValueError):
            response.as_turn()

    def test_raw_parts_survive_a_json_round_trip_exactly(self):
        turn = model_turn()

        restored = ConversationTurn.model_validate_json(turn.model_dump_json())

        assert json.dumps(restored.raw_parts) == json.dumps(CALL_PARTS)


class TestCacheKey:
    def test_plain_request_key_is_unchanged_from_main(self):
        """Golden value computed with the cache code on `main` before tools existed.

        Pins backwards compatibility: every existing cache entry stays valid.
        """
        assert (
            compute_cache_key(request())
            == "e14bd274def8e5fc3986a0cf71f750ee73aaf19ef028c4ea11655e7f680a7b08"
        )

    def test_plain_request_payload_has_no_conversation_fields(self):
        payload = cache_key_payload(request())

        assert "tools" not in payload
        assert "history" not in payload

    def test_the_key_includes_the_model_identity(self):
        payload = cache_key_payload(request())

        assert payload["model_name"] == DEV_MODEL
        assert payload["model_snapshot"] == DEV_MODEL

    @pytest.mark.parametrize(
        "change",
        [
            {"model_name": EVAL_MODEL},
            {"model_snapshot": EVAL_MODEL},
            {"model_name": EVAL_MODEL, "model_snapshot": EVAL_MODEL},
        ],
    )
    def test_evaluation_and_development_models_never_share_a_key(self, change):
        assert compute_cache_key(request()) != compute_cache_key(request(**change))

    def test_adding_tools_changes_the_key(self):
        assert compute_cache_key(request()) != compute_cache_key(request(tools=[ADD]))

    @pytest.mark.parametrize(
        "variant",
        [
            ADD.model_copy(update={"description": "Add two numbers."}),
            ADD.model_copy(update={"name": "plus"}),
            ADD.model_copy(update={"parameters": {"type": "object"}}),
        ],
    )
    def test_changing_a_tool_definition_changes_the_key(self, variant):
        assert compute_cache_key(request(tools=[ADD])) != compute_cache_key(
            request(tools=[variant])
        )

    def test_tool_order_changes_the_key(self):
        other = ToolSpec(name="noop")

        assert compute_cache_key(request(tools=[ADD, other])) != compute_cache_key(
            request(tools=[other, ADD])
        )

    def test_a_prior_turn_changes_the_key(self):
        base = request(tools=[ADD])
        with_history = request(tools=[ADD], history=[model_turn(), tool_turn()])

        assert compute_cache_key(base) != compute_cache_key(with_history)

    @pytest.mark.parametrize(
        "history_b",
        [
            # A different tool result.
            [model_turn(), tool_turn(result=6)],
            # A different call id.
            [model_turn(), tool_turn(call_id="call_2")],
            # The same parts with one signature altered.
            [
                model_turn([CALL_PARTS[0], {**CALL_PARTS[1], "thoughtSignature": "dGFtcGVyZWQ="}]),
                tool_turn(),
            ],
            # The same parts reordered.
            [model_turn(list(reversed(CALL_PARTS))), tool_turn()],
            # One part dropped.
            [model_turn(CALL_PARTS[1:]), tool_turn()],
        ],
    )
    def test_any_change_in_prior_turns_changes_the_key(self, history_b):
        a = request(tools=[ADD], history=[model_turn(), tool_turn()])
        b = request(tools=[ADD], history=history_b)

        assert compute_cache_key(a) != compute_cache_key(b)

    def test_identical_conversations_share_a_key(self):
        a = request(request_id="r1", run_id="x", tools=[ADD], history=[model_turn(), tool_turn()])
        b = request(request_id="r2", run_id="y", tools=[ADD], history=[model_turn(), tool_turn()])

        assert compute_cache_key(a) == compute_cache_key(b)


def gemini_gateway(settings, transport: GeminiTransport, cache_dir) -> LLMGateway:
    return LLMGateway(
        settings,
        primary=GeminiProvider(api_key="k", client=transport.client()),
        fallback=None,
        cache=ResponseCache(cache_dir),
        retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
    )


def run_conversation(gateway: LLMGateway, model: str = DEV_MODEL):
    """The two-turn add() round trip, exactly as the probe drives it."""
    first = gateway.complete("What is 2 + 3? Use the tool.", tools=[ADD], model_name=model)
    call = first.tool_calls[0]
    result = ConversationTurn(
        role="tool",
        tool_results=[
            ToolResult(
                name=call.name,
                response={"result": call.arguments["a"] + call.arguments["b"]},
                call_id=call.call_id,
            )
        ],
    )
    second = gateway.complete(
        "What is 2 + 3? Use the tool.",
        tools=[ADD],
        history=[first.as_turn(), result],
        model_name=model,
    )
    return first, second


class TestCachedConversationReplay:
    def test_a_cached_conversation_replays_with_signatures_unchanged(self, make_settings, tmp_path):
        settings = make_settings()
        live = GeminiTransport(gemini_body(parts=CALL_PARTS), gemini_body(parts=FINAL_PARTS))
        live_first, live_second = run_conversation(gemini_gateway(settings, live, tmp_path / "llm"))
        assert len(live.requests) == 2

        # A new process: a fresh gateway over the same on-disk cache, whose
        # provider fails the test if it is ever reached.
        def unreachable(request):
            raise AssertionError("replay must be served from the cache")

        offline = GeminiTransport(unreachable)
        replay_first, replay_second = run_conversation(
            gemini_gateway(settings, offline, tmp_path / "llm")
        )

        assert offline.requests == []
        assert replay_first.cached is True and replay_second.cached is True
        # Byte-exact: order, keys and every signature value.
        assert json.dumps(replay_first.parts) == json.dumps(CALL_PARTS)
        assert json.dumps(replay_second.parts) == json.dumps(FINAL_PARTS)
        assert json.dumps(replay_first.parts) == json.dumps(live_first.parts)
        assert replay_second.text == live_second.text == "2 + 3 = 5"
        # The second live request carried turn one's parts unchanged.
        sent_model_turn = live.payloads[1]["contents"][1]
        assert sent_model_turn == {"role": "model", "parts": CALL_PARTS}

    def test_cached_results_never_cross_between_eval_and_dev_models(self, make_settings, tmp_path):
        settings = make_settings()
        transport = GeminiTransport(
            gemini_body(parts=CALL_PARTS),
            gemini_body(parts=FINAL_PARTS),
            gemini_body(parts=CALL_PARTS),
            gemini_body(parts=FINAL_PARTS),
        )
        gateway = gemini_gateway(settings, transport, tmp_path / "llm")

        run_conversation(gateway, model=DEV_MODEL)
        first, second = run_conversation(gateway, model=EVAL_MODEL)

        assert len(transport.requests) == 4  # nothing served across models
        assert first.cached is False and second.cached is False
        paths = [r.url.path for r in transport.requests]
        assert sum(EVAL_MODEL in p for p in paths) == 2
        assert sum(DEV_MODEL in p for p in paths) == 2


class TestOtherProviders:
    def test_anthropic_refuses_tools_rather_than_dropping_them(self):
        adapter = AnthropicProvider(api_key="k", client=object())

        with pytest.raises(InvalidRequestError):
            adapter.complete(request(provider="anthropic", tools=[ADD]))

    def test_anthropic_refuses_history(self):
        adapter = AnthropicProvider(api_key="k", client=object())

        with pytest.raises(InvalidRequestError):
            adapter.complete(request(provider="anthropic", history=[tool_turn()]))
