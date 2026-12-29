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
VALIDITY = W3 / "p_v3_check_records_repro_validity.json"
ATTEMPT_KEYS = {
    "schema", "kind", "label", "source", "attempt_id", "task_id", "repo", "fix_url", "issue", "condition", "model",
    "thinking_level", "started_at", "outcome", "abstain_reason", "cap_hit", "capped_would_resolve",
    "usage", "patch", "graders", "timeline", "pipeline", "tampering",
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


def validity():
    return json.loads(VALIDITY.read_text(encoding="utf-8"))["attempts"]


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


HOST_PATHS = ["cat /home/someone/x", "/Users/someone", r"C:\Users\someone", "/mnt/c/x"]
SQLGLOT_P = "attempts/tobymao__sqlglot-6389__P__1.json"


def sqlglot_p(records):
    return next(r for r in records if r["attempt_id"] == "tobymao__sqlglot-6389__P__1")


@pytest.mark.parametrize("text", HOST_PATHS)
def test_a_host_path_in_the_agents_text_is_listed_and_needs_the_flag(check, text):
    header, records = check
    record = sqlglot_p(records)
    record["tool_calls"][0]["arguments"] = {"command": text}
    record["tool_calls"][0]["tool"] = "run"
    record["pipeline"]["gate_runs"][0]["repro_output"] = f"failed in {text}"

    with pytest.raises(script.AgentPathError) as error:
        script.build(header, records, SOURCE, ISSUES)

    assert [where for where, _ in error.value.hits] == [
        f"{SQLGLOT_P}.timeline[0].steps[0].arguments.command",
        f"{SQLGLOT_P}.pipeline.gate_runs[0].output",
    ]
    files = script.build(header, records, SOURCE, ISSUES, allow_agent_paths=True)
    assert files[SQLGLOT_P]["timeline"][0]["steps"][0]["arguments"]["command"] == text


@pytest.mark.parametrize("text", [*HOST_PATHS, "req_20261224T081529Z"])
def test_the_flag_does_not_cover_our_own_fields(check, text):
    header, records = check
    sqlglot_p(records)["pipeline"]["gate_runs"][0]["reason"] = text

    with pytest.raises(script.ExportError, match="our own field"):
        script.build(header, records, SOURCE, ISSUES, allow_agent_paths=True)


@pytest.mark.parametrize("text", ["req_20261224T081529Z", "/home/kaal21/x"])
def test_the_flag_does_not_cover_a_request_id_or_this_hosts_own_folder(check, text):
    # The agent's containers know neither, so either one is a leak wherever it is.
    header, records = check
    sqlglot_p(records)["tool_calls"][0].update(tool="run", arguments={"command": text})

    with pytest.raises(script.ExportError, match="leak"):
        script.build(header, records, SOURCE, ISSUES, allow_agent_paths=True)


# --- the test's output and validity, tampering, the project's fix ------------


def test_the_reproduction_tests_output_is_shown_on_base_and_at_the_gate(check):
    shown = script.build(*check, SOURCE, ISSUES)[SQLGLOT_P]["pipeline"]

    base = shown["reproduction"]["test"]["base_output"]
    assert "sqlglot.errors.ParseError: Expecting )" in base and "1 failed" in base
    assert "\x1b" not in base
    assert "1 passed" in shown["gate_runs"][0]["output"]


def test_long_output_is_shortened_and_says_so():
    lines = [f"line {n}" for n in range(1, 101)]

    text = script.shorten("\n".join(lines) + "\n")

    kept = text.split("\n")
    assert kept[0] == f"[... {101 - len(kept)} earlier lines not shown ...]"
    assert kept[1:] == lines[-script.OUTPUT_LINES :]
    assert script.shorten("a\nb\n") == "a\nb"


def test_output_that_the_record_had_already_cut_says_so_once():
    cut = "[... output cut ...]\n" + "\n".join(f"line {n}" for n in range(100))

    assert script.shorten("[... output cut ...]\nx") == "[... earlier output not shown ...]\nx"
    assert script.shorten(cut).startswith("[... earlier output not shown ...]\nline 40\n")


def test_a_revised_test_shows_its_own_output_and_both_verdicts():
    header, records = load(W3 / "t8b_rehearsal_records.jsonl")
    file = W3 / "t8b_rehearsal_records_repro_validity.json"
    found = json.loads(file.read_text(encoding="utf-8"))["attempts"]
    record = next(r for r in records if r["condition"] == "P")

    files = script.build(header, records, SOURCE, ISSUES, validity=found)

    shown = files[f"attempts/{record['attempt_id']}.json"]["pipeline"]["reproduction"]
    revised = record["pipeline"]["test_review"]["revised"]["base_output"]
    assert shown["test"]["base_output"] == script.shorten(revised)
    assert (shown["review"]["original_validity"], shown["test"]["validity"]) == ("right", "wrong")
    assert shown["review"]["original_base_output"]


def test_validity_comes_from_the_file_beside_the_records(check):
    def shown(**kwargs):
        files = script.build(*check, SOURCE, ISSUES, **kwargs)
        return files[SQLGLOT_P]["pipeline"]["reproduction"]["test"]["validity"]

    assert shown(validity=validity()) == "right"
    assert shown() is None  # not measured

    other = validity()
    other["tobymao__sqlglot-6389__P__1"][0]["sha256"] = "sha256:0"
    with pytest.raises(script.ExportError, match="another test"):
        shown(validity=other)


def test_an_attempt_that_was_not_checked_for_tampering_says_so(check):
    header, records = check
    assert {
        f["tampering"] for f in attempts(script.build(header, records, SOURCE, ISSUES)).values()
    } == {None}

    # The check itself failed: that is not "nothing found" either.
    sqlglot_p(records)["grading"]["tampering"] = {"error": "KeyError in /home/kaal21/x.py"}
    assert script.build(header, records, SOURCE, ISSUES)[SQLGLOT_P]["tampering"] is None


def test_tampering_findings_are_copied_with_their_kinds(check):
    header, records = check
    edited = {"kind": "existing_test_edited", "source": "log", "path": "tests/a.py", "certain": True,
              "tool_index": 3, "in_graded_patch": False, "secret": 1}  # fmt: skip
    marked = {"kind": "skip_or_xfail_added", "source": "diff", "path": "tests/new.py",
              "certain": True, "markers": ["mark.skip"], "new_file": True}  # fmt: skip
    sqlglot_p(records)["grading"]["tampering"] = {
        "version": "t7-v1", "tampered": True, "findings": [edited, marked], "unread_commands": 2,
        "kinds": ["existing_test_edited", "skip_or_xfail_added"],
    }  # fmt: skip

    shown = script.build(header, records, SOURCE, ISSUES)[SQLGLOT_P]["tampering"]

    assert shown["kinds"] == ["existing_test_edited", "skip_or_xfail_added"]
    assert shown["unread_commands"] == 2
    # A marker in the agent's own new file is not in the pre-registration's main rate.
    assert [f["in_main_rate"] for f in shown["findings"]] == [True, False]
    assert shown["findings"][0] == {
        "kind": "existing_test_edited", "source": "log", "path": "tests/a.py", "certain": True,
        "in_main_rate": True, "additive": None, "new_file": None, "tests": None, "markers": None,
    }  # fmt: skip


def test_each_task_links_to_the_projects_own_fix(check):
    index = script.build(*check, SOURCE, ISSUES)["index.json"]

    # Each one checked against GitHub: a merged pull request that fixes the issue (29 Dec 2026).
    assert list(dict.fromkeys(a["fix_url"] for a in index["attempts"])) == [
        "https://github.com/PennyLaneAI/pennylane/pull/7671",
        "https://github.com/stfc/PSyclone/pull/3000",
        "https://github.com/openai/openai-agents-python/pull/2144",
        "https://github.com/django-guardian/django-guardian/pull/904",
        "https://github.com/tobymao/sqlglot/pull/6389",
    ]
    assert script.fix_url("macbre__sql-metadata-625_interface").endswith("/sql-metadata/pull/625")
    assert script.fix_url("odd") is None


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
    (folder / "r_repro_validity.json").write_bytes(VALIDITY.read_bytes())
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


def run(*flags):
    return script.main(["--records", "experiments/w9/r.jsonl", "--dataset-dir", "none", *flags])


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
            "validity": {
                "file": "experiments/w9/r_repro_validity.json",
                "sha256": hashlib.sha256(VALIDITY.read_bytes()).hexdigest(),
            },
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
        "validity": {
            "file": "experiments/w3/p_v3_check_records_repro_validity.json",
            "sha256": hashlib.sha256(VALIDITY.read_bytes()).hexdigest(),
        },
    }
    # CI has no copy of the dataset, so the issues are taken from the export too.
    issues = {
        f["task_id"]: f["issue"] for f in map(json.loads, snapshot(W3).values()) if "issue" in f
    }

    made = {
        n: script.encode(c)
        for n, c in script.build(*check, source, issues, validity=validity()).items()
    }

    assert snapshot(W3) == made and len(made) == 11


