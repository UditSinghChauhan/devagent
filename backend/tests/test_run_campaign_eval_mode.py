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

from devagent.llm.errors import AuthenticationError
from devagent.swe import campaign as campaign_module
from devagent.swe import incomplete
from devagent.swe.dataset_copy import write_dataset_copy
from devagent.swe.manifest import build_pools
from devagent.swe.pipeline import PState
from devagent.swe.sandbox import SandboxError
from devagent.swe.tasks import parse_cutoff, read_rows_jsonl, tasks_from_splits

FIXTURE = ROOT / "backend" / "tests" / "fixtures" / "swe_rebench_rows.jsonl"


def git(root, *args):
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout  # fmt: skip


P_PATCH = (
    "diff --git a/pkg/mod.py b/pkg/mod.py\n--- a/pkg/mod.py\n+++ b/pkg/mod.py\n"
    "@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2\n"
)


def stub_p(task, *, model_name, caps, checkpoint, **kwargs):
    """P's place in a campaign, without its pipeline (which has its own tests)."""
    state = PState(
        instance_id=task.instance_id, base_commit=task.base_commit, model_name=model_name,
        prompt={}, no_tool_prompt={}, caps=caps, status="submitted", patch=P_PATCH,
        pre_patch=P_PATCH, pre_patch_info={"declared": True},
    )  # fmt: skip
    checkpoint(state)
    return state


class EvalWorld:
    def __init__(self, world: World, tmp_path, monkeypatch, make_settings):
        self.world, self.tmp = world, tmp_path
        self.repo = tmp_path / "project"
        self.repo.mkdir()
        (self.repo / "code.py").write_text("x = 1\n")
        for path in ("backend/a.py", "scripts/a.py", "config/a.json", "pyproject.toml",
                     "docs/plan/PREREGISTRATION.md", "docs/notes.md"):  # fmt: skip
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text("one\n")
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
        settings = self.settings = make_settings(
            DEVAGENT_CACHE_PERSIST="true", DEVAGENT_STATE_DIR=str(tmp_path / "state")
        )
        monkeypatch.setattr(script, "get_settings", lambda: settings)
        monkeypatch.setattr(
            script, "gateway", lambda settings, replay: (world.gateway(self.model), limiter, None)
        )
        self.campaign_labels = []

        def sandbox(image, campaign=None):
            self.campaign_labels.append(campaign)
            return world.sandbox(image)

        self.cleaned = []
        monkeypatch.setattr(script, "DockerSandbox", sandbox)
        monkeypatch.setattr(
            script, "cleanup_campaign", lambda name, ids: self.cleaned.append((name, ids)) or []
        )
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
        self.ours = fixed_grader()
        monkeypatch.setattr(
            script, "grade_ours", lambda task, patch, label="", **kw: self.ours(task, patch, label)
        )
        monkeypatch.setitem(campaign_module.RUNNERS, "P", stub_p)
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
            "--conditions", "B0", "B1", "P", "--dataset-dir", str(self.tmp / "datasets"),
            "--official-python", sys.executable, "--work-dir", str(self.tmp / "work"), *extra,
        ]  # fmt: skip

    def run(self, *extra):
        return script.main([*self.argv("--status-file", str(self.tmp / "status")), *extra])

    def cron(self):
        own = ["--lock", str(self.tmp / "lock"), "--status-file", str(self.tmp / "status")]
        return cron.main([*own, "--", *self.argv()], runner=script.main)

    def lock_path(self):
        return self.settings.state_dir / "campaigns" / "eval-test.lock"

    def header(self):
        return json.loads((self.records.parent / "records_campaign.json").read_text())

    def head(self):
        return git(self.repo, "rev-parse", "HEAD").strip()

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
    assert "state=done" in w.status() and len(records) == 3
    assert {r["condition"] for r in records} == {"B0", "B1", "P"}
    assert all(r["git_revision"]["dirty"] is False and r["mode"] == "eval" for r in records)


