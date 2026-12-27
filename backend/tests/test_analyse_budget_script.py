"""scripts/analyse_budget.py: where the call budget goes, offline (no model, no dataset)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "devagent_analyse_budget", ROOT / "scripts" / "analyse_budget.py"
)
assert _spec is not None and _spec.loader is not None
script = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = script
_spec.loader.exec_module(script)
runner_invocations = script._audit().runner_invocations


@pytest.mark.parametrize(
    "command, category",
    [
        ("sed -n '10,40p' src/a.py", "view"),
        ("cat src/a.py", "view"),
        ("# look again\nsed -n '1,5p' src/a.py", "view"),
        ("grep -rn foo src", "search"),
        ("find . -name '*.py' | head -20", "search"),
        ("sed -i 's/a/b/' src/a.py", "edit"),
        ("cat > reproduce.py <<'EOF'\nprint(1 > 0)\nEOF", "edit"),
        ("git checkout src/a.py", "edit"),
        ("rm reproduce.py", "edit"),
        ("python -m pytest tests/test_a.py", "test"),
        ('python -c "print(3 > 2)"', "script"),
        ("python3 - <<'EOF'\nopen('src/a.py', 'w').write('x')\nEOF", "edit"),
        ("python reproduce.py 2>&1", "script"),
        ("echo hello", "other"),
        ("ls -la 2>/dev/null", "search"),
    ],
)
def test_classify_command(command, category):
    assert script.classify_command(command, runner_invocations) == category


def test_quoted_and_heredoc_text_does_not_count_as_shell():
    skeleton = script.shell_skeleton("cat <<EOF\n> not a redirect\nEOF\necho 'a > b'")
    assert ">" not in skeleton.replace("<<EOF", "")


@pytest.mark.parametrize(
    "command, window",
    [("sed -n '10,40p' a.py", 31), ("head -n 50 a.py", 50), ("tail -20 a.py", 20), ("cat a.py", None)],
)  # fmt: skip
def test_command_window(command, window):
    assert script.command_window(command) == window


def test_command_files_normalises_testbed_paths():
    assert script.command_files("cat /testbed/src/a.py ./b.py") == ["src/a.py", "b.py"]


def _b1_state():
    tool = lambda name, **args: {"tool": name, "arguments": args}  # noqa: E731
    return {
        "calls": [
            {"input_tokens": 1_000, "tool_calls": ["search"]},
            {"input_tokens": 2_000, "tool_calls": ["view", "view"]},
            {"input_tokens": 3_000, "tool_calls": ["view"]},
            {"input_tokens": 4_000, "tool_calls": ["run"]},
            {"input_tokens": 5_000, "tool_calls": ["edit"]},
            {"input_tokens": 6_000, "tool_calls": ["submit"]},
        ],
        "tools": [
            tool("search", pattern="foo"),
            tool("view", path="src/other.py", start_line=1, end_line=20),
            tool("view", path="src/other.py", start_line=21, end_line=900),
            tool("view", path="src/gold.py"),
            tool("run", command="cat > reproduce.py <<'EOF'\nx\nEOF"),
            tool("edit", path="src/gold.py", old="a", new="b"),
            tool("submit"),
        ],
    }


def _record(condition="B1", **extra):
    return {
        "attempt_id": f"t__{condition}__1", "task_id": "t", "condition": condition,
        "model": {"id": "gemini-x"}, "outcome": "submitted", "cap_hit": None,
        "grading": {"official": {"resolved": False}}, **extra,
    }  # fmt: skip


def test_b1_attempt_metrics():
    row = script.analyse_attempt(_record(), _b1_state(), ["src/gold.py"], runner_invocations)
    assert row["calls"] == 6 and row["actions"] == 7
    assert row["calls_before_first_edit"] == 3  # the reproduce.py write in call 4
    assert row["calls_before_first_gold_view"] == 2
    assert row["calls_before_first_gold_edit"] == 4
    assert row["edited_a_gold_file"] is True
    assert row["repeated_views"] == 1 and row["max_views_of_one_file"] == 2
    windows = row["view_windows"]
    assert windows["whole_page"] == 1 and windows["max_lines"] == script.VIEW_MAX_LINES
    assert windows["at_most_30_lines"] == 1 and windows["unbounded"] == 0
    assert row["calls_by_category"]["view"] == 2 and row["calls_by_category"]["submit"] == 1
    assert row["input_tokens"] == {
        "first": 1_000, "at_call_30": None, "last": 6_000, "growth_per_call": 1_000,
        "total": 21_000,
    }  # fmt: skip


def test_b0_attempt_metrics_and_never():
    state = {
        "calls": [{"input_tokens": 100}, {"input_tokens": 300}],
        "messages": [
            {"role": "system", "content": "x"},
            {"role": "assistant", "extra": {"actions": [{"command": "grep -rn foo ."}]}},
            {"role": "user", "content": "<returncode>0</returncode>"},
            {"role": "assistant", "extra": {"actions": [{"command": "cat src/x.py"}]}},
        ],
    }
    row = script.analyse_attempt(_record("B0"), state, ["src/gold.py"], runner_invocations)
    assert row["calls_before_first_edit"] is None
    assert row["calls_before_first_gold_view"] is None
    assert row["view_windows"]["unbounded"] == 1
    assert row["actions_by_category"]["search"] == 1


def test_main_writes_json_and_markdown(tmp_path, monkeypatch):
    records = tmp_path / "records.jsonl"
    rows = [_record(), {**_record(), "attempt_id": "old", "superseded": True, "outcome": None}]
    records.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    final = tmp_path / "cache" / "c" / "final"
    final.mkdir(parents=True)
    (final / "t__B1__1.json").write_text(json.dumps({"state": _b1_state()}))
    monkeypatch.setattr(script, "CAMPAIGNS", {"c": records})
    monkeypatch.setattr(script, "gold_files_for", lambda ids, _: {i: ["src/gold.py"] for i in ids})
    out = tmp_path / "budget.json"
    assert script.main(["--out", str(out), "--cache-dir", str(tmp_path / "cache")]) == 0
    report = json.loads(out.read_text())
    assert report["model_calls"] == 0 and len(report["attempts"]) == 1  # superseded skipped
    group = report["by_group"]["B1 gemini-x"]
    assert group["attempts"] == 1 and group["median_calls_before_first_gold_edit"] == 4
    md = out.with_suffix(".md").read_text()
    assert "never reaches a prompt" in md and "| `t` B1 |" in md
