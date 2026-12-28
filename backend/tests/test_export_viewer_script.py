"""scripts/export_viewer.py: the replay viewer's JSON, offline."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from devagent.swe.dataset_copy import write_dataset_copy
from devagent.utils.jsonl import json_lines

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "devagent_export_viewer", ROOT / "scripts" / "export_viewer.py"
)
script = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = script
_spec.loader.exec_module(script)

W3 = ROOT / "experiments" / "w3"
RECORDS = W3 / "p_v3_check_records.jsonl"
VIEWER = W3 / "viewer"
SOURCE = {
    "records": "experiments/w9/r.jsonl",
    "sha256": "0" * 64,
    "commit": "c" * 40,
    "dataset": {},
}

SOURCE_KEYS = {"records", "sha256", "commit", "dataset"}
ATTEMPT_KEYS = {
    "schema", "kind", "label", "source", "attempt_id", "task_id", "repo", "issue", "condition", "model",
    "thinking_level", "started_at", "outcome", "abstain_reason", "cap_hit", "capped_would_resolve",
    "usage", "patch", "graders", "timeline", "pipeline",
}  # fmt: skip
STAGE_KEYS = {"role", "round", "status", "calls", "budget", "tokens", "steps"}
STEP_KEYS = {"tool", "arguments", "ok", "exit_code", "error", "seconds"}


def load(path):
    records = [json.loads(x) for x in json_lines(path.read_text(encoding="utf-8"))]
    header = json.loads(path.with_name(f"{path.stem}_campaign.json").read_text(encoding="utf-8"))
    return header, records


class Issues(dict):
    """An issue for any task."""

    def get(self, task, default=None):
        return f"Title of {task}\n\nIt fails in /home/reporter/project."


ISSUES = Issues()
DATASET = {
    "name": "nebius/SWE-rebench-leaderboard",
    "revision": "34d5a58864acf91613740a09ec5d205228dcfa39",
    "sha256": "66eef490d24761523b804de04af773cfec6c26e2c70057bf5a047db9a44bce3d",
}


def attempts(files):
    return {n: f for n, f in files.items() if n != "index.json"}


@pytest.fixture
def check():
    return load(RECORDS)


@pytest.fixture
def frozen(check):
    """The same records, as if they were the frozen evaluation's."""
    header, records = copy.deepcopy(check)
    manifest = {"hash": "sha256:x", "status": "frozen", "batch": "A"}
    header.update(mode="eval", manifest=manifest)
    for record in records:
        record.update(mode="eval", manifest=dict(manifest))
    return header, records


# --- the allowlist ----------------------------------------------------------


def test_only_the_named_fields_are_copied(check):
    header, records = check
    for record in records:
        record["secret"] = record["patch"]["secret"] = "LEAK"
        for call in [*record["calls"], *record["tool_calls"]]:
            call["secret"] = "LEAK"
        for call in record["tool_calls"]:
            call["arguments"]["secret"] = "LEAK"
        if record["grading"]:
            for part in ("official", "ours"):
                record["grading"][part]["secret"] = "LEAK"
        for part in [record.get("pipeline")] if record.get("pipeline") else []:
            part["secret"] = "LEAK"
            for item in [*part["roles"], *part["gate_runs"], part["repro"], part["test_review"]]:
                if item:
                    item["secret"] = "LEAK"
    header["secret"] = "LEAK"

    files = script.build(header, records, SOURCE, ISSUES)

    assert "LEAK" not in json.dumps(files) and "secret" not in json.dumps(files)
    for shown in attempts(files).values():
        assert set(shown) == ATTEMPT_KEYS and set(shown["source"]) == SOURCE_KEYS
        for stage in shown["timeline"]:
            assert set(stage) == STAGE_KEYS
            assert all(set(step) == STEP_KEYS for step in stage["steps"])


def test_an_unknown_tool_keeps_its_name_and_error_only():
    call = {"tool": "made_up", "arguments": {"x": "y"}, "ok": False, "error": "unknown tool"}

    step = script._step(call)

    assert step["arguments"] == {} and step["error"] == "unknown tool"


