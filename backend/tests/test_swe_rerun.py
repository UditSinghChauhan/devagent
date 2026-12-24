"""Decision 9: what a re-run plan must say, and which main campaign it fits."""

from __future__ import annotations

import json

import pytest

from devagent.swe.rerun import (
    PLAN_SCHEMA,
    PlanError,
    load_plan,
    main_records,
    plan_path,
    rerun_records,
)

FIX, OTHER_FIX = "a" * 40, "b" * 40
HEADER = {
    "campaign_id": "eval", "tasks": ["t1", "t2", "t3"],
    "code_changes": [{"to": FIX, "files": ["backend/x.py"]}, {"to": OTHER_FIX, "files": []}],
}  # fmt: skip


def fault(**changes):
    return {
        "fix_commit": FIX, "fault": "the gate read the wrong file",
        "trigger_rule": "a test path with a space in it",
        "task_derivation": "every task whose repository has such a path",
        "touches_shared_code": False, "confirmed_by": "Udit",
        "conditions": ["P"], "tasks": ["t1", "t2"], **changes,
    }  # fmt: skip


@pytest.fixture
def write(tmp_path):
    def _write(*faults, **changes):
        path = tmp_path / "eval_records_rerun_plan.json"
        data = {"schema": PLAN_SCHEMA, "campaign": "eval", "faults": list(faults), **changes}
        path.write_text(json.dumps(data))
        return path

    return _write


def test_a_plan_names_its_attempts_and_the_files_follow_from_the_records(write, tmp_path):
    path = write(fault(), fault(fix_commit=OTHER_FIX, conditions=["B0", "P"], tasks=["t2", "t3"]))
    plan = load_plan(path)
    plan.check_against(HEADER)
    assert plan.attempts == {("t1", "P"), ("t2", "P"), ("t3", "P"), ("t2", "B0"), ("t3", "B0")}
    assert plan.conditions == ["B0", "P"] and plan.tasks == {"t1", "t2", "t3"}

    records = tmp_path / "eval_records.jsonl"
    assert plan_path(records) == path and main_records(path) == records
    assert rerun_records(records).name == "eval_records_rerun.jsonl"
    with pytest.raises(PlanError, match="is named"):
        main_records(tmp_path / "plan.json")


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"fault": " "}, "fault is empty"),
        ({"trigger_rule": ""}, "trigger_rule is empty"),
        ({"task_derivation": ""}, "task_derivation is empty"),
        ({"confirmed_by": ""}, "confirmed_by is empty"),
        ({"tasks": []}, "tasks"),
        ({"tasks": ["t1", "t1"]}, "repeats"),
        ({"conditions": ["B9"]}, "conditions"),
        ({"touches_shared_code": "no"}, "true or false"),
        ({"touches_shared_code": True}, "B0, B1, P"),
        ({"touches_shared_code": True, "conditions": ["B1", "P"]}, "B0, B1, P"),
        ({"note": "x"}, "exactly these keys"),
        ({"task_derivation": "the tasks that P resolved"}, "never refers to scores"),
        ({"trigger_rule": "a low score"}, "never refers to scores"),
        ({"fault": "it caused wrong submissions"}, "never refers to scores"),
    ],
)
def test_a_plan_that_breaks_a_rule_is_refused(write, changes, match):
    with pytest.raises(PlanError, match=match):
        load_plan(write(fault(**changes)))


def test_a_fix_in_shared_code_takes_all_three_conditions(write):
    plan = load_plan(write(fault(touches_shared_code=True, conditions=["P", "B1", "B0"])))
    assert plan.conditions == ["B0", "B1", "P"]


def test_a_missing_or_malformed_plan_is_refused(write, tmp_path):
    with pytest.raises(PlanError, match="cannot read"):
        load_plan(tmp_path / "none.json")
    (tmp_path / "bad.json").write_text("{")
    with pytest.raises(PlanError, match="cannot read"):
        load_plan(tmp_path / "bad.json")
    with pytest.raises(PlanError, match="no fault"):
        load_plan(write())
    with pytest.raises(PlanError, match="schema"):
        load_plan(write(fault(), schema="x"))


def test_a_plan_must_fit_the_main_campaign(write):
    plan = load_plan(write(fault()))
    with pytest.raises(PlanError, match="no declared fault fix"):
        plan.check_against({**HEADER, "code_changes": []})
    with pytest.raises(PlanError, match="not a fix declared"):
        plan.check_against({**HEADER, "code_changes": [{"to": OTHER_FIX}]})
    with pytest.raises(PlanError, match="is for 'eval'"):
        plan.check_against({**HEADER, "campaign_id": "other"})
    with pytest.raises(PlanError, match="1 planned task"):
        plan.check_against({**HEADER, "tasks": ["t1"]})
