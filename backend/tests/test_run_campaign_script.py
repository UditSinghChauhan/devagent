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

    monkeypatch.setattr(script, "open_dataset_copy", refuse)
    monkeypatch.setattr(script, "read_dataset_copy", refuse)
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


@pytest.mark.parametrize(
    "extra",
    [
        ["--model", "gemini-3.5-flash-lite"],  # B0 and B1 by default
        ["--model", "gemini-3.5-flash-lite", "--conditions", "B0"],
        ["--model", "gemini-3.1-flash-lite", "--conditions", "B1"],
        ["--model", "gemini-3.5-flash", "--conditions", "B1"],
        ["--model", "gemini-3.5-flash-lite", "--conditions", "B1", "--mode", "eval",
         "--manifest", "m.json"],
    ],
)  # fmt: skip
def test_the_w3_probe_runs_only_b1_on_gemini_3_5_flash_lite_in_dev_mode(
    no_loading, tmp_path, capsys, extra
):
    code = script.main(
        ["--name", "t", "--records", str(tmp_path / "r.jsonl"), "--select", "w3-probe", *extra]
    )

    assert code == 2 and "w3-probe" in capsys.readouterr().err
    assert not (tmp_path / "r.jsonl").exists()


def test_the_w3_probe_selection_is_the_eight_w2_development_tasks_in_w2_order():
    w2 = json.loads((ROOT / "experiments" / "w2" / "dev_records_campaign.json").read_text())
    args = script.argparse.Namespace(
        select="w3-probe", tasks=None, seed=0, pools_file=str(script.POOLS)
    )

    tasks, held = script.select(args)

    assert tasks == w2["tasks"] and len(tasks) == 8 and held == []


@pytest.mark.parametrize(
    "extra",
    [
        ["--model", "gemini-3.5-flash-lite"],  # B0 and B1 by default
        ["--model", "gemini-3.5-flash-lite", "--conditions", "B1"],
        ["--model", "gemini-3.5-flash-lite", "--conditions", "P", "B1"],
        ["--model", "gemini-3.1-flash-lite", "--conditions", "P"],
        ["--model", "gemini-3.5-flash-lite", "--conditions", "P", "--mode", "eval",
         "--manifest", "m.json"],
    ],
)  # fmt: skip
def test_the_w3_p_probe_runs_only_p_on_gemini_3_5_flash_lite_in_dev_mode(
    no_loading, tmp_path, capsys, extra
):
    code = script.main(
        ["--name", "t", "--records", str(tmp_path / "r.jsonl"), "--select", "w3-p-probe", *extra]
    )

    assert code == 2 and "w3-p-probe" in capsys.readouterr().err
    assert not (tmp_path / "r.jsonl").exists()


def test_p_on_gemini_3_5_outside_the_p_probe_selection_is_refused(
    no_loading, pools, tmp_path, capsys
):
    code = script.main(
        ["--name", "t", "--records", str(tmp_path / "r.jsonl"), "--tasks", "dev__task-1",
         "--pools-file", str(pools), "--model", "gemini-3.5-flash-lite", "--conditions", "P"]
    )  # fmt: skip

    assert code == 2 and "gemini-3.5" in capsys.readouterr().err


def test_the_w3_p_probe_selection_is_the_same_eight_tasks_in_w2_order():
    w2 = json.loads((ROOT / "experiments" / "w2" / "dev_records_campaign.json").read_text())
    args = script.argparse.Namespace(
        select="w3-p-probe", tasks=None, seed=0, pools_file=str(script.POOLS)
    )

    tasks, held = script.select(args)

    assert tasks == w2["tasks"] and len(tasks) == 8 and held == []


