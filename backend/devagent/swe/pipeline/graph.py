"""P: the role pipeline, a LangGraph ``StateGraph`` (W3 T5).

Code Explainer → Test Generator → Code Generator → Verify → Debugger (at most
:attr:`RoleBudgets.debugger_rounds` rounds, each followed by Verify) →
Documentation Writer (one call, only after the gate passes).

**Graph.** Every node is one step: one model call of the current role (with
its tools), or one harness step (Verify). A conditional edge routes on
``PState.stage``; a stopped attempt (any status but ``running``) ends the run.
So LangGraph's checkpointer saves the state after every model call, as B1's
campaign checkpoint does. With ``checkpoint_db`` the checkpointer is SQLite
(``langgraph-checkpoint-sqlite``), one thread per attempt.

**Resume.** The campaign resumes P exactly as it resumes B1: from its JSON
checkpoint (written by ``checkpoint`` after every step, the same state the
SQLite checkpointer holds), in a fresh container whose working tree is
restored from the snapshot. :func:`load_checkpoint` reads the same state back
from the SQLite database, so a run can also resume from LangGraph's own store.

**Parity with B1.** Same model, no temperature, the same sandbox, tools (v2),
patch rule, caps (60 calls across all roles, 60 min active time, the token
ceiling), quota, infrastructure and error rules, and graders. Role prompts are
B1's prompt per workflow step (:mod:`.prompts`).

**Context isolation.** Each role starts a fresh conversation; it receives
only the task prompt and the typed handoffs, rendered by the harness. Spans
are handed over directly, as code.

**Outcomes.** Gate passed → the Documentation Writer's call → ``submitted``
with the gated patch. Gate failed after the last Debugger round →
``abstained``. The Code Generator's first patch declared done is kept as
P-pre (``pre_patch``) and graded separately.

**Versions** (:data:`~.state.P_GRAPH_VERSIONS`). p-v1 ran the W3 P probe and
smoke and still replays them. p-v2 (DECISIONS, 2026-12-18, "P v2"; B1
unchanged) differs in four components:

1. **Explored spans.** An Explainer that runs out of calls hands over the code
   it viewed (most recent first, within the handoff limits), topped up to
   :data:`FORCED_SPANS` with the localisation tool's matches. p-v1 handed
   over the localisation tool's matches only. Either way the code is inline.
2. **Calls left.** The role's prompt shows its budget, and each turn's last
   tool result (or the reply to a turn without tools) shows the calls left.
3. **Narrowing.** At a third of the role's calls or fewer, its tools narrow
   (:func:`~.roles.narrowed_tools`).
4. **Budgets** :data:`~.state.P_BUDGETS` ``["p-v2"]``.

p-v3 (plan revision 5, section 6) keeps those and changes the reproduction test:

1. **No valid test, no submission.** P abstains with :data:`~.state.NO_VALID_TEST`.
   The Code Generator still runs, so P-pre is recorded and graded; the gate, the
   Debugger and the Documentation Writer do not.
2. **Validity.** The test must fail on base for the right reason
   (:func:`~.gate.base_failure_valid`).
3. **One review** (Test Generator → Test Reviewer → Code Generator), before any
   patch exists, from a fresh context that sees the issue and the test only. A
   revised test must be valid on base again, or there is no valid test. A
   reviewer that runs out of calls leaves the test as it was.
4. **The review is recorded** (:class:`~.state.TestReview`).
5. **Budgets** ``P_BUDGETS["p-v3"]``.
6. **P-pre on every scored ending.** If the Code Generator abstains, or a cap ends
   the attempt before P-pre is set, the current source diff is kept as P-pre,
   not declared done. p-v1 and p-v2 leave it unset there.

A test that the review rejects, or whose revision is not valid, is also taken out
of the working tree, so the Code Generator does not work towards it.
"""

from __future__ import annotations

import re
import shlex
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, TypedDict

