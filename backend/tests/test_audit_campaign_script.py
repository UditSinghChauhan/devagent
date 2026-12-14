"""scripts/audit_campaign.py: counting tool errors, truncation and test runs."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / "scripts" / "audit_campaign.py"
_spec = importlib.util.spec_from_file_location("devagent_audit_campaign", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_audit_campaign"] = script
_spec.loader.exec_module(script)


@pytest.mark.parametrize(
    ("command", "runners"),
    [
        ("pytest tests/test_a.py -q", ["pytest"]),
        ("cd /testbed && python -m pytest -x", ["python -m pytest"]),
        ("timeout 300 python3 -m unittest discover", ["python3 -m unittest"]),
        ("PYTHONPATH=. pytest", ["pytest"]),
        ("/opt/conda/bin/pytest -k foo", ["pytest"]),
        ("ls; tox -e py310", ["tox"]),
        ("python - <<'EOF'\nimport pytest\nEOF", []),
        ("python - <<'EOF'\npytest.main(['-q'])\nEOF", []),
        ("grep -rn pytest setup.cfg", []),
        ("pip show pytest-cov", []),
        ("cat pytest.ini", []),
    ],
)
def test_only_a_runner_at_command_position_counts_as_a_test_run(command, runners):
    assert [r for r, _ in script.runner_invocations(command)] == runners


@pytest.mark.parametrize(
    ("args", "whole"),
    [
        ("", True),
        ("-q -x", True),
        ("tests/test_a.py", False),
        ("tests/test_a.py::test_b -q", False),
        ("-k test_b", False),
        ("-q 2>&1 | tail", True),
    ],
)
def test_a_run_without_a_path_or_selector_is_a_whole_suite(args, whole):
    assert script.is_whole_suite(args) is whole


def test_f2p_names_the_test_patch_adds_do_not_exist_at_base():
    files, names = script.f2p_targets(
        ["tests/test_a.py::test_new[x]", "tests/test_a.py::TestK::test_old", "test_bare"]
    )
    assert files == {"tests/test_a.py"}
    assert names == {"test_new", "test_old", "test_bare"}
    patch = (
        "--- a/tests/test_a.py\n+++ b/tests/test_a.py\n"
        "+def test_new(x):\n+    pass\n     def test_old(self):\n"
    )
    assert script.names_added_by(patch, names) == {"test_new"}


def _task(f2p, test_patch="+def test_new():\n"):
    return SimpleNamespace(evaluation=SimpleNamespace(FAIL_TO_PASS=f2p, test_patch=test_patch))


def _record(condition):
    return {"attempt_id": f"t__1__{condition}__1", "task_id": "t__1", "condition": condition,
            "outcome": "submitted", "cap_hit": None}  # fmt: skip


def test_b1_counts_refused_calls_truncation_and_runs_of_an_f2p_file():
    def tool(name, ok=True, truncated=False, exit_code=0, **arguments):
        return {"tool": name, "arguments": arguments, "ok": ok, "error": None if ok else "no",
                "truncated": truncated, "exit_code": exit_code}  # fmt: skip

    state = {
        "tools": [
            tool("view", truncated=True, path="a.py"),
            tool("edit", ok=False, exit_code=None),
            tool("run", command="python -m pytest tests/test_a.py", exit_code=1),
            tool("search", exit_code=1, pattern="x"),
        ]
    }
    row = script.audit_attempt(_record("B1"), state, _task(["tests/test_a.py::test_new"]))
    assert (row["actions"], row["tool_errors"], row["truncated"]) == (4, 1, 1)
    assert row["truncated_by_tool"] == {"view": 1}
    assert row["nonzero_exits"] == 2
    assert (row["ran_tests"], row["ran_whole_suite"], row["ran_f2p_file_or_test"]) == (
        True,
        False,
        True,
    )
    assert (row["f2p_names_added_by_test_patch"], row["f2p_names"]) == (1, 1)


def test_b0_reads_exceptions_truncation_and_format_errors_from_observations():
    def ask(*commands):
        return {
            "role": "assistant",
            "content": "",
            "extra": {"actions": [{"command": c} for c in commands]},
        }

    def seen(code, extra=""):
        return {
            "role": "user",
            "content": f"{extra}<returncode>{code}</returncode>\n<output>x</output>",
        }

    state = {
        "format_errors": 1,
        "messages": [
            {"role": "system", "content": "s"},
            ask("pytest -q"),
            seen(0, "<warning>\nThe output of your last command was too long.\n</warning>"),
            {"role": "user", "content": "Tool call error:\n<error>no tool</error>"},
            ask("sleep 999"),
            seen(-1, "<exception>timed out</exception>\n"),
        ],
    }
    row = script.audit_attempt(_record("B0"), state, _task(["tests/test_a.py::test_new"]))
    assert (row["actions"], row["truncated"], row["nonzero_exits"]) == (2, 1, 1)
    assert (row["tool_errors"], row["format_errors"]) == (2, 1)
    assert (row["ran_tests"], row["ran_whole_suite"], row["ran_f2p_file_or_test"]) == (
        True,
        True,
        False,
    )


def test_the_summary_rates_count_format_errors_as_turns():
    rows = [
        {"condition": "B0", "actions": 9, "format_errors": 1, "tool_errors": 1, "truncated": 3,
         "truncated_by_tool": {"bash": 3}, "nonzero_exits": 0, "ran_tests": True,
         "ran_whole_suite": False, "ran_f2p_file_or_test": True},
    ]  # fmt: skip
    summary = script.summarise(rows)["B0"]
    assert summary["tool_error_rate"] == 0.1
    assert summary["truncated_rate"] == round(3 / 9, 4)
    assert summary["attempts_that_ran_an_f2p_file_or_test"] == 1


def test_the_audit_needs_the_verified_dataset_copy(tmp_path, capsys):
    records = tmp_path / "x_records.jsonl"
    records.write_text(json.dumps({"superseded": False}) + "\n")
    code = script.main(
        ["--name", "x", "--records", str(records), "--dataset-dir", str(tmp_path / "none"),
         "--final-dir", str(tmp_path)]
    )  # fmt: skip
    assert code == 2
    assert "snapshot_dataset.py" in capsys.readouterr().err
