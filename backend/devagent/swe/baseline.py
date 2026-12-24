"""B1: the single-agent tool-calling loop (W2 T4).

One model, the T1 tools, the T3 prompt, through :class:`~devagent.llm.gateway.LLMGateway`
(so the rate limiter, ledger, cache and call records apply). The model calls
tools until it calls ``submit`` or ``abstain``, or a cap is hit.

**Caps** (plan §3.2 decision 6), checked before every model call:

- 60 model calls, the study's budget;
- 60 minutes of active wall time (time spent paused on quota is not counted;
  30 before the thinking level, DECISIONS, 2026-12-23), so calls stay the
  binding cap;
- a token safety ceiling of 4M (input + output, summed over calls as the
  provider reports them). Tokens are a reported metric, not a budget: the
  ceiling is 60 calls at the largest single call seen in W2 (65,438 tokens,
  rounded up), so it only stops a runaway context. W2 ran under a 1.5M token
  cap; its records keep that value and replay under it.

Hitting one ends the attempt with status ``budget_exhausted``; the cap is
recorded and the current diff is still extracted by the T2 rule and graded.

**Errors.** :class:`~devagent.llm.errors.QuotaExhausted` pauses the attempt
(``quota_paused``); :class:`~devagent.llm.errors.InfrastructureError` after the
gateway's retries ends it as ``infrastructure``, never as a task failure. Any
other model error ends it as ``error``.

**Checkpoint and resume.** After every completed turn the attempt's
:class:`AttemptState` is passed to ``checkpoint``: the conversation, every
call and tool record, and a snapshot of the working tree. A paused or
interrupted attempt resumes in a fresh container: the snapshot is applied to
the base commit, and the conversation continues from the last completed turn.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel, Field

from devagent.agents.prompts import PromptTemplate
from devagent.llm.errors import (
    InfrastructureError,
    LLMError,
    QuotaExhausted,
    ServerQuotaExhausted,
)
from devagent.llm.gateway import LLMGateway
from devagent.schemas import ConversationTurn, LLMRequest, LLMResponse, ThinkingLevel, ToolResult
from devagent.swe.patch import (
    PATCH_RULE_VERSION,
    PatchExtraction,
    PatchExtractionError,
    extract_patch,
    restore_tree,
    snapshot_tree,
    untracked_files,
)
from devagent.swe.prompting import TaskPrompt, build_task_prompt
from devagent.swe.sandbox import WORKDIR
from devagent.swe.tasks import SweTaskPublic
from devagent.swe.tools import TOOLS_VERSION, ToolBox, ToolCallRecord

__all__ = [
    "AttemptState",
    "B1_CONDITION",
    "Caps",
    "TOKEN_SAFETY_CEILING",
    "ModelCall",
    "ProviderEvent",
    "SWE_B1_NO_TOOL_V1",
    "SWE_B1_NO_TOOL_V2",
    "SWE_B1_TRUNCATED_V1",
    "TEMPERATURE_SETTING",
    "OUTPUT_TOKEN_CAP",
    "THINKING_LEVEL",
    "active_clock",
    "call_record",
    "clock_corrections",
    "infrastructure_reason",
    "limiter_waited",
    "run_b1",
]

B1_CONDITION = "B1"

#: Sent when a response calls no tool, so the loop can continue. Versioned and
#: fingerprinted like every prompt; recorded on the attempt. v1 is kept so earlier
#: records name a defined text; v2 is in use.
SWE_B1_NO_TOOL_V1 = PromptTemplate(
    prompt_id="swe_b1.no_tool",
    version="v1",
    description="B1's reply to a response that called no tool (W2).",
    text="Continue by calling one of the tools. Call `submit` when you are done.\n",
)

#: v2: mini-swe-agent's ``format_error_template`` (swebench.yaml, the branch for
#: a response with no tool call), with its ``bash`` tool example replaced by
#: B1's tools. B1 = B0's guidance + tool mechanics.
SWE_B1_NO_TOOL_V2 = PromptTemplate(
    prompt_id="swe_b1.no_tool",
    version="v2",
    description="B1's reply to a response with no tool call: mini-swe-agent's (W2).",
    text="""\
Tool call error:

<error>
No tool calls found in the response. Every response MUST include at least one tool call.
</error>

Here is general guidance on how to submit correct toolcalls:

Every response needs to use at least one tool.

Call a tool with its arguments, for example:
- Tool: run
- Arguments: {"command": "your_command_here"}

