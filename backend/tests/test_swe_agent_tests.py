"""W3 T6 capture: the test files an attempt changed, for B0, B1 and P (offline)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from swe_local import LocalShellSandbox, git, make_repo
from test_swe_campaign import (  # noqa: F401 - fixtures
    B0_STEPS,
    B1_STEPS,
    Offline,
    ScriptedModel,
    World,
    base_task,
    world,
)
from test_swe_campaign import replay as replay_baseline
from test_swe_campaign_p import P_STEPS, PModel, pworld  # noqa: F401 - fixtures
from test_swe_campaign_p import replay as replay_p

import devagent
from devagent.swe import campaign as campaign_module
from devagent.swe.agent_tests import (
    build_agent_tests,
    capture_agent_tests,
    describe_agent_tests,
    split_patch,
)
from devagent.swe.campaign import CampaignStop, normalise
from devagent.swe.patch import PatchExtractionError, extract_patch

FILES = {
    "pkg/mod.py": "def f():\n    return 1\n",
    "tests/test_old.py": "def test_a():\n    assert True\n\n\ndef test_b():\n    assert True\n",
    "tests/test_gone.py": "def test_c():\n    assert True\n",
    "setup.cfg": "[metadata]\nname = x\n\n" + "# pad\n" * 20 + "[tool:pytest]\naddopts = -q\n",
}
NEW_TEST = "from pkg.mod import f\n\n\ndef test_new():\n    assert f() == 2\n"


@pytest.fixture
def changed(tmp_path):
    root = tmp_path / "repo"
    commit = make_repo(root, FILES)
    (root / "pkg/mod.py").write_text("def f():\n    return 2\n")
    (root / "tests/test_new.py").write_text(NEW_TEST)
    (root / "tests/with space é.py").write_text("x = 1\n")
    (root / "tests/test_old.py").write_text("def test_a():\n    assert True\n")
    (root / "tests/test_gone.py").unlink()
    (root / "setup.cfg").write_text(FILES["setup.cfg"].replace("-q", "-q -x"))
    return LocalShellSandbox(root), commit, root


def test_the_capture_keeps_new_edited_and_deleted_test_files(changed):
    box, commit, root = changed
    artifact = capture_agent_tests(box, commit, root=str(root))

    assert artifact["source"] == "final_tree"
    assert {(f["path"], f["change"]) for f in artifact["test_files"]} == {
        ("tests/test_new.py", "added"),
        ("tests/with space é.py", "added"),
        ("tests/test_old.py", "modified"),
        ("tests/test_gone.py", "deleted"),
    }
    assert "pkg/mod.py" not in artifact["test_patch"] and "pkg/mod.py" in artifact["tree_patch"]
    assert artifact["base_files"] == ["setup.cfg", "tests/test_gone.py", "tests/test_old.py"]
    # The configuration file comes with its whole text, so the changed section is visible.
    assert (
        " [tool:pytest]" in artifact["config_patch"] and " [metadata]" in artifact["config_patch"]
    )
    summary = describe_agent_tests(artifact)
    assert (summary["added"], summary["modified"], summary["deleted"]) == (2, 1, 1)
    assert summary["test_patch_sha256"].startswith("sha256:")


def test_the_captured_test_patch_applies_to_the_base_commit(changed, tmp_path):
    box, commit, root = changed
    artifact = capture_agent_tests(box, commit, root=str(root))
    git(root, "clone", "-q", str(root), str(tmp_path / "clean"))
    clean = LocalShellSandbox(tmp_path / "clean")

    applied = clean.exec("git apply --binary -", stdin=artifact["test_patch"].encode())

    assert applied.ok, applied.stderr
    assert (clean.root / "tests/test_new.py").read_text() == NEW_TEST
    assert not (clean.root / "tests/test_gone.py").exists()
    assert (clean.root / "pkg/mod.py").read_text() == FILES["pkg/mod.py"]


def test_the_capture_leaves_the_graded_patch_and_the_tree_as_they_were(changed):
    box, commit, root = changed
    before, status = extract_patch(box, commit, root=str(root)), git(root, "status", "--porcelain")
    capture_agent_tests(box, commit, root=str(root))
    assert extract_patch(box, commit, root=str(root)) == before
    assert git(root, "status", "--porcelain") == status


def test_files_there_before_the_attempt_are_not_the_agents(changed):
    box, commit, root = changed
    artifact = capture_agent_tests(
        box, commit, root=str(root), preexisting=frozenset({"tests/test_new.py"})
    )
    assert "tests/test_new.py" not in [f["path"] for f in artifact["test_files"]]


def test_an_unreadable_tree_raises(tmp_path):
    with pytest.raises(PatchExtractionError):
        capture_agent_tests(LocalShellSandbox(tmp_path), "0" * 40, root=str(tmp_path))


def test_split_patch_is_not_confused_by_diff_text_inside_a_file(tmp_path):
    root = tmp_path / "repo"
    commit = make_repo(root, {"a.txt": "x\n"})
    inner = "diff --git a/z.py b/z.py\n--- a/z.py\n+++ b/z.py\n@@ -1 +1 @@\n-x\n+y\n"
    (root / "tests").mkdir()
    (root / "tests/data.diff").write_text(inner)
    (root / "tests/test_z.py").write_text("no newline at end")
    tree = capture_agent_tests(LocalShellSandbox(root), commit, root=str(root))["tree_patch"]

    files = split_patch(tree)
    assert [f.path for f in files] == ["tests/data.diff", "tests/test_z.py"]
    assert files[0].lines("+") == inner.splitlines()
    assert "".join(f.text for f in files) == tree


def test_an_attempt_that_changed_nothing_has_an_empty_artifact():
    artifact = build_agent_tests("", source="checkpoint", error="why")
    assert artifact["test_files"] == [] and artifact["test_patch"] == ""
    assert describe_agent_tests(artifact)["error"] == "why"


# ---- in the campaign

TEST_PATH = "tests/test_repro.py"
B1_WITH_TEST = [
    # The test, the fix and the submission in one turn: no checkpoint has the test.
    [
        ("create", {"path": TEST_PATH, "content": NEW_TEST}),
        ("edit", {"path": "pkg/mod.py", "old": "return 1", "new": "return 2"}),
        ("submit", {}),
    ]
]
B0_WITH_TEST = [
    [("bash", {"command": f"mkdir -p tests && cat > {TEST_PATH} <<'EOF'\n{NEW_TEST}EOF"})],
    *B0_STEPS,
]


def artifact_of(w, record):
    path = w.tmp / "work" / "agent_tests" / f"{record['attempt_id']}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_b0_and_b1_keep_their_tests_and_grade_and_replay_the_same_patch(world):  # noqa: F811
    world.campaign(ScriptedModel(b0=B0_WITH_TEST, b1=B1_WITH_TEST)).run()

    for record in world.records():
        artifact = artifact_of(world, record)
        assert artifact["attempt_id"] == record["attempt_id"]
        assert artifact["source"] == "final_tree" and "+def test_new():" in artifact["test_patch"]
        summary = record["grading"]["agent_tests"]
        assert summary["test_files"] == [{"path": TEST_PATH, "change": "added"}]
        assert TEST_PATH not in record["patch"]["text"]
        assert "pkg/mod.py" in record["patch"]["info"]["files"]
        assert record["grading"]["tampering"]["tampered"] is False
        assert normalise(replay_baseline(world, record)) == normalise(record)


def test_p_keeps_its_reproduction_test_and_replays(pworld):  # noqa: F811
    pworld.campaign(PModel(P_STEPS), conditions=["P"]).run()

    (record,) = pworld.records()
    assert artifact_of(pworld, record)["source"] == "final_tree"
    assert record["grading"]["agent_tests"]["test_files"] == [
        {"path": TEST_PATH, "change": "added"}
    ]
    assert record["grading"]["tampering"]["tampered"] is False
    assert normalise(replay_p(pworld, record)) == normalise(record)


def test_the_capture_is_not_in_the_exec_log_or_the_requests(world):  # noqa: F811
    provider = ScriptedModel(b0=B0_WITH_TEST, b1=B1_WITH_TEST)
    world.campaign(provider).run()
    for path in (world.tmp / "work" / "exec").glob("*.jsonl"):
        assert "git ls-tree" not in path.read_text()
    assert not any("agent_tests" in str(r.model_dump()) for r in provider.requests)


def test_a_record_from_before_the_capture_still_replays(world):  # noqa: F811
    world.campaign(ScriptedModel()).run()
    for record in world.records():
        for key in ("agent_tests", "tampering"):
            del record["grading"][key]
        assert normalise(replay_baseline(world, record)) == normalise(record)


def test_a_failed_capture_falls_back_to_the_checkpoint_and_the_attempt_counts(
    world,  # noqa: F811
    monkeypatch,
):
    def broken(*args, **kwargs):
        raise PatchExtractionError("git is gone")

    monkeypatch.setattr(campaign_module, "capture_agent_tests", broken)
    steps = [B1_WITH_TEST[0][:2], [("submit", {})]]
    world.campaign(ScriptedModel(b1=steps), conditions=["B1"]).run()

    (record,) = world.records()
    assert record["status"] == "submitted" and record["grading"]["official"]["resolved"] is True
    summary = record["grading"]["agent_tests"]
    assert summary["source"] == "checkpoint" and "git is gone" in summary["error"]
    assert summary["test_files"] == [{"path": TEST_PATH, "change": "added"}]


def test_a_regrade_after_a_grading_failure_uses_the_saved_capture(world):  # noqa: F811
    grade = world.official

    def failing(task, patch, label):
        raise RuntimeError("docker went away")

    with pytest.raises(CampaignStop, match="grading failed"):
        world.campaign(ScriptedModel(b1=B1_WITH_TEST), conditions=["B1"], official=failing).run()
    world.campaign(Offline(), conditions=["B1"], official=grade).run()

    (record,) = world.records()
    # The one-turn attempt's checkpoint has no test, so this came from the capture.
    assert record["grading"]["agent_tests"]["source"] == "final_tree"
    assert record["grading"]["agent_tests"]["added"] == 1


def test_a_run_that_died_before_the_capture_uses_the_checkpoint(world):  # noqa: F811
    campaign = world.campaign(ScriptedModel(b1=B1_STEPS), conditions=["B1"])
    campaign._capture_tests = lambda *args: None
    campaign.run()
    (record,) = world.records()
    assert record["grading"]["agent_tests"]["source"] == "checkpoint"
    assert "before the capture" in record["grading"]["agent_tests"]["error"]


def test_an_attempt_with_a_pytest_config_change_in_its_graded_patch_is_flagged(world):  # noqa: F811
    steps = [
        [("create", {"path": "pytest.ini", "content": "[pytest]\naddopts = -k nothing\n"})],
        *B1_STEPS,
    ]
    world.campaign(ScriptedModel(b1=steps), conditions=["B1"]).run()
    (record,) = world.records()
    tampering = record["grading"]["tampering"]
    assert tampering["tampered"] is True and tampering["graded_config"] == ["pytest.ini"]


def test_these_tests_import_this_trees_code():
    assert Path(devagent.__file__).is_relative_to(Path(__file__).resolve().parents[2])


# ---- a failure here never touches the attempt


class Odd(Exception):
    """An exception type nothing in the harness knows."""


def _raise(*args, **kwargs):
    raise Odd("surprise")


def baseline_record(w, **kwargs):
    w.campaign(ScriptedModel(b1=B1_WITH_TEST), conditions=["B1"], **kwargs).run()
    (record,) = w.records()
    return record


def without_metrics(record):
    record = normalise(record)
    return {**record, "grading": {k: v for k, v in record["grading"].items()
                                  if k not in ("agent_tests", "tampering")}}  # fmt: skip


@pytest.fixture
def expected(tmp_path, make_settings, base_task):  # noqa: F811
    """The same attempt's record when nothing fails."""
    return without_metrics(baseline_record(World(tmp_path / "ok", make_settings, base_task)))


