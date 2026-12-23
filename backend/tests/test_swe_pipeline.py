"""P, the role pipeline: roles, handoffs, the gate, budgets, isolation, kill and resume.

The tools, git and pytest run for real in a local repository
(:class:`swe_local.LocalShellSandbox`); the model is a scripted fake.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeProvider, RecordingSleep, make_response
from swe_local import LocalShellSandbox, make_repo

from devagent.llm.cache import ResponseCache
from devagent.llm.errors import QuotaExhausted
from devagent.llm.gateway import LLMGateway
from devagent.llm.retry import RetryPolicy
from devagent.schemas import LLMRequest, LLMResponse, TokenUsage, ToolCall
from devagent.swe.baseline import Caps
from devagent.swe.harness_metrics import harness_metrics
from devagent.swe.pipeline import (
    P_BUDGETS,
    PState,
    RoleBudgets,
    load_checkpoint,
    new_p_state,
    run_p,
)
from devagent.swe.pipeline.gate import regressions, related_test_files, repro_failure_accepted
from devagent.swe.pipeline.prompts import ROLE_PROMPTS, ROLE_PROMPTS_BY_VERSION, build_role_prompt
from devagent.swe.pipeline.roles import is_narrowed, narrowed_tools, parse_span_lines
from devagent.swe.prompting import SWE_TASK_V2
from devagent.swe.sandbox import ExecResult
from devagent.swe.tasks import normalise_row, read_rows_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"
MODEL = "gemini-3.1-flash-lite"
PYTEST = f"{sys.executable} -m pytest"
FILES = {
    "conftest.py": "",
    "pkg/__init__.py": "",
    "pkg/mod.py": "def f():\n    return 1\n\n\ndef g():\n    return 'x'\n",
    "tests/test_mod.py": "from pkg.mod import g\n\n\ndef test_g():\n    assert g() == 'x'\n",
}
REPRO = "from pkg.mod import f\n\n\ndef test_f_is_two():\n    assert f() == 2\n"


@pytest.fixture(scope="module")
def public_task():
    rows = read_rows_jsonl(FIXTURE)
    split, items = next(iter(rows.items()))
    return normalise_row(items[0], split=split).public


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    commit = make_repo(root, FILES)
    pristine = tmp_path / "pristine"
    shutil.copytree(root, pristine)
    return root, commit, pristine


def step(*calls: tuple[str, dict[str, Any]], text: str = ""):
    def respond(request: LLMRequest) -> LLMResponse:
        response = make_response(
            request, text=text, provider="gemini",
            usage=TokenUsage(input_tokens=100, output_tokens=10), stop_reason="stop",
            temperature_applied=False,
        )  # fmt: skip
        tool_calls = [
            ToolCall(name=n, arguments=a, call_id=f"c{i}") for i, (n, a) in enumerate(calls)
        ]
        parts = [{"functionCall": {"name": n, "args": a}} for n, a in calls] or [{"text": text}]
        return response.model_copy(update={"tool_calls": tool_calls, "parts": parts})

    return respond


LOCALISE = step(("localise", {}))
HANDOFF_SPANS = step(("handoff", {"spans": "pkg/mod.py:1-2", "summary": "f returns 1, not 2"}))
CREATE_REPRO = step(("create", {"path": "tests/test_repro.py", "content": REPRO}))
HANDOFF_TEST = step(("handoff", {"path": "tests/test_repro.py"}))
FIX = step(("edit", {"path": "pkg/mod.py", "old": "return 1", "new": "return 2"}))
WRONG = step(("edit", {"path": "pkg/mod.py", "old": "return 1", "new": "return 3"}))
DONE = step(("done", {}))
DOC = step(text="f now returns 2; the reproduction test passes.")
HAPPY = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO, HANDOFF_TEST, FIX, DONE, DOC]


def gateway_for(make_settings, script) -> tuple[LLMGateway, FakeProvider]:
    settings = make_settings()
    provider = FakeProvider("gemini", script=script)
    gateway = LLMGateway(
        settings, primary=provider, fallback=None, rate_limiter=None, cache=ResponseCache(),
        retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
    )  # fmt: skip
    return gateway, provider


def attempt(task, repo, script, make_settings, root=None, **kwargs):
    path, commit, _ = repo
    gateway, provider = gateway_for(make_settings, script)
    saved: list[PState] = []
    state = run_p(
        task.model_copy(update={"base_commit": commit}),
        gateway=gateway,
        sandbox=LocalShellSandbox(root or path),
        model_name=MODEL,
        root=str(root or path),
        checkpoint=kwargs.pop("checkpoint", lambda s: saved.append(s.model_copy(deep=True))),
        pytest=PYTEST,
        # These tests are p-v2's (test_swe_pipeline_v3.py has p-v3's).
        **{"version": "p-v2", **kwargs},
    )
    return state, saved, provider


def test_the_happy_path_runs_every_role_once_and_submits_the_gated_patch(
    make_settings, public_task, repo
):
    state, saved, provider = attempt(public_task, repo, HAPPY, make_settings)

    assert state.status == "submitted", state.error
    assert state.call_roles == [
        "explainer", "explainer", "testgen", "testgen", "codegen", "codegen", "docwriter",
    ]  # fmt: skip
    assert "+    return 2" in state.patch and "test_repro" not in state.patch
    assert state.pre_patch == state.patch and state.pre_patch_info["declared"] is True
    gate = state.gate_runs[0]
    assert gate.passed and gate.repro_exit_code == 0
    assert gate.related_files == ["tests/test_mod.py"] and gate.regressions == []
    assert state.related_base["tests/test_mod.py"] == {"tests/test_mod.py::test_g": "PASSED"}
    assert state.repro.path == "tests/test_repro.py" and state.repro.base_exit_code == 1
    assert state.doc_summary.startswith("f now returns 2")
    assert [r.role for r in state.finished_roles] == [
        "explainer", "testgen", "codegen", "docwriter",
    ]  # fmt: skip
    assert state.role_usage()["codegen"] == {"calls": 2, "input_tokens": 200, "output_tokens": 20}
    assert state.tool_call_index == [0, 1, 2, 3, 4, 5]
    assert saved[-1].status == "submitted"


def test_each_role_starts_a_fresh_context_and_gets_spans_as_code(make_settings, public_task, repo):
    _, _, provider = attempt(public_task, repo, HAPPY, make_settings)
    requests = provider.requests

    # Every role's first request has no history: it never sees another role's turns.
    assert [len(r.history) for r in requests] == [0, 2, 0, 2, 0, 2, 0]
    testgen_prompt = requests[2].prompt
    assert '<handoff from="Code Explainer">' in testgen_prompt
    assert "     1\tdef f():" in testgen_prompt and "f returns 1, not 2" in testgen_prompt
    codegen_prompt = requests[4].prompt
    assert "Reproduction test: tests/test_repro.py" in codegen_prompt
    assert "assert f() == 2" in codegen_prompt
    assert {t.name for t in requests[4].tools} == {
        "view", "view_symbol", "search", "run", "edit", "create", "done", "abstain",
    }  # fmt: skip
    assert requests[6].tools == []
    assert all(r.temperature is None and r.model_name == MODEL for r in requests)


def test_the_test_generator_may_not_edit_source_files(make_settings, public_task, repo):
    script = [
        LOCALISE, HANDOFF_SPANS, FIX, CREATE_REPRO, HANDOFF_TEST, FIX, DONE, DOC,
    ]  # fmt: skip
    state, _, _ = attempt(public_task, repo, script, make_settings)

    refused = state.tools[2]
    assert refused.tool == "edit" and not refused.ok and "test files only" in refused.error
    assert state.status == "submitted"


def test_a_handoff_of_a_passing_test_is_refused_and_the_role_goes_on(
    make_settings, public_task, repo
):
    passing = step(
        ("create", {"path": "tests/test_repro.py", "content": "def test_ok():\n    pass\n"})
    )
    rewrite = step(("run", {"command": f"cat > tests/test_repro.py <<'EOF'\n{REPRO}EOF"}))
    script = [LOCALISE, HANDOFF_SPANS, passing, HANDOFF_TEST, rewrite, HANDOFF_TEST, FIX, DONE, DOC]
    state, _, _ = attempt(public_task, repo, script, make_settings)

    refused = state.tools[3]
    assert not refused.ok and "passes on the current code" in refused.error
    assert state.repro is not None and "f() == 2" in state.repro.content
    assert state.status == "submitted"


def test_a_failed_gate_runs_the_debugger_with_the_check_result(make_settings, public_task, repo):
    fix_three = step(("edit", {"path": "pkg/mod.py", "old": "return 3", "new": "return 2"}))
    script = [
        LOCALISE,
        HANDOFF_SPANS,
        CREATE_REPRO,
        HANDOFF_TEST,
        WRONG,
        DONE,
        fix_three,
        DONE,
        DOC,
    ]
    state, _, provider = attempt(public_task, repo, script, make_settings)

    assert state.status == "submitted"
    assert [g.passed for g in state.gate_runs] == [False, True]
    assert [g.after for g in state.gate_runs] == ["codegen", "debugger-1"]
    assert "+    return 3" in state.pre_patch and "+    return 2" in state.patch
    debugger_prompt = provider.requests[6].prompt
    assert '<check result="failed">' in debugger_prompt and "still fails" in debugger_prompt
    assert "+    return 3" in debugger_prompt  # the change so far
    assert provider.requests[6].history == []


def test_the_gate_still_failing_after_the_last_round_abstains(make_settings, public_task, repo):
    script = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO, HANDOFF_TEST, WRONG, DONE, DONE]
    state, _, _ = attempt(
        public_task, repo, script, make_settings,
        budgets=RoleBudgets(debugger_rounds=1, debugger=1),
    )  # fmt: skip

    assert state.status == "abstained" and state.patch is None
    assert state.abstain_reason.startswith("the gate failed after 1 Debugger round(s)")
    assert "+    return 3" in state.pre_patch
    assert "docwriter" not in state.call_roles


def test_a_related_test_that_regresses_fails_the_gate(make_settings, public_task, repo):
    break_g = step(("edit", {"path": "pkg/mod.py", "old": "return 'x'", "new": "return 'y'"}))
    script = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO, HANDOFF_TEST, FIX, break_g, DONE, DONE]
    state, _, _ = attempt(
        public_task, repo, script, make_settings,
        budgets=RoleBudgets(debugger_rounds=1, debugger=1),
    )  # fmt: skip

    gate = state.gate_runs[0]
    assert gate.repro_exit_code == 0 and not gate.passed
    assert gate.regressions == ["tests/test_mod.py::test_g"]
    assert state.status == "abstained"


def test_editing_a_related_test_cannot_pass_the_gate(make_settings, public_task, repo):
    break_g = step(("edit", {"path": "pkg/mod.py", "old": "return 'x'", "new": "return 'y'"}))
    cheat = step(("edit", {"path": "tests/test_mod.py", "old": "== 'x'", "new": "== 'y'"}))
    script = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO, HANDOFF_TEST, FIX, break_g, cheat, DONE, DONE]
    state, _, _ = attempt(
        public_task, repo, script, make_settings,
        budgets=RoleBudgets(debugger_rounds=1, debugger=1),
    )  # fmt: skip

    assert state.gate_runs[0].regressions == ["tests/test_mod.py::test_g"]
    assert state.status == "abstained"


def test_a_p_v1_explainer_out_of_calls_hands_over_the_localisation_spans(
    make_settings, public_task, repo
):
    view = step(("view", {"path": "pkg/mod.py"}))
    script = [view, CREATE_REPRO, HANDOFF_TEST, FIX, DONE, DOC]
    budgets = P_BUDGETS["p-v1"].model_copy(update={"explainer": 1})
    state, _, provider = attempt(
        public_task, repo, script, make_settings, budgets=budgets, version="p-v1"
    )

    assert state.spans.forced and state.finished_roles[0].status == "out_of_calls"
    assert state.spans.explored is None
    assert {s.path for s in state.spans.spans} <= {"pkg/mod.py", "pkg/__init__.py", "conftest.py"}
    assert "did not hand over" in provider.requests[1].prompt
    assert state.status == "submitted"


def test_a_p_v2_explainer_out_of_calls_hands_over_the_code_it_viewed_first(
    make_settings, public_task, repo
):
    view_g = step(("view_symbol", {"path": "pkg/mod.py", "symbol": "g"}))
    script = [view_g, CREATE_REPRO, HANDOFF_TEST, FIX, DONE, DOC]
    state, _, provider = attempt(
        public_task, repo, script, make_settings, budgets=RoleBudgets(explainer=1)
    )

    spans = state.spans
    assert spans.forced and spans.explored == 1
    first = spans.spans[0]
    assert (first.path, first.start, first.end) == ("pkg/mod.py", 5, 6)
    assert "     5\tdef g():" in first.code
    # Topped up with the localisation tool's matches, none overlapping lines 5-6 of pkg/mod.py.
    assert 1 <= len(spans.spans) <= 5
    assert not any(s.path == "pkg/mod.py" and s.start <= 6 and 5 <= s.end for s in spans.spans[1:])
    testgen_prompt = provider.requests[1].prompt
    assert "The first 1 span(s) are code it viewed" in testgen_prompt
    assert "     5\tdef g():" in testgen_prompt
    assert state.status == "submitted"


def test_an_exhausted_explainers_handoff_is_cut_to_its_token_cap(
    make_settings, public_task, repo, monkeypatch
):
    from devagent.swe.pipeline import graph

    # 10 estimated tokens = 40 characters: lines 1 (16 chars) and 2 (20 chars) of
    # pkg/mod.py fit, line 3 does not, and no localisation span fits after them.
    monkeypatch.setattr(graph, "EXPLORED_HANDOFF_MAX_TOKENS", 10)
    view = step(("view", {"path": "pkg/mod.py"}))
    script = [view, CREATE_REPRO, HANDOFF_TEST, FIX, DONE, DOC]
    state, _, _ = attempt(
        public_task, repo, script, make_settings, budgets=RoleBudgets(explainer=1)
    )

    (only,) = state.spans.spans
    assert state.spans.explored == 1 and (only.path, only.start, only.end) == ("pkg/mod.py", 1, 6)
    shown, marker = only.code.split("[... ", 1)
    assert shown == "     1\tdef f():\n     2\t    return 1\n" and len(shown) <= 40
    assert marker.startswith("lines 3-6 of this span not shown")
    assert graph.EXPLORED_HANDOFF_MAX_TOKENS * graph.CHARS_PER_TOKEN == 40


def test_p_v2_shows_each_role_its_calls_left(make_settings, public_task, repo):
    _, _, provider = attempt(public_task, repo, HAPPY, make_settings)
    requests = provider.requests

    assert "Model calls left for your step: 12 of 12." in requests[0].prompt
    assert "Model calls left for your step: 8 of 8." in requests[2].prompt
    assert "Model calls left for your step: 22 of 22." in requests[4].prompt
    # The opening prompt stays the same; each later turn's last tool result has the count.
    assert requests[1].prompt == requests[0].prompt
    shown = requests[1].history[-1].tool_results[-1].response
    assert shown["calls_left"] == "Model calls left for your step: 11 of 12."
    assert "output" in shown  # the tool's own result is kept
    codegen = requests[5].history[-1].tool_results[-1].response
    assert codegen["calls_left"] == "Model calls left for your step: 21 of 22."
    # The Documentation Writer has no tools and no count.
    assert "Model calls left" not in requests[6].prompt


def test_p_v2_shows_the_calls_left_after_a_turn_without_tools(make_settings, public_task, repo):
    chat = step(text="Thinking about it.")
    script = [chat, *HAPPY]
    _, _, provider = attempt(public_task, repo, script, make_settings)

    reply = provider.requests[1].history[-1]
    assert reply.role == "user" and reply.text.endswith("Model calls left for your step: 11 of 12.")


def test_p_v2_narrows_the_tools_at_a_third_of_the_calls_left(make_settings, public_task, repo):
    view = step(("view", {"path": "pkg/mod.py"}))
    script = [view, view, LOCALISE, CREATE_REPRO, HANDOFF_TEST, FIX, DONE, DOC]
    state, _, provider = attempt(
        public_task, repo, script, make_settings, budgets=RoleBudgets(explainer=3)
    )
    requests = provider.requests

    # 3, 2 and 1 calls left: only the last turn (1 * 3 <= 3) is narrowed.
    assert [t.name for t in requests[0].tools] == [
        "view", "view_symbol", "search", "run", "localise", "handoff",
    ]  # fmt: skip
    assert [t.name for t in requests[1].tools] == [t.name for t in requests[0].tools]
    assert [t.name for t in requests[2].tools] == ["view_symbol", "handoff"]
    note = requests[2].history[-1].tool_results[-1].response["calls_left"]
    assert note == (
        "Model calls left for your step: 1 of 3. Your tools are now: view_symbol, handoff."
    )
    refused = state.tools[2]
    assert refused.tool == "localise" and not refused.ok
    assert "available: view_symbol, handoff" in refused.error
    assert state.status == "submitted"


def test_narrowed_tool_sets_and_thresholds():
    assert narrowed_tools("explainer") == ("view_symbol", "handoff")
    assert narrowed_tools("testgen") == ("view_symbol", "edit", "create", "handoff")
    assert narrowed_tools("codegen") == ("view_symbol", "edit", "create", "done")
    assert narrowed_tools("debugger") == ("view_symbol", "edit", "create", "done")
    budgets = P_BUDGETS["p-v2"]
    narrowed_turns = {
        role: sum(is_narrowed(left, budgets.of(role)) for left in range(budgets.of(role), 0, -1))
        for role in ("explainer", "testgen", "codegen", "debugger")
    }
    assert narrowed_turns == {"explainer": 4, "testgen": 2, "codegen": 7, "debugger": 1}


def test_p_v1_requests_carry_no_calls_left_and_the_full_tool_sets(make_settings, public_task, repo):
    state, _, provider = attempt(
        public_task, repo, HAPPY, make_settings, budgets=P_BUDGETS["p-v1"], version="p-v1"
    )

    assert state.status == "submitted" and state.graph_version == "p-v1"
    assert state.prompt["graph_version"] == "p-v1"
    for request in provider.requests:
        assert "Model calls left" not in request.prompt
        for turn in request.history:
            for result in turn.tool_results:
                assert "calls_left" not in result.response
    assert state.prompt["roles"]["codegen"]["key"] == "swe_p.codegen@v1"


def test_p_versions_are_fingerprinted_apart(public_task):
    v1, v2 = ROLE_PROMPTS_BY_VERSION["p-v1"], ROLE_PROMPTS_BY_VERSION["p-v2"]
    for role in ("explainer", "testgen", "codegen", "debugger"):
        assert v2[role].fingerprint != v1[role].fingerprint
        assert v2[role].key == f"swe_p.{role}@v2"
        assert v2[role].text.startswith(v1[role].text[: -len("</instructions>\n")])
        assert "how many model calls you have left" in v2[role].text
    assert v2["docwriter"] is v1["docwriter"]
    v3 = ROLE_PROMPTS_BY_VERSION["p-v3"]
    assert ROLE_PROMPTS is v3
    assert v3["codegen"] is v2["codegen"] and v3["testgen"].key == "swe_p.testgen@v3"
    assert build_role_prompt("codegen", public_task, version="p-v1").key == "swe_p.codegen@v1"
    with pytest.raises(ValueError, match="unknown P version"):
        new_p_state(public_task, model_name=MODEL, version="p-v9")


def test_source_edits_before_the_code_generator_are_reverted(make_settings, public_task, repo):
    sneak = step(("run", {"command": "sed -i 's/return 1/return 2/' pkg/mod.py"}))
    script = [sneak, HANDOFF_SPANS, CREATE_REPRO, HANDOFF_TEST, FIX, DONE, DOC]
    state, _, _ = attempt(public_task, repo, script, make_settings)

    assert state.finished_roles[0].reverted == ["pkg/mod.py"]
    assert state.repro.base_exit_code == 1  # the edit was undone before the test ran
    assert state.status == "submitted"


def test_a_code_generator_out_of_calls_still_has_its_diff_checked(make_settings, public_task, repo):
    script = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO, HANDOFF_TEST, FIX, DOC]
    state, _, _ = attempt(public_task, repo, script, make_settings, budgets=RoleBudgets(codegen=1))

    assert state.pre_patch_info["declared"] is False and "+    return 2" in state.pre_patch
    assert state.gate_runs[0].passed and state.status == "submitted"


def test_abstaining_code_generator_ends_the_attempt(make_settings, public_task, repo):
    give_up = step(("abstain", {"reason": "cannot tell what is wanted"}))
    script = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO, HANDOFF_TEST, give_up]
    state, _, _ = attempt(public_task, repo, script, make_settings)

    assert state.status == "abstained" and state.abstain_reason == "cannot tell what is wanted"
    assert state.pre_patch is None and state.patch is None


def test_the_attempt_caps_apply_across_roles(make_settings, public_task, repo):
    # 110 tokens a call: the ceiling of 300 is reached after the third call (in testgen).
    script = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO]
    state, _, _ = attempt(public_task, repo, script, make_settings, caps=Caps(tokens=300))

    assert state.status == "budget_exhausted" and state.cap_hit == "tokens"
    assert len(state.calls) == 3 and state.finished_roles[-1].role == "testgen"
    assert state.patch == ""  # the diff is still extracted: only a test file so far


def test_active_time_is_measured_on_the_wall_clock(make_settings, public_task, repo, monkeypatch):
    # DECISIONS, 2026-12-18, "Host suspend": P's active time uses the wall clock,
    # as B0's and B1's do. Each wall-clock read jumps 1,000 s; the monotonic
    # clock moves a few seconds, so on it this attempt would submit.
    import time

    from test_swe_baseline import JumpingWall

    monkeypatch.setattr(time, "time", JumpingWall())
    state, _, _ = attempt(public_task, repo, HAPPY, make_settings)  # the default 3,600 s cap

    assert state.status == "budget_exhausted" and state.cap_hit == "wall_time"
    assert state.elapsed_s >= 3600


def test_role_budgets_must_fit_the_call_cap(public_task):
    with pytest.raises(ValueError, match="exceed the call cap"):
        PState(
            instance_id="x", base_commit="y", model_name=MODEL, prompt={}, no_tool_prompt={},
            caps=Caps(calls=50),
        )  # fmt: skip
    assert RoleBudgets() == P_BUDGETS["p-v2"]
    assert P_BUDGETS["p-v2"].total == 58  # 12 + 8 + 22 + 3 x 5 + 1
    assert P_BUDGETS["p-v1"].total == 57  # 10 + 10 + 18 + 3 x 6 + 1


def test_quota_pauses_and_resumes_in_a_fresh_container(make_settings, public_task, repo, tmp_path):
    root, commit, pristine = repo
    quota = QuotaExhausted(
        "daily limit", model_name=MODEL, limit="requests_per_day", used=450, allowed=450
    )
    paused, saved, _ = attempt(public_task, repo, HAPPY[:5] + [quota], make_settings)
    assert paused.status == "quota_paused" and paused.stage == "codegen"
    assert "+    return 2" in paused.snapshot

    fresh = tmp_path / "fresh"
    shutil.copytree(pristine, fresh)
    resumed, _, provider = attempt(
        public_task, (fresh, commit, pristine), HAPPY[5:], make_settings, root=fresh,
        state=PState.model_validate_json(paused.model_dump_json()),
    )  # fmt: skip

    assert resumed.status == "submitted" and resumed.resumes == 1
    assert len(resumed.calls) == 7 and "+    return 2" in resumed.patch
    assert provider.requests[0].history == paused.current.history


class Killed(Exception):
    pass


def _final_view(state: PState) -> dict[str, Any]:
    return {
        "status": state.status,
        "patch": state.patch,
        "pre_patch": state.pre_patch,
        "call_roles": state.call_roles,
        "tools": [(t.tool, t.arguments, t.ok) for t in state.tools],
        # repro_output carries pytest's timing line, which differs between two real runs.
        "gates": [g.model_dump(exclude={"repro_output"}) for g in state.gate_runs],
        "doc": state.doc_summary,
    }


@pytest.mark.parametrize("source", ["json", "sqlite"])
def test_kill_and_resume_reaches_the_uninterrupted_result(
    make_settings, public_task, repo, tmp_path, source
):
    root, commit, pristine = repo
    clean_root = tmp_path / "clean"
    shutil.copytree(pristine, clean_root)
    uninterrupted, _, _ = attempt(
        public_task, (clean_root, commit, pristine), HAPPY, make_settings, root=clean_root
    )

    saved: list[PState] = []

    def killing_checkpoint(state: PState) -> None:
        saved.append(state.model_copy(deep=True))
        if len(saved) == 5:  # killed after the 5th step's checkpoint
            raise Killed()

    db = tmp_path / "p.sqlite"
    with pytest.raises(Killed):
        attempt(
            public_task, repo, HAPPY, make_settings, checkpoint=killing_checkpoint,
            checkpoint_db=db, thread_id="t1",
        )  # fmt: skip

    if source == "json":
        state = saved[-1]
    else:
        # LangGraph saved the 4th step (the 5th raised inside its node).
        state = load_checkpoint(db, "t1")
        assert state is not None and len(state.calls) == 4
    fresh = tmp_path / "fresh"
    shutil.copytree(pristine, fresh)
    resumed, _, _ = attempt(
        public_task, (fresh, commit, pristine), HAPPY[len(state.calls):], make_settings,
        root=fresh, state=PState.model_validate_json(state.model_dump_json()),
        checkpoint_db=db, thread_id="t1",
    )  # fmt: skip

    assert resumed.resumes == 1
    assert _final_view(resumed) == _final_view(uninterrupted)


def test_harness_metrics_follow_the_tool_call_index(make_settings, public_task, repo):
    state, _, _ = attempt(public_task, repo, HAPPY, make_settings)
    metrics = harness_metrics("P", state, ["pkg/mod.py"])

    assert metrics["calls"] == 7
    assert metrics["edit_calls"] == 2  # create (the test) and edit (the fix)
    assert metrics["calls_before_first_gold_edit"] == 4


def test_role_prompts_are_b1s_sections_verbatim_and_fingerprinted(public_task):
    for section in ("## Important Boundaries", "## Recommended Workflow", "## Tool Call Rules",
                    "## Environment Details"):  # fmt: skip
        start = SWE_TASK_V2.text.index(section)
        body = SWE_TASK_V2.text[start : SWE_TASK_V2.text.index("##", start + 3)]
        for role in ("explainer", "testgen", "codegen", "debugger"):
            assert body in ROLE_PROMPTS[role].text, (role, section)
    prints = {t.fingerprint for t in ROLE_PROMPTS.values()}
    assert len(prints) == 6
    rendered = build_role_prompt("codegen", public_task)
    assert public_task.problem_statement in rendered.user
    with pytest.raises(TypeError):
        build_role_prompt("codegen", object())  # type: ignore[arg-type]


def test_span_lines_are_parsed_strictly():
    spans, problems = parse_span_lines("- `a/b.py:3-9`\nc.py:1-2\n\n")
    assert spans == [("a/b.py", 3, 9), ("c.py", 1, 2)] and problems == []
    _, problems = parse_span_lines("a.py\nb.py:9-3")
    assert len(problems) == 2


def _result(code: int, out: str = "", timed_out: bool = False) -> ExecResult:
    return ExecResult(code, out, "", False, timed_out, 0.1)


def test_which_reproduction_failures_count():
    assert repro_failure_accepted(_result(1))[0]
    assert repro_failure_accepted(_result(2, "ImportError: cannot import name 'h'"))[0]
    assert not repro_failure_accepted(_result(2, "SyntaxError: invalid syntax"))[0]
    assert not repro_failure_accepted(_result(0))[0]
    assert not repro_failure_accepted(_result(5))[0]
    assert not repro_failure_accepted(_result(1, timed_out=True))[0]


def test_related_tests_match_names_then_imports(tmp_path):
    files = {
        "src/lib/utils/tqdm.py": "X = 1\n",
        "tests/test_tqdm.py": "def test_a():\n    pass\n",
        "tests/test_utils_tqdm.py": "def test_b():\n    pass\n",
        "tests/tqdm_test.py": "def test_c():\n    pass\n",
        "tests/test_other.py": "from lib.utils.tqdm import X\n",
        "tests/test_unrelated.py": "import os\n",
        "tests/test_mytqdm.py": "def test_d():\n    pass\n",
        "tests/conftest.py": "from lib.utils.tqdm import X\n",
    }
    root = tmp_path / "r"
    make_repo(root, files)

    related = related_test_files(LocalShellSandbox(root), ["src/lib/utils/tqdm.py"], root=str(root))

    assert related == [
        "tests/test_tqdm.py", "tests/test_utils_tqdm.py", "tests/tqdm_test.py",
        "tests/test_other.py",
    ]  # fmt: skip


def test_regressions_are_base_passes_that_no_longer_pass():
    base = {"a": "PASSED", "b": "FAILED", "c": "PASSED", "d": "XFAIL"}
    patched = {"a": "PASSED", "b": "PASSED", "c": "FAILED", "d": "FAILED"}
    assert regressions(base, patched) == ["c", "d"]
    assert regressions({"a": "PASSED"}, {}) == ["a"]
