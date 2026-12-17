"""Gold/empty validation and official-grader agreement, with fakes (no Docker)."""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from devagent.swe import validation
from devagent.swe.sandbox import PatchResult, ProcResult, SandboxError, TestRunResult
from devagent.swe.tasks import normalise_row, read_rows_jsonl
from devagent.swe.validation import TaskValidation, measure_disk, summarise, validate_task

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"
F2P = "tests/test_alpha.py::test_issue_1"
P2P = "tests/test_alpha.py::test_basic"

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "validate_harness.py"
_spec = importlib.util.spec_from_file_location("devagent_validate_harness", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_validate_harness"] = script
_spec.loader.exec_module(script)

DF = "Filesystem 1024-blocks Used Available Capacity Mounted\noverlay 1000 300 700 30% /\n"
INSPECT = json.dumps([{"Id": "sha256:i", "RepoDigests": ["img@sha256:d"], "Size": 2_000_000}])


@pytest.fixture
def task():
    return normalise_row(copy.deepcopy(read_rows_jsonl(FIXTURE)["2026_02"][0]))


class Runner:
    def __init__(self, *, present=True, df=DF):
        self.present = present
        self.df = df
        self.calls = []

    def __call__(self, argv, *, timeout=None, input=None):
        self.calls.append(list(argv))
        joined = " ".join(argv)
        if "image inspect" in joined:
            return ProcResult(0 if self.present else 1, INSPECT.encode(), b"")
        if "docker pull" in joined:
            self.present = True
            return ProcResult(0, b"", b"", seconds=3.0)
        if " df " in joined:
            return ProcResult(0, self.df.encode(), b"")
        return ProcResult(0, b"", b"")


def run(statuses, parsed=None):
    parsed = parsed if parsed is not None else {k: v for k, v in statuses.items() if v != "MISSING"}
    return TestRunResult(statuses, parsed, 0, False, False, True, 1.5, "log")


class FakeBox:
    """Answers run_tests by phase: gold boxes see the patch, empty ones do not."""

    def __init__(self, *, gold_status="PASSED", empty_status="FAILED", patch_ok=True, test_ok=True):
        self.gold_status, self.empty_status = gold_status, empty_status
        self.patch_ok, self.test_ok = patch_ok, test_ok
        self.patched = False
        self.entered = self.exited = 0

    def __call__(self, image):
        box = copy.copy(self)
        box.patched = False
        self.last = box
        return box

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return None

    def apply_patch(self, diff):
        self.patched = True
        return PatchResult(self.patch_ok, "git apply --verbose" if self.patch_ok else None, "out")

    def apply_test_patch(self, plan, diff):
        return PatchResult(self.test_ok, "git apply --verbose" if self.test_ok else None, "t")

    def run_tests(self, plan, ids):
        status = self.gold_status if self.patched else self.empty_status
        statuses = {i: (status if i == F2P else "PASSED") for i in ids}
        return run(statuses)


def official(resolved=True):
    return lambda iid: {"resolved": resolved}


class TestValidateTask:
    def test_a_good_task_is_valid_and_agrees(self, task):
        runner = Runner(present=False)
        rec = validate_task(task, runner=runner, sandbox_factory=FakeBox(), official=official())
        assert rec.valid and rec.agrees is True and rec.error is None
        assert rec.gold["resolved"] and rec.empty["all_fail_to_pass_fail"]
        assert rec.image_info["size_bytes"] == 2_000_000
        assert rec.image_info["pull_seconds"] == 3.0 and not rec.image_info["already_present"]
        assert set(rec.disk) >= {"before_pull", "after_pull", "after_prune", "validation_seconds"}
        assert rec.disk["before_pull"] == {
            "total_bytes": 1000 * 1024,
            "used_bytes": 300 * 1024,
            "free_bytes": 700 * 1024,
        }
        assert ["docker", "image", "rm", "--force", task.public.docker_image] in runner.calls

    def test_a_gold_failure_is_invalid(self, task):
        rec = validate_task(
            task, runner=Runner(), sandbox_factory=FakeBox(gold_status="FAILED"), official=None
        )
        assert not rec.valid and rec.gold["resolved"] is False
        assert rec.gold["report"]["FAIL_TO_PASS"]["failure"] == [F2P]
        assert rec.agrees is None

    def test_a_passing_empty_run_is_invalid(self, task):
        rec = validate_task(task, runner=Runner(), sandbox_factory=FakeBox(empty_status="PASSED"))
        assert not rec.valid and rec.empty["fail_to_pass_passing"] == [F2P]

    def test_a_missing_test_in_the_empty_run_counts_as_failing(self, task):
        rec = validate_task(task, runner=Runner(), sandbox_factory=FakeBox(empty_status="MISSING"))
        assert rec.valid

    def test_a_patch_that_does_not_apply_is_unresolved(self, task):
        rec = validate_task(task, runner=Runner(), sandbox_factory=FakeBox(patch_ok=False))
        assert rec.gold["resolved"] is False and "run" not in rec.gold

    def test_a_test_patch_that_does_not_apply_fails_both_checks(self, task):
        rec = validate_task(task, runner=Runner(), sandbox_factory=FakeBox(test_ok=False))
        assert rec.gold["resolved"] is False and rec.empty["all_fail_to_pass_fail"] is False

    def test_disagreement_is_reported(self, task):
        rec = validate_task(
            task, runner=Runner(), sandbox_factory=FakeBox(), official=official(False)
        )
        assert rec.agrees is False

    def test_an_official_error_is_recorded_not_raised(self, task):
        def broken(iid):
            raise RuntimeError("no official report")

        rec = validate_task(task, runner=Runner(), sandbox_factory=FakeBox(), official=broken)
        assert "no official report" in rec.official["error"] and rec.agrees is None
        assert rec.valid  # our own verdict stands; agreement is unknown

    def test_a_sandbox_error_is_recorded_and_the_image_still_pruned(self, task):
        def factory(image):
            raise SandboxError("could not start")

        runner = Runner()
        rec = validate_task(task, runner=runner, sandbox_factory=factory)
        assert rec.error == "could not start" and not rec.valid
        assert any(c[:3] == ["docker", "image", "rm"] for c in runner.calls)

    def test_no_prune_keeps_the_image(self, task):
        runner = Runner()
        rec = validate_task(task, runner=runner, sandbox_factory=FakeBox(), prune=False)
        assert "after_prune" not in rec.disk
        assert not any(c[:3] == ["docker", "image", "rm"] for c in runner.calls)

    def test_run_install_reaches_the_plan(self, task):
        seen = {}

        class Box(FakeBox):
            def run_tests(self, plan, ids):
                seen["run_install"] = plan.run_install
                return super().run_tests(plan, ids)

        validate_task(task, runner=Runner(), sandbox_factory=Box(), run_install=True)
        assert seen["run_install"] is True


class TestDisk:
    def test_unparseable_df_is_an_error_not_a_crash(self):
        assert "error" in measure_disk(runner=Runner(df="garbage"))


class TestSummary:
    def test_summary_counts(self):
        good = TaskValidation("a", "i", image_info={"size_bytes": 10, "pull_seconds": 1.5})
        good.gold, good.empty, good.official = (
            {"resolved": True},
            {"all_fail_to_pass_fail": True},
            {"resolved": True},
        )
        bad = TaskValidation("b", "i", image_info={"size_bytes": 30, "pull_seconds": 2.0})
        bad.gold, bad.empty, bad.official = (
            {"resolved": False},
            {"all_fail_to_pass_fail": True},
            {"resolved": True},
        )
        unknown = TaskValidation("c", "i", error="pull failed")
        s = summarise([good, bad, unknown])
        assert s["valid"] == 1 and s["invalid"] == ["b", "c"]
        assert s["official_compared"] == 2 and s["official_agree"] == 1
        assert s["official_disagree"] == ["b"]
        assert s["image_bytes_total"] == 40 and s["image_bytes_max"] == 30
        assert s["pull_seconds_total"] == 3.5
        assert good.describe()["agrees_with_official"] is True


class TestScript:
    @pytest.fixture
    def pools(self, tmp_path):
        path = tmp_path / "pools.json"
        dev = [{"instance_id": "alpha__alpha-1"}, {"instance_id": "beta__beta-2"}]
        path.write_text(json.dumps({"development": dev, "evaluation": []}))
        return path

    def _main(self, pools, tmp_path, *extra, validate=None):
        out = tmp_path / "out.json"
        argv = ["--pools-file", str(pools), "--rows-jsonl", str(FIXTURE), "--out", str(out)]
        code = script.main(
            [*argv, "--no-official", *extra], validate=validate or self._fake_validate
        )
        return code, out

    @staticmethod
    def _fake_validate(task, **kw):
        rec = TaskValidation(task.instance_id, task.public.docker_image)
        rec.gold, rec.empty = {"resolved": True}, {"all_fail_to_pass_fail": True}
        rec.official = {"seen_kwargs": sorted(kw)}
        return rec

    def test_the_first_n_dev_tasks_are_validated_and_written(self, pools, tmp_path):
        code, out = self._main(pools, tmp_path, "--n", "2")
        data = json.loads(out.read_text())
        assert code == 0
        assert [t["instance_id"] for t in data["tasks"]] == ["alpha__alpha-1", "beta__beta-2"]
        assert data["summary"]["valid"] == 2 and data["official_harness"] is None
        assert data["prune"] is True and data["sandbox"]["network"] == "none"

    def test_n_limits_the_selection(self, pools, tmp_path):
        _, out = self._main(pools, tmp_path, "--n", "1", "--no-prune")
        data = json.loads(out.read_text())
        assert len(data["tasks"]) == 1 and data["prune"] is False

    def test_an_invalid_task_makes_the_exit_code_non_zero(self, pools, tmp_path):
        def bad(task, **kw):
            rec = self._fake_validate(task, **kw)
            rec.gold = {"resolved": False}
            return rec

        code, _ = self._main(pools, tmp_path, validate=bad)
        assert code == 1

    def test_only_the_development_pool_is_allowed(self, pools, tmp_path, capsys):
        out = tmp_path / "x.json"
        argv = ["--pool", "eval", "--pools-file", str(pools), "--out", str(out)]
        assert script.main(argv) == 2
        assert "development-pool tasks only" in capsys.readouterr().err

    def test_an_unknown_task_is_refused(self, tmp_path, capsys):
        pools = tmp_path / "p.json"
        pools.write_text(json.dumps({"development": [{"instance_id": "nope__nope-1"}]}))
        code, _ = self._main(pools, tmp_path)
        assert code == 2 and "not in the dataset" in capsys.readouterr().err


class TestOfficialGrader:
    @staticmethod
    def _fake_run(calls, tmp_path, model="gold", instance="x__y-1"):
        def fake_run(argv, cwd, **kw):
            calls.update(argv=argv, cwd=cwd, env=kw.get("env"))
            report = tmp_path / f"logs/run_evaluation/rid/{model}/{instance}/report.json"
            report.parent.mkdir(parents=True)
            report.write_text(json.dumps({instance: {"resolved": True}}))
            return subprocess.CompletedProcess(argv, 0, "", "")

        return fake_run

    def test_it_runs_the_fork_and_reads_its_report(self, tmp_path, monkeypatch):
        calls = {}
        task = "alpha__alpha-1"  # listed in two splits, like every SWE-rebench task
        monkeypatch.setattr(
            validation.subprocess, "run", self._fake_run(calls, tmp_path, instance=task)
        )
        copy = self._copy(tmp_path)
        grade = script.official_grader(Path("/venv/python"), tmp_path, "rid", 900, copy)
        assert grade(task)["resolved"] is True
        argv = calls["argv"]
        assert argv[:3] == ["/venv/python", "-m", "swebench.harness.run_evaluation"]
        assert argv[argv.index("--predictions_path") + 1] == "gold"
        assert argv[argv.index("--namespace") + 1] == "swerebench"
        assert argv[argv.index("--instance_ids") + 1] == task
        # The task's one row of the pinned copy, never the Hub's moving main.
        dataset = Path(argv[argv.index("--dataset_name") + 1])
        rows = [json.loads(line) for line in dataset.read_text().splitlines()]
        assert [r["instance_id"] for r in rows] == [task]
        assert calls["env"]["HF_DATASETS_OFFLINE"] == "1"
        assert calls["cwd"] == tmp_path

    @staticmethod
    def _copy(tmp_path):
        from devagent.swe.dataset_copy import write_dataset_copy

        return write_dataset_copy(tmp_path / "datasets", read_rows_jsonl(FIXTURE))

    def test_the_validation_grader_refuses_an_unpinned_revision(self, tmp_path):
        from dataclasses import replace

        from devagent.swe.dataset_copy import UnpinnedRevision

        unpinned = replace(self._copy(tmp_path), revision="main")
        with pytest.raises(UnpinnedRevision):
            script.official_grader(Path("p"), tmp_path, "rid", 900, unpinned)

    def test_validation_without_a_dataset_copy_is_refused(self, tmp_path, capsys):
        pools = tmp_path / "p.json"
        pools.write_text(json.dumps({"development": [{"instance_id": "alpha__alpha-1"}]}))
        argv = ["--pools-file", str(pools), "--dataset-dir", str(tmp_path / "none"),
                "--out", str(tmp_path / "o.json")]  # fmt: skip
        assert script.main(argv) == 2
        assert "snapshot_dataset.py" in capsys.readouterr().err

    def test_a_predictions_file_is_read_from_its_model_directory(self, tmp_path, monkeypatch):
        calls = {}
        monkeypatch.setattr(
            validation.subprocess, "run", self._fake_run(calls, tmp_path, model="agent_x")
        )
        out = validation.run_official_grader(
            "x__y-1",
            python=Path("p"),
            workdir=tmp_path,
            run_id="rid",
            dataset="d",
            predictions="/tmp/preds.json",
            model_name="agent_x",
        )
        assert out["resolved"] is True and "agent_x" in out["report_path"]
        assert calls["argv"][calls["argv"].index("--predictions_path") + 1] == "/tmp/preds.json"

    @pytest.mark.parametrize("offline", [False, True])
    def test_offline_keeps_the_process_off_the_hub(self, tmp_path, monkeypatch, offline):
        seen = {}

        def fake_run(argv, cwd, **kw):
            seen.update(kw)
            report = tmp_path / "logs/run_evaluation/rid/gold/x__y-1/report.json"
            report.parent.mkdir(parents=True)
            report.write_text(json.dumps({"x__y-1": {"resolved": False}}))
            return subprocess.CompletedProcess(argv, 0, "", "")

        monkeypatch.setattr(validation.subprocess, "run", fake_run)
        validation.run_official_grader(
            "x__y-1", python=Path("p"), workdir=tmp_path, run_id="rid", dataset="d.jsonl",
            offline=offline,
        )  # fmt: skip
        if offline:
            assert seen["env"]["HF_HUB_OFFLINE"] == "1"
            assert seen["env"]["HF_DATASETS_OFFLINE"] == "1"
        else:
            assert seen["env"] is None

    def test_a_missing_report_raises_with_the_output(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            validation.subprocess,
            "run",
            lambda argv, cwd, **kw: subprocess.CompletedProcess(argv, 1, "", "boom"),
        )
        grade = script.official_grader(Path("p"), tmp_path, "rid", 900, self._copy(tmp_path))
        with pytest.raises(RuntimeError, match="boom"):
            grade("alpha__alpha-1")