@pytest.mark.parametrize(
    "text",
    [
        "cat /home/someone/x",
        "/Users/someone",
        r"C:\Users\someone",
        "/mnt/c/x",
        "req_20261224T081529Z",
    ],
)
def test_a_host_path_or_request_id_in_a_copied_field_stops_the_export(check, text):
    header, records = check
    records[0]["tool_calls"][0]["arguments"]["command"] = text

    with pytest.raises(script.ExportError, match="host path or request ID"):
        script.build(header, records, SOURCE, ISSUES)


def test_the_issue_is_copied_with_its_title_and_may_hold_a_reporters_path(check):
    files = script.build(*check, SOURCE, ISSUES)

    first = files["index.json"]["attempts"][0]
    assert first["issue_title"] == f"Title of {first['task_id']}"
    assert "/home/reporter" in files[first["file"]]["issue"]


def test_a_task_without_an_issue_is_refused(check):
    with pytest.raises(script.ExportError, match="no issue text"):
        script.build(*check, SOURCE, {})


def test_issues_come_from_the_dataset_copy_the_records_name(tmp_path):
    rows = {"test": [{"instance_id": "a__b-1", "problem_statement": "Broken"},
                     {"instance_id": "a__b-2", "problem_statement": "Other"}]}  # fmt: skip
    copy = write_dataset_copy(tmp_path, rows, dataset=DATASET["name"], revision=DATASET["revision"])
    named = {"name": copy.dataset, "revision": copy.revision, "local_copy_sha256": copy.sha256}

    assert script.read_issues(tmp_path, named, ["a__b-1"]) == {"a__b-1": "Broken"}
    with pytest.raises(script.ExportError, match="not the one"):
        script.read_issues(tmp_path, {**named, "local_copy_sha256": "0"}, ["a__b-1"])
    with pytest.raises(script.ExportError, match="no local copy"):
        script.read_issues(tmp_path / "none", named, ["a__b-1"])


# --- outcomes ---------------------------------------------------------------


def test_outcomes_match_the_records_and_the_checks_own_summary(check):
    header, records = check
    index = script.build(header, records, SOURCE, ISSUES)["index.json"]

    # p_v3_check_summary.md's table, by hand.
    assert [(a["task_id"].split("__")[0], a["condition"], a["outcome"]) for a in index["attempts"]] == [
        ("PennyLaneAI", "B1", "resolved"), ("PennyLaneAI", "P", "resolved"),
        ("stfc", "B1", "capped"), ("stfc", "P", "abstained"),
        ("openai", "B1", "wrong_submission"), ("openai", "P", "abstained"),
        ("django-guardian", "B1", "resolved"), ("django-guardian", "P", "resolved"),
        ("tobymao", "B1", "wrong_submission"), ("tobymao", "P", "wrong_submission"),
    ]  # fmt: skip
    assert index["not_shown"] == {"superseded": 3, "unfinished": 0}


def test_a_capped_attempt_is_never_resolved():
    # The control's own summary counts this attempt as resolved; section 5 does not.
    header, records = load(W3 / "b0_control_35_records.jsonl")

    shown = attempts(script.build(header, records, SOURCE, ISSUES)).values()

    capped = [a for a in shown if a["cap_hit"]]
    assert [a["outcome"] for a in capped] == ["capped", "capped"]
    assert [a["capped_would_resolve"] for a in capped].count(True) == 1
    assert sum(a["outcome"] == "resolved" for a in shown) == 4


@pytest.mark.parametrize(
    ("status", "text", "official", "expected"),
    [
        ("submitted", "diff", True, "resolved"),
        ("submitted", "diff", False, "wrong_submission"),
        ("submitted", " \n", False, "empty_patch"),
        ("abstained", "diff", True, "abstained"),
        ("budget_exhausted", "diff", True, "capped"),
        ("format_error_exit", "diff", True, "format_error_exit"),
    ],
)
def test_each_outcome(status, text, official, expected):
    record = {
        "status": status,
        "patch": {"text": text},
        "grading": {"official": {"resolved": official}},
    }

    assert script.outcome(record) == expected


