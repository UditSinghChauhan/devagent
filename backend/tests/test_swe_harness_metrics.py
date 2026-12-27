"""W3: per-call actions and the grading-time harness metrics, for every condition."""

from __future__ import annotations

import pytest

from devagent.swe.harness_metrics import (
    attempt_actions,
    classify_command,
    first_call,
    harness_metrics,
)
from devagent.swe.metrics import harness_summary


def _tool(name, **args):
    return {"tool": name, "arguments": args}


def _b1_like_state():
    return {
        "calls": [
            {"tool_calls": ["localise"]},
            {"tool_calls": ["view_symbol", "view"]},
            {"tool_calls": ["run"]},
            {"tool_calls": ["edit"]},
            {"tool_calls": []},  # a no-tool turn is still a call
            {"tool_calls": ["handoff"]},
        ],
        "tools": [
            _tool("localise"),
            _tool("view_symbol", path="pkg/gold.py", symbol="f"),
            _tool("view", path="pkg/gold.py", start_line=1, end_line=50),
            _tool("run", command="cat > tests/test_repro.py <<'EOF'\nassert 1 > 0\nEOF"),
            _tool("edit", path="/testbed/pkg/gold.py", old="a", new="b"),
            _tool("handoff"),
        ],
    }


def test_b1_and_p_states_are_assigned_call_by_call():
    per_call = attempt_actions("P", _b1_like_state())

    assert [[a["category"] for a in call] for call in per_call] == [
        ["search"], ["view", "view"], ["edit"], ["edit"], [], ["submit"],
    ]  # fmt: skip
    assert per_call[3][0]["files"] == ["pkg/gold.py"]


def test_metrics_count_calls_before_the_first_gold_edit_and_the_edit_share():
    metrics = harness_metrics("B1", _b1_like_state(), ["pkg/gold.py", "CHANGELOG.md"])

    assert metrics["calls"] == 6 and metrics["edit_calls"] == 2
    assert metrics["edit_share"] == round(2 / 6, 4)
    # The reproduction-test write in call 3 is an edit, but not of a gold file.
    assert metrics["calls_before_first_gold_edit"] == 3
    assert metrics["gold_files"] == ["CHANGELOG.md", "pkg/gold.py"]


def test_an_attempt_that_never_edits_a_gold_file_has_none():
    assert (
        harness_metrics("B1", _b1_like_state(), ["other.py"])["calls_before_first_gold_edit"]
        is None
    )
    assert harness_metrics("B1", {"calls": [], "tools": []}, ["x"])["edit_share"] is None


def test_b0_messages_are_one_call_each():
    state = {
        "messages": [
            {"role": "system", "content": "s"},
            {"role": "assistant", "extra": {"actions": [{"command": "grep -rn x ."}]}},
            {"role": "user", "content": "<returncode>0</returncode>"},
            {"role": "assistant", "extra": {"actions": [{"command": "sed -i 's/a/b/' pkg/gold.py"}]}},
            {"role": "assistant", "extra": {"actions": [
                {"command": "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"}]}},
        ]
    }  # fmt: skip

    metrics = harness_metrics("B0", state, ["pkg/gold.py"])

    assert metrics["calls"] == 3 and metrics["calls_before_first_gold_edit"] == 1
    assert attempt_actions("B0", state)[2][0]["category"] == "submit"


def test_a_pydantic_state_is_accepted():
    from devagent.swe.baseline import AttemptState, Caps

    state = AttemptState(
        instance_id="t", base_commit="b", model_name="m", prompt={}, no_tool_prompt={}, caps=Caps()
    )
    assert harness_metrics("B1", state, ["x"])["calls"] == 0


@pytest.mark.parametrize(
    "command, runner, category",
    [
        ("python -m pytest -q", None, "test"),
        ("tox -e py", None, "test"),
        ("python -m pytest -q", lambda c: False, "script"),
    ],
)
def test_the_default_runner_and_an_injected_one(command, runner, category):
    assert classify_command(command, runner) == category


def test_first_call():
    assert first_call([[], [{"x": 1}]], lambda a: a.get("x")) == 1
    assert first_call([[]], lambda a: True) is None


def _row(metrics):
    return {"grading": {"harness_metrics": metrics} if metrics else {}}


def test_harness_summary_over_records_with_and_without_metrics():
    rows = [
        _row({"calls_before_first_gold_edit": 4, "edit_share": 0.2}),
        _row({"calls_before_first_gold_edit": 10, "edit_share": 0.4}),
        _row({"calls_before_first_gold_edit": None, "edit_share": 0.0}),
        _row(None),  # graded before W3
    ]

    summary = harness_summary(rows)

    assert summary["records_with_metrics"] == 3
    assert summary["edited_a_gold_file"] == 2 and summary["never_edited_a_gold_file"] == 1
    assert summary["calls_before_first_gold_edit"] == {"mean": 7.0, "median": 7.0, "max": 10}
    assert summary["edit_share"]["median"] == 0.2