from devagent.llm.errors import InfrastructureError, LLMError, QuotaExhausted
from devagent.llm.gateway import LLMGateway
from devagent.schemas import ConversationTurn, LLMResponse, ThinkingLevel, ToolResult
from devagent.swe.baseline import (
    OUTPUT_TOKEN_CAP,
    SWE_B1_NO_TOOL_V2,
    SWE_B1_TRUNCATED_V1,
    THINKING_LEVEL,
    Caps,
    ProviderEvent,
    active_clock,
    call_record,
    clock_corrections,
    infrastructure_reason,
    limiter_waited,
)
from devagent.swe.localise import localise
from devagent.swe.patch import (
    PATCH_RULE_VERSION,
    PatchExtraction,
    PatchExtractionError,
    extract_patch,
    restore_tree,
    snapshot_tree,
    untracked_files,
)
from devagent.swe.pipeline.gate import (
    PYTEST,
    RELATED_TIMEOUT_S,
    REPRO_TIMEOUT_S,
    by_file,
    outcomes,
    regressions,
    related_test_files,
    run_pytest,
    tail,
)
from devagent.swe.pipeline.prompts import build_role_prompt, role_prompt_fingerprints
from devagent.swe.pipeline.roles import (
    HANDOFF_MAX_LINES,
    HANDOFF_MAX_SPANS,
    HANDOFF_SPAN_MAX_LINES,
    ReviewArgs,
    RoleOutcome,
    RoleTools,
    check_base_failure,
    is_narrowed,
    narrowed_tools,
    render_handoff_spans,
    render_repro,
    render_test_for_review,
)
from devagent.swe.pipeline.state import (
    NO_VALID_TEST,
    P_BUDGETS,
    P_CONDITION,
    P_GRAPH_VERSION,
    P_GRAPH_VERSIONS,
    GateResult,
    HandoffSpanItem,
    PState,
    ReproTest,
    RoleBudgets,
    RoleRun,
    SpanHandoff,
    TestReview,
    TestVersion,
)
from devagent.swe.prompting import INTERFACE_RULE, INTERFACE_SHOWN, SWE_TASK_V2
from devagent.swe.sandbox import WORKDIR
from devagent.swe.tasks import SweTaskPublic
from devagent.swe.tools import TOOLS_VERSION, ToolBox, _ToolError
from devagent.utils.hashing import content_hash

__all__ = ["P_GRAPH_VERSION", "RECURSION_LIMIT", "load_checkpoint", "new_p_state", "run_p"]

#: Steps per run: at most 60 calls, the Verify steps and the routing around them.
RECURSION_LIMIT = 400
#: Spans the harness hands over when the Explainer runs out of calls (p-v2: at
#: least this many, the Explainer's viewed code first).
FORCED_SPANS = 5
#: p-v2: the most code, in estimated tokens, an exhausted Explainer's handoff
#: carries (owner, 18 Dec 2026). A voluntary handoff's 400 lines are about this.
EXPLORED_HANDOFF_MAX_TOKENS = 4_000
#: The estimate the rate limiter uses (``estimate_request_tokens``).
CHARS_PER_TOKEN = 4
#: The header of a successful ``view`` or ``view_symbol`` result (tools v2).
_VIEWED = re.compile(r"^(?P<path>[^\s:]+): lines (?P<start>\d+)-(?P<a>\d+)(?: and \d+-(?P<b>\d+))?")
_MUTATING = frozenset({"edit", "create", "run"})
_NEXT = {"explainer": "testgen", "testgen": "codegen", "codegen": "verify", "debugger": "verify"}
#: The versions that submit only with a valid, reviewed reproduction test.
_TEST_REQUIRED = frozenset({"p-v3"})
#: The versions that record P-pre however a scored attempt ends.
_PRE_ALWAYS = frozenset({"p-v3"})


class _GraphState(TypedDict):
    p: dict[str, Any]


@dataclass
class _Ctx:
    task: SweTaskPublic
    gateway: LLMGateway
    toolbox: ToolBox
    model_name: str
    clock: Callable[[], float]
    pytest: str
    dirty: bool = False


def p_prompt_record(patch_rule: str, version: str = P_GRAPH_VERSION) -> dict[str, Any]:
    """What a P record says about its prompts: the role prompts and what they derive from."""
    return {
        "roles": role_prompt_fingerprints(version),
        "derived_from": {"key": SWE_TASK_V2.key, "fingerprint": SWE_TASK_V2.fingerprint},
        "interface_shown": INTERFACE_SHOWN,
        "interface_rule": INTERFACE_RULE,
        "patch_rule_version": patch_rule,
        "graph_version": version,
    }


def new_p_state(
    task: SweTaskPublic,
    *,
    model_name: str,
    caps: Optional[Caps] = None,
    budgets: Optional[RoleBudgets] = None,
    patch_rule: str = PATCH_RULE_VERSION,
    tools_version: str = TOOLS_VERSION,
    version: str = P_GRAPH_VERSION,
    thinking_level: Optional[ThinkingLevel] = THINKING_LEVEL,
    max_output_tokens: Optional[int] = OUTPUT_TOKEN_CAP,
) -> PState:
    if version not in P_GRAPH_VERSIONS:
        raise ValueError(f"unknown P version {version!r}; known: {P_GRAPH_VERSIONS}")
    return PState(
        instance_id=task.instance_id,
        base_commit=task.base_commit,
        model_name=model_name,
        graph_version=version,
        prompt=p_prompt_record(patch_rule, version),
        no_tool_prompt={
            "no_tool": {"key": SWE_B1_NO_TOOL_V2.key, "fingerprint": SWE_B1_NO_TOOL_V2.fingerprint},
            "truncated": {
                "key": SWE_B1_TRUNCATED_V1.key,
                "fingerprint": SWE_B1_TRUNCATED_V1.fingerprint,
            },
        },
        caps=caps or Caps(),
        budgets=budgets or P_BUDGETS[version],
        patch_rule=patch_rule,
        tools_version=tools_version,
        thinking_level=thinking_level,
        max_output_tokens=max_output_tokens,
    )