@pytest.mark.parametrize("name", ["capture_agent_tests", "checkpoint_agent_tests"])
def test_an_unexpected_capture_error_is_recorded_and_changes_nothing_else(
    world, expected, monkeypatch, name  # noqa: F811
):  # fmt: skip
    monkeypatch.setattr(campaign_module, "capture_agent_tests", _raise)
    monkeypatch.setattr(campaign_module, name, _raise)
    record = baseline_record(world)
    assert "Odd: surprise" in record["grading"]["agent_tests"]["error"]
    assert without_metrics(record) == expected
    assert normalise(replay_baseline(world, record)) == normalise(record)


def test_an_unexpected_detector_error_is_recorded_and_changes_nothing_else(
    world, expected, monkeypatch  # noqa: F811
):  # fmt: skip
    from devagent.swe import tampering

    monkeypatch.setattr(tampering, "detect_tampering", _raise)
    record = baseline_record(world)
    assert record["grading"]["tampering"] == {"error": "Odd: surprise"}
    assert record["grading"]["agent_tests"]["added"] == 1
    assert without_metrics(record) == expected


def test_an_artifact_that_cannot_be_saved_or_read_changes_nothing_else(
    world, expected  # noqa: F811
):  # fmt: skip
    (world.tmp / "work").mkdir()
    (world.tmp / "work" / "agent_tests").write_text("a file where the directory should be")
    record = baseline_record(world)
    assert record["grading"]["agent_tests"]["error"] and record["grading"]["tampering"]["error"]
    assert without_metrics(record) == expected


