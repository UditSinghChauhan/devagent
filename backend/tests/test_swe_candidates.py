"""W3 T3: gold/empty validation under both graders (devagent.swe.candidates), offline."""

from __future__ import annotations

import importlib.util
import itertools
import json
import sys
from pathlib import Path

import pytest

from devagent.swe.candidates import (
    EMPTY_CHECK_PATCH,
    EMPTY_CHECK_PATH,
    classify,
    gold_patch_checks,
    validate_candidate,
)
from devagent.swe.patch import changed_paths, is_artifact_path, is_test_path
from devagent.swe.sandbox import ImageInfo, SandboxError
from devagent.swe.tasks import read_rows_jsonl, tasks_from_splits

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "backend" / "tests" / "fixtures" / "swe_rebench_rows.jsonl"
TASK = tasks_from_splits(read_rows_jsonl(FIXTURE))[0]
F2P = list(TASK.evaluation.FAIL_TO_PASS)


def _file(path: str, body: str = "+x\n") -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-y\n{body}"


def _info(image: str) -> ImageInfo:
    return ImageInfo(image, "sha256:1", "digest", 5_000_000_000, 12.5, False)


class Graders:
    """Scripted graders: ``outcomes[(grader, label)] = (resolved, f2p_passing)``."""

    def __init__(self, tmp_path: Path, outcomes=None, raises=None):
        self.tmp_path, self.calls = tmp_path, []
        self.outcomes = outcomes or {}
        self.raises = raises or {}
        self.counter = itertools.count()

    def default(self, label):
        return (False, []) if label == "empty" else (True, F2P)

    def ours(self, task, patch, label):
        self.calls.append(("ours", label, patch))
        if ("ours", label) in self.raises:
            raise self.raises[("ours", label)]
        resolved, passing = self.outcomes.get(("ours", label), self.default(label))
        return {
            "resolved": resolved,
            "report": {
                "resolved": resolved,
                "FAIL_TO_PASS": {"success": passing, "failure": []},
                "PASS_TO_PASS": {"success": [], "failure": []},
            },
        }

    def official(self, task, patch, label):
        self.calls.append(("official", label, patch))
        if ("official", label) in self.raises:
            raise self.raises[("official", label)]
        resolved, passing = self.outcomes.get(("official", label), self.default(label))
        path = self.tmp_path / f"report-{next(self.counter)}.json"
        status = {"FAIL_TO_PASS": {"success": passing, "failure": []}}
        path.write_text(
            json.dumps({task.instance_id: {"resolved": resolved, "tests_status": status}})
        )
        return {"resolved": resolved, "report_path": str(path)}


def _validate(graders, pull=_info):
    ticks = itertools.count()
    return validate_candidate(
        TASK, ours=graders.ours, official=graders.official, pull=pull,
        clock=lambda: float(next(ticks)),
    )  # fmt: skip


# --- the empty check and the gold patch checks ----------------------------------------


def test_the_empty_check_patch_adds_one_inert_file_that_no_rule_drops():
    assert changed_paths(EMPTY_CHECK_PATCH) == [EMPTY_CHECK_PATH]
    assert not is_test_path(EMPTY_CHECK_PATH) and not is_artifact_path(EMPTY_CHECK_PATH)
    assert not EMPTY_CHECK_PATH.endswith(".py") and "/" not in EMPTY_CHECK_PATH
    assert EMPTY_CHECK_PATCH.strip()  # the official grader skips an empty prediction


def test_gold_patch_checks_list_dropped_files_and_pytest_configuration():
    patch = "".join(
        [
            _file("src/pkg/mod.py"),
            _file("tests/test_mod.py"),
            _file("conftest.py"),
            _file("pyproject.toml", "+[tool.pytest.ini_options]\n"),
            _file("sub/pyproject.toml", "+[project]\n"),
            _file("setup.cfg"),
            _file("tox.ini"),
            _file("docs/old.orig"),
        ]
    )

    checks = gold_patch_checks(patch)

    assert {d["path"]: d["why"] for d in checks["dropped"]} == {
        "tests/test_mod.py": "test file",
        "conftest.py": "test file",
        "docs/old.orig": "artifact",
    }
    assert checks["pytest_config"] == ["conftest.py", "pyproject.toml", "setup.cfg", "tox.ini"]
    assert len(checks["gold_files"]) == 8


# --- one task ---------------------------------------------------------------------------