def run_p(
    task: SweTaskPublic,
    *,
    gateway: LLMGateway,
    sandbox: Any,
    model_name: str,
    state: Optional[PState] = None,
    caps: Optional[Caps] = None,
    checkpoint: Callable[[PState], None] = lambda state: None,
    root: str = WORKDIR,
    clock: Callable[[], float] = active_clock,
    patch_rule: str = PATCH_RULE_VERSION,
    tools_version: str = TOOLS_VERSION,
    budgets: Optional[RoleBudgets] = None,
    checkpoint_db: Optional[Path] = None,
    thread_id: Optional[str] = None,
    pytest: str = PYTEST,
    version: str = P_GRAPH_VERSION,
    thinking_level: Optional[ThinkingLevel] = THINKING_LEVEL,
    max_output_tokens: Optional[int] = OUTPUT_TOKEN_CAP,
) -> PState:
    """Run (or resume) one P attempt in ``sandbox``, a freshly started container.

    Arguments as :func:`~devagent.swe.baseline.run_b1`; ``budgets`` are the
    per-role call budgets (default: the version's), ``checkpoint_db`` the
    SQLite file of LangGraph's checkpointer (``thread_id`` defaults to the task
    id), ``version`` P's version for a new attempt (a resumed one keeps its own).
    """
    if gateway.has_fallback:
        raise ValueError("P runs on one model; build the gateway with fallback=None")
    if type(task) is not SweTaskPublic:
        raise TypeError("run_p takes SweTaskPublic only: evaluation material must not reach it")
    if state is None:
        state = new_p_state(
            task, model_name=model_name, caps=caps, budgets=budgets, patch_rule=patch_rule,
            tools_version=tools_version, version=version, thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
        )  # fmt: skip
        state.preexisting = sorted(untracked_files(sandbox, root=root))
    else:
        if state.instance_id != task.instance_id or state.model_name != model_name:
            raise ValueError("the checkpoint belongs to a different task or model")
        if state.prompt != p_prompt_record(state.patch_rule, state.graph_version):
            raise ValueError("the prompts changed since the checkpoint; start a new attempt")
        if state.finished:
            return state
        restore_tree(sandbox, state.snapshot, root=root)
        state.resumes += 1
        state.status = "running"
        state.error = state.quota_limit = state.quota_resets_at = None
        state.infrastructure_reason = None

    toolbox = ToolBox(
        sandbox, task.base_commit, root=root, preexisting=frozenset(state.preexisting),
        clock=clock, patch_rule=state.patch_rule, version=state.tools_version,
    )  # fmt: skip
    ctx = _Ctx(task, gateway, toolbox, model_name, clock, pytest)
    holder: dict[str, PState] = {}

    def on_attempt_error(error: LLMError) -> None:
        current = holder.get("state")
        if current is not None:
            current.provider_events.append(
                ProviderEvent(
                    call_index=len(current.calls),
                    error_type=error.error_type,
                    status_code=error.status_code,
                )
            )
        if previous_sink is not None:
            previous_sink(error)

    previous_sink = gateway.attempt_sink
    gateway.attempt_sink = on_attempt_error
    conn: Optional[sqlite3.Connection] = None
    try:
        app, conn = _compile(ctx, checkpoint, holder, checkpoint_db)
        config = {
            "configurable": {"thread_id": thread_id or state.instance_id},
            "recursion_limit": RECURSION_LIMIT,
        }
        result = app.invoke({"p": state.model_dump(mode="json")}, config=config)
        return PState.model_validate(result["p"])
    finally:
        gateway.attempt_sink = previous_sink
        if conn is not None:
            conn.close()