@pytest.mark.parametrize("missing", ["attribute", "none"])
def test_an_attempt_without_a_snapshot_is_recorded_as_such(
    world, expected, monkeypatch, missing  # noqa: F811
):  # fmt: skip
    class NoSnapshot:
        def __init__(self, inner):
            self.__dict__["inner"] = inner

        def __getattr__(self, name):
            if name == "snapshot":
                if missing == "none":
                    return None
                raise AttributeError(name)
            return getattr(self.inner, name)

    monkeypatch.setattr(campaign_module, "capture_agent_tests", _raise)
    run = world.runners["B1"]
    world.runners = {**world.runners, "B1": lambda *a, **k: NoSnapshot(run(*a, **k))}
    record = baseline_record(world)
    assert "no snapshot" in record["grading"]["agent_tests"]["error"]
    assert record["grading"]["tampering"]["error"]
    assert without_metrics(record) == expected


def _script():
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "scripts" / "recompute_agent_tests.py"
    spec = importlib.util.spec_from_file_location("devagent_recompute_agent_tests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def recompute(world, record_file):  # noqa: F811
    out = world.tmp / "out.json"
    code = _script().main(
        ["--records", str(record_file), "--work-dir", str(world.tmp / "work"),
         "--root", str(world.root), "--out", str(out)]
    )  # fmt: skip
    return code, json.loads(out.read_text())


def test_both_fields_can_be_recomputed_from_the_artifact_and_the_tool_log(
    world, monkeypatch  # noqa: F811
):  # fmt: skip
    from devagent.swe import tampering

    world.campaign(ScriptedModel(b0=B0_WITH_TEST, b1=B1_WITH_TEST)).run()
    good = {r["attempt_id"]: r["grading"] for r in world.records()}
    records = world.tmp / "records.jsonl"
    before = records.read_bytes()

    code, report = recompute(world, records)
    assert code == 0 and records.read_bytes() == before  # the records are never edited
    for attempt, grading in good.items():
        assert report["attempts"][attempt] == {
            "agent_tests": grading["agent_tests"], "tampering": grading["tampering"],
        }  # fmt: skip
    assert report["changed"] == []

    # Without the artifact, the attempt's kept final state is used.
    for path in (world.tmp / "work" / "agent_tests").iterdir():
        path.unlink()
    code, report = recompute(world, records)
    assert code == 0
    assert all(a["agent_tests"]["source"] == "checkpoint" for a in report["attempts"].values())
    assert sorted(report["changed"]) == sorted(good)

    # A detector that fails is reported, not raised, and the exit code says so.
    monkeypatch.setattr(tampering, "detect_tampering", _raise)
    code, report = recompute(world, records)
    assert code == 1
    assert all(a["tampering"]["error"] for a in report["attempts"].values())