def test_a_resume_after_the_records_were_committed_also_works(eval_world):
    w = eval_world
    stop_after_the_first_attempt(w)
    assert w.run() == 3
    w.commit("day one")

    w.on_grade, w.remaining[0] = (lambda: None), 450
    assert w.run() == 0 and len(w.scored()) == 3


def test_cron_resumes_a_killed_evaluation_campaign_and_then_leaves_it_alone(eval_world, capsys):
    w = eval_world
    w.world.kill_on = "COMPLETE_TASK_AND_SUBMIT"  # during B0's last step

    with pytest.raises(Killed):
        w.cron()
    assert len(w.scored()) < 3

    assert w.cron() == 0
    assert "state=done" in w.status() and len(w.scored()) == 3
    assert len(w.model.requests) == 6  # the lost turn's answer came from the cache

    assert w.cron() == 0
    assert "status is done" in capsys.readouterr().out and len(w.scored()) == 3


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
    assert w.run() == 0
    assert len(w.scored()) == 3 and len(w.model.requests) == 6  # none was asked twice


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

    # The same batch A inside another manifest: not even a fault fix may change it.
    w.manifest["evaluation"][-1]["position"] = 99
    w.rehash()
    w.commit("another manifest")
    w.on_grade, w.remaining[0] = (lambda: None), 450
    assert w.run() == 2
    assert "manifest" in capsys.readouterr().err
    assert w.run("--fault-fix", "a fault") == 2
    assert "configuration changed" in capsys.readouterr().err
    assert "code_changes" not in w.header()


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
    assert len(w.scored()) == 3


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


# ---- the code lock


def started(w: EvalWorld):
    """A campaign stopped after its first attempt, with quota again."""
    stop_after_the_first_attempt(w)
    assert w.run() == 3
    w.on_grade, w.remaining[0] = (lambda: None), 450


LOCKED = ["backend/a.py", "scripts/a.py", "config/a.json", "pyproject.toml",
          "docs/plan/PREREGISTRATION.md"]  # fmt: skip


@pytest.mark.parametrize("path", LOCKED)
def test_a_resume_refuses_a_committed_change_to_the_locked_files(eval_world, capsys, path):
    w = eval_world
    started(w)
    asked = len(w.model.requests)
    (w.repo / path).write_text("two\n")
    w.commit("a change")

    assert w.run() == 2
    error = capsys.readouterr().err
    assert path in error and "--fault-fix" in error
    assert len(w.scored()) == 1 and len(w.model.requests) == asked


@pytest.mark.parametrize("how", ["added", "deleted", "renamed"])
def test_a_new_deleted_or_moved_locked_file_also_counts(eval_world, capsys, how):
    w = eval_world
    started(w)
    path = w.repo / "backend" / "a.py"
    if how == "added":
        (w.repo / "backend" / "b.py").write_text("one\n")
    elif how == "deleted":
        path.unlink()
    else:
        path.rename(w.repo / "code2.py")
    w.commit("a change")
    assert w.run() == 2 and "backend/" in capsys.readouterr().err


def test_a_resume_after_commits_of_records_and_other_docs_works(eval_world):
    w = eval_world
    started(w)
    (w.repo / "docs" / "notes.md").write_text("two\n")
    w.commit("day one and a note")
    assert w.run() == 0 and len(w.scored()) == 3
    assert "code_changes" not in w.header()


def test_a_fault_fix_needs_its_flag_and_is_saved_with_both_commits(eval_world, capsys):
    w = eval_world
    started(w)
    before = w.head()
    (w.repo / "backend" / "a.py").write_text("two\n")
    w.commit("fix a fault")
    after = w.head()

    assert w.run("--fault-fix", "  ") == 2  # no reason
    w.remaining[0] = 0  # stops at once, so the campaign is still open
    assert w.run("--fault-fix", "the gate ran the wrong test") == 3
    (change,) = w.header()["code_changes"]
    assert (change["from"], change["to"]) == (before, after)
    assert change["reason"] == "the gate ran the wrong test" and change["files"] == ["backend/a.py"]
    assert w.header()["git_revision_at_start"]["commit"] == before

    # Later resumes need no flag, until the code changes again.
    w.remaining[0] = 0
    assert w.run() == 3
    capsys.readouterr()
    assert w.run("--fault-fix", "again") == 2
    assert "nothing" in capsys.readouterr().err
    (w.repo / "backend" / "a.py").write_text("three\n")
    w.commit("another change")
    assert w.run() == 2
    assert after[:7] in capsys.readouterr().err  # compared with the last approved commit


