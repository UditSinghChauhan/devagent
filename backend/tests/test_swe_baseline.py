"""B1, the single-agent loop (W2 T4), offline: scripted model, local git repository."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeProvider, RecordingSleep, make_response
from swe_local import LocalShellSandbox, git, make_repo

from devagent.llm.cache import ResponseCache
from devagent.llm.errors import AuthenticationError, QuotaExhausted, TransientProviderError
from devagent.llm.gateway import LLMGateway
from devagent.llm.retry import RetryPolicy
from devagent.schemas import LLMRequest, LLMResponse, TokenUsage, ToolCall
from devagent.swe.baseline import (
    SWE_B1_NO_TOOL_V2,
    SWE_B1_TRUNCATED_V1,
    TOKEN_SAFETY_CEILING,
    AttemptState,
    Caps,
    run_b1,
)
from devagent.swe.tasks import normalise_row, read_rows_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"
MODEL = "gemini-3.1-flash-lite"
FILES = {"pkg/mod.py": "def f():\n    return 1\n", "tests/test_mod.py": "def test_f():\n    pass\n"}


@pytest.fixture(scope="module")
def public_task():
    rows = read_rows_jsonl(FIXTURE)
    split, items = next(iter(rows.items()))
    return normalise_row(items[0], split=split).public


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    commit = make_repo(root, FILES)
    return root, commit


def step(
    *calls: tuple[str, dict[str, Any]],
    input_tokens: int = 100,
    output_tokens: int = 10,
    stop: str = "stop",
):
    """A scripted model turn calling ``calls`` in order."""

    def respond(request: LLMRequest) -> LLMResponse:
        response = make_response(
            request,
            text="",
            provider="gemini",
            usage=TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens),
            stop_reason=stop,
            temperature_applied=False,
        )
        tool_calls = [
            ToolCall(name=n, arguments=a, call_id=f"c{i}") for i, (n, a) in enumerate(calls)
        ]
        parts = [{"functionCall": {"name": n, "args": a}} for n, a in calls] or [{"text": "hmm"}]
        return response.model_copy(update={"tool_calls": tool_calls, "parts": parts})

    return respond


EDIT = ("edit", {"path": "pkg/mod.py", "old": "return 1", "new": "return 2"})
VIEW = ("view", {"path": "pkg/mod.py"})
SUBMIT = ("submit", {})


def gateway_for(make_settings, script, **kwargs) -> LLMGateway:
    settings = make_settings()
    return LLMGateway(
        settings,
        primary=FakeProvider("gemini", script=script),
        fallback=None,
        cache=ResponseCache(),
        rate_limiter=None,
        retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
        **kwargs,
    )


def attempt(task, repo, gateway, **kwargs) -> tuple[AttemptState, list[AttemptState]]:
    root, commit = repo
    saved: list[AttemptState] = []
    state = run_b1(
        task.model_copy(update={"base_commit": commit}),
        gateway=gateway,
        sandbox=LocalShellSandbox(root),
        model_name=MODEL,
        root=str(root),
        checkpoint=lambda s: saved.append(s.model_copy(deep=True)),
        **kwargs,
    )
    return state, saved


def test_a_submitted_attempt_carries_the_patch_and_every_record(make_settings, public_task, repo):
    gateway = gateway_for(make_settings, [step(VIEW), step(EDIT), step(SUBMIT)])

    state, saved = attempt(public_task, repo, gateway)

    assert state.status == "submitted"
    assert state.cap_hit is None
    assert "-    return 1\n+    return 2" in state.patch
    assert state.patch_info["files"] == ["pkg/mod.py"]
    assert [c.tool_calls for c in state.calls] == [["view"], ["edit"], ["submit"]]
    assert [t.tool for t in state.tools] == ["view", "edit", "submit"]
    assert all(c.temperature is None and c.temperature_applied is False for c in state.calls)
    assert state.tokens_used == 330
    assert len(saved) == 3 and saved[-1].status == "submitted"
    assert [t.role for t in state.history] == ["model", "tool"] * 3


def test_temperature_is_left_to_the_provider(make_settings, public_task, repo):
    provider = FakeProvider("gemini", script=[step(SUBMIT)])
    settings = make_settings()
    gateway = LLMGateway(settings, primary=provider, fallback=None, rate_limiter=None)

    attempt(public_task, repo, gateway)

    assert provider.requests[0].temperature is None
    assert provider.requests[0].model_name == MODEL
    assert {t.name for t in provider.requests[0].tools} >= {"view", "edit", "submit", "abstain"}


def test_each_request_repeats_the_conversation_so_far(make_settings, public_task, repo):
    provider = FakeProvider("gemini", script=[step(VIEW), step(SUBMIT)])
    settings = make_settings()
    gateway = LLMGateway(settings, primary=provider, fallback=None, rate_limiter=None)

    attempt(public_task, repo, gateway)

    first, second = provider.requests
    assert first.history == []
    assert [t.role for t in second.history] == ["model", "tool"]
    result = second.history[1].tool_results[0]
    assert result.name == "view" and result.call_id == "c0"
    assert "def f():" in result.response["output"]
    assert public_task.problem_statement in first.prompt


def test_test_files_are_left_out_of_the_submitted_patch(make_settings, public_task, repo):
    edit_test = ("edit", {"path": "tests/test_mod.py", "old": "pass", "new": "assert True"})
    gateway = gateway_for(make_settings, [step(EDIT, edit_test, SUBMIT)])

    state, _ = attempt(public_task, repo, gateway)

    assert state.patch_info["files"] == ["pkg/mod.py"]
    assert state.patch_info["excluded"] == ["tests/test_mod.py"]


def test_calls_after_a_terminal_call_in_the_same_turn_are_not_run(make_settings, public_task, repo):
    gateway = gateway_for(make_settings, [step(SUBMIT, EDIT)])

    state, _ = attempt(public_task, repo, gateway)

    assert state.status == "submitted"
    assert [t.tool for t in state.tools] == ["submit"]
    assert state.patch == ""


def test_a_response_without_a_tool_call_gets_the_versioned_nudge(make_settings, public_task, repo):
    gateway = gateway_for(make_settings, [step(), step(SUBMIT)])

    state, _ = attempt(public_task, repo, gateway)

    assert state.status == "submitted"
    assert state.no_tool_turns == 1
    assert state.history[1].role == "user"
    assert state.history[1].text == SWE_B1_NO_TOOL_V2.text
    assert state.no_tool_prompt["no_tool"]["fingerprint"] == SWE_B1_NO_TOOL_V2.fingerprint


def test_the_no_tool_reply_is_mini_swe_agents_format_error_with_b1s_tools():
    import yaml
    from jinja2 import Template

    from devagent.swe.baseline_b0 import CONFIG_FILE

    template = yaml.safe_load(CONFIG_FILE.read_text())["model"]["format_error_template"]
    mini = Template(template).render(
        error="No tool calls found in the response. Every response MUST include at least one "
        "tool call.",
        finish_reason="stop",
        has_tool_calls=False,
    )
    ours = SWE_B1_NO_TOOL_V2.text
    assert (
        mini.replace(
            "use the 'bash' tool at least once to execute commands", "use at least one tool"
        ).replace(
            "Call the bash tool with your command as the argument:\n- Tool: bash",
            "Call a tool with its arguments, for example:\n- Tool: run",
        )
        == ours
    )
    truncated = Template(template).render(error="", finish_reason="length", has_tool_calls=False)
    assert truncated.replace("one bash tool call", "one tool call") == SWE_B1_TRUNCATED_V1.text


def test_a_truncated_response_gets_mini_swe_agents_length_reply(make_settings, public_task, repo):
    gateway = gateway_for(make_settings, [step(stop="max_tokens"), step(SUBMIT)])

    state, _ = attempt(public_task, repo, gateway)

    assert state.history[1].text == SWE_B1_TRUNCATED_V1.text


def test_neither_temperature_is_sent_and_the_record_says_provider_default(
    make_settings, public_task, repo
):
    state, _ = attempt(public_task, repo, gateway_for(make_settings, [step(SUBMIT)]))

    assert state.temperature == "provider default"
    assert state.calls[0].temperature is None


def test_a_server_quota_429_ends_the_attempt_as_infrastructure(make_settings, public_task, repo):
    from devagent.llm.errors import ServerQuotaExhausted

    daily = ServerQuotaExhausted("per day", status_code=429)
    state, _ = attempt(public_task, repo, gateway_for(make_settings, [step(VIEW), daily]))

    assert state.status == "infrastructure"
    assert state.infrastructure_reason == "server_quota"
    assert len(state.provider_events) == 1  # not retried


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 1.0  # every read: one active second
        return self.t


class WaitingLimiter:
    """A limiter that 'waits' ``wait`` seconds on every call, on a fake or real clock."""

    def __init__(self, wait: float, clock: "FakeClock | None" = None) -> None:
        self.wait, self.clock, self.total = wait, clock, 0.0

    def acquire(self, model_name: str, estimated_tokens: int) -> object:
        if self.clock is not None:
            self.clock.t += self.wait
        else:
            import time

            time.sleep(self.wait)
        self.total += self.wait
        return object()

    def settle(self, reservation: object, actual_tokens: object) -> None:
        return None

    def waited(self, model_name: str) -> float:
        return self.total


def test_limiter_waits_do_not_count_towards_the_time_cap(make_settings, public_task, repo):
    clock = FakeClock()
    gateway = gateway_for(make_settings, [step(VIEW), step(EDIT), step(SUBMIT)])
    gateway.rate_limiter = WaitingLimiter(600.0, clock)

    state, _ = attempt(public_task, repo, gateway, caps=Caps(wall_time_s=1000), clock=clock)

    assert state.status == "submitted"  # 1,800 s of waiting, a few active seconds
    assert state.limiter_wait_s == pytest.approx(1800.0)
    assert state.elapsed_s < 100
    assert [c.limiter_wait_s for c in state.calls] == [600.0, 600.0, 600.0]


def test_abstain_records_the_reason_and_no_patch(make_settings, public_task, repo):
    gateway = gateway_for(make_settings, [step(("abstain", {"reason": "cannot reproduce"}))])

    state, _ = attempt(public_task, repo, gateway)

    assert state.status == "abstained"
    assert state.abstain_reason == "cannot reproduce"
    assert state.patch is None


def test_a_bad_tool_call_is_returned_to_the_model_not_raised(make_settings, public_task, repo):
    gateway = gateway_for(make_settings, [step(("view", {"path": "../etc/passwd"})), step(SUBMIT)])

    state, _ = attempt(public_task, repo, gateway)

    assert state.status == "submitted"
    assert state.tools[0].ok is False
    assert "error" in state.history[1].tool_results[0].response


# ---- caps


def test_the_call_cap_ends_the_attempt_and_the_diff_is_still_extracted(
    make_settings, public_task, repo
):
    gateway = gateway_for(make_settings, [step(EDIT)] + [step(VIEW)] * 10)

    state, _ = attempt(public_task, repo, gateway, caps=Caps(calls=3))

    assert state.status == "budget_exhausted"
    assert state.cap_hit == "calls"
    assert len(state.calls) == 3
    assert state.patch_info["files"] == ["pkg/mod.py"]


def test_calls_are_the_budget_and_tokens_only_a_ceiling_above_60_of_w2s_largest_calls():
    # DECISIONS: 60 calls is the only budget; the token ceiling must not bind
    # before it at the largest call W2 actually made.
    records = Path(__file__).parents[2] / "experiments" / "w2"
    largest = max(
        (c["input_tokens"] or 0) + (c["output_tokens"] or 0)
        for name in ("dev_records.jsonl", "smoke_records.jsonl")
        for line in (records / name).read_text(encoding="utf-8").splitlines()
        if line.strip()
        for c in json.loads(line)["calls"]
    )
    caps = Caps()
    assert (caps.calls, caps.wall_time_s) == (60, 3600.0)
    assert caps.tokens == TOKEN_SAFETY_CEILING == 4_000_000
    assert caps.tokens >= caps.calls * largest


def test_the_token_cap_counts_input_and_output(make_settings, public_task, repo):
    big = [step(VIEW, input_tokens=600, output_tokens=100)] * 5
    gateway = gateway_for(make_settings, big)

    state, _ = attempt(public_task, repo, gateway, caps=Caps(tokens=1400))

    assert state.cap_hit == "tokens"
    assert len(state.calls) == 2  # 700 + 700 reaches 1,400 before a third call
    assert state.patch == ""


class JumpingWall:
    """``time.time`` that advances ``step`` seconds at every read (the monotonic clock is untouched)."""

    def __init__(self, step: float = 1000.0):
        import time

        self.now, self.step = time.time(), step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def test_active_time_is_measured_on_the_wall_clock(make_settings, public_task, repo, monkeypatch):
    # DECISIONS, 2026-12-18, "Host suspend": B1's active time uses the wall
    # clock, as B0's does. The monotonic clock moves only a few seconds here.
    import time

    monkeypatch.setattr(time, "time", JumpingWall())
    gateway = gateway_for(make_settings, [step(VIEW), step(SUBMIT)])

    state, _ = attempt(public_task, repo, gateway, caps=Caps(wall_time_s=1e9))

    assert state.status == "submitted"
    assert state.elapsed_s >= 2000  # at least two turns, each spanning a wall-clock jump


def test_the_time_cap_binds_on_the_wall_clock(make_settings, public_task, repo, monkeypatch):
    import time

    monkeypatch.setattr(time, "time", JumpingWall())
    gateway = gateway_for(make_settings, [step(VIEW)] * 5)

    state, _ = attempt(public_task, repo, gateway)  # the default 3,600 s cap

    assert state.status == "budget_exhausted" and state.cap_hit == "wall_time"
    assert len(state.calls) < 5


def test_the_wall_time_cap_uses_active_time(make_settings, public_task, repo):
    ticks = iter(range(0, 10_000, 100))  # every clock read advances 100 s
    gateway = gateway_for(make_settings, [step(VIEW)] * 20)

    state, _ = attempt(
        public_task, repo, gateway, caps=Caps(wall_time_s=1000), clock=lambda: next(ticks)
    )

    assert state.status == "budget_exhausted"
    assert state.cap_hit == "wall_time"
    assert state.elapsed_s >= 1000


# ---- errors


def test_quota_pauses_the_attempt_and_it_resumes_in_a_fresh_container(
    make_settings, public_task, repo, tmp_path
):
    quota = QuotaExhausted(
        "daily limit", model_name=MODEL, limit="requests_per_day", used=450, allowed=450
    )
    gateway = gateway_for(make_settings, [step(EDIT), quota])

    paused, saved = attempt(public_task, repo, gateway)

    assert paused.status == "quota_paused"
    assert paused.quota_limit == "requests_per_day"
    assert len(paused.calls) == 1
    assert "+    return 2" in paused.snapshot
    assert saved[-1].status == "quota_paused"

    # A fresh container: the base commit again, nothing the agent did.
    root, commit = repo
    fresh = tmp_path / "fresh"
    shutil.copytree(root, fresh)
    git(fresh, "checkout", "-q", "--", ".")
    assert "return 1" in (fresh / "pkg/mod.py").read_text()

    provider = FakeProvider("gemini", script=[step(SUBMIT)])
    settings = make_settings()
    resumed_gateway = LLMGateway(settings, primary=provider, fallback=None, rate_limiter=None)
    resumed, _ = attempt(
        public_task,
        (fresh, commit),
        resumed_gateway,
        state=AttemptState.model_validate_json(paused.model_dump_json()),
    )

    assert resumed.status == "submitted"
    assert resumed.resumes == 1
    assert "+    return 2" in resumed.patch
    assert len(resumed.calls) == 2
    assert provider.requests[0].history == paused.history
    assert resumed.quota_limit is None


def test_an_attempt_keeps_its_patch_rule_in_its_prompt_record_and_across_a_resume(
    make_settings, public_task, repo
):
    # A W2 checkpoint carries "w2-v2"; stamping the current rule into its
    # prompt record would refuse the resume and break the replay comparison.
    quota = QuotaExhausted(
        "daily limit", model_name=MODEL, limit="requests_per_day", used=450, allowed=450
    )
    paused, _ = attempt(
        public_task, repo, gateway_for(make_settings, [step(EDIT), quota]), patch_rule="w2-v2"
    )
    assert paused.patch_rule == "w2-v2"
    assert paused.prompt["patch_rule_version"] == "w2-v2"

    git(repo[0], "checkout", "-q", "--", ".")  # a fresh container
    resumed, _ = attempt(
        public_task,
        repo,
        gateway_for(make_settings, [step(SUBMIT)]),
        state=AttemptState.model_validate_json(paused.model_dump_json()),
    )
    assert resumed.status == "submitted"
    assert resumed.patch_rule == resumed.patch_info["rule_version"] == "w2-v2"
    assert resumed.prompt["patch_rule_version"] == "w2-v2"


def test_provider_failures_after_retries_are_infrastructure(make_settings, public_task, repo):
    failures = [TransientProviderError("503", status_code=503)] * 10
    gateway = gateway_for(make_settings, [step(VIEW)] + failures)

    state, _ = attempt(public_task, repo, gateway)

    assert state.status == "infrastructure"
    attempts = gateway.retry_policy.max_attempts
    assert len(state.provider_events) == attempts
    assert {(e.call_index, e.status_code) for e in state.provider_events} == {(1, 503)}


def test_a_retried_failure_is_counted_but_the_attempt_goes_on(make_settings, public_task, repo):
    gateway = gateway_for(
        make_settings, [TransientProviderError("429", status_code=429), step(SUBMIT)]
    )

    state, _ = attempt(public_task, repo, gateway)

    assert state.status == "submitted"
    assert [(e.error_type, e.status_code) for e in state.provider_events] == [
        ("TransientProviderError", 429)
    ]
    assert state.calls[0].attempts == 2


def test_the_attempt_sink_is_restored_afterwards(make_settings, public_task, repo):
    seen: list = []
    gateway = gateway_for(
        make_settings,
        [TransientProviderError("429", status_code=429), step(SUBMIT)],
        attempt_sink=seen.append,
    )

    attempt(public_task, repo, gateway)

    assert len(seen) == 1
    assert gateway.attempt_sink == seen.append


def test_other_model_errors_end_the_attempt_as_error(make_settings, public_task, repo):
    gateway = gateway_for(make_settings, [AuthenticationError("401")])

    state, _ = attempt(public_task, repo, gateway)

    assert state.status == "error"
    assert state.error.startswith("AuthenticationError")


def test_a_gateway_with_a_fallback_is_refused(make_settings, public_task, repo):
    settings = make_settings()
    gateway = LLMGateway(
        settings, primary=FakeProvider(), fallback=FakeProvider("secondary"), rate_limiter=None
    )

    with pytest.raises(ValueError, match="fallback"):
        attempt(public_task, repo, gateway)


# ---- resume guards


def test_a_finished_state_is_returned_unchanged(make_settings, public_task, repo):
    state, _ = attempt(public_task, repo, gateway_for(make_settings, [step(SUBMIT)]))
    provider = FakeProvider("gemini")
    gateway = LLMGateway(make_settings(), primary=provider, fallback=None, rate_limiter=None)

    again, saved = attempt(public_task, repo, gateway, state=state)

    assert again is state
    assert provider.call_count == 0
    assert saved == []


def test_a_checkpoint_from_another_task_is_refused(make_settings, public_task, repo):
    quota = QuotaExhausted("x", model_name=MODEL, limit="requests_per_day", used=1, allowed=1)
    paused, _ = attempt(public_task, repo, gateway_for(make_settings, [quota]))
    other = paused.model_copy(update={"instance_id": "someone-else"})

    with pytest.raises(ValueError, match="different task"):
        attempt(public_task, repo, gateway_for(make_settings, []), state=other)


def test_files_untracked_at_start_are_not_submitted(make_settings, public_task, repo):
    root, _ = repo
    (root / "leftover.txt").write_text("shipped with the image\n")
    gateway = gateway_for(make_settings, [step(EDIT), step(SUBMIT)])

    state, _ = attempt(public_task, repo, gateway)

    assert state.preexisting == ["leftover.txt"]
    assert state.patch_info["files"] == ["pkg/mod.py"]
