"""``--mode eval`` end to end on a real git repository: start, stop, resume, outside change.

The script, the campaign, git and the dataset copy are real. The model, the containers and
the graders are stand-ins, so nothing here makes a request or needs Docker.
"""

# ruff: noqa: F811 - pytest fixtures imported from the campaign's own tests

from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from test_campaign_cron_script import cron
from test_run_campaign_script import ROOT, script
from test_swe_campaign import (  # noqa: F401 - fixtures
    Killed,
    ScriptedModel,
    World,
    base_task,
    fixed_grader,
    world,
)

from devagent.swe import campaign as campaign_module
from devagent.swe.dataset_copy import write_dataset_copy
from devagent.swe.manifest import build_pools
from devagent.swe.tasks import parse_cutoff, read_rows_jsonl, tasks_from_splits

FIXTURE = ROOT / "backend" / "tests" / "fixtures" / "swe_rebench_rows.jsonl"


def git(root, *args):
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout  # fmt: skip


class EvalWorld:
    def __init__(self, world: World, tmp_path, monkeypatch, make_settings):
        self.world, self.tmp = world, tmp_path
        self.repo = tmp_path / "project"
        self.repo.mkdir()
        (self.repo / "code.py").write_text("x = 1\n")
        (self.repo / ".gitignore").write_text("state/\n.cache/\n")

        rows = read_rows_jsonl(FIXTURE)
        write_dataset_copy(tmp_path / "datasets", rows)
        self.manifest = json.loads(
            json.dumps(
                build_pools(
                    tasks_from_splits(rows), parse_cutoff("2000-01"), seed=0, allow_shortfall=True
                ).describe()
            )
        )
        self.manifest["status"] = "frozen"
        # One task in batch A, so a run is short.
        for entry in self.manifest["evaluation"][1:]:
            entry["batch"] = "B"
        self.rehash()

        self.records = self.repo / "experiments" / "records.jsonl"
        self.records.parent.mkdir()
        (self.records.parent / "README").write_text("results\n")
        git(self.repo, "init", "-q")
        self.commit("start")

        self.remaining, self.model = [450], ScriptedModel()
        self.used_up_after = None
        limiter = SimpleNamespace(
            remaining_today=lambda model: self.remaining[0],
            usage=lambda model: {"requests": 0, "tokens": 0},
        )
        monkeypatch.setattr(script, "ROOT", self.repo)
        settings = make_settings(DEVAGENT_CACHE_PERSIST="true")
        monkeypatch.setattr(script, "get_settings", lambda: settings)
        monkeypatch.setattr(
            script, "gateway", lambda settings, replay: (world.gateway(self.model), limiter, None)
        )
        monkeypatch.setattr(script, "DockerSandbox", world.sandbox)
        monkeypatch.setattr(script, "pull_image", lambda image: SimpleNamespace(image=image))
        monkeypatch.setattr(script, "remove_image", lambda image: None)
        monkeypatch.setattr(script, "first_problem", lambda: None)
        self.official = fixed_grader()
        self.on_grade = lambda: None

        def official(task, patch, label):
            self.on_grade()
            report = tmp_path / "report.json"
            report.write_text("{}")
            verdict = self.official(task, patch, label)
            return {**verdict, "report_path": str(report), "run_id": label.replace("/", "_")}

        monkeypatch.setattr(script, "OfficialGrader", lambda **kwargs: official)
        monkeypatch.setattr(script, "grade_ours", fixed_grader())
        for name, runner in world.runners.items():
            monkeypatch.setitem(campaign_module.RUNNERS, name, self.on_the_local_commit(runner))

    def on_the_local_commit(self, runner):
        """The fixture row's task, on the local repository's base commit."""
        commit = self.world.task.public.base_commit
        return lambda task, **kwargs: runner(
            task.model_copy(update={"base_commit": commit}), **kwargs
        )

    def rehash(self):
        from devagent.swe.manifest import pools_from_manifest

        tasks = {t.instance_id: t for t in tasks_from_splits(read_rows_jsonl(FIXTURE))}
        rebuilt = pools_from_manifest(self.manifest, tasks)
        self.manifest["manifest_hash"] = rebuilt.manifest_hash
        (self.repo / "manifest.json").write_text(json.dumps(self.manifest))

    def commit(self, message):
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message)

    def status(self):
        return (self.tmp / "status").read_text()

    def argv(self, *extra):
        return [
            "--mode", "eval", "--name", "eval-test", "--records", str(self.records),
            "--manifest", str(self.repo / "manifest.json"), "--batch", "A",
            "--conditions", "B0", "B1", "--dataset-dir", str(self.tmp / "datasets"),
            "--official-python", sys.executable, "--work-dir", str(self.tmp / "work"), *extra,
        ]  # fmt: skip

    def run(self, *extra):
        return script.main([*self.argv("--status-file", str(self.tmp / "status")), *extra])

    def cron(self):
        own = ["--lock", str(self.tmp / "lock"), "--status-file", str(self.tmp / "status")]
        return cron.main([*own, "--", *self.argv()], runner=script.main)

    def scored(self):
        lines = self.records.read_text().splitlines() if self.records.exists() else []
        return [json.loads(line) for line in lines]


