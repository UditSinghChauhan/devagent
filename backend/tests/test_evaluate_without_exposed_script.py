"""scripts/evaluate_without_exposed.py, on the synthetic campaign of test_swe_evaluation.py.

Its eight tasks have answers worked out by hand. The audit files here are made by the audit's
own ``summarise``, so their shape is the real one.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from test_swe_evaluation import (
    FIXED,
    HEADER,
    TASKS,
    declared,
    p_record,
    records,
    write,
    write_plan,
    write_reruns,
)
from test_swe_evaluation import script as frozen

ROOT = Path(__file__).resolve().parents[2]


def _script(name):
    spec = importlib.util.spec_from_file_location(
        f"devagent_{name}_for_exposed", ROOT / "scripts" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _script("evaluate_without_exposed")
audit = _script("audit_history")


def write_audit(folder, header, rows, exposed=(), *, reruns=(), images=True, **changes):
    """The audit of these records, with a case in each ``exposed`` (task, condition)."""
    attempts = [
        {"campaign": name, "attempt_id": r["attempt_id"], "task_id": r["task_id"],
         "condition": r["condition"], "scored": not r["superseded"], "git": {},
         "cases": [{"case": "unclear"}] if (r["task_id"], r["condition"]) in exposed else []}
        for name, rs in (("eval", rows), ("eval-rerun", reruns)) for r in rs
    ]  # fmt: skip
    found = {t: {"task_id": t, "later_commits": []} for t in header["tasks"]} if images else None
    path = folder / "history_audit.json"
    path.write_text(json.dumps({**audit.summarise(header, found, attempts), **changes}))
    return path


def tables(path):
    """The pre-registered tables, as step 8 of the runbook makes them."""
    out = path.with_name("eval_tables.md")
    assert frozen.main(["--records", str(path), "--out", str(out)]) == 0
    return out


def run(path, audit_file, **changes):
    args = {"records": path, "tables": path.with_name("eval_tables.md"), "audit": audit_file,
            "out": path.with_name("second.md"), **changes}  # fmt: skip
    return script.main([x for k, v in args.items() for x in (f"--{k}", str(v))])


def result(path):
    return json.loads(path.with_name("second.json").read_text())


def by_hand(tmp_path, header, rows, gone):
    """The frozen script's numbers for a campaign that never had the tasks in ``gone``."""
    folder = tmp_path / "by_hand"
    folder.mkdir()
    header = {**header, "tasks": [t for t in header["tasks"] if t not in gone]}
    path = write(folder, header, [r for r in rows if r["task_id"] not in gone])
    return path


def test_with_nothing_exposed_the_numbers_are_the_frozen_scripts(tmp_path):
    path = write(tmp_path, HEADER, records())
    main = tables(path)
    assert run(path, write_audit(tmp_path, HEADER, records())) == 0
    found = result(path)
    assert found["tables"] == json.loads(main.with_suffix(".json").read_text())
    assert (found["left_out"], found["tasks_left"]) == ([], 8)
    text = path.with_name("second.md").read_text()
    assert "**No scored attempt is exposed,**" in text and "## " not in text


@pytest.mark.parametrize("gone", [{"t1"}, {"t4"}, {"t7"}, {"t8"}, {"t3", "t5"}])
@pytest.mark.parametrize("condition", ["B0", "P"])
def test_without_a_task_everything_equals_a_campaign_made_without_it(tmp_path, gone, condition):
    path = write(tmp_path, HEADER, records())
    tables(path)
    file = write_audit(tmp_path, HEADER, records(), {(t, condition) for t in gone})
    assert run(path, file) == 0

    other = tables(by_hand(tmp_path, HEADER, records(), gone))
    found = result(path)
    assert found["tables"] == json.loads(other.with_suffix(".json").read_text())
    assert (found["left_out"], found["tasks_left"]) == (sorted(gone), 8 - len(gone))
    # And the same tables as text, under this check's own title.
    text = path.with_name("second.md").read_text()
    assert text.endswith(other.read_text().partition("\n")[2].lstrip("\n"))


def test_an_exposed_task_leaves_all_three_conditions(tmp_path):
    rows = records()
    retry = {**rows[0], "attempt_id": "t1__B0__0", "status": "infrastructure", "superseded": True}
    path = write(tmp_path, HEADER, [retry, *rows])
    tables(path)
    assert run(path, write_audit(tmp_path, HEADER, [retry, *rows], {("t1", "B1")})) == 0
    numbers = result(path)["tables"]
    assert [numbers["outcomes"][c]["scored"] for c in ("B0", "B1", "P")] == [7, 7, 7]
    assert "t1" not in [t["task"] for t in numbers["per_task"]]
    assert numbers["reliability"]["B0"]["superseded"] == {}
    # By hand: only B1 wrong on t2 to t6, only P on t8. 2 * (1 + 6) / 2^6.
    assert numbers["primary"]["p"] == pytest.approx(0.21875)


def test_only_a_scored_attempt_takes_its_task_out(tmp_path):
    rows = records()
    retry = {**rows[0], "attempt_id": "t1__B0__0", "status": "infrastructure", "superseded": True}
    path = write(tmp_path, HEADER, [retry, *rows])
    tables(path)
    file = write_audit(tmp_path, HEADER, [retry, *rows], {("t1", "B0")})
    data = json.loads(file.read_text())
    for a in data["attempts"]:
        if a["scored"]:
            a["cases"] = []
    file.write_text(json.dumps({**data, script.LEFT_OUT: []}))
    assert run(path, file) == 0
    assert result(path)["left_out"] == []