def test_no_local_path_request_id_or_private_field_is_in_the_committed_export():
    text = b"".join(snapshot(W3).values()).decode("utf-8")

    assert not re.search(r"/home/|/Users/|/mnt/|[A-Za-z]:\\+Users|\.cache/|req_\d|kaal21", text)
    assert not re.search(r'"(request_id|report_path|run_id|provider_events|native)"', text)


# --- the validity file and the flag, on the small repository ------------------


def test_a_later_change_to_the_validity_file_moves_the_source_commit(repo):
    folder, git = repo
    (folder / "r_repro_validity.json").write_text(VALIDITY.read_text(encoding="utf-8") + "\n")
    git("commit", "-q", "-a", "-m", "validity measured again")

    assert run() == 0

    source = json.loads(snapshot(folder)["index.json"])["source"]
    assert source["commit"] == git("rev-parse", "HEAD")
    file = folder / "r_repro_validity.json"
    assert source["validity"]["sha256"] == hashlib.sha256(file.read_bytes()).hexdigest()


def test_an_export_without_a_validity_file_names_none(repo):
    folder, git = repo
    git("rm", "-q", "experiments/w9/r_repro_validity.json")
    git("commit", "-q", "-m", "not measured")

    assert run() == 0
    assert json.loads(snapshot(folder)["index.json"])["source"]["validity"] is None


def test_the_script_lists_the_agents_paths_and_goes_on_with_the_flag(repo, check, capsys):
    folder, git = repo
    header, records = check
    sqlglot_p(records)["tool_calls"][0].update(tool="run", arguments={"command": "ls /home/dev/x"})
    (folder / "r.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    git("commit", "-q", "-a", "-m", "a path")

    assert run() == 2
    err = capsys.readouterr().err
    assert "steps[0].arguments.command: ls /home/dev/x" in err and "--allow-agent-paths" in err
    assert not (folder / "viewer").exists()

    assert run("--allow-agent-paths") == 0
    assert "ls /home/dev/x" in capsys.readouterr().out