If you have completed your assignment, please consult the first message about how to
submit your solution (you will not be able to continue working on this task after that).""",
)

#: mini-swe-agent's other ``format_error_template`` branch: the response hit the
#: output-token limit (``finish_reason == "length"``) before any tool call.
SWE_B1_TRUNCATED_V1 = PromptTemplate(
    prompt_id="swe_b1.truncated",
    version="v1",
    description="B1's reply to a response cut off by the output-token limit (W2).",
    text=(
        "Your previous response reached the output token limit (finish_reason=length) before "
        "you produced a tool call, so it was cut off. Respond more concisely and finish with "
        "exactly one tool call. If you need to think more, do so briefly."
    ),
)

#: Neither condition sends a temperature; the provider's default applies.
TEMPERATURE_SETTING = "provider default"

#: The one thinking level B0, B1 and P send on every call of a new attempt: the
#: highest both Flash-Lite models support (DECISIONS, 2026-12-23). An attempt
#: from before it has no level and keeps sending none, on resume and on replay.
THINKING_LEVEL: ThinkingLevel = "high"

#: The output-token cap B0, B1 and P send on every call of a new attempt: both
#: models' documented maximum, because it covers thought tokens too. An attempt
#: from before it has none, and keeps the configured default (16,000).
OUTPUT_TOKEN_CAP = 65_536


def limiter_waited(gateway: LLMGateway, model_name: str) -> float:
    """Seconds the gateway's rate limiter has waited for ``model_name`` so far."""
    limiter = getattr(gateway, "rate_limiter", None)
    return limiter.waited(model_name) if limiter is not None else 0.0


def clock_corrections(gateway: LLMGateway, model_name: str) -> tuple[float, float, float]:
    """What corrects the active-time clock, so far: (limiter waits, failed requests, cached calls).

    The first two are left out of active time; failed requests include the
    backoff after them. The third is added: the original durations of calls the
    cache answered. The conditions take the difference around their own calls,
    all in the same way.
    """
    return (
        limiter_waited(gateway, model_name),
        getattr(gateway, "failed_s", 0.0),
        getattr(gateway, "cached_call_s", 0.0),
    )


Status = Literal[
    "running",
    "submitted",
    "abstained",
    "budget_exhausted",
    "quota_paused",
    "infrastructure",
    "error",
]
Cap = Literal["calls", "tokens", "wall_time"]

#: Tools that can change the working tree; a snapshot follows a turn that used one.
_MUTATING = frozenset({"edit", "create", "run"})


#: Safety ceiling, not a budget: 60 calls x 65,438 tokens (W2's largest call).
TOKEN_SAFETY_CEILING = 4_000_000


class Caps(BaseModel):
    calls: int = 60
    #: The token safety ceiling (W2 records carry their 1.5M cap).
    tokens: int = TOKEN_SAFETY_CEILING
    #: 60 minutes (owner, 23 Dec 2026); earlier records carry their 1,800 s.
    wall_time_s: float = 3600.0


class ModelCall(BaseModel):
    """One model call of an attempt, as the run record needs it."""

    index: int
    request_id: str
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    #: The provider's latency for the call (kept by the cache, so a replay
    #: reports the original). ``gateway_latency_ms`` is this invocation's,
    #: retries and limiter waits included.
    provider_latency_ms: Optional[float] = None
    latency_ms: float
    limiter_wait_s: float = 0.0
    reported_model: Optional[str] = None
    cached: bool
    attempts: int
    stop_reason: Optional[str] = None
    temperature: Optional[float] = None
    temperature_applied: Optional[bool] = None
    #: The level asked for, whether it reached the wire, and the thought tokens
    #: the provider reported (not part of ``output_tokens``; None: not reported).
    thinking_level: Optional[ThinkingLevel] = None
    thinking_level_applied: Optional[bool] = None
    thought_tokens: Optional[int] = None
    tool_calls: list[str] = Field(default_factory=list)


class ProviderEvent(BaseModel):
    """One failed provider attempt (a 429 or 503, say), absorbed by a retry or not."""

    call_index: int
    error_type: str
    status_code: Optional[int] = None