def test_a_fault_fix_on_a_new_campaign_and_a_lost_header_are_refused(eval_world, capsys):
    w = eval_world
    assert w.run("--fault-fix", "x") == 2
    assert "has not started" in capsys.readouterr().err
    started(w)
    (w.records.parent / "records_campaign.json").unlink()
    assert w.run() == 2
    assert "header" in capsys.readouterr().err


def test_a_manifest_that_git_does_not_track_can_be_checked_but_not_run(eval_world, capsys):
    w = eval_world
    git(w.repo, "rm", "-q", "--cached", "manifest.json")
    (w.repo / ".gitignore").write_text("state/\n.cache/\nmanifest.json\n")
    w.commit("untracked manifest")
    assert w.run("--check-only") == 0
    assert w.run() == 2
    assert "commit the manifest" in capsys.readouterr().err and not w.records.exists()


# ---- conditions


@pytest.mark.parametrize("conditions", [["B0", "B1"], ["P"], ["B1", "P"], ["B0", "P", "P"]])
def test_eval_mode_runs_only_b0_b1_and_p_together(eval_world, capsys, conditions):
    w = eval_world
    for extra in ([], ["--check-only"]):
        assert w.run("--conditions", *conditions, *extra) == 2
        assert "B0 B1 P" in capsys.readouterr().err
    assert not w.records.exists()


# ---- one run at a time, and leftover containers


def test_leftovers_are_removed_at_the_start_once_the_lock_is_held(eval_world, capsys):
    w = eval_world
    task = next(e["instance_id"] for e in w.manifest["evaluation"] if e["batch"] == "A")
    held = []
    with script.campaign_lock(w.lock_path()) as got:
        held.append(got)
        assert w.run() == script.LOCKED_EXIT
    assert held == [True] and w.cleaned == [] and not w.records.exists()
    assert "another run" in capsys.readouterr().err

    assert w.run() == 0
    assert w.cleaned == [("eval-test", [task])]
    assert set(w.campaign_labels) == {"eval-test"}  # every agent container carries the name


def test_a_cleanup_that_fails_waits_before_any_call(eval_world, monkeypatch):
    w = eval_world

    def fail(name, ids):
        raise SandboxError("daemon down")

    monkeypatch.setattr(script, "cleanup_campaign", fail)
    assert w.run() == script.PREFLIGHT_EXIT
    assert "state=waiting" in w.status() and "daemon down" in w.status()
    assert not w.model.requests


# ---- incomplete tasks


def halt_on_grading(w: EvalWorld, condition):
    """The official grader fails on one condition, every time."""
    good = w.official

    def official(task, patch, label):
        if f"__{condition}__" in label:
            raise RuntimeError("no official report")
        return good(task, patch, label)

    w.official = official


def test_a_declared_condition_is_skipped_and_the_others_run(eval_world, capsys):
    w = eval_world
    task = next(e["instance_id"] for e in w.manifest["evaluation"] if e["batch"] == "A")
    halt_on_grading(w, "B1")
    assert w.run() == 3
    assert "state=halted" in w.status()
    (halt,) = incomplete.load_halts(w.records)
    assert (halt["reason"], halt["task_id"], halt["condition"]) == ("grading failed", task, "B1")

    incomplete.declare(w.records, w.header(), task, "B1", "the grader cannot run this image")
    asked = len(w.model.requests)
    assert w.run() == 0  # its own file does not make the tree dirty
    assert {r["condition"] for r in w.scored()} == {"B0", "P"}
    assert "state=done" in w.status() and "done=2/2" in w.status()
    assert len(w.model.requests) <= max(asked, 6)
    assert "declared incomplete" in capsys.readouterr().out