def test_a_task_whose_every_run_behaves_is_valid(tmp_path):
    graders = Graders(tmp_path)

    record = _validate(graders)

    assert record["status"] == "valid" and record["reasons"] == []
    labels = [(r["grader"], r["label"]) for r in record["runs"]]
    assert labels == [
        (g, label)
        for label in ("gold-1", "gold-2", "gold-3", "empty")
        for g in ("ours", "official")
    ]
    gold_patches = {p for g, label, p in graders.calls if label != "empty"}
    assert gold_patches == {TASK.evaluation.patch}
    assert {p for g, label, p in graders.calls if label == "empty"} == {EMPTY_CHECK_PATCH}
    assert record["gold_seconds"] == {"ours": [1.0, 1.0, 1.0], "official": [1.0, 1.0, 1.0]}
    assert record["image_info"]["size_bytes"] == 5_000_000_000
    assert all(r["f2p_passing"] == F2P for r in record["runs"] if r["kind"] == "gold")


def test_one_unresolved_gold_run_makes_the_task_invalid_and_is_a_disagreement(tmp_path):
    record = _validate(Graders(tmp_path, outcomes={("official", "gold-2"): (False, [])}))

    assert record["status"] == "invalid"
    assert record["reasons"] == ["gold_unresolved: official gold-2", "graders_disagree: gold-2"]


def test_an_empty_check_that_passes_a_fail_to_pass_test_is_invalid(tmp_path):
    record = _validate(Graders(tmp_path, outcomes={("ours", "empty"): (False, F2P[:1])}))

    assert record["status"] == "invalid"
    assert record["reasons"] == ["empty_passes_fail_to_pass: ours"]


def test_an_empty_check_that_resolves_is_invalid(tmp_path):
    outcomes = {("ours", "empty"): (True, F2P), ("official", "empty"): (True, F2P)}

    record = _validate(Graders(tmp_path, outcomes=outcomes))

    assert "empty_resolves: ours" in record["reasons"]
    assert "empty_resolves: official" in record["reasons"]


def test_an_image_that_cannot_be_pulled_is_invalid_and_nothing_is_graded(tmp_path):
    graders = Graders(tmp_path)

    def broken(image):
        raise SandboxError("pull failed")

    record = _validate(graders, pull=broken)

    assert record["status"] == "invalid" and record["reasons"][0].startswith("image_pull_failed")
    assert graders.calls == [] and record["runs"] == []


def test_a_container_that_will_not_start_is_invalid(tmp_path):
    graders = Graders(tmp_path, raises={("ours", "gold-1"): SandboxError("no start")})

    record = _validate(graders)

    assert record["status"] == "invalid"
    assert record["reasons"][0].startswith("container_failed")
    assert len(graders.calls) == 1


def test_a_grader_crash_is_an_infrastructure_error_not_a_verdict(tmp_path):
    graders = Graders(tmp_path, raises={("official", "gold-3"): RuntimeError("no official report")})

    record = _validate(graders)

    assert record["status"] == "error"
    assert record["reasons"] == ["official gold-3: RuntimeError: no official report"]


def test_classify_does_not_call_a_missing_official_verdict_a_disagreement():
    runs = [{"kind": "gold", "label": "gold-1", "grader": "ours", "verdict": {"resolved": True}}]

    assert classify(runs) == ("valid", [])


# --- the script ---------------------------------------------------------------------------


