"""scripts/summarise_probe.py: the W3 probe summary and its decision rule, offline."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "devagent_summarise_probe", ROOT / "scripts" / "summarise_probe.py"
)
script = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = script
_spec.loader.exec_module(script)
runner_invocations = script._audit().runner_invocations

TASKS = [f"t{i}" for i in range(8)]


def record(task, *, resolved=False, superseded=False, commands=(), calls=10, ours=None):
    return {
        "task_id": task, "condition": "B1", "attempt_id": f"{task}__B1__1",
        "superseded": superseded, "outcome": None if superseded else "submitted",
        "cap_hit": None, "infrastructure_reason": "provider" if superseded else None,
        "error": "HTTP 503" if superseded else None,
        "usage": {"calls": calls, "input_tokens": 9_000, "output_tokens": 1_000},
        "grading": None if superseded else {
            "official": {"resolved": resolved},
            "ours": {"resolved": resolved if ours is None else ours},
        },
        "tool_calls": [{"tool": "run", "arguments": {"command": c}} for c in commands],
        "model": {"model_versions": ["gemini-3.5-flash-lite"]},
    }  # fmt: skip


def _summary(records, w2=()):
    header = {"tasks": TASKS, "model": "gemini-3.5-flash-lite"}
    return script.summarise(header, list(records), list(w2), runner_invocations)


@pytest.mark.parametrize(("resolved", "decision"), [(0, "NO-GO"), (1, "NO-GO"), (2, "GO")])
def test_the_decision_rule_is_two_of_eight(resolved, decision):
    records = [record(t, resolved=n < resolved) for n, t in enumerate(TASKS)]

    assert _summary(records)["decision"] == decision


def test_a_task_with_no_scored_attempt_is_not_completed_and_not_resolved():
    records = [record("t0", superseded=True, calls=38), record("t1", resolved=True)]

    summary = _summary(records)

    assert summary["resolved"] == 1 and summary["decision"] == "NO-GO"
    assert summary["not_completed"] == TASKS[:1] + TASKS[2:]
    assert summary["superseded_attempts"][0]["calls"] == 38


def test_rows_pair_the_w2_attempt_and_count_test_runs_by_the_audit_definition():
    probe = [record("t0", resolved=True, commands=["python -m pytest tests -q", "ls", "cat x"])]
    w2 = [record("t0", calls=40, commands=["python -c 'import pytest'"])]

    row = _summary(probe, w2)["rows"][0]

    assert row["probe"]["test_runs"] == 1 and row["probe"]["tokens_per_call"] == 1_000
    assert row["w2"]["test_runs"] == 0 and row["w2"]["calls"] == 40
    assert row["probe"]["graders_agree"] is True


def test_the_rendered_summary_is_headed_as_a_development_probe(tmp_path):
    records = [record(t, resolved=t == "t3") for t in TASKS[:7]]
    records.append(record("t7", superseded=True))
    path = tmp_path / "probe_records.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    (tmp_path / "probe_records_campaign.json").write_text(
        json.dumps({"tasks": TASKS, "model": "gemini-3.5-flash-lite"})
    )
    w2 = tmp_path / "w2.jsonl"
    w2.write_text(json.dumps(record("t3", calls=55)) + "\n")

    assert script.main(["--records", str(path), "--w2-records", str(w2)]) == 0

    text = (tmp_path / "probe_summary.md").read_text()
    assert text.startswith("# Development probe: not the evaluation")
    assert "**Resolved: 1 of 8**" in text and "**Decision: NO-GO.**" in text
    assert "| `t7` | no | not completed |" in text
    assert json.loads((tmp_path / "probe_summary.json").read_text())["not_completed"] == ["t7"]