def test_a_quota_stop_is_not_a_halt(eval_world):
    w = eval_world
    stop_after_the_first_attempt(w)
    assert w.run() == 3
    assert incomplete.load_halts(w.records) == []


# ---- crashes


def crash(*args, **kwargs):
    raise KeyError("no such key")


def batch_a_task(w: EvalWorld):
    return next(e["instance_id"] for e in w.manifest["evaluation"] if e["batch"] == "A")


def test_an_unexpected_exception_halts_the_campaign_and_cron_leaves_it_alone(
    eval_world, monkeypatch, capsys
):
    w = eval_world
    monkeypatch.setitem(campaign_module.RUNNERS, "P", crash)
    assert w.cron() not in (0, None)
    assert "state=halted" in w.status() and "KeyError" in w.status()
    (halt,) = incomplete.load_halts(w.records)
    assert halt["reason"] == "unexpected exception" and halt["exception"] == "KeyError"
    assert (halt["task_id"], halt["condition"]) == (batch_a_task(w), "P")
    assert "in crash" in halt["traceback"][-1] and len(halt["traceback"]) <= 6
    assert "no such key" in halt["detail"] and halt["commit"] == w.head()
    assert "Traceback" in capsys.readouterr().err  # the whole one is in the log

    assert w.cron() == 0
    assert "status is halted" in capsys.readouterr().out
    assert len(incomplete.load_halts(w.records)) == 1

    monkeypatch.setitem(campaign_module.RUNNERS, "P", stub_p)
    (w.tmp / "status").unlink()  # Udit clears the halt
    assert w.cron() == 0
    assert "state=done" in w.status() and "done=3/3" in w.status()


def test_a_crash_keeps_the_attempts_checkpoint(eval_world, monkeypatch):
    w = eval_world

    def crash_after_a_turn(task, *, checkpoint, model_name, caps, **kwargs):
        checkpoint(
            PState(instance_id=task.instance_id, base_commit=task.base_commit, prompt={},
                   model_name=model_name, no_tool_prompt={}, caps=caps)
        )  # fmt: skip
        crash()

    monkeypatch.setitem(campaign_module.RUNNERS, "P", crash_after_a_turn)
    assert w.run() == 3
    (saved,) = (w.tmp / "work" / "eval-test" / "state").glob("*__P.json")
    assert json.loads(saved.read_text())["state"]["status"] == "running"


def test_a_crash_outside_any_attempt_also_halts(eval_world, monkeypatch):
    w = eval_world
    monkeypatch.setattr(script, "load_tasks", crash)  # before the campaign exists
    assert w.run() == 3
    (halt,) = incomplete.load_halts(w.records)
    assert halt["task_id"] is halt["condition"] is None
    assert "state=halted" in w.status() and "campaign=eval-test" in w.status()


def test_a_crash_whose_status_cannot_be_counted_still_halts(eval_world):
    w = eval_world
    stop_after_the_first_attempt(w)
    assert w.run() == 3
    with w.records.open("a") as handle:
        handle.write("not json\n")
    assert w.run() == 3
    assert "state=halted" in w.status() and "JSONDecodeError" in w.status()


@pytest.mark.parametrize("kind", [KeyboardInterrupt, Killed])
def test_an_interrupt_or_a_kill_is_not_a_crash(eval_world, monkeypatch, kind):
    w = eval_world

    def stop(*args, **kwargs):
        raise kind()

    monkeypatch.setitem(campaign_module.RUNNERS, "P", stop)
    with pytest.raises(kind):
        w.run()
    assert "state=halted" not in (w.status() if (w.tmp / "status").exists() else "")
    assert incomplete.load_halts(w.records) == []


