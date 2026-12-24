"""scripts/summarise_campaign.py: the Markdown summary of a campaign's records."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / "scripts" / "summarise_campaign.py"
_spec = importlib.util.spec_from_file_location("devagent_summarise_campaign", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_summarise_campaign"] = script
_spec.loader.exec_module(script)


def record(task, condition, status, resolved, calls=10, superseded=False):
    return {
        "task_id": task,
        "condition": condition,
        "patch": {"text": "diff"},
        "status": status,
        "cap_hit": "calls" if status == "budget_exhausted" else None,
        "superseded": superseded,
        "usage": {"calls": calls, "input_tokens": 1000 * calls, "output_tokens": 50 * calls},
        "elapsed_s": 12.5 * calls,
        "grading": {
            "official": {"resolved": resolved},
            "ours": {"resolved": resolved, "patch_applied": True},
            "agree": True,
        },
        "reliability": {"http_429": 1 if superseded else 0},
        "resumes": 0,
    }


RECORDS = [
    record("t1", "B0", "submitted", True, calls=12),
    record("t1", "B1", "submitted", False, calls=20),
    record("t2", "B0", "infrastructure", False, calls=3, superseded=True),
    record("t2", "B0", "budget_exhausted", False, calls=60),
    record("t2", "B1", "abstained", False, calls=9),
]
HEADER = {"campaign_id": "w2-dev", "model": "m", "tasks": ["t1", "t2"], "held_back": ["t9"]}


def test_the_summary_is_headed_as_development_results(tmp_path):
    path = tmp_path / "dev_records.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in RECORDS))
    (tmp_path / "dev_records_campaign.json").write_text(json.dumps(HEADER))
    out = tmp_path / "dev_summary.md"

    assert script.main([str(path), "--out", str(out)]) == 0

    text = out.read_text()
    assert text.startswith("# Development results: not the evaluation\n")
    numbers = json.loads(out.with_suffix(".json").read_text())
    b0, b1 = numbers["conditions"]["B0"], numbers["conditions"]["B1"]
    assert (b0["attempts"], b0["resolved"], b0["no_decision"]["attempts"]) == (2, 1, 1)
    assert b0["reliability"]["infrastructure_endings"] == 1
    assert b0["reliability"]["http_429"] == 1
    assert (b1["outcomes"]["abstained"], b1["precision"]) == (1, 0.0)
    assert numbers["paired_b1_vs_b0"]["only_second_resolved"] == 1
    assert "| `t2` | no_decision, unresolved, 60 calls" in text
    assert "held back by seed: ['t9']" in text