def load_checkpoint(checkpoint_db: Path, thread_id: str) -> Optional[PState]:
    """The last state LangGraph's SQLite checkpointer saved for ``thread_id``."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    conn = sqlite3.connect(str(checkpoint_db), check_same_thread=False)
    try:
        saved = SqliteSaver(conn).get_tuple({"configurable": {"thread_id": thread_id}})
    finally:
        conn.close()
    if saved is None or "p" not in saved.checkpoint.get("channel_values", {}):
        return None
    return PState.model_validate(saved.checkpoint["channel_values"]["p"])


# ---------------------------------------------------------------------------
# The graph
# ---------------------------------------------------------------------------


def _compile(ctx: _Ctx, checkpoint, holder, checkpoint_db: Optional[Path]):
    from langgraph.graph import END, START, StateGraph

    steps: dict[str, Callable[[_Ctx, PState], None]] = {
        "explainer": _role_step,
        "testgen": _role_step,
        "test_review": _role_step,
        "codegen": _role_step,
        "debugger": _role_step,
        "verify": _verify,
        "docwriter": _doc,
    }
    graph = StateGraph(_GraphState)
    for name, step in steps.items():
        graph.add_node(name, _node(ctx, step, checkpoint, holder))
    targets = {name: name for name in steps}
    targets[END] = END

    def route(graph_state: _GraphState) -> str:
        p = graph_state["p"]
        if p["status"] != "running" or p["stage"] == "done":
            return END
        return p["stage"]

    graph.add_conditional_edges(START, route, targets)
    for name in steps:
        graph.add_conditional_edges(name, route, targets)
    if checkpoint_db is None:
        return graph.compile(), None
    from langgraph.checkpoint.sqlite import SqliteSaver

    Path(checkpoint_db).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(checkpoint_db), check_same_thread=False)
    return graph.compile(checkpointer=SqliteSaver(conn)), conn


def _node(ctx: _Ctx, step, checkpoint, holder):
    """One step, timed on the active clock, snapshotted if it changed the tree, checkpointed."""

    def node(graph_state: _GraphState) -> _GraphState:
        state = PState.model_validate(graph_state["p"])
        holder["state"] = state
        started = ctx.clock()
        before = clock_corrections(ctx.gateway, ctx.model_name)
        ctx.dirty = False
        try:
            step(ctx, state)
            if ctx.dirty and state.status in ("running", "quota_paused"):
                state.snapshot = snapshot_tree(
                    ctx.toolbox.sandbox, ctx.task.base_commit, root=ctx.toolbox.root,
                    preexisting=ctx.toolbox.preexisting,
                )  # fmt: skip
        except PatchExtractionError as error:
            state.status = "infrastructure"
            state.infrastructure_reason = "harness"
            state.error = f"{state.stage}: {error}"[:500]
        after = clock_corrections(ctx.gateway, ctx.model_name)
        waited, failed, cached = (now - then for now, then in zip(after, before))
        state.elapsed_s += max(0.0, ctx.clock() - started - waited - failed) + cached
        state.cached_call_s += cached
        state.limiter_wait_s += waited
        state.provider_failure_s += failed
        checkpoint(state)
        return {"p": state.model_dump(mode="json")}

    return node


# ---------------------------------------------------------------------------
# Role steps
# ---------------------------------------------------------------------------


def _role_step(ctx: _Ctx, s: PState) -> None:
    cap = s.cap_reached()
    if cap is not None:
        _cap(ctx, s, cap)
        return
    if s.current is None:
        _start_role(ctx, s, s.stage)
    run = s.current
    assert run is not None
    if run.calls >= run.budget:
        _out_of_calls(ctx, s, run)
        return
    _turn(ctx, s, run)


def _start_role(ctx: _Ctx, s: PState, role: str) -> None:
    round_ = 0
    if role == "debugger":
        s.debug_rounds += 1
        round_ = s.debug_rounds
    s.current = RoleRun(
        role=role, round=round_, budget=s.budgets.of(role), handoff_text=_handoffs(ctx, s, role)
    )


def _handoffs(ctx: _Ctx, s: PState, role: str) -> str:
    if role == "test_review":
        assert s.repro is not None
        return render_test_for_review(s.repro)
    parts = []
    if role != "explainer" and s.spans is not None:
        parts.append(render_handoff_spans(s.spans))
    if role in ("codegen", "debugger"):
        parts.append(render_repro(s.repro, required=s.graph_version in _TEST_REQUIRED))
    if role == "debugger":
        change = _source_patch(ctx).patch
        parts.append(f"<change>\n{tail(change, 20_000)}</change>\n")
        gate = s.gate_runs[-1]
        lines = [f'<check result="failed">\n{gate.reason}']
        if gate.repro_exit_code is not None:
            lines.append(f"Reproduction test output:\n{gate.repro_output}")
        if gate.regressions:
            lines.append("Tests that passed before the change and fail now:")
            lines += gate.regressions[:30]
        lines.append("</check>")
        parts.append("\n".join(lines) + "\n")
    return "".join(parts)


def _no_tool_reply(response: LLMResponse) -> str:
    if response.stop_reason == "max_tokens":
        return SWE_B1_TRUNCATED_V1.render()
    return SWE_B1_NO_TOOL_V2.render()


def _call(ctx: _Ctx, s: PState, role: str, prompt, specs, history) -> Optional[LLMResponse]:
    """One model call with B1's error rules; ``None`` when the attempt stopped."""
    request = ctx.gateway.build_request(
        prompt.user,
        system=prompt.system,
        temperature=None,
        thinking_level=s.thinking_level,
        max_tokens=s.max_output_tokens,
        tools=specs,
        history=history,
        model_name=ctx.model_name,
        metadata={"condition": P_CONDITION, "instance_id": ctx.task.instance_id, "role": role},
    )
    waited_before = limiter_waited(ctx.gateway, ctx.model_name)
    try:
        response = ctx.gateway.complete_request(request)
    except QuotaExhausted as error:
        s.status = "quota_paused"
        s.quota_limit = error.limit
        s.quota_resets_at = error.resets_at.isoformat() if error.resets_at else None
        return None
    except InfrastructureError as error:
        s.status = "infrastructure"
        s.infrastructure_reason = infrastructure_reason(error)
        s.error = f"{error.error_type}: {error.message}"[:500]
        return None
    except LLMError as error:
        s.status = "error"
        s.error = f"{error.error_type}: {error.message}"[:500]
        return None
    waited = limiter_waited(ctx.gateway, ctx.model_name) - waited_before
    s.calls.append(call_record(len(s.calls), response, request, waited))
    s.call_roles.append(role)
    return response