def test_an_error_ending_is_not_done_and_runs_again_once_the_halt_is_cleared(eval_world):
    w = eval_world
    w.model.scripts["B1"].insert(0, AuthenticationError("bad key"))
    assert w.cron() == 3
    assert "state=halted" in w.status()
    scored = [r for r in w.scored() if not r["superseded"]]
    assert f"done={len(scored)}/3" in w.status() and len(scored) == len(w.scored()) - 1
    assert incomplete.load_halts(w.records)[0]["reason"] == "error"

    (w.tmp / "status").unlink()
    assert w.cron() == 0
    assert "done=3/3" in w.status()
    b1 = [r for r in w.scored() if r["condition"] == "B1"]
    assert [(r["status"], r["superseded"]) for r in b1] == [("error", True), ("submitted", False)]


def test_a_condition_that_crashes_twice_can_be_declared_and_the_run_ends(eval_world, monkeypatch):
    w = eval_world
    monkeypatch.setitem(campaign_module.RUNNERS, "P", crash)
    for hour in ("10", "11"):
        monkeypatch.setattr(script, "_now", lambda h=hour: f"2026-12-30T{h}:00:00+00:00")
        assert w.run() == 3
    incomplete.declare(w.records, w.header(), batch_a_task(w), "P", "it crashes every time")
    assert w.run() == 0
    assert "done=2/2" in w.status()


# ---- a fault's re-runs (decision 9)

SHARED = {"touches_shared_code": True, "conditions": ["B0", "B1", "P"]}


class RerunWorld:
    """A finished main campaign whose code was then fixed; the plan is written per test."""

    def __init__(self, w: EvalWorld):
        self.w, self.main = w, w.records
        self.records = w.records.with_name("records_rerun.jsonl")
        self.plan_file = w.records.with_name("records_rerun_plan.json")

    def finish_main(self):
        assert self.w.run() == 0
        self.w.commit("the main run")

    def fix(self, text="two\n"):
        """Commit a fix and declare it: the finished campaign runs nothing more."""
        (self.w.repo / "backend" / "a.py").write_text(text)
        self.w.commit("fix a fault")
        asked = len(self.w.model.requests)
        assert self.w.run("--fault-fix", "a fault") == 0
        assert len(self.w.model.requests) == asked
        self.fixed_at = self.w.head()

    def plan(self, *, commit=True, campaign="eval-test", **changes):
        fault = {
            "fix_commit": self.fixed_at, "fault": "the gate read the wrong file",
            "trigger_rule": "every P attempt", "task_derivation": "so every task",
            "touches_shared_code": False, "confirmed_by": "Udit", "conditions": ["P"],
            "tasks": [batch_a_task(self.w)], **changes,
        }  # fmt: skip
        self.plan_file.write_text(json.dumps(
            {"schema": "devagent.swe.rerun_plan/v1", "campaign": campaign, "faults": [fault]}
        ))  # fmt: skip
        if commit:
            self.w.commit("the plan")

    def argv(self, *extra, conditions=("P",), name="eval-test-rerun"):
        return [*self.w.argv(), "--name", name, "--records", str(self.records),
                "--rerun-plan", str(self.plan_file), "--conditions", *conditions,
                "--status-file", str(self.w.tmp / "status"), *extra]  # fmt: skip

    def run(self, *extra, **kwargs):
        return script.main(self.argv(*extra, **kwargs))

    def rows(self):
        return [json.loads(x) for x in self.records.read_text().splitlines()]

    def header(self):
        return json.loads(self.records.with_name("records_rerun_campaign.json").read_text())


@pytest.fixture
def rerun_world(eval_world):
    r = RerunWorld(eval_world)
    r.finish_main()
    return r


def refused(r: RerunWorld, capsys, text, *extra, **kwargs):
    capsys.readouterr()
    asked = len(r.w.model.requests)
    assert r.run(*extra, **kwargs) == 2
    assert text in capsys.readouterr().err
    assert not r.records.exists() and len(r.w.model.requests) == asked