@pytest.fixture
def eval_world(world, tmp_path, monkeypatch, make_settings):
    return EvalWorld(world, tmp_path, monkeypatch, make_settings)


def stop_after_the_first_attempt(w: EvalWorld):
    """The day's quota is gone once the first attempt is graded."""

    def spend():
        w.remaining[0] = 0

    w.on_grade = spend


def test_an_evaluation_campaign_starts_stops_and_resumes_over_its_own_outputs(eval_world):
    w = eval_world
    stop_after_the_first_attempt(w)

    assert w.run() == 3
    assert "state=waiting" in w.status() and len(w.scored()) == 1
    # The stop leaves the run's own records, header and reports uncommitted.
    changed = git(w.repo, "status", "--porcelain", "--untracked-files=all")
    assert "records.jsonl" in changed and "records_campaign.json" in changed
    assert "records_official_reports/" in changed

    w.on_grade, w.remaining[0] = (lambda: None), 450
    assert w.run() == 0
    records = w.scored()
    assert "state=done" in w.status() and len(records) == 2
    assert {r["condition"] for r in records} == {"B0", "B1"}
    assert all(r["git_revision"]["dirty"] is False and r["mode"] == "eval" for r in records)


def test_a_resume_after_the_records_were_committed_also_works(eval_world):
    w = eval_world
    stop_after_the_first_attempt(w)
    assert w.run() == 3
    w.commit("day one")

    w.on_grade, w.remaining[0] = (lambda: None), 450
    assert w.run() == 0 and len(w.scored()) == 2


def test_cron_resumes_a_killed_evaluation_campaign_and_then_leaves_it_alone(eval_world, capsys):
    w = eval_world
    w.world.kill_on = "COMPLETE_TASK_AND_SUBMIT"  # during B0's last step

    with pytest.raises(Killed):
        w.cron()
    assert len(w.scored()) < 2

    assert w.cron() == 0
    assert "state=done" in w.status() and len(w.scored()) == 2
    assert len(w.model.requests) == 6  # the lost turn's answer came from the cache

    assert w.cron() == 0
    assert "status is done" in capsys.readouterr().out and len(w.scored()) == 2


@pytest.mark.parametrize("change", ["tracked", "untracked"])
def test_an_evaluation_campaign_does_not_start_or_resume_over_an_outside_change(
    eval_world, capsys, change
):
    w = eval_world
    path = w.repo / ("code.py" if change == "tracked" else "new.py")

    path.write_text("x = 2\n")
    assert w.run() == 2
    assert path.name in capsys.readouterr().err and not w.records.exists()
    assert not w.model.requests

    git(w.repo, "stash", "-u", "-q")
    stop_after_the_first_attempt(w)
    assert w.run() == 3
    asked = len(w.model.requests)
    w.on_grade, w.remaining[0] = (lambda: None), 450
    path.write_text("x = 2\n")
    assert w.run() == 2
    assert path.name in capsys.readouterr().err
    assert len(w.scored()) == 1 and len(w.model.requests) == asked


