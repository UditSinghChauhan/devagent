"""scripts/run_campaign.py: refusals before any task, model or container is touched."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / "scripts" / "run_campaign.py"
_spec = importlib.util.spec_from_file_location("devagent_run_campaign", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_run_campaign"] = script
_spec.loader.exec_module(script)

POOLS = {
    "evaluation": [{"instance_id": "eval__task-1"}],
    "development": [{"instance_id": "dev__task-1"}, {"instance_id": "dev__task-2"}],
}


@pytest.fixture
def no_loading(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a task was loaded")

    monkeypatch.setattr(script, "load_split_rows", refuse)
    monkeypatch.setattr(script, "hub_main_sha", refuse)
    monkeypatch.setattr(script, "GeminiProvider", refuse)


@pytest.fixture
def pools(tmp_path):
    path = tmp_path / "pools.json"
    path.write_text(json.dumps(POOLS))
    return path


def test_dev_mode_refuses_an_evaluation_task_before_loading_anything(
    no_loading, pools, tmp_path, capsys
):
    code = script.main(
        ["--mode", "dev", "--name", "t", "--records", str(tmp_path / "r.jsonl"),
         "--tasks", "eval__task-1", "--pools-file", str(pools)]
    )  # fmt: skip

    assert code == 2
    assert "refuses evaluation-pool tasks" in capsys.readouterr().err
    assert not (tmp_path / "r.jsonl").exists()


def test_gemini_3_5_is_refused(no_loading, pools, tmp_path, capsys):
    code = script.main(
        ["--name", "t", "--records", str(tmp_path / "r.jsonl"), "--tasks", "dev__task-1",
         "--pools-file", str(pools), "--model", "gemini-3.5-flash-lite"]
    )  # fmt: skip

    assert code == 2 and "gemini-3.5" in capsys.readouterr().err


def test_eval_mode_needs_a_manifest(no_loading, tmp_path):
    with pytest.raises(SystemExit):
        script.main(["--mode", "eval", "--name", "t", "--records", str(tmp_path / "r.jsonl")])


def test_the_w2_dev_selection_drops_the_smoke_task_and_holds_one_back(tmp_path):
    ids = [e["instance_id"] for e in json.loads((ROOT / script.POOLS.relative_to(ROOT)).read_text())[
        "development"
    ]]  # fmt: skip
    args = script.argparse.Namespace(
        select="w2-dev",
        tasks=None,
        seed=0,
        pools_file=str(script.POOLS),
        validation_file=str(script.VALIDATION),
    )

    tasks, held = script.select(args)

    assert len(tasks) == 8 and len(held) == 1
    assert script.SMOKE_TASK not in tasks + held
    assert set(tasks + held) <= set(ids)


def test_official_reports_are_copied_for_a_relative_records_path(tmp_path, monkeypatch):
    report = tmp_path / "report.json"
    report.write_text("{}")
    monkeypatch.chdir(tmp_path)

    def grader(task, patch, label):
        return {"resolved": True, "report_path": str(report), "run_id": "r1"}

    verdict = script.with_report_copy(grader, Path("out") / "reports")(None, "diff", "B1")

    assert (tmp_path / "out" / "reports" / "r1.json").read_text() == "{}"
    assert verdict["report_copy"].endswith("r1.json")


def test_a_resumed_campaign_may_not_change_its_configuration(tmp_path):
    path = tmp_path / "c.json"
    header = {"mode": "dev", "seed": 0, "model": "m", "conditions": ["B0", "B1"],
              "tasks": ["a"], "caps": {}, "prompts": {}, "patch_rule": "w2-v2",
              "created_at": "x"}  # fmt: skip
    script.check_header(path, header)
    script.check_header(path, {**header, "created_at": "later"})

    with pytest.raises(script.ModeError, match="tasks"):
        script.check_header(path, {**header, "tasks": ["a", "b"]})


def test_no_evaluation_pool_id_appears_in_experiments_w2():
    pools = json.loads(script.POOLS.read_text(encoding="utf-8"))
    evaluation = [e["instance_id"] for e in pools["evaluation"]]
    found = []
    for path in (ROOT / "experiments" / "w2").rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [(path.name, i) for i in evaluation if i in text]
    assert found == []