def _calls_note(role: str, left: int, budget: int) -> str:
    """p-v2: the calls left for the role's step, and its tools once they narrow."""
    note = f"Model calls left for your step: {left} of {budget}."
    if is_narrowed(left, budget):
        note += f" Your tools are now: {', '.join(narrowed_tools(role))}."
    return note


def _turn(ctx: _Ctx, s: PState, run: RoleRun) -> None:
    v2 = s.graph_version != "p-v1"
    handoffs = run.handoff_text
    narrowed = False
    if v2:
        narrowed = is_narrowed(run.budget - run.calls, run.budget)
        # The opening prompt is the same every turn: it shows the whole budget.
        handoffs += _calls_note(run.role, run.budget, run.budget) + "\n"
    tools = RoleTools(
        run.role, ctx.toolbox, ctx.task.problem_statement, ctx.clock, ctx.pytest,
        narrowed=narrowed, strict_test=s.graph_version in _TEST_REQUIRED,
    )  # fmt: skip
    prompt = build_role_prompt(run.role, ctx.task, handoffs, version=s.graph_version)
    response = _call(ctx, s, run.role, prompt, tools.specs(), run.history)
    if response is None:
        return
    run.calls += 1
    index = len(s.calls) - 1
    if response.parts is None:
        s.status = "error"
        s.error = "the response carried no provider parts to continue the conversation"
        return
    results: list[ToolResult] = []
    terminal: Optional[RoleOutcome] = None
    for call in response.tool_calls:
        outcome = tools.call(call.name, call.arguments)
        s.tools.append(outcome.record)
        s.tool_call_index.append(index)
        results.append(ToolResult(name=call.name, response=outcome.response, call_id=call.call_id))
        if call.name in _MUTATING:
            ctx.dirty = True
        if outcome.localised is not None:
            s.localised = outcome.localised
        if outcome.terminal is not None:
            terminal = outcome
            break
    note = None
    left = run.budget - run.calls
    if v2 and terminal is None and left > 0:
        note = _calls_note(run.role, left, run.budget)
    turn = response.as_turn()
    if results:
        if note is not None:
            last = results[-1]
            results[-1] = last.model_copy(
                update={"response": {**last.response, "calls_left": note}}
            )
        run.history += [turn, ConversationTurn(role="tool", tool_results=results)]
    else:
        run.no_tool_turns += 1
        s.no_tool_turns += 1
        reply = _no_tool_reply(response) + (f"\n\n{note}" if note is not None else "")
        run.history += [turn, ConversationTurn(role="user", text=reply)]
    if terminal is not None:
        _terminal(ctx, s, run, terminal)


def _terminal(ctx: _Ctx, s: PState, run: RoleRun, outcome: RoleOutcome) -> None:
    role = run.role
    if outcome.terminal == "abstain":
        if s.graph_version in _PRE_ALWAYS:  # only the Code Generator can abstain
            _set_pre_patch(s, _source_patch(ctx), declared=False)
            assert s.pre_patch_info is not None
            s.pre_patch_info["codegen_abstained"] = True
        run.status = "abstained"
        s.status = "abstained"
        s.abstain_reason = outcome.abstain_reason
        _finish_role(ctx, s, "done")
        return
    run.status = "handed_off"
    if role == "explainer":
        s.spans = outcome.spans
    elif role == "testgen":
        s.repro = outcome.repro
    elif role == "test_review":
        assert outcome.review is not None
        _apply_review(ctx, s, run, outcome.review)
    elif role == "codegen":
        _set_pre_patch(s, _source_patch(ctx), declared=True)
    _finish_role(ctx, s, _next_stage(s, role))


def _out_of_calls(ctx: _Ctx, s: PState, run: RoleRun) -> None:
    run.status = "out_of_calls"
    if run.role == "explainer":
        s.spans = (
            _forced_spans(ctx, s) if s.graph_version == "p-v1" else _explored_spans(ctx, s, run)
        )
    elif run.role == "test_review":
        assert s.repro is not None
        s.test_review = TestReview(
            outcome="out_of_calls", path=s.repro.path, original=_test_version(s.repro),
            calls=run.calls,
        )  # fmt: skip
    elif run.role == "codegen":
        _set_pre_patch(s, _source_patch(ctx), declared=False)
    _finish_role(ctx, s, _next_stage(s, run.role))