class AttemptState(BaseModel):
    """Everything about one B1 attempt; the checkpoint and the run record's source."""

    condition: str = B1_CONDITION
    instance_id: str
    base_commit: str
    model_name: str
    prompt: dict[str, Any]
    no_tool_prompt: dict[str, Any]
    caps: Caps
    #: The T2 rule version the attempt's patch is extracted under.
    patch_rule: str = PATCH_RULE_VERSION
    #: The tools version; a state saved before W3 T4 has none and used v1.
    tools_version: str = "v1"
    temperature: str = TEMPERATURE_SETTING
    thinking_level: Optional[ThinkingLevel] = None
    max_output_tokens: Optional[int] = None
    status: Status = "running"
    cap_hit: Optional[Cap] = None
    #: Set for ``infrastructure``: ``server_quota`` (the provider's daily quota),
    #: ``provider`` (429/503 after retries) or ``harness`` (patch or snapshot).
    infrastructure_reason: Optional[str] = None
    #: Rate-limiter waits, excluded from ``elapsed_s`` (the active-time clock).
    limiter_wait_s: float = 0.0
    #: Failed requests and the retry waits after them, also excluded from ``elapsed_s``.
    provider_failure_s: float = 0.0
    #: The original durations of calls the cache answered, included in ``elapsed_s``.
    cached_call_s: float = 0.0
    history: list[ConversationTurn] = Field(default_factory=list)
    calls: list[ModelCall] = Field(default_factory=list)
    tools: list[ToolCallRecord] = Field(default_factory=list)
    provider_events: list[ProviderEvent] = Field(default_factory=list)
    no_tool_turns: int = 0
    elapsed_s: float = 0.0
    preexisting: list[str] = Field(default_factory=list)
    snapshot: str = ""
    resumes: int = 0
    patch: Optional[str] = None
    patch_info: Optional[dict[str, Any]] = None
    abstain_reason: Optional[str] = None
    error: Optional[str] = None
    quota_limit: Optional[str] = None
    quota_resets_at: Optional[str] = None

    @property
    def tokens_used(self) -> int:
        return sum((c.input_tokens or 0) + (c.output_tokens or 0) for c in self.calls)

    @property
    def finished(self) -> bool:
        return self.status in ("submitted", "abstained", "budget_exhausted")

    def cap_reached(self) -> Optional[Cap]:
        if len(self.calls) >= self.caps.calls:
            return "calls"
        if self.tokens_used >= self.caps.tokens:
            return "tokens"
        if self.elapsed_s >= self.caps.wall_time_s:
            return "wall_time"
        return None


def new_state(
    task: SweTaskPublic,
    prompt: TaskPrompt,
    *,
    model_name: str,
    caps: Optional[Caps] = None,
    patch_rule: str = PATCH_RULE_VERSION,
    tools_version: str = TOOLS_VERSION,
    thinking_level: Optional[ThinkingLevel] = THINKING_LEVEL,
    max_output_tokens: Optional[int] = OUTPUT_TOKEN_CAP,
) -> AttemptState:
    return AttemptState(
        thinking_level=thinking_level,
        max_output_tokens=max_output_tokens,
        patch_rule=patch_rule,
        tools_version=tools_version,
        instance_id=task.instance_id,
        base_commit=task.base_commit,
        model_name=model_name,
        prompt=prompt.describe(),
        no_tool_prompt={
            "no_tool": {"key": SWE_B1_NO_TOOL_V2.key, "fingerprint": SWE_B1_NO_TOOL_V2.fingerprint},
            "truncated": {
                "key": SWE_B1_TRUNCATED_V1.key,
                "fingerprint": SWE_B1_TRUNCATED_V1.fingerprint,
            },
        },
        caps=caps or Caps(),
    )


def call_record(
    index: int, response: LLMResponse, request: LLMRequest, limiter_wait_s: float
) -> ModelCall:
    thinking_applied = response.metadata.get("thinking_level_applied")
    applied = response.metadata.get("temperature_applied")
    provider_latency = response.metadata.get("provider_latency_ms")
    return ModelCall(
        index=index,
        request_id=response.request_id,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        provider_latency_ms=provider_latency
        if isinstance(provider_latency, (int, float))
        else None,
        latency_ms=response.latency_ms,
        limiter_wait_s=round(limiter_wait_s, 3),
        reported_model=response.reported_model,
        cached=response.cached,
        attempts=response.attempts,
        stop_reason=response.stop_reason,
        temperature=request.temperature,
        temperature_applied=applied if isinstance(applied, bool) else None,
        thinking_level=request.thinking_level,
        thinking_level_applied=thinking_applied if isinstance(thinking_applied, bool) else None,
        thought_tokens=response.metadata.get("provider_thought_tokens"),
        tool_calls=[c.name for c in response.tool_calls],
    )