def test_the_title_and_the_main_tables(tmp_path):
    path = write(tmp_path, HEADER, records())
    main = tables(path)
    before = main.read_bytes(), main.with_suffix(".json").read_bytes()
    file = write_audit(tmp_path, HEADER, records(), {("t1", "P")})
    assert run(path, file) == 0
    text = path.with_name("second.md").read_text()
    assert text.startswith("# Added check:")
    assert "**The pre-registered result stays primary.**" in text
    assert "**7 of 8 tasks are left.**" in text and "for B0, B1, P" in text and "`t1`" in text
    assert "# Evaluation results" not in text
    assert (main.read_bytes(), main.with_suffix(".json").read_bytes()) == before
    assert run(path, file) == 0  # its own file can be made again


def test_it_never_writes_over_another_file(tmp_path, capsys):
    path = write(tmp_path, HEADER, records())
    main = tables(path)
    file = write_audit(tmp_path, HEADER, records())
    for target in (main, path, file, file.with_suffix(".md"), tmp_path / "new.json"):
        before = {p: p.read_bytes() for p in tmp_path.iterdir()}
        assert run(path, file, out=target) == 2, target
        assert "another file" in capsys.readouterr().err
        assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_an_unfinished_campaign_is_refused(tmp_path, capsys):
    path = write(tmp_path, HEADER, records())
    tables(path)
    file = write_audit(tmp_path, HEADER, records(), {("t1", "P")})
    write(tmp_path, HEADER, records()[:-1])
    assert run(path, file) == 2
    captured = capsys.readouterr()
    assert "1 of 24 attempts" in captured.err and "left out" not in captured.out
    assert not path.with_name("second.md").exists() and not path.with_name("second.json").exists()


def test_main_tables_that_are_missing_or_not_these_records_are_refused(tmp_path, capsys):
    path = write(tmp_path, HEADER, records())
    file = write_audit(tmp_path, HEADER, records())
    assert run(path, file) == 2
    assert "is missing" in capsys.readouterr().err
    main = tables(path)
    main.write_text(main.read_text().replace("6 of 8", "5 of 8"))
    assert run(path, file) == 2
    assert not path.with_name("second.md").exists()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"campaign": "other"}, "not one of this campaign"),
        ({"schema": "x"}, "not one of this campaign"),
        ({"images": False}, "judged no exposure"),
        ({"rows": slice(1, None)}, "doesn't fit the records"),
        ({script.LEFT_OUT: []}, "doesn't follow from its cases"),
        ({script.LEFT_OUT: ["t1", "t2"]}, "doesn't follow from its cases"),
    ],
)
def test_an_audit_that_does_not_fit_is_refused(tmp_path, capsys, changes, message):
    path = write(tmp_path, HEADER, records())
    tables(path)
    changes = dict(changes)
    rows = records()[changes.pop("rows", slice(None))]
    file = write_audit(tmp_path, HEADER, rows, {("t1", "P")}, **changes)
    assert run(path, file) == 2
    assert message in capsys.readouterr().err
    assert not path.with_name("second.md").exists()


def test_a_task_declared_incomplete_is_left_out_too(tmp_path):
    rows = [r for r in records() if (r["task_id"], r["condition"]) != ("t1", "P")]
    path = write(tmp_path, HEADER, rows)
    declared(path, ("t1", "P"))
    tables(path)
    assert run(path, write_audit(tmp_path, HEADER, rows, {("t1", "B1")})) == 0
    numbers = result(path)["tables"]
    assert (numbers["incomplete"], numbers["declared"], numbers["complete"]) == ({}, [], 7)
    assert numbers["primary_with_incomplete"] is None


@pytest.mark.parametrize("gone", ["t7", "t8"])
def test_reruns_are_left_out_with_their_task(tmp_path, gone):
    path = write(tmp_path, FIXED, records())
    again = [p_record(t, "submitted", True, pre=True, gates=[True]) for t in ("t7", "t8")]
    write_reruns(path, write_plan(path, tasks=("t7", "t8")), again)
    tables(path)
    file = write_audit(tmp_path, FIXED, records(), {(gone, "P")}, reruns=again)
    assert run(path, file) == 0

    other = by_hand(tmp_path, FIXED, records(), {gone})
    kept = [r for r in again if r["task_id"] != gone]
    write_reruns(other, write_plan(other, tasks=[r["task_id"] for r in kept]), kept)
    expected = json.loads(tables(other).with_suffix(".json").read_text())
    found = result(path)["tables"]
    found["rerun_plan"].pop("hash"), expected["rerun_plan"].pop("hash")  # another plan file
    assert found == expected
    assert path.with_name("second.md").read_text().count("## Primary analysis") == 2


def test_with_every_task_exposed_there_are_no_tables(tmp_path):
    path = write(tmp_path, HEADER, records())
    tables(path)
    assert run(path, write_audit(tmp_path, HEADER, records(), {(t, "P") for t in TASKS})) == 0
    assert result(path)["tables"] is None
    text = path.with_name("second.md").read_text()
    assert "**0 of 8 tasks are left.**" in text and "there are no tables" in text


def test_a_rehearsal_is_still_marked_as_one(tmp_path):
    manifest = {**HEADER["manifest"], "status": "rehearsal"}
    header = {**HEADER, "manifest": manifest}
    rows = [{**r, "manifest": manifest} for r in records()]
    path = write(tmp_path, header, rows)
    tables(path)
    assert run(path, write_audit(tmp_path, header, rows, {("t1", "P")})) == 0
    assert "**REHEARSAL: not a result**" in path.with_name("second.md").read_text()