def _next_stage(s: PState, role: str) -> str:
    """The stage after ``role``; under p-v3 it also ends an attempt without a valid test."""
    if s.graph_version in _TEST_REQUIRED:
        if role == "testgen" and s.repro is not None:
            return "test_review"
        if role == "test_review":
            return "codegen"
        if role == "codegen" and s.repro is None:
            s.status = "abstained"
            s.abstain_reason = NO_VALID_TEST
            return "done"
    return _NEXT[role]


def _test_version(repro: ReproTest) -> TestVersion:
    return TestVersion(
        content=repro.content, sha256=content_hash(repro.content),
        base_exit_code=repro.base_exit_code, base_output=repro.base_output,
    )  # fmt: skip


def _apply_review(ctx: _Ctx, s: PState, run: RoleRun, review: ReviewArgs) -> None:
    """Keep, replace or drop the reproduction test, and record the review."""
    repro = s.repro
    assert repro is not None
    record: dict[str, Any] = {
        "verdict": review.verdict, "reason": review.reason, "path": repro.path,
        "original": _test_version(repro), "calls": run.calls,
    }  # fmt: skip
    if review.verdict == "keep":
        s.test_review = TestReview(outcome="kept", **record)
        return
    if review.verdict == "reject":
        s.test_review = TestReview(outcome="rejected", **record)
        _drop_test(ctx, s)
        return
    _write_test(ctx, repro.path, review.revised_test)
    accepted, why, result, output = check_base_failure(
        ctx.toolbox, repro.path, ctx.pytest, strict=True
    )
    revised = ReproTest(
        path=repro.path, content=review.revised_test, command=repro.command,
        base_exit_code=result.exit_code, base_output=output,
    )  # fmt: skip
    s.test_review = TestReview(
        outcome="revised" if accepted else "revision_invalid", problem=why or None,
        revised=_test_version(revised), **record,
    )  # fmt: skip
    if accepted:
        s.repro = revised
    else:
        _drop_test(ctx, s)


def _write_test(ctx: _Ctx, path: str, content: str) -> None:
    written = ctx.toolbox.sandbox.exec(
        f'cd {shlex.quote(ctx.toolbox.root)}\nmkdir -p "$(dirname {shlex.quote(path)})"\n'
        f"cat > {shlex.quote(path)}",
        timeout=60,
        activate=False,
        stdin=content.encode("utf-8"),
    )
    if not written.ok:
        raise PatchExtractionError(f"could not write the reproduction test: {written.stderr}")


def _drop_test(ctx: _Ctx, s: PState) -> None:
    """No valid test: forget it, and put its file back as it is in the base commit."""
    assert s.repro is not None
    path, base = shlex.quote(s.repro.path), shlex.quote(ctx.toolbox.base_commit)
    dropped = ctx.toolbox.sandbox.exec(
        f"cd {shlex.quote(ctx.toolbox.root)}\n"
        f"if git cat-file -e {base}:{path} 2>/dev/null; then git checkout {base} -- {path}; "
        f"else rm -f -- {path}; fi",
        timeout=60,
        activate=False,
    )
    if not dropped.ok:
        raise PatchExtractionError(f"could not remove the rejected test: {dropped.stderr}")
    s.repro = None


def _viewed(run: RoleRun) -> list[tuple[str, int, int]]:
    """The ranges the role's ``view`` and ``view_symbol`` calls showed, most recent first."""
    seen = []
    for turn in reversed(run.history):
        for result in reversed(turn.tool_results if turn.role == "tool" else []):
            if result.name not in ("view", "view_symbol"):
                continue
            match = _VIEWED.match(str(result.response.get("output", "")))
            if match:
                end = match["b"] or match["a"]
                seen.append((match["path"], int(match["start"]), int(end)))
    return seen