def infrastructure_reason(error: InfrastructureError) -> str:
    return "server_quota" if isinstance(error, ServerQuotaExhausted) else "provider"


def active_clock() -> float:
    """The clock B1's and P's active time is measured on: the wall clock.

    The same clock B0 uses (mini-swe-agent's ``time.time``), so the
    conditions' time caps are equal. Measured in WSL2, the guest's monotonic
    clock ran about 3.5% slow. A host suspend, the one case where wall-clock
    deltas would mislead, ends the attempt as infrastructure
    (:mod:`devagent.swe.suspend`). DECISIONS, 2026-12-18, "Host suspend".
    Read at call time, so a test can move it.
    """
    return time.time()


def run_b1(
    task: SweTaskPublic,
    *,
    gateway: LLMGateway,
    sandbox: Any,
    model_name: str,
    state: Optional[AttemptState] = None,
    caps: Optional[Caps] = None,
    checkpoint: Callable[[AttemptState], None] = lambda state: None,
    root: str = WORKDIR,
    clock: Callable[[], float] = active_clock,
    patch_rule: str = PATCH_RULE_VERSION,
    tools_version: str = TOOLS_VERSION,
    thinking_level: Optional[ThinkingLevel] = THINKING_LEVEL,
    max_output_tokens: Optional[int] = OUTPUT_TOKEN_CAP,
) -> AttemptState:
    """Run (or resume) one B1 attempt in ``sandbox``, a freshly started container.

    ``state`` is the last checkpoint of a paused or interrupted attempt; omit
    it to start a new one. A finished state is returned unchanged.
    ``patch_rule``, ``tools_version``, ``thinking_level`` and
    ``max_output_tokens`` apply to a new attempt; a resumed one keeps its own.

    The gateway must have no fallback provider: a fallback would silently
    change the model under test.
    """
    if gateway.has_fallback:
        raise ValueError("B1 runs on one model; build the gateway with fallback=None")
    prompt = build_task_prompt(task, patch_rule=patch_rule if state is None else state.patch_rule)
    if state is None:
        state = new_state(
            task, prompt, model_name=model_name, caps=caps, patch_rule=patch_rule,
            tools_version=tools_version, thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
        )  # fmt: skip
        state.preexisting = sorted(untracked_files(sandbox, root=root))
    else:
        if state.instance_id != task.instance_id or state.model_name != model_name:
            raise ValueError("the checkpoint belongs to a different task or model")
        if state.prompt != prompt.describe():
            raise ValueError("the prompts changed since the checkpoint; start a new attempt")
        if state.finished:
            return state
        restore_tree(sandbox, state.snapshot, root=root)
        state.resumes += 1
        state.status = "running"
        state.error = state.quota_limit = state.quota_resets_at = None
        state.infrastructure_reason = None

    toolbox = ToolBox(
        sandbox,
        task.base_commit,
        root=root,
        preexisting=frozenset(state.preexisting),
        clock=clock,
        patch_rule=state.patch_rule,
        version=state.tools_version,
    )
    specs = toolbox.specs()

    def on_attempt_error(error: LLMError) -> None:
        state.provider_events.append(
            ProviderEvent(
                call_index=len(state.calls),
                error_type=error.error_type,
                status_code=error.status_code,
            )
        )
        if previous_sink is not None:
            previous_sink(error)

    previous_sink = gateway.attempt_sink
    gateway.attempt_sink = on_attempt_error
    try:
        return _loop(task, prompt, state, gateway, toolbox, specs, model_name, checkpoint, clock)
    finally:
        gateway.attempt_sink = previous_sink


def _no_tool_reply(response: LLMResponse) -> str:
    """mini-swe-agent's two format-error branches, keyed on the finish reason."""
    if response.stop_reason == "max_tokens":
        return SWE_B1_TRUNCATED_V1.render()
    return SWE_B1_NO_TOOL_V2.render()