# --- the timeline and P's parts ---------------------------------------------


@pytest.mark.parametrize(
    "path", sorted(p for w in ("w2", "w3") for p in (ROOT / "experiments" / w).glob("*records.jsonl"))
)  # fmt: skip
def test_every_committed_records_file_can_be_shown(path):
    header, records = load(path)
    by_id = {r["attempt_id"]: r for r in records}

    for shown in attempts(script.build(header, records, SOURCE, ISSUES)).values():
        record = by_id[shown["attempt_id"]]
        assert shown["kind"] == "development"
        assert sum(len(s["steps"]) for s in shown["timeline"]) == len(record["tool_calls"])
        assert sum(s["calls"] for s in shown["timeline"]) == record["usage"]["calls"]
        tokens = shown["usage"]["tokens"]
        assert tokens["input"] == record["usage"]["input_tokens"]
        assert tokens["output"] == record["usage"]["output_tokens"]


def test_p_shows_its_roles_its_test_and_the_patch_it_held_back(check):
    files = script.build(*check, SOURCE, ISSUES)

    passed = files["attempts/tobymao__sqlglot-6389__P__1.json"]
    assert [s["role"] for s in passed["timeline"]] == [
        "explainer", "testgen", "test_review", "codegen", "docwriter",
    ]  # fmt: skip
    test = passed["pipeline"]["reproduction"]["test"]
    assert (
        test["base_exit_code"] == 1 and passed["pipeline"]["gate_runs"][0]["repro_exit_code"] == 0
    )
    assert passed["pipeline"]["patch_before_filter"] == {"same_as_final": True, "graders": None}

    held = files["attempts/openai__openai-agents-python-2144__P__1.json"]
    assert held["patch"]["diff"] == "" and held["pipeline"]["reproduction"]["test"] is None
    before = held["pipeline"]["patch_before_filter"]
    assert before["diff"].startswith("diff --git") and before["graders"]["official"] is False
    assert files["attempts/tobymao__sqlglot-6389__B1__1.json"]["pipeline"] is None


# --- development and evaluation ---------------------------------------------


def test_development_data_carries_the_label(check):
    for content in script.build(*check, SOURCE, ISSUES).values():
        assert content["kind"] == "development"
        assert content["label"] == "Development run, not a result"


def test_an_unfinished_evaluation_is_refused_without_naming_a_task(frozen):
    header, records = frozen
    records.remove(next(r for r in records if not r["superseded"]))

    with pytest.raises(script.ExportError, match="1 of 10 attempts") as error:
        script.build(header, records, SOURCE, ISSUES)

    assert not any(t in str(error.value) for t in header["tasks"])


def test_a_finished_evaluation_is_exported(frozen):
    header, records = frozen
    assert {f["kind"] for f in script.build(header, records, SOURCE, ISSUES).values()} == {
        "evaluation"
    }

    gone = next(r for r in records if not r["superseded"])
    records.remove(gone)
    declared = [{"task_id": gone["task_id"], "condition": gone["condition"], "reason": "r",
                 "halts": ["not copied"]}]  # fmt: skip
    index = script.build(header, records, SOURCE, ISSUES, declared)["index.json"]
    assert len(index["attempts"]) == 9
    assert [set(d) for d in index["declared_incomplete"]] == [{"task_id", "condition", "reason"}]


def test_evaluation_records_under_a_development_header_are_refused(check, frozen):
    with pytest.raises(script.ExportError, match="another campaign or manifest"):
        script.build(check[0], frozen[1], SOURCE, ISSUES)


@pytest.mark.parametrize("manifest", [None, {"status": "draft"}])
def test_an_unclear_kind_is_refused(manifest):
    with pytest.raises(script.ExportError, match="not known"):
        script.kind_of({"mode": "eval", "manifest": manifest})


# --- the script, on a small repository --------------------------------------