def _explored_spans(ctx: _Ctx, s: PState, run: RoleRun) -> SpanHandoff:
    """p-v2's forced handoff: the code the Explainer viewed, then the localisation tool's.

    Within the handoff's limits (:data:`~.roles.HANDOFF_MAX_SPANS` spans,
    :data:`~.roles.HANDOFF_SPAN_MAX_LINES` lines each,
    :data:`~.roles.HANDOFF_MAX_LINES` in all) and a token cap of
    :data:`EXPLORED_HANDOFF_MAX_TOKENS` on all the code handed over (estimated at
    4 characters a token, as the rate limiter estimates). A range overlapping
    one already taken is skipped; a span that only partly fits the token cap is
    cut to whole lines that fit. The localisation tool's matches fill up to
    :data:`FORCED_SPANS` spans, each only if it fits whole.
    """
    items: list[HandoffSpanItem] = []
    used = 0
    chars_left = EXPLORED_HANDOFF_MAX_TOKENS * CHARS_PER_TOKEN

    def overlaps(path: str, start: int, end: int) -> bool:
        return any(i.path == path and start <= i.end and i.start <= end for i in items)

    for path, start, end in _viewed(run):
        if len(items) >= HANDOFF_MAX_SPANS or used >= HANDOFF_MAX_LINES:
            break
        if overlaps(path, start, end):
            continue
        shown_end = min(
            end, start + HANDOFF_SPAN_MAX_LINES - 1, start + HANDOFF_MAX_LINES - used - 1
        )
        try:
            lines, _, _ = ctx.toolbox._numbered(ctx.toolbox._path(path), start, shown_end)
        except _ToolError:
            continue
        kept: list[str] = []
        size = 0
        for line in lines:
            if size + len(line) > chars_left:
                break
            kept.append(line)
            size += len(line)
        if not kept:
            if lines:
                break  # the token cap is reached
            continue
        shown_end = start + len(kept) - 1
        code = "".join(kept)
        if shown_end < end:
            code += f"[... lines {shown_end + 1}-{end} of this span not shown ...]\n"
        used += len(kept)
        chars_left -= size
        items.append(HandoffSpanItem(path=path, start=start, end=end, code=code))
    explored = len(items)
    if explored < FORCED_SPANS:
        for sp in _forced_spans(ctx, s).spans:
            if len(items) >= FORCED_SPANS:
                break
            size = sp.code.count("\n")
            fits = used + size <= HANDOFF_MAX_LINES and len(sp.code) <= chars_left
            if overlaps(sp.path, sp.start, sp.end) or not fits:
                continue
            used += size
            chars_left -= len(sp.code)
            items.append(sp)
    return SpanHandoff(spans=items, forced=True, explored=explored)


def _forced_spans(ctx: _Ctx, s: PState) -> SpanHandoff:
    if s.localised is None:
        try:
            spans, _ = localise(
                ctx.toolbox.sandbox, ctx.task.problem_statement, root=ctx.toolbox.root
            )
            s.localised = [{**sp.describe(), "code": sp.code} for sp in spans]
        except RuntimeError:
            s.localised = []
    items = [
        HandoffSpanItem(path=sp["path"], start=sp["start"], end=sp["end"], code=sp["code"])
        for sp in s.localised[:FORCED_SPANS]
    ]
    return SpanHandoff(spans=items, forced=True)


def _finish_role(ctx: _Ctx, s: PState, next_stage: str) -> None:
    run = s.current
    assert run is not None
    if run.role in ("explainer", "testgen", "test_review"):
        # Only the Code Generator and the Debugger change source files.
        run.reverted = _revert_source(ctx)
    s.finished_roles.append(run)
    s.current = None
    s.stage = next_stage  # type: ignore[assignment]
    ctx.dirty = True


def _source_patch(ctx: _Ctx) -> PatchExtraction:
    tb = ctx.toolbox
    return extract_patch(
        tb.sandbox, tb.base_commit, root=tb.root, preexisting=tb.preexisting, rule=tb.patch_rule
    )


def _apply(ctx: _Ctx, patch: str, *, reverse: bool) -> None:
    flag = " -R" if reverse else ""
    result = ctx.toolbox.sandbox.exec(
        f"cd {shlex.quote(ctx.toolbox.root)}\ngit apply{flag} --binary --whitespace=nowarn -\n",
        timeout=300,
        activate=False,
        stdin=patch.encode("utf-8"),
    )
    if not result.ok:
        raise PatchExtractionError(
            f"could not {'reverse-' if reverse else ''}apply the source patch "
            f"(exit {result.exit_code}): {result.stderr.strip()[-300:]}"
        )


def _revert_source(ctx: _Ctx) -> list[str]:
    patch = _source_patch(ctx)
    if patch.empty:
        return []
    _apply(ctx, patch.patch, reverse=True)
    return list(patch.files)


def _set_pre_patch(s: PState, patch: PatchExtraction, *, declared: bool) -> None:
    if s.pre_patch is not None:
        return
    s.pre_patch = patch.patch
    s.pre_patch_info = {**patch.describe(), "declared": declared}


def _set_patch(s: PState, patch: PatchExtraction) -> None:
    s.patch = patch.patch
    s.patch_info = patch.describe()


def _cap(ctx: _Ctx, s: PState, cap) -> None:
    """End at a cap, as B1 does: the current diff is extracted and graded."""
    s.cap_hit = cap
    patch = _source_patch(ctx)
    _set_patch(s, patch)
    if s.graph_version in _PRE_ALWAYS:
        _set_pre_patch(s, patch, declared=False)
    if s.current is not None:
        s.current.status = "out_of_calls"
        s.finished_roles.append(s.current)
        s.current = None
    s.status = "budget_exhausted"
    s.stage = "done"


# ---------------------------------------------------------------------------
# Verify and the Documentation Writer
# ---------------------------------------------------------------------------


def _verify(ctx: _Ctx, s: PState) -> None:
    after = "codegen" if s.debug_rounds == 0 else f"debugger-{s.debug_rounds}"
    gate = _gate(ctx, s, after)
    s.gate_runs.append(gate)
    ctx.dirty = True
    if gate.passed:
        _set_patch(s, _source_patch(ctx))
        s.stage = "docwriter"
    elif s.debug_rounds < s.budgets.debugger_rounds:
        s.stage = "debugger"
    else:
        s.status = "abstained"
        s.abstain_reason = (
            f"the gate failed after {s.debug_rounds} Debugger round(s): {gate.reason}"
        )[:500]
        s.stage = "done"


