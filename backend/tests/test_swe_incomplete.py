"""Decision 5: which conditions may be declared incomplete, and how that is saved."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from devagent.swe import incomplete
from devagent.swe.incomplete import IncompleteError, declare, load_declared, record_halt

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "devagent_declare_incomplete", ROOT / "scripts" / "declare_incomplete.py"
)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_declare_incomplete"] = script
_spec.loader.exec_module(script)

HEADER = {"campaign_id": "eval", "tasks": ["t1", "t2"], "conditions": ["B0", "B1", "P"]}
REPEATED = "repeated infrastructure endings"


@pytest.fixture
def records(tmp_path):
    path = tmp_path / "records.jsonl"
    path.write_text("")
    (tmp_path / "records_campaign.json").write_text(json.dumps(HEADER))
    return path


def halt(records, reason, *, start, task="t1", condition="P"):
    record_halt(records, started_at=start, commit="abc", reason=reason, detail="d",
                task_id=task, condition=condition)  # fmt: skip


def test_two_separate_starts_that_halted_on_infrastructure_allow_it(records):
    halt(records, REPEATED, start="10:00")
    with pytest.raises(IncompleteError, match="two separate starts"):
        declare(records, HEADER, "t1", "P", "the image crashes the host")
    halt(records, REPEATED, start="10:00")  # the same start twice is still one
    halt(records, REPEATED, start="11:00", condition="B1")  # another condition
    halt(records, REPEATED, start="11:00", task="t2")  # another task
    with pytest.raises(IncompleteError):
        declare(records, HEADER, "t1", "P", "the image crashes the host")

    halt(records, REPEATED, start="12:00")
    declare(records, HEADER, "t1", "P", "the image crashes the host")
    (entry,) = load_declared(records)
    assert (entry["task_id"], entry["condition"]) == ("t1", "P")
    assert entry["reason"] == "the image crashes the host" and entry["declared_at"][:4].isdigit()
    assert {h["started_at"] for h in entry["halts"]} == {"10:00", "12:00"}


@pytest.mark.parametrize("reason", ["grading failed", "grader disagreement"])
def test_a_grading_halt_allows_it(records, reason):
    halt(records, reason, start="10:00")
    declare(records, HEADER, "t1", "P", "cannot be resolved")
    assert len(load_declared(records)) == 1


@pytest.mark.parametrize("reason", ["dirty tree", "provider outage over 24 hours", "image"])
def test_no_other_halt_does(records, reason):
    for start in ("10:00", "11:00"):
        halt(records, reason, start=start)
    with pytest.raises(IncompleteError):
        declare(records, HEADER, "t1", "P", "x")


@pytest.mark.parametrize(
    "reasons",
    [
        ("error", "error"),
        ("unexpected exception", "unexpected exception"),
        ("error", "unexpected exception"),
        (REPEATED, "error"),
        ("unexpected exception", REPEATED),
    ],
)
def test_crashes_in_two_separate_starts_allow_it_in_any_mix(records, reasons):
    halt(records, reasons[0], start="10:00")
    halt(records, reasons[1], start="10:00")  # the same start twice is still one
    halt(records, reasons[1], start="11:00", condition="B1")  # another condition
    with pytest.raises(IncompleteError, match="two separate starts"):
        declare(records, HEADER, "t1", "P", "it crashes every time")
    halt(records, reasons[1], start="12:00")
    declare(records, HEADER, "t1", "P", "it crashes every time")
    (entry,) = load_declared(records)
    assert {h["started_at"] for h in entry["halts"]} == {"10:00", "12:00"}


def test_a_scored_attempt_is_never_declared_incomplete(records):
    halt(records, "grading failed", start="10:00")
    row = {"task_id": "t1", "condition": "P", "status": "submitted", "superseded": False}
    records.write_text(json.dumps(row) + "\n")
    with pytest.raises(IncompleteError, match="scored"):
        declare(records, HEADER, "t1", "P", "x")


def test_a_reason_a_known_attempt_and_a_first_declaration_are_needed(records):
    halt(records, "grading failed", start="10:00")
    for task, condition, reason, match in (
        ("t1", "P", " ", "reason"),
        ("t9", "P", "x", "campaign"),
        ("t1", "B9", "x", "campaign"),
    ):
        with pytest.raises(IncompleteError, match=match):
            declare(records, HEADER, task, condition, reason)
    declare(records, HEADER, "t1", "P", "x")
    with pytest.raises(IncompleteError, match="already"):
        declare(records, HEADER, "t1", "P", "x")


def test_the_script_declares_under_the_campaigns_lock(records, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(script, "get_settings", lambda: SimpleNamespace(state_dir=tmp_path))
    halt(records, "grading failed", start="10:00")
    argv = ["--records", str(records), "--task", "t1", "--condition", "P", "--reason", "x"]
    with incomplete.campaign_lock(tmp_path / "campaigns" / "eval.lock"):
        assert script.main(argv) == 2
    assert "running" in capsys.readouterr().err and load_declared(records) == []
    assert script.main(argv) == 0
    assert len(load_declared(records)) == 1
    assert script.main(argv) == 2
