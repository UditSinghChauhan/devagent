"""scripts/summarise_control.py: the B0 control's table and its decision rule, offline."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "devagent_summarise_control", ROOT / "scripts" / "summarise_control.py"
)
script = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = script
_spec.loader.exec_module(script)

TASKS = [f"t{i}" for i in range(8)]


def record(task, *, status="submitted", cap=None, resolved=False, superseded=False):
    return {
        "task_id": task, "status": status, "cap_hit": cap, "superseded": superseded,
        "elapsed_s": 120.0, "reliability": {"limiter_wait_s": 1.0},
        "usage": {"calls": 2, "input_tokens": 1000, "output_tokens": 50, "thought_tokens": 700},
        "calls": [
            {"attempts": 1, "stop_reason": "max_tokens"},
            {"attempts": 2, "stop_reason": "end_turn"},
        ],
        "grading": {"official": {"resolved": resolved}},
    }  # fmt: skip


def write(tmp_path, name, model, records):
    path = tmp_path / f"{name}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    header = {"campaign_id": name, "model": model, "tasks": TASKS}
    path.with_name(f"{name}_campaign.json").write_text(json.dumps(header))
    return str(path)


def test_the_table_counts_caps_thought_tokens_and_unscored_tasks(tmp_path, capsys):
    records = [
        record("t0", resolved=True),
        record("t1", status="infrastructure", superseded=True),
        record("t1", status="budget_exhausted", cap="calls", resolved=True),
        record("t2", status="budget_exhausted", cap="wall_time"),
    ]
    out = tmp_path / "s.md"

    code = script.main(
        ["--records", write(tmp_path, "a", script.MODEL_31, records), "--out", str(out)]
    )

    assert code == 0
    text = capsys.readouterr().out
    assert "Resolved: 2 of 3 scored; not scored: 5" in text
    assert "on the 60-call cap: 1; on the 60-minute cap: 1" in text
    assert "| `t0` | submitted | none | yes | 2 | 3 | 2.0 | 1,000 | 50 | 700 | 1 |" in text
    assert "| `t7` | not scored |" in text
    saved = json.loads(out.with_suffix(".json").read_text())
    # A patch from an attempt that ended on a cap counts (the W2 definition).
    assert saved["campaigns"][0]["resolved"] == 2 and saved["decision"].startswith("proceed")


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ((2, 0), None, "proceed"),
        ((2, 6), (0, 8), "proceed"),  # the unscored tasks cannot change it
        ((1, 1), (8, 0), "undecided: 3.1"),
        ((0, 1), None, "undecided: 3.5 has not run"),
        ((0, 1), (2, 0), "stop and report: only 3.5"),
        ((1, 0), (2, 6), "stop and report: only 3.5"),
        ((1, 0), (1, 1), "undecided: 3.5's unscored"),
        ((1, 0), (0, 1), "stop: both models resolved 0-1"),
    ],
)
def test_the_rule_waits_only_for_tasks_that_could_change_it(first, second, expected):
    def result(pair):
        return None if pair is None else {"resolved": pair[0], "unscored": pair[1]}

    assert script.decide(result(first), result(second)).startswith(expected)