def _script():
    spec = importlib.util.spec_from_file_location(
        "devagent_validate_candidates", ROOT / "scripts" / "validate_candidates.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _script()


def test_the_evaluation_pool_needs_the_w3_validation_flag(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(script, "open_dataset_copy", None)

    code = script.main(["--pool", "evaluation", "--out", str(tmp_path / "r.json")])

    assert code == 2 and "--w3-validation" in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()


def test_the_development_selection_is_the_pool_minus_w1s_validated_tasks():
    ids = script.select("development", script.POOLS, script.W1_VALIDATION)
    w1 = {t["instance_id"] for t in json.loads(script.W1_VALIDATION.read_text())["tasks"]}
    pool = [e["instance_id"] for e in json.loads(script.POOLS.read_text())["development"]]

    assert ids == [i for i in pool if i not in w1] and len(ids) == 4


def test_batch_a_is_the_first_30_valid_in_draw_order():
    order = [f"t{i}" for i in range(40)]
    records = [{"instance_id": i, "status": "invalid" if n % 7 == 0 else "valid"}
               for n, i in enumerate(reversed(order))]  # fmt: skip

    a, b = script.batches(records, order)

    valid = [
        i for i in order if next(r for r in records if r["instance_id"] == i)["status"] == "valid"
    ]
    assert a == valid[:30] and b == valid[30:]


def test_the_report_renders_pending_and_finished_tasks(tmp_path):
    record = {
        "instance_id": "a__b-1", "status": "invalid", "reasons": ["gold_unresolved: ours gold-1"],
        "image_info": {"size_bytes": 2_000_000_000}, "gold_seconds": {"ours": [1.0]},
        "patch_rule": {"dropped": [], "pytest_config": ["tox.ini"], "gold_files": []},
        "image_kept": False,
    }  # fmt: skip
    report = {"pools": {"evaluation": {"order": ["a__b-1", "c__d-2"], "tasks": [record]}}}

    script.write(tmp_path / "v.json", report)

    text = (tmp_path / "v.md").read_text()
    assert "| 2 | `c__d-2` | pending |" in text and "gold_unresolved" in text
    saved = json.loads((tmp_path / "v.json").read_text())
    assert saved["pools"]["evaluation"]["summary"]["gold_pytest_config"] == {"a__b-1": ["tox.ini"]}
    assert saved["batch_a"] == []


def test_no_evaluation_pool_id_appears_in_experiments_w3_outside_the_validation_report():
    pools = json.loads(script.POOLS.read_text(encoding="utf-8"))
    evaluation = [e["instance_id"] for e in pools["evaluation"]]
    found = []
    for path in (ROOT / "experiments" / "w3").rglob("*"):
        if path.is_file() and not path.name.startswith("validation_report."):
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [(path.name, i) for i in evaluation if i in text]
    assert found == []


class FakeCopy:
    revision = "34d5a58864acf91613740a09ec5d205228dcfa39"
    sha256 = "0" * 64

    def describe(self):
        return {"revision": self.revision, "local_copy_sha256": self.sha256}


@pytest.fixture
def fake_run(tmp_path, monkeypatch):
    """``main`` over the fixture's tasks with fake graders, Docker and dataset copy."""
    rows = read_rows_jsonl(FIXTURE)
    ids = [t.instance_id for t in tasks_from_splits(rows)]
    pools = tmp_path / "pools.json"
    pools.write_text(json.dumps({"evaluation": [{"instance_id": i} for i in ids]}))
    state = {"statuses": {}, "removed": [], "validated": [], "down": None}
    monkeypatch.setattr(script, "open_dataset_copy", lambda path: FakeCopy())
    monkeypatch.setattr(script, "read_dataset_copy", lambda copy: rows)
    monkeypatch.setattr(script, "OfficialGrader", lambda **kwargs: None)
    monkeypatch.setattr(script, "remove_image", state["removed"].append)
    monkeypatch.setattr(script, "infrastructure_down", lambda: state["down"])

    def validate(task, **kwargs):
        state["validated"].append(task.instance_id)
        status = state["statuses"].get(task.instance_id, "valid")
        return {
            "instance_id": task.instance_id, "image": task.public.docker_image,
            "status": status, "reasons": [] if status == "valid" else ["x"],
            "image_info": {"size_bytes": 1}, "runs": [],
            "patch_rule": {"dropped": [], "pytest_config": [], "gold_files": []},
        }  # fmt: skip

    monkeypatch.setattr(script, "validate_candidate", validate)
    argv = ["--pool", "evaluation", "--w3-validation", "--pools-file", str(pools),
            "--out", str(tmp_path / "v.json"), "--dataset-dir", str(tmp_path)]  # fmt: skip
    return ids, state, argv, tmp_path / "v.json"


def test_main_keeps_valid_images_resumes_and_retries_only_unclassified_tasks(fake_run):
    ids, state, argv, out = fake_run
    state["statuses"] = {ids[0]: "invalid", ids[-1]: "error"}

    assert script.main(argv) == 0

    report = json.loads(out.read_text())
    assert report["batch_a"] == ids[1:-1]
    kept = {r["instance_id"]: r["image_kept"] for r in report["pools"]["evaluation"]["tasks"]}
    assert kept == {i: i in ids[1:-1] for i in ids}
    assert len(state["removed"]) == 2  # the invalid and the errored task's images

    state["validated"].clear()
    state["statuses"] = {}
    assert script.main(argv) == 0
    assert state["validated"] == [ids[-1]]  # only the unclassified task runs again
    assert json.loads(out.read_text())["batch_a"] == ids[1:]


def test_main_stops_before_a_task_when_the_infrastructure_is_down(fake_run, capsys):
    ids, state, argv, out = fake_run
    state["down"] = "DNS cannot resolve registry-1.docker.io"

    assert script.main(argv) == 3

    assert state["validated"] == [] and "stopped before" in capsys.readouterr().out
    assert json.loads(out.read_text())["pools"]["evaluation"]["tasks"] == []


@pytest.mark.parametrize("failure", ["dns", "docker"])
def test_validation_stops_when_dns_or_docker_is_down(monkeypatch, failure):
    def no_dns(*args, **kwargs):
        raise OSError("Temporary failure in name resolution")

    class Done:
        returncode = 1

    if failure == "dns":
        monkeypatch.setattr(script.socket, "getaddrinfo", no_dns)
    else:
        monkeypatch.setattr(script.socket, "getaddrinfo", lambda *a, **k: [])
        monkeypatch.setattr(script.subprocess, "run", lambda *a, **k: Done())

    reason = script.infrastructure_down()

    assert reason and ("DNS" in reason if failure == "dns" else "docker" in reason)