def test_an_outside_change_during_the_run_halts_it_before_the_record_is_written(eval_world):
    w = eval_world
    w.on_grade = lambda: (w.repo / "code.py").write_text("x = 2\n")

    assert w.run() == 3
    assert "state=halted" in w.status() and "dirty tree" in w.status()
    assert w.scored() == []

    git(w.repo, "checkout", "-q", "code.py")  # undone: the kept attempt is recorded
    w.on_grade = lambda: None
    asked = len(w.model.requests)
    assert w.run() == 0
    assert len(w.scored()) == 2 and len(w.model.requests) == asked + 3


def test_a_commit_during_the_run_halts_it(eval_world):
    w = eval_world

    def commit():
        (w.repo / "code.py").write_text("x = 2\n")
        w.commit("a change")

    w.on_grade = commit
    assert w.run() == 3
    assert "HEAD moved" in w.status() and w.scored() == []


def test_records_outside_the_repository_are_refused_in_eval_mode(eval_world, capsys):
    w = eval_world
    w.records = w.tmp / "elsewhere.jsonl"
    assert w.run() == 2
    assert "inside the repository" in capsys.readouterr().err


# ---- the manifest


def test_the_campaign_header_names_its_manifest_and_a_resume_may_not_change_it(eval_world, capsys):
    w = eval_world
    stop_after_the_first_attempt(w)
    assert w.run() == 3
    header = json.loads((w.records.parent / "records_campaign.json").read_text())
    assert header["manifest"] == {
        "hash": w.manifest["manifest_hash"],
        "status": "frozen",
        "batch": "A",
    }

    # The same batch A inside another manifest.
    w.manifest["evaluation"][-1]["position"] = 99
    w.rehash()
    w.commit("another manifest")
    w.on_grade, w.remaining[0] = (lambda: None), 450
    assert w.run() == 2
    assert "manifest" in capsys.readouterr().err


def test_check_only_selects_and_stops_before_the_gateway(eval_world, capsys, monkeypatch):
    w = eval_world
    monkeypatch.setattr(script, "gateway", lambda *a, **k: pytest.fail("a gateway was built"))
    assert w.run("--check-only") == 0
    out = capsys.readouterr().out
    assert w.manifest["manifest_hash"] in out and "1 task" in out
    wanted = [e["instance_id"] for e in w.manifest["evaluation"] if e["batch"] == "A"]
    assert script.ids_digest(wanted) in out
    assert not any(e["instance_id"] in out for e in w.manifest["evaluation"])
    assert not w.records.exists()


# ---- a rehearsal


def make_rehearsal(w: EvalWorld):
    w.manifest["status"] = "rehearsal"
    w.manifest["evaluation"] = w.manifest["evaluation"][:1]
    w.rehash()
    w.commit("rehearsal")
    return w.manifest["evaluation"][0]["instance_id"]


def pools_file(w: EvalWorld, monkeypatch, *, development, evaluation=()):
    path = w.tmp / "pools.json"
    entries = {"development": development, "evaluation": evaluation}
    path.write_text(json.dumps({k: [{"instance_id": i} for i in v] for k, v in entries.items()}))
    monkeypatch.setattr(script, "POOLS", path)
    monkeypatch.setattr(script, "R5_DEVELOPMENT", path)


def test_a_rehearsal_manifest_runs_a_development_task_and_is_marked(eval_world, monkeypatch):
    w = eval_world
    task = make_rehearsal(w)
    pools_file(w, monkeypatch, development=[task])
    assert w.run("--name", "t8-rehearsal") == 0
    header = json.loads((w.records.parent / "records_campaign.json").read_text())
    assert header["manifest"]["status"] == "rehearsal"
    assert len(w.scored()) == 2


def test_a_rehearsal_refuses_a_task_outside_the_development_pools(eval_world, monkeypatch, capsys):
    w = eval_world
    task = make_rehearsal(w)
    pools_file(w, monkeypatch, development=["dev__task-1"], evaluation=[task])
    assert w.run("--name", "t8-rehearsal") == 2
    assert "refuses evaluation-pool" in capsys.readouterr().err and not w.model.requests


def test_a_rehearsal_is_named_as_one_and_an_evaluation_is_not(eval_world, monkeypatch, capsys):
    w = eval_world
    assert w.run("--name", "t8-rehearsal") == 2  # a frozen manifest
    task = make_rehearsal(w)
    pools_file(w, monkeypatch, development=[task])
    assert w.run() == 2
    assert capsys.readouterr().err.count("rehearsal") >= 2
    assert not w.model.requests