@pytest.fixture
def repo(tmp_path, monkeypatch, check):
    """A repository with the check's records committed as experiments/w9/r.jsonl."""
    folder = tmp_path / "experiments" / "w9"
    folder.mkdir(parents=True)
    (folder / "r.jsonl").write_bytes(RECORDS.read_bytes())
    (folder / "r_campaign.json").write_text(json.dumps(check[0]), encoding="utf-8")
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "read_issues", lambda *args: ISSUES)

    def git(*args):
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false"]
        done = subprocess.run([*command, *args], cwd=tmp_path, capture_output=True, check=True)
        return done.stdout.decode().strip()

    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "records")
    return folder, git


def run():
    return script.main(["--records", "experiments/w9/r.jsonl", "--dataset-dir", "none"])


def snapshot(folder):
    out = folder / "viewer"
    return {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}


def test_the_same_records_give_the_same_bytes_at_a_later_commit(repo):
    folder, git = repo
    commit = git("rev-parse", "HEAD")
    assert run() == 0
    first = snapshot(folder)
    git("add", ".")
    git("commit", "-q", "-m", "the export")
    (folder / "r.jsonl").write_text("an uncommitted change is not read")

    assert run() == 0

    assert snapshot(folder) == first and len(first) == 11
    for content in first.values():
        source = json.loads(content)["source"]
        assert source == {
            "records": "experiments/w9/r.jsonl",
            "sha256": hashlib.sha256(RECORDS.read_bytes()).hexdigest(),
            "commit": commit,
            "dataset": DATASET,
        }


def test_a_refused_evaluation_writes_nothing(repo, frozen, capsys):
    folder, git = repo
    header, records = frozen
    (folder / "r.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records[:-1]))
    (folder / "r_campaign.json").write_text(json.dumps(header))
    git("commit", "-q", "-a", "-m", "evaluation")

    assert run() == 2

    assert "no export before the evaluation is done" in capsys.readouterr().err
    assert not (folder / "viewer").exists()


@pytest.mark.parametrize("name", ["r_rerun_plan.json", "r_rerun.jsonl"])
def test_a_campaign_with_reruns_is_refused(repo, name, capsys):
    folder, git = repo
    (folder / name).write_text("{}")
    git("add", ".")
    git("commit", "-q", "-m", "re-runs")

    assert run() == 2 and "re-runs" in capsys.readouterr().err


def test_files_of_another_export_are_not_mixed_in(repo, capsys):
    folder, _ = repo
    (folder / "viewer").mkdir()
    (folder / "viewer" / "old.json").write_text("{}")

    assert run() == 2 and "another export" in capsys.readouterr().err
    assert set(snapshot(folder)) == {"old.json"}


@pytest.mark.parametrize(
    "path", ["r.jsonl", "experiments/r.jsonl", "experiments/../r.jsonl", "/a/b/c"]
)
def test_the_records_must_be_in_a_week_folder(path, capsys):
    assert (
        script.main(["--records", path, "--dataset-dir", "none"]) == 2
        and "experiments/<week>" in capsys.readouterr().err
    )


# --- the committed export ---------------------------------------------------


def test_the_committed_export_is_what_the_script_makes(check):
    # CI's clone is shallow, so the commit is taken from the export itself.
    commit = json.loads((VIEWER / "index.json").read_text(encoding="utf-8"))["source"]["commit"]
    source = {
        "records": "experiments/w3/p_v3_check_records.jsonl",
        "sha256": hashlib.sha256(RECORDS.read_bytes()).hexdigest(),
        "commit": commit,
        "dataset": DATASET,
    }
    # CI has no copy of the dataset, so the issues are taken from the export too.
    issues = {
        f["task_id"]: f["issue"] for f in map(json.loads, snapshot(W3).values()) if "issue" in f
    }

    made = {n: script.encode(c) for n, c in script.build(*check, source, issues).items()}

    assert snapshot(W3) == made and len(made) == 11


def test_no_local_path_request_id_or_private_field_is_in_the_committed_export():
    text = b"".join(snapshot(W3).values()).decode("utf-8")

    assert not re.search(r"/home/|/Users/|/mnt/|[A-Za-z]:\\+Users|\.cache/|req_\d|kaal21", text)
    assert not re.search(r'"(request_id|report_path|run_id|provider_events|native)"', text)