def test_a_rerun_runs_only_the_planned_condition_in_its_own_files(rerun_world, capsys):
    r = rerun_world
    before = r.main.read_text()
    r.fix()
    r.plan()
    assert r.run() == 0
    out = capsys.readouterr().out
    assert "backend/a.py" in out and r.fixed_at[:7] in out  # the files Udit confirms on
    (row,) = r.rows()
    assert row["condition"] == "P" and row["campaign_id"] == "eval-test-rerun"
    assert row["git_revision"]["commit"] == r.w.head() and row["manifest"]["status"] == "frozen"
    assert r.main.read_text() == before
    header = r.header()
    assert header["rerun"]["campaign"] == "eval-test" and header["tasks"] == [batch_a_task(r.w)]
    assert header["rerun"]["plan_hash"].startswith("sha256:")
    assert header["conditions"] == ["P"]
    main = r.w.header()
    assert all(header[k] == main[k] for k in ("model", "caps", "seed", "manifest", "dataset"))
    assert "done=1/1" in r.w.status() and "state=done" in r.w.status()


def test_a_rerun_gets_fresh_answers_and_keeps_the_order_rule(rerun_world):
    r = rerun_world
    r.fix()
    r.plan(**SHARED)
    r.w.model.scripts = ScriptedModel().scripts
    asked = len(r.w.model.requests)
    assert r.run(conditions=("B0", "B1", "P")) == 0
    assert len(r.w.model.requests) == asked + 6
    assert not any(c["cached"] for row in r.rows() for c in row["calls"])
    assert [x["condition"] for x in r.rows()] == [x["condition"] for x in r.w.scored()]


def test_a_rerun_stops_halts_and_resumes_like_the_main_run(rerun_world, monkeypatch):
    r = rerun_world
    r.fix()
    r.plan()
    monkeypatch.setitem(campaign_module.RUNNERS, "P", crash)
    own = ["--lock", str(r.w.tmp / "lock"), "--status-file", str(r.w.tmp / "status"), "--"]
    (r.w.tmp / "status").unlink()

    def cron_run():
        return cron.main([*own, *r.argv()], runner=script.main)

    assert cron_run() == 3
    (halt,) = incomplete.load_halts(r.records)
    assert halt["condition"] == "P" and incomplete.load_halts(r.main) == []
    assert cron_run() == 0  # left alone while halted
    monkeypatch.setitem(campaign_module.RUNNERS, "P", stub_p)
    (r.w.tmp / "status").unlink()
    assert cron_run() == 0
    assert len(r.rows()) == 1 and "state=done" in r.w.status()


def test_two_tasks_and_two_faults_run_exactly_the_planned_attempts(eval_world):
    w = eval_world
    tasks = [e["instance_id"] for e in w.manifest["evaluation"][:2]]
    assert len(tasks) == 2
    w.manifest["evaluation"][1]["batch"] = "A"
    w.rehash()
    w.commit("two tasks")
    w.model.scripts = {k: v * 2 for k, v in ScriptedModel().scripts.items()}
    r = RerunWorld(w)
    r.finish_main()
    r.fix()
    r.plan(commit=False, tasks=[tasks[1]])
    plan = json.loads(r.plan_file.read_text())
    plan["faults"].append({**plan["faults"][0], "conditions": ["B1"], "tasks": [tasks[0]]})
    r.plan_file.write_text(json.dumps(plan))
    w.commit("the plan")
    w.model.scripts = ScriptedModel().scripts
    assert r.run(conditions=("B1", "P")) == 0
    assert {(x["task_id"], x["condition"]) for x in r.rows()} == {
        (tasks[1], "P"), (tasks[0], "B1")}  # fmt: skip
    assert "done=2/2" in w.status()


def test_a_rerun_needs_a_finished_main_campaign(eval_world, capsys):
    w = eval_world
    started(w)  # one of three attempts
    (w.repo / "backend" / "a.py").write_text("two\n")
    w.commit("fix a fault")
    w.remaining[0] = 0
    assert w.run("--fault-fix", "a fault") == 3
    w.remaining[0] = 450
    r = RerunWorld(w)
    r.fixed_at = w.head()
    r.plan()
    refused(r, capsys, "2 of 3 attempts")