@pytest.mark.parametrize(
    "extra",
    [
        ["--model", "gemini-3.5-flash-lite"],  # B0 and B1 by default
        ["--model", "gemini-3.1-flash-lite", "--conditions", "B1"],
        ["--model", "gemini-3.5-flash-lite", "--conditions", "P", "B1"],
        ["--model", "gemini-3.5-flash", "--conditions", "P"],
        ["--model", "gemini-3.1-flash-lite", "--conditions", "P", "--mode", "eval",
         "--manifest", "m.json"],
    ],
)  # fmt: skip
def test_the_w3_p_select_runs_only_p_on_the_two_flash_lite_models_in_dev_mode(
    no_loading, tmp_path, capsys, extra
):
    code = script.main(
        ["--name", "t", "--records", str(tmp_path / "r.jsonl"), "--select", "w3-p-select", *extra]
    )

    err = capsys.readouterr().err
    assert code == 2 and "w3-p-select" in err
    assert "gemini-3.5-flash-lite or gemini-3.1-flash-lite" in err
    assert not (tmp_path / "r.jsonl").exists()


def test_the_w3_p_select_selection_is_the_same_eight_tasks_in_w2_order_and_needs_a_clean_tree():
    w2 = json.loads((ROOT / "experiments" / "w2" / "dev_records_campaign.json").read_text())
    args = script.argparse.Namespace(
        select="w3-p-select", tasks=None, seed=0, pools_file=str(script.POOLS)
    )

    tasks, held = script.select(args)

    assert tasks == w2["tasks"] and len(tasks) == 8 and held == []
    assert "w3-p-select" in script.CLEAN_TREE_SELECTIONS


@pytest.mark.parametrize(
    "extra",
    [
        ["--model", "gemini-3.1-flash-lite"],  # B0 and B1 by default
        ["--model", "gemini-3.5-flash-lite", "--conditions", "P"],
        ["--model", "gemini-3.5-flash", "--conditions", "B0"],
        ["--model", "gemini-3.1-flash-lite", "--conditions", "B0", "--mode", "eval",
         "--manifest", "m.json"],
    ],
)  # fmt: skip
def test_the_control_runs_only_b0_on_the_two_flash_lite_models_in_dev_mode(
    no_loading, tmp_path, capsys, extra
):
    records = tmp_path / "r.jsonl"
    code = script.main(
        ["--name", "t", "--records", str(records), "--select", "w3-b0-control", *extra]
    )

    err = capsys.readouterr().err
    assert code == 2 and "w3-b0-control runs only B0" in err
    assert not records.exists()


def test_the_control_selection_is_the_first_eight_valid_tasks_of_the_revision_5_draw():
    args = script.argparse.Namespace(
        select="w3-b0-control", tasks=None, seed=0, pools_file=str(script.POOLS)
    )

    tasks, held = script.select(args)

    pool = json.loads(script.R5_DEVELOPMENT.read_text())
    validation = json.loads(script.CONTROL_VALIDATION.read_text())
    valid = {t["instance_id"] for t in validation["tasks"] if t["status"] == "valid"}
    drawn = [e["instance_id"] for e in pool["development"] if e["instance_id"] in valid]
    assert tasks == drawn[:8] and len(tasks) == 8 and held == []
    assert validation["manifest_hash"] == pool["manifest_hash"]
    assert "evaluation" not in pool  # the evaluation half waits for the freeze
    assert "w3-b0-control" in script.CLEAN_TREE_SELECTIONS


def test_the_control_selection_refuses_a_task_outside_the_revision_5_pool(tmp_path, monkeypatch):
    path = tmp_path / "v.json"
    path.write_text(json.dumps({"control_set": ["dev__task-1"]}))
    monkeypatch.setattr(script, "CONTROL_VALIDATION", path)
    args = script.argparse.Namespace(
        select="w3-b0-control", tasks=None, seed=0, pools_file=str(script.POOLS)
    )

    with pytest.raises(script.ModeError, match="not in the development pool"):
        script.select(args)


def test_campaign_calls_time_out_after_300_s(monkeypatch, make_settings):
    seen = {}
    monkeypatch.setattr(script, "GeminiProvider", lambda **kw: seen.update(kw) or object())
    monkeypatch.setattr(script, "LLMGateway", lambda *a, **kw: None)

    script.gateway(make_settings(), replay=False)

    assert seen["timeout_seconds"] == script.CALL_TIMEOUT_S == 300.0
    assert {"caps", "thinking_level", "max_output_tokens", "call_timeout_s"} <= set(script.FIXED)


