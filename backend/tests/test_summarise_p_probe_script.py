"""scripts/summarise_p_probe.py: the P probe summary and its decision rule, offline."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "devagent_summarise_p_probe", ROOT / "scripts" / "summarise_p_probe.py"
)
script = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = script
_spec.loader.exec_module(script)
runner_invocations = script._b1._audit().runner_invocations

TASKS = [f"t{i}" for i in range(8)]
ROLES = ["explainer"] * 2 + ["testgen"] * 2 + ["codegen"] * 2 + ["debugger"] * 2


def p_record(task, *, resolved=False, superseded=False, pre=None, gates=(), cached=()):
    calls = [{"cached": i in cached} for i in range(len(ROLES))]
    grading = {"official": {"resolved": resolved}, "ours": {"resolved": resolved}}
    if pre is not None:
        grading["pre"] = pre
    return {
        "task_id": task, "condition": "P", "attempt_id": f"{task}__P__1",
        "superseded": superseded, "outcome": None if superseded else "abstained",
        "abstain_reason": "the gate failed", "cap_hit": None,
        "infrastructure_reason": "provider" if superseded else None,
        "error": "HTTP 503" if superseded else None,
        "usage": {"calls": len(ROLES), "input_tokens": 9_000, "output_tokens": 1_000},
        "grading": None if superseded else grading,
        "calls": calls,
        "tool_calls": [
            {"tool": "edit", "role": "testgen", "arguments": {}},
            {"tool": "run", "role": "codegen", "arguments": {"command": "python -m pytest -q"}},
        ],
        "pipeline": {
            "call_roles": ROLES, "debug_rounds": 1, "repro": None,
            "gate_runs": [{"passed": ok, "reason": None if ok else "no source file"} for ok in gates],
        },
        "model": {"model_versions": ["gemini-3.5-flash-lite"]},
    }  # fmt: skip


def b1_record(task, resolved=False):
    return {
        "task_id": task, "condition": "B1", "attempt_id": f"{task}__B1__1", "superseded": False,
        "outcome": "no_decision", "cap_hit": "calls",
        "usage": {"calls": 60, "input_tokens": 9_000, "output_tokens": 1_000},
        "grading": {"official": {"resolved": resolved}, "ours": {"resolved": resolved}},
        "tool_calls": [], "model": {"model_versions": ["gemini-3.5-flash-lite"]},
    }  # fmt: skip


def _summary(records, paired=()):
    header = {"tasks": TASKS, "model": "gemini-3.5-flash-lite"}
    return script.summarise(header, list(records), list(paired), runner_invocations)


@pytest.mark.parametrize(("resolved", "decision"), [(0, "NO-GO"), (1, "NO-GO"), (2, "GO")])
def test_the_decision_rule_is_two_of_eight_final_p_attempts(resolved, decision):
    records = [p_record(t, resolved=n < resolved) for n, t in enumerate(TASKS)]

    assert _summary(records)["decision"] == decision


def test_p_pre_is_reported_but_never_counted():
    records = [p_record(t, pre={"official": {"resolved": True}}) for t in TASKS]

    summary = _summary(records)

    assert summary["resolved"] == 0 and summary["decision"] == "NO-GO"
    assert all(r["p"]["pre_resolved"] is True for r in summary["rows"])


def test_p_pre_identical_to_the_final_patch_takes_its_grade():
    row = _summary([p_record("t0", resolved=True, pre={"same_as_final": True})])["rows"][0]

    assert row["p"]["pre_resolved"] is True and row["p"]["resolved"] is True


def test_tasks_without_a_scored_attempt_are_not_completed_and_not_resolved():
    records = [p_record(t) for t in TASKS[:6]] + [p_record("t6", superseded=True)]

    summary = _summary(records)

    assert summary["completed"] == 6 and summary["not_completed"] == ["t6", "t7"]
    assert summary["superseded_attempts"][0]["reason"] == "provider"


def test_rows_count_calls_cache_hits_edits_and_gates_by_role_and_pair_b1():
    record = p_record("t0", gates=(False, False), cached=(6, 7))

    row = _summary([record], [b1_record("t0")])["rows"][0]

    assert row["p"]["calls_by_role"] == {
        "explainer": 2, "testgen": 2, "codegen": 2, "debugger": 2, "docwriter": 0,
    }  # fmt: skip
    assert row["p"]["cached_calls_by_role"] == {"debugger": 2}
    assert row["p"]["edit_calls_by_role"] == {"testgen": 1}
    assert (row["p"]["gate_runs"], row["p"]["gates_passed"]) == (2, 0)
    assert row["p"]["gate_reasons"] == ["no source file"]
    assert row["p"]["test_runs"] == 1
    assert row["b1"]["completed"] and row["b1"]["calls"] == 60


def test_the_rendered_summary_is_headed_as_a_development_probe(tmp_path):
    records = [p_record(t, gates=(False,), cached=(7,)) for t in TASKS[:6]]
    records.append(p_record("t6", superseded=True))
    path = tmp_path / "p_probe_records.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    (tmp_path / "p_probe_records_campaign.json").write_text(
        json.dumps({"tasks": TASKS, "model": "gemini-3.5-flash-lite"})
    )
    paired = tmp_path / "b1.jsonl"
    paired.write_text("".join(json.dumps(b1_record(t)) + "\n" for t in TASKS[:7]))

    assert script.main(["--records", str(path), "--paired", str(paired)]) == 0

    text = (tmp_path / "p_probe_summary.md").read_text()
    assert text.startswith("# Development probe: not the evaluation")
    assert "**Resolved: 0 of 8** (official grader; 6 completed)" in text
    assert "**Decision: NO-GO.**" in text
    [t7] = [line for line in text.splitlines() if line.startswith("| `t7` |")]
    cells = [c.strip() for c in t7.strip("|").split("|")]
    assert cells == ["`t7`", "no", "", "not completed", "", "", "", "", "not completed"]
    assert "no source file (6)" in text and "debugger 1" in text
    summary = json.loads((tmp_path / "p_probe_summary.json").read_text())
    assert summary["not_completed"] == ["t6", "t7"]
    assert "W3 P probe: P on `gemini-3.5-flash-lite`" in text and "2026-12-18" in text
    assert "B1 on `gemini-3.5-flash-lite`, same tasks (`b1.jsonl`): 0 of 8." in text


def _selection_summary(
    resolved, model="gemini-3.1-flash-lite", paired_model="gemini-3.1-flash-lite"
):
    records = [p_record(t, resolved=n < resolved) for n, t in enumerate(TASKS)]
    paired = [{**b1_record(t), "model": {"model_versions": [paired_model]}} for t in TASKS]
    header = {"tasks": TASKS, "model": model, "campaign_id": "w3-p-select-31"}
    return script.summarise(header, records, paired, runner_invocations, "experiments/w2/dev.jsonl")


@pytest.mark.parametrize(
    ("resolved", "decision"),
    [(1, "does not select `gemini-3.1-flash-lite`"), (2, "selects `gemini-3.1-flash-lite`")],
)
def test_the_selection_probe_states_its_own_rule_and_registration(resolved, decision):
    summary = _selection_summary(resolved)

    assert summary["decision"] == decision
    assert summary["rule"] == (
        ">= 2 of 8 resolved (official grader) selects this model (3.5 first, then 3.1)"
    )
    text = script.render(summary)
    assert "W3 P v2 model-selection probe: P on `gemini-3.1-flash-lite`" in text
    assert "2026-12-19, date amended to 2026-12-22" in text and "2026-12-18" not in text


def test_the_paired_column_names_the_paired_records_own_model_and_file():
    text = script.render(_selection_summary(0))

    assert "B1 on `gemini-3.1-flash-lite`, same tasks (`experiments/w2/dev.jsonl`)" in text
    assert "| B1 on `gemini-3.1-flash-lite`: resolved, outcome, calls |" in text
    assert "B1 3.5" not in text
