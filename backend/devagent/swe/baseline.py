"""B1: the single-agent tool-calling loop (W2 T4).

One model, the T1 tools, the T3 prompt, through :class:`~devagent.llm.gateway.LLMGateway`
(so the rate limiter, ledger, cache and call records apply). The model calls
tools until it calls ``submit`` or ``abstain``, or a cap is hit.

**Caps** (plan §3.2 decision 6), checked before every model call:

- 60 model calls,
- 1.5M tokens (input + output, summed over calls as the provider reports them),
- 30 minutes of active wall time (time spent paused on quota is not counted).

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
from devagent.llm.errors import InfrastructureError, LLMError, QuotaExhausted
from devagent.llm.gateway import LLMGateway
from devagent.schemas import ConversationTurn, LLMResponse, ToolResult
from devagent.swe.patch import (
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
from devagent.swe.tools import ToolBox, ToolCallRecord

__all__ = [
    "AttemptState",
    "B1_CONDITION",
    "Caps",
    "ModelCall",
    "ProviderEvent",
    "SWE_B1_NO_TOOL_V1",
    "run_b1",
]

B1_CONDITION = "B1"

#: Sent when a response calls no tool, so the loop can continue. Versioned and
#: fingerprinted like every prompt; recorded on the attempt.
SWE_B1_NO_TOOL_V1 = PromptTemplate(
    prompt_id="swe_b1.no_tool",
    version="v1",
    description="B1's reply to a response that called no tool (W2).",
    text="Continue by calling one of the tools. Call `submit` when you are done.\n",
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


class Caps(BaseModel):
    calls: int = 60
    tokens: int = 1_500_000
    wall_time_s: float = 1800.0


class ModelCall(BaseModel):
    """One model call of an attempt, as the run record needs it."""

    index: int
    request_id: str
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_ms: float
    reported_model: Optional[str] = None
    cached: bool
    attempts: int
    stop_reason: Optional[str] = None
    temperature: Optional[float] = None
    temperature_applied: Optional[bool] = None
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
    no_tool_prompt: dict[str, str]
    caps: Caps
    status: Status = "running"
    cap_hit: Optional[Cap] = None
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
    task: SweTaskPublic, prompt: TaskPrompt, *, model_name: str, caps: Optional[Caps] = None
) -> AttemptState:
    return AttemptState(
        instance_id=task.instance_id,
        base_commit=task.base_commit,
        model_name=model_name,
        prompt=prompt.describe(),
        no_tool_prompt={
            "key": SWE_B1_NO_TOOL_V1.key,
            "fingerprint": SWE_B1_NO_TOOL_V1.fingerprint,
        },
        caps=caps or Caps(),
    )


def _call_record(index: int, response: LLMResponse, temperature: Optional[float]) -> ModelCall:
    applied = response.metadata.get("temperature_applied")
    return ModelCall(
        index=index,
        request_id=response.request_id,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        latency_ms=response.latency_ms,
        reported_model=response.reported_model,
        cached=response.cached,
        attempts=response.attempts,
        stop_reason=response.stop_reason,
        temperature=temperature,
        temperature_applied=applied if isinstance(applied, bool) else None,
        tool_calls=[c.name for c in response.tool_calls],
    )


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
    clock: Callable[[], float] = time.monotonic,
) -> AttemptState:
    """Run (or resume) one B1 attempt in ``sandbox``, a freshly started container.

    ``state`` is the last checkpoint of a paused or interrupted attempt; omit
    it to start a new one. A finished state is returned unchanged.

    The gateway must have no fallback provider: a fallback would silently
    change the model under test.
    """
    if gateway.has_fallback:
        raise ValueError("B1 runs on one model; build the gateway with fallback=None")
    prompt = build_task_prompt(task)
    if state is None:
        state = new_state(task, prompt, model_name=model_name, caps=caps)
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

    toolbox = ToolBox(
        sandbox, task.base_commit, root=root, preexisting=frozenset(state.preexisting), clock=clock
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
    while True:
        cap = state.cap_reached()
        if cap is not None:
            state.cap_hit = cap
            return _finish_with_diff(state, toolbox, "budget_exhausted", checkpoint)

        started = clock()
        request = gateway.build_request(
            prompt.user,
            system=prompt.system,
            temperature=None,
            tools=specs,
            history=state.history,
            model_name=model_name,
            metadata={"condition": B1_CONDITION, "instance_id": task.instance_id},
        )
        try:
            response = gateway.complete_request(request)
        except QuotaExhausted as error:
            state.elapsed_s += clock() - started
            state.status = "quota_paused"
            state.quota_limit = error.limit
            state.quota_resets_at = error.resets_at.isoformat() if error.resets_at else None
            checkpoint(state)
            return state
        except InfrastructureError as error:
            return _stop(state, "infrastructure", error, started, clock, checkpoint)
        except LLMError as error:
            return _stop(state, "error", error, started, clock, checkpoint)

        state.calls.append(_call_record(len(state.calls), response, request.temperature))
        if response.parts is None:
            state.elapsed_s += clock() - started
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
                state.elapsed_s += clock() - started
                state.status = "infrastructure"
                state.error = "patch extraction failed at submit"
                checkpoint(state)
                return state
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
            state.history += [turn, ConversationTurn(role="user", text=SWE_B1_NO_TOOL_V1.render())]
        state.elapsed_s += clock() - started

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
                state.status = "infrastructure"
                state.error = f"working-tree snapshot failed: {error}"
                checkpoint(state)
                return state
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


def _finish_with_diff(
    state: AttemptState,
    toolbox: ToolBox,
    status: Status,
    checkpoint: Callable[[AttemptState], None],
) -> AttemptState:
    """End at a cap: the current diff is still extracted and graded."""
    try:
        patch = extract_patch(
            toolbox.sandbox, toolbox.base_commit, root=toolbox.root, preexisting=toolbox.preexisting
        )
    except PatchExtractionError as error:
        state.status = "infrastructure"
        state.error = f"patch extraction failed at the cap: {error}"
        checkpoint(state)
        return state
    _set_patch(state, patch)
    state.status = status
    checkpoint(state)
    return state


def _stop(
    state: AttemptState,
    status: Status,
    error: LLMError,
    started: float,
    clock: Callable[[], float],
    checkpoint: Callable[[AttemptState], None],
) -> AttemptState:
    state.elapsed_s += clock() - started
    state.status = status
    state.error = f"{error.error_type}: {error.message}"[:500]
    checkpoint(state)
    return state