def test_a_campaigns_own_outputs_are_its_records_header_reports_and_replay():
    own = script.own_outputs(ROOT / "experiments" / "w3" / "p_select_35_records.jsonl")
    assert own == [
        "experiments/w3/p_select_35_records.jsonl",
        "experiments/w3/p_select_35_records_campaign.json",
        "experiments/w3/p_select_35_records_official_reports/",
        "experiments/w3/p_select_35_records_replay.json",
        "experiments/w3/p_select_35_records_halts.jsonl",
        "experiments/w3/p_select_35_records_incomplete.json",
    ]


def test_a_clean_tree_selection_refuses_a_dirty_tree_before_loading_anything(
    no_loading, tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(script, "tree_problem", lambda *a: "uncommitted changes: x.py")
    records = ROOT / "experiments" / "w3" / "never_written_records.jsonl"
    code = script.main(
        ["--name", "t", "--records", str(records), "--select", "w3-p-select",
         "--model", "gemini-3.1-flash-lite", "--conditions", "P"]
    )  # fmt: skip

    assert code == 2
    assert "clean, committed tree: uncommitted changes: x.py" in capsys.readouterr().err
    assert not records.exists()


def test_a_p_campaign_header_carries_ps_prompt_fingerprints_and_others_do_not():
    assert "P" not in script.prompts(["B0", "B1"])
    p = script.prompts(["P"])["P"]
    assert set(p["roles"]) == {
        "explainer", "testgen", "test_review", "codegen", "debugger", "docwriter", "system",
    }  # fmt: skip
    assert p["budgets"]["codegen"] == 20 and p["graph_version"] == "p-v3"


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


def test_tasks_are_loaded_from_the_verified_copy_and_its_revision_is_fixed(tmp_path):
    from devagent.swe.dataset_copy import write_dataset_copy
    from devagent.swe.tasks import read_rows_jsonl

    rows = read_rows_jsonl(ROOT / "backend" / "tests" / "fixtures" / "swe_rebench_rows.jsonl")
    write_dataset_copy(tmp_path, rows)
    args = script.argparse.Namespace(dataset_dir=str(tmp_path))
    copy = script.dataset_copy(args, settings=None)
    wanted = next(iter(rows.values()))[0]["instance_id"]

    tasks = script.load_tasks([wanted], copy)

    assert list(tasks) == [wanted]
    assert copy.describe()["local_copy_sha256"] == copy.sha256
    assert "dataset" in script.FIXED  # a resume may not switch copies
    with pytest.raises(script.ModeError, match="not in the dataset"):
        script.load_tasks(["nobody__nothing-1"], copy)


def test_a_missing_dataset_copy_stops_the_run_before_any_model(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(script, "GeminiProvider", None)
    settings = script.argparse.Namespace(state_dir=tmp_path / "state")
    args = script.argparse.Namespace(dataset_dir=None)

    with pytest.raises(script.DatasetCopyError, match="snapshot_dataset.py"):
        script.dataset_copy(args, settings)


def test_snapshot_dataset_writes_a_copy_campaigns_can_open(tmp_path, capsys):
    spec = importlib.util.spec_from_file_location(
        "devagent_snapshot_dataset", ROOT / "scripts" / "snapshot_dataset.py"
    )
    snapshot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(snapshot)
    fixture = ROOT / "backend" / "tests" / "fixtures" / "swe_rebench_rows.jsonl"

    assert snapshot.main(["--out", str(tmp_path), "--rows-jsonl", str(fixture)]) == 0

    copy = script.dataset_copy(script.argparse.Namespace(dataset_dir=str(tmp_path)), None)
    assert copy.sha256 in capsys.readouterr().out
    with pytest.raises(Exception, match="not pinned"):
        snapshot.main(["--out", str(tmp_path), "--rows-jsonl", str(fixture), "--revision", "main"])


def test_no_evaluation_pool_id_appears_in_experiments_w2():
    pools = json.loads(script.POOLS.read_text(encoding="utf-8"))
    evaluation = [e["instance_id"] for e in pools["evaluation"]]
    found = []
    for path in (ROOT / "experiments" / "w2").rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [(path.name, i) for i in evaluation if i in text]
    assert found == []