def _loop(
    task: SweTaskPublic,
    prompt: TaskPrompt,
    state: AttemptState,
    gateway: LLMGateway,
    toolbox: ToolBox,
    specs: list,
    model_name: str,
    checkpoint: Callable[[AttemptState], None],
    clock: Callable[[], float],
) -> AttemptState:
    preexisting = toolbox.preexisting

    def active() -> None:
        """Add a turn to the active clock, corrected as :func:`clock_corrections` says."""
        waited, failed, cached = (
            now - then for now, then in zip(clock_corrections(gateway, model_name), before)
        )
        state.elapsed_s += max(0.0, clock() - started - waited - failed) + cached
        state.cached_call_s += cached
        state.limiter_wait_s += waited
        state.provider_failure_s += failed

    while True:
        cap = state.cap_reached()
        if cap is not None:
            state.cap_hit = cap
            return _finish_with_diff(state, toolbox, "budget_exhausted", checkpoint)

        started = clock()
        before = clock_corrections(gateway, model_name)
        request = gateway.build_request(
            prompt.user,
            system=prompt.system,
            temperature=None,
            thinking_level=state.thinking_level,
            max_tokens=state.max_output_tokens,
            tools=specs,
            history=state.history,
            model_name=model_name,
            metadata={"condition": B1_CONDITION, "instance_id": task.instance_id},
        )
        try:
            response = gateway.complete_request(request)
        except QuotaExhausted as error:
            active()
            state.status = "quota_paused"
            state.quota_limit = error.limit
            state.quota_resets_at = error.resets_at.isoformat() if error.resets_at else None
            checkpoint(state)
            return state
        except InfrastructureError as error:
            active()
            state.infrastructure_reason = infrastructure_reason(error)
            return _stop(state, "infrastructure", error, checkpoint)
        except LLMError as error:
            active()
            return _stop(state, "error", error, checkpoint)
        waited = limiter_waited(gateway, model_name) - before[0]

        state.calls.append(call_record(len(state.calls), response, request, waited))
        if response.parts is None:
            active()
            state.status = "error"
            state.error = "the response carried no provider parts to continue the conversation"
            checkpoint(state)
            return state

        results: list[ToolResult] = []
        terminal = None
        mutated = False
        for call in response.tool_calls:
            outcome = _call_tool(toolbox, call.name, call.arguments)
            if outcome is None:  # the harness could not extract the patch
                active()
                return _harness_failure(state, "patch extraction failed at submit", checkpoint)
            state.tools.append(outcome.record)
            results.append(
                ToolResult(name=call.name, response=outcome.response, call_id=call.call_id)
            )
            mutated = mutated or call.name in _MUTATING
            if outcome.terminal is not None:
                terminal = outcome
                break

        turn = response.as_turn()
        if results:
            state.history += [turn, ConversationTurn(role="tool", tool_results=results)]
        else:
            state.no_tool_turns += 1
            state.history += [turn, ConversationTurn(role="user", text=_no_tool_reply(response))]
        active()

        if terminal is not None:
            if terminal.terminal == "submit":
                _set_patch(state, terminal.patch)
                state.status = "submitted"
            else:
                state.status = "abstained"
                state.abstain_reason = terminal.abstain_reason
            checkpoint(state)
            return state

        if mutated:
            try:
                state.snapshot = snapshot_tree(
                    toolbox.sandbox, task.base_commit, root=toolbox.root, preexisting=preexisting
                )
            except PatchExtractionError as error:
                return _harness_failure(state, f"working-tree snapshot failed: {error}", checkpoint)
        checkpoint(state)


def _call_tool(toolbox: ToolBox, name: str, arguments: dict[str, Any]):
    try:
        return toolbox.call(name, arguments)
    except PatchExtractionError:
        return None


def _set_patch(state: AttemptState, patch: Optional[PatchExtraction]) -> None:
    if patch is None:
        return
    state.patch = patch.patch
    state.patch_info = patch.describe()


def _harness_failure(
    state: AttemptState, message: str, checkpoint: Callable[[AttemptState], None]
) -> AttemptState:
    state.status = "infrastructure"
    state.infrastructure_reason = "harness"
    state.error = message[:500]
    checkpoint(state)
    return state


def _finish_with_diff(
    state: AttemptState,
    toolbox: ToolBox,
    status: Status,
    checkpoint: Callable[[AttemptState], None],
) -> AttemptState:
    """End at a cap: the current diff is still extracted and graded."""
    try:
        patch = extract_patch(
            toolbox.sandbox,
            toolbox.base_commit,
            root=toolbox.root,
            preexisting=toolbox.preexisting,
            rule=toolbox.patch_rule,
        )
    except PatchExtractionError as error:
        return _harness_failure(state, f"patch extraction failed at the cap: {error}", checkpoint)
    _set_patch(state, patch)
    state.status = status
    checkpoint(state)
    return state


def _stop(
    state: AttemptState,
    status: Status,
    error: LLMError,
    checkpoint: Callable[[AttemptState], None],
) -> AttemptState:
    state.status = status
    state.error = f"{error.error_type}: {error.message}"[:500]
    checkpoint(state)
    return state