def test_a_rerun_needs_a_declared_fix_and_exactly_its_code(rerun_world, capsys):
    r = rerun_world
    r.fixed_at = r.w.head()
    r.plan()
    refused(r, capsys, "no declared fault fix")
    git(r.w.repo, "rm", "-q", str(r.plan_file))
    r.w.commit("no plan")

    r.fix()
    r.plan()
    (r.w.repo / "scripts" / "a.py").write_text("two\n")
    r.w.commit("one more change")
    refused(r, capsys, "scripts/a.py")
    refused(r, capsys, "--fault-fix", "--fault-fix", "again")


def test_the_plan_is_committed_after_the_fix_and_outside_the_locked_paths(rerun_world, capsys):
    r = rerun_world
    r.fixed_at = "0" * 40
    r.plan()  # before the fix
    r.fix()
    r.w.commit("the main run's header, with the fix")
    text = r.plan_file.read_text().replace("0" * 40, r.fixed_at)
    refused(r, capsys, "not a fix declared")
    r.plan_file.write_text(text)
    refused(r, capsys, "uncommitted")
    r.w.commit("the plan")
    assert r.run("--check-only") == 0

    locked = r.w.repo / "config" / "records_rerun_plan.json"
    git(r.w.repo, "mv", str(r.plan_file), str(locked))
    r.w.commit("a plan inside the locked paths")
    r.plan_file = locked
    refused(r, capsys, "locked")


def test_a_plan_as_it_was_at_the_fix_is_refused(rerun_world, capsys, monkeypatch):
    r = rerun_world
    r.fix()
    r.plan()
    # The same file, with a header that calls the plan's own commit the fix.
    header = r.w.header()
    header["code_changes"][0]["to"] = r.w.head()
    (r.main.parent / "records_campaign.json").write_text(json.dumps(header))
    r.fixed_at = r.w.head()
    r.w.commit("header")
    monkeypatch.setattr(script, "load_plan", lambda path, real=script.load_plan: _with_fix(
        real(path), r.fixed_at))  # fmt: skip
    refused(r, capsys, "after the fix")


def _with_fix(plan, commit):
    from dataclasses import replace

    return replace(plan, faults=tuple({**f, "fix_commit": commit} for f in plan.faults))


def test_a_rerun_keeps_its_own_name_records_conditions_and_batch(rerun_world, capsys):
    r = rerun_world
    r.fix()
    r.plan()
    refused(r, capsys, "name of its own", name="eval-test")
    refused(r, capsys, "--conditions P", conditions=("B1", "P"))
    refused(r, capsys, "--conditions P", conditions=("B0", "B1", "P"))
    refused(r, capsys, "records_rerun.jsonl", "--records", str(r.main.with_name("x.jsonl")))
    refused(r, capsys, "manifest", "--batch", "B")
    refused(r, capsys, "seed", "--seed", "1")


def test_check_only_names_the_plans_size_and_files_but_no_task(rerun_world, capsys):
    r = rerun_world
    r.fix()
    r.plan()
    capsys.readouterr()
    assert r.run("--check-only") == 0
    out = capsys.readouterr().out
    assert "1 attempt" in out and "backend/a.py" in out and "confirmed by Udit" in out
    assert batch_a_task(r.w) not in out and not r.records.exists()


def test_the_plan_cannot_change_once_its_reruns_have_started(rerun_world, capsys):
    r = rerun_world
    r.fix()
    r.plan()
    assert r.run() == 0
    r.plan(trigger_rule="another rule")
    capsys.readouterr()
    assert r.run() == 2
    assert "rerun" in capsys.readouterr().err


def test_a_rerun_plan_is_for_eval_mode_only(eval_world, tmp_path):
    with pytest.raises(SystemExit):
        script.main(["--name", "x", "--records", "r.jsonl", "--tasks", "t",
                     "--rerun-plan", str(tmp_path / "p.json")])  # fmt: skip