def _gate(ctx: _Ctx, s: PState, after: str) -> GateResult:
    tb = ctx.toolbox
    patch = _source_patch(ctx)
    if patch.empty:
        return GateResult(after=after, passed=False, reason="the change edits no source file")
    root = shlex.quote(tb.root)
    if s.repro is not None:
        restored = tb.sandbox.exec(
            f'cd {root}\nmkdir -p "$(dirname {shlex.quote(s.repro.path)})"\n'
            f"cat > {shlex.quote(s.repro.path)}",
            timeout=60,
            activate=False,
            stdin=s.repro.content.encode("utf-8"),
        )
        if not restored.ok:
            raise PatchExtractionError(
                f"could not restore the reproduction test: {restored.stderr}"
            )
    exclude = (s.repro.path,) if s.repro is not None else ()
    related = related_test_files(tb.sandbox, list(patch.files), root=tb.root, exclude=exclude)
    changed_tests = [f for f in related if f in set(patch.excluded)]
    if changed_tests:
        quoted = " ".join(shlex.quote(f) for f in changed_tests)
        reset = tb.sandbox.exec(
            f"cd {root}\ngit checkout {shlex.quote(tb.base_commit)} -- {quoted}",
            timeout=60,
            activate=False,
        )
        if not reset.ok:
            raise PatchExtractionError(f"could not restore related tests: {reset.stderr}")

    fresh = tuple(dict.fromkeys([*patch.files, *patch.excluded, *related, *exclude]))
    repro_result = None
    if s.repro is not None:
        repro_result = run_pytest(
            tb.sandbox, [s.repro.path], root=tb.root, pytest=ctx.pytest, timeout=REPRO_TIMEOUT_S,
            fresh=fresh,
        )  # fmt: skip
    patched: dict[str, str] = {}
    patched_timed_out = False
    if related:
        result = run_pytest(
            tb.sandbox, related, root=tb.root, pytest=ctx.pytest, timeout=RELATED_TIMEOUT_S,
            fresh=fresh,
        )  # fmt: skip
        patched, patched_timed_out = outcomes(result), result.timed_out
        missing = [f for f in related if f not in s.related_base]
        if missing:
            _apply(ctx, patch.patch, reverse=True)
            try:
                base = run_pytest(
                    tb.sandbox, missing, root=tb.root, pytest=ctx.pytest,
                    timeout=RELATED_TIMEOUT_S, fresh=fresh,
                )  # fmt: skip
            finally:
                _apply(ctx, patch.patch, reverse=False)
            s.related_base.update(by_file(outcomes(base), missing))
    base_outcomes = {t: st for f in related for t, st in s.related_base.get(f, {}).items()}
    regressed = regressions(base_outcomes, patched)

    reasons = []
    repro_ok = True
    if repro_result is not None:
        repro_ok = repro_result.exit_code == 0 and not repro_result.timed_out
        if not repro_ok:
            reasons.append(
                "the reproduction test still fails"
                + (
                    " (timed out)"
                    if repro_result.timed_out
                    else f" (exit {repro_result.exit_code})"
                )
            )
    if regressed:
        reasons.append(f"{len(regressed)} related test(s) that passed before now fail")
    if patched_timed_out:
        reasons.append("the related tests timed out")
    if s.repro is None:
        reasons.append("no reproduction test: only related tests were checked")
    passed = repro_ok and not regressed and not patched_timed_out
    return GateResult(
        after=after,
        passed=passed,
        repro_exit_code=repro_result.exit_code if repro_result is not None else None,
        repro_output=tail(repro_result.stdout + repro_result.stderr) if repro_result else "",
        related_files=related,
        regressions=regressed,
        related_timed_out=patched_timed_out,
        reason="; ".join(reasons) or "passed",
    )


def _doc(ctx: _Ctx, s: PState) -> None:
    """The Documentation Writer: one call, no tools; the summary is recorded, not graded."""
    if s.cap_reached() is None:
        summary = s.spans.summary if s.spans is not None and s.spans.summary else ""
        handoff = (f"Summary from the code analysis: {summary}\n" if summary else "") + (
            f"<change>\n{tail(s.patch or '', 20_000)}</change>\n"
        )
        prompt = build_role_prompt("docwriter", ctx.task, handoff, version=s.graph_version)
        response = _call(ctx, s, "docwriter", prompt, [], [])
        if response is None:
            return
        s.doc_summary = (response.text or "")[:4000]
        s.finished_roles.append(
            RoleRun(role="docwriter", budget=s.budgets.docwriter, handoff_text=handoff, calls=1,
                    status="handed_off")
        )  # fmt: skip
    s.status = "submitted"
    s.stage = "done"
