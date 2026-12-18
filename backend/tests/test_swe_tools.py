"""T1: the agent's tools, run for real against a local git repository."""

from __future__ import annotations

import os

import pytest
from swe_local import LocalShellSandbox, make_repo

from devagent.swe.sandbox import ExecResult
from devagent.swe.tools import (
    OUTPUT_LIMIT_CHARS,
    PATH_ESCAPE_EXIT,
    SEARCH_MAX_MATCHES,
    TOOL_NAMES,
    VIEW_MAX_LINES,
    PathEscapeError,
    ToolBox,
    parameters_schema,
    resolve_path,
    truncate,
)

FILES = {
    "pkg/__init__.py": "",
    "pkg/api.py": "def add(a, b):\n    return a - b\n\n\ndef sub(a, b):\n    return a - b\n",
    "pkg/long.py": "".join(f"line_{i} = {i}\n" for i in range(1, 1001)),
    "README.md": "hello\n",
}


@pytest.fixture
def box(tmp_path):
    """v1's tools: the tests below document W2's behaviour, which must not change."""
    root = (tmp_path / "testbed").resolve()
    base = make_repo(root, FILES)
    return ToolBox(LocalShellSandbox(root), base, root=str(root), version="v1")


def out(outcome):
    assert outcome.record.ok, outcome.response
    return outcome.response["output"]


# --- pure helpers --------------------------------------------------------------


@pytest.mark.parametrize(
    "path,expected",
    [
        ("pkg/api.py", "/testbed/pkg/api.py"),
        ("./pkg/../pkg/api.py", "/testbed/pkg/api.py"),
        ("/testbed/pkg", "/testbed/pkg"),
        (".", "/testbed"),
    ],
)
def test_resolve_path_inside_root(path, expected):
    assert resolve_path(path, "/testbed") == expected


@pytest.mark.parametrize(
    "path", ["../etc/passwd", "/etc/passwd", "/testbedx/a", "", "  ", "a\x00b"]
)
def test_resolve_path_refuses_escapes(path):
    with pytest.raises(PathEscapeError):
        resolve_path(path, "/testbed")


def test_truncate_keeps_head_and_tail_with_a_marker():
    text = "a" * 10 + "b" * 100 + "c" * 10
    short, cut = truncate(text, limit=20)
    assert cut and short.startswith("a" * 10) and short.endswith("c" * 10)
    assert "[... 100 characters truncated by the harness ...]" in short
    assert truncate("short", limit=20) == ("short", False)


def test_specs_cover_every_tool_with_plain_schemas():
    specs = {s.name: s for s in ToolBox(None, "base", version="v1").specs()}
    assert tuple(specs) == TOOL_NAMES
    allowed = {"type", "description", "properties", "required", "minimum", "maximum"}

    def keys(schema):
        found = set(schema)
        for prop in schema.get("properties", {}).values():
            found |= keys(prop)
        return found

    for spec in specs.values():
        assert spec.description
        assert spec.parameters["type"] == "object"
        assert keys(spec.parameters) <= allowed, spec.name
    view = specs["view"].parameters
    assert view["required"] == ["path"]
    assert view["properties"]["end_line"] == {
        "type": "integer",
        "description": view["properties"]["end_line"]["description"],
        "minimum": 1,
    }
    assert specs["run"].parameters["properties"]["timeout_s"]["maximum"] == 600
    assert "required" not in specs["submit"].parameters


def test_schema_refuses_unsupported_types():
    from typing import Optional, Union

    from pydantic import BaseModel

    class Bad(BaseModel):
        x: Union[int, str]

    class AlsoBad(BaseModel):
        x: list[int]

    class Fine(BaseModel):
        x: Optional[bool] = None

    with pytest.raises(TypeError):
        parameters_schema(Bad)
    with pytest.raises(TypeError):
        parameters_schema(AlsoBad)
    assert parameters_schema(Fine)["properties"]["x"] == {"type": "boolean"}


# --- view ------------------------------------------------------------------------


def test_view_numbers_lines(box):
    text = out(box.call("view", {"path": "pkg/api.py", "start_line": 2, "end_line": 3}))
    assert text.splitlines()[0] == "pkg/api.py: lines 2-3 of 6"
    assert "     2\t    return a - b" in text and "     3\t" in text
    assert "def add" not in text


def test_view_defaults_to_the_first_lines_and_caps_the_range(box):
    text = out(box.call("view", {"path": "pkg/long.py"}))
    assert text.splitlines()[0] == f"pkg/long.py: lines 1-{VIEW_MAX_LINES} of 1000"
    assert f"line_{VIEW_MAX_LINES} =" in text and f"line_{VIEW_MAX_LINES + 1} =" not in text
    text = out(box.call("view", {"path": "pkg/long.py", "start_line": 10, "end_line": 900}))
    assert f"(at most {VIEW_MAX_LINES} lines per call)" in text
    assert "line_409 =" in text and "line_410 =" not in text


def test_view_past_the_end_says_so(box):
    text = out(box.call("view", {"path": "pkg/api.py", "start_line": 50}))
    assert "start_line 50 is past the end (6 lines)" in text


def test_view_errors(box):
    missing = box.call("view", {"path": "pkg/nope.py"})
    assert not missing.record.ok and "not a file" in missing.response["error"]
    directory = box.call("view", {"path": "pkg"})
    assert "not a file" in directory.response["error"]
    backwards = box.call("view", {"path": "pkg/api.py", "start_line": 5, "end_line": 2})
    assert "before start_line" in backwards.response["error"]
    escape = box.call("view", {"path": "../../etc/passwd"})
    assert "outside the repository" in escape.response["error"]


def test_a_symlink_out_of_the_repository_is_refused_inside_the_container(box, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret\n", encoding="utf-8")
    os.symlink(secret, box.sandbox.root / "link.txt")
    outcome = box.call("view", {"path": "link.txt"})
    assert not outcome.record.ok and outcome.record.exit_code == PATH_ESCAPE_EXIT
    assert "top secret" not in str(outcome.response)
    edit = box.call("edit", {"path": "link.txt", "old": "top", "new": "x"})
    assert edit.record.exit_code == PATH_ESCAPE_EXIT
    assert secret.read_text(encoding="utf-8") == "top secret\n"


# --- search ----------------------------------------------------------------------


def test_search_finds_matches_with_relative_paths(box):
    text = out(box.call("search", {"pattern": r"return a - b"}))
    assert "pkg/api.py:2:    return a - b" in text and "pkg/api.py:6:" in text
    assert str(box.root) not in text


def test_search_in_one_file_still_names_it(box):
    text = out(box.call("search", {"pattern": "hello", "path": "README.md"}))
    assert text == "README.md:1:hello"


def test_search_without_matches(box):
    outcome = box.call("search", {"pattern": "no_such_symbol_xyz"})
    assert outcome.record.ok and outcome.response["output"] == "No matches."


def test_search_caps_matches(box):
    text = out(box.call("search", {"pattern": "line_", "path": "pkg/long.py"}))
    assert text.count("\n") == SEARCH_MAX_MATCHES
    assert f"[1000 matching lines; showing the first {SEARCH_MAX_MATCHES}." in text


def test_search_pattern_is_not_a_shell_injection(box):
    outcome = box.call("search", {"pattern": "'; touch /tmp/pwned_devagent_test; '"})
    assert outcome.record.ok
    assert not (box.sandbox.root / "pwned").exists()
    assert not os.path.exists("/tmp/pwned_devagent_test")


def test_search_reports_a_bad_regex(box):
    outcome = box.call("search", {"pattern": "("})
    assert not outcome.record.ok and outcome.record.exit_code == 2


# --- edit --------------------------------------------------------------------------


def test_edit_replaces_exactly_one_occurrence(box):
    outcome = box.call(
        "edit",
        {
            "path": "pkg/api.py",
            "old": "def add(a, b):\n    return a - b",
            "new": "def add(a, b):\n    return a + b",
        },
    )
    assert out(outcome) == "Edited pkg/api.py: replaced 1 occurrence (now lines 1-2)."
    text = (box.sandbox.root / "pkg/api.py").read_text(encoding="utf-8")
    assert text.startswith("def add(a, b):\n    return a + b\n")
    assert text.endswith("def sub(a, b):\n    return a - b\n")


def test_edit_refuses_ambiguous_or_missing_text_and_changes_nothing(box):
    before = (box.sandbox.root / "pkg/api.py").read_bytes()
    many = box.call("edit", {"path": "pkg/api.py", "old": "return a - b", "new": "x"})
    assert not many.record.ok and "occurs 2 times" in many.response["error"]
    none = box.call("edit", {"path": "pkg/api.py", "old": "nothing like this", "new": "x"})
    assert "not found" in none.response["error"]
    empty = box.call("edit", {"path": "pkg/api.py", "old": "", "new": "x"})
    assert "invalid arguments" in empty.response["error"]
    assert (box.sandbox.root / "pkg/api.py").read_bytes() == before


def test_edit_keeps_non_ascii_text_and_file_mode(box):
    target = box.sandbox.root / "pkg/uni.py"
    target.write_text("name = 'café'\nother = 1\n", encoding="utf-8")
    target.chmod(0o755)
    out(box.call("edit", {"path": "pkg/uni.py", "old": "other = 1", "new": "other = 'ü'"}))
    assert target.read_text(encoding="utf-8") == "name = 'café'\nother = 'ü'\n"
    assert target.stat().st_mode & 0o777 == 0o755


def test_edit_refuses_binary_files(box):
    (box.sandbox.root / "blob.bin").write_bytes(b"\xff\xfe\x00abc")
    outcome = box.call("edit", {"path": "blob.bin", "old": "abc", "new": "x"})
    assert "not UTF-8" in outcome.response["error"]


def test_edit_refuses_large_files(box, monkeypatch):
    import devagent.swe.tools as tools

    monkeypatch.setattr(tools, "EDIT_MAX_FILE_BYTES", 10)
    outcome = box.call("edit", {"path": "pkg/long.py", "old": "line_1 =", "new": "x"})
    assert "larger than 10 bytes" in outcome.response["error"]


# --- create ------------------------------------------------------------------------


def test_create_writes_new_files_and_directories(box):
    content = "def helper():\n    return 1\n"
    assert out(box.call("create", {"path": "pkg/sub/helper.py", "content": content})) == (
        "Created pkg/sub/helper.py (2 lines)."
    )
    assert (box.sandbox.root / "pkg/sub/helper.py").read_text(encoding="utf-8") == content


def test_create_never_overwrites(box):
    outcome = box.call("create", {"path": "pkg/api.py", "content": "boom"})
    assert not outcome.record.ok and "already exists" in outcome.response["error"]
    assert (box.sandbox.root / "pkg/api.py").read_text(encoding="utf-8") == FILES["pkg/api.py"]
    escape = box.call("create", {"path": "/tmp/devagent_escape.py", "content": "x"})
    assert "outside the repository" in escape.response["error"]
    assert not os.path.exists("/tmp/devagent_escape.py")


# --- run ---------------------------------------------------------------------------


def test_run_returns_exit_code_and_both_streams(box):
    outcome = box.call("run", {"command": "echo out; echo err >&2; exit 3"})
    assert outcome.record.ok and outcome.record.exit_code == 3
    assert outcome.response["exit_code"] == 3 and outcome.response["timed_out"] is False
    assert outcome.response["output"] == "out\n\n[stderr]\nerr\n"


def test_run_activates_the_environment_and_uses_the_timeout(box):
    box.call("run", {"command": "true", "timeout_s": 7})
    assert box.sandbox.calls[-1]["activate"] is True and box.sandbox.calls[-1]["timeout"] == 7
    box.call("view", {"path": "README.md"})
    assert box.sandbox.calls[-1]["activate"] is False


def test_run_reports_a_timeout(box):
    outcome = box.call("run", {"command": "sleep 5", "timeout_s": 1})
    assert outcome.response["timed_out"] is True
    assert "[the command was stopped after 1 s]" in outcome.response["output"]


def test_run_refuses_a_timeout_over_the_cap(box):
    outcome = box.call("run", {"command": "true", "timeout_s": 601})
    assert "less than or equal to 600" in outcome.response["error"]


def test_run_output_is_truncated_visibly(box):
    outcome = box.call("run", {"command": "python3 -c \"print('x' * 50000)\""})
    assert outcome.record.truncated and outcome.record.result_chars > OUTPUT_LIMIT_CHARS
    assert len(outcome.response["output"]) < OUTPUT_LIMIT_CHARS + 100
    assert "characters truncated by the harness" in outcome.response["output"]


def test_run_with_no_output(box):
    assert out(box.call("run", {"command": "true"})) == "(no output)"


def test_captured_output_cut_is_flagged():
    class Huge:
        def exec(self, command, **kwargs):
            return ExecResult(0, "x" * 10, "", True, False, 0.0)

    outcome = ToolBox(Huge(), "base").call("run", {"command": "yes"})
    assert outcome.record.truncated
    assert "each output stream was cut" in outcome.response["output"]


# --- submit, abstain and bad calls ------------------------------------------------


def test_submit_extracts_the_patch(box):
    box.call(
        "edit",
        {
            "path": "pkg/api.py",
            "old": "def add(a, b):\n    return a - b",
            "new": "def add(a, b):\n    return a + b",
        },
    )
    box.call("create", {"path": "tests/test_mine.py", "content": "x = 1\n"})
    outcome = box.call("submit", {})
    assert outcome.terminal == "submit" and outcome.record.ok
    assert outcome.patch.files == ("pkg/api.py",)
    assert outcome.patch.excluded == ("tests/test_mine.py",)
    assert out(outcome) == "Submitted. The patch changes 1 file(s)."


def test_submit_leaves_out_files_untracked_at_start(tmp_path):
    from devagent.swe.patch import untracked_files

    root = (tmp_path / "testbed").resolve()
    base = make_repo(root, FILES)
    (root / "shipped.txt").write_text("from the image\n", encoding="utf-8")
    sandbox = LocalShellSandbox(root)
    start = untracked_files(sandbox, root=str(root))
    tools = ToolBox(sandbox, base, root=str(root), preexisting=start)
    tools.call("create", {"path": "pkg/fix.py", "content": "x = 1\n"})
    outcome = tools.call("submit", {})
    assert outcome.patch.files == ("pkg/fix.py",)
    assert outcome.patch.ignored == ("shipped.txt",)


def test_abstain_ends_without_a_patch(box):
    outcome = box.call("abstain", {"reason": "cannot reproduce"})
    assert outcome.terminal == "abstain" and outcome.abstain_reason == "cannot reproduce"
    assert outcome.patch is None
    assert not box.call("abstain", {}).record.ok


def test_unknown_tools_and_bad_arguments_are_reported_to_the_model(box):
    unknown = box.call("delete", {"path": "x"})
    assert not unknown.record.ok and "unknown tool 'delete'" in unknown.response["error"]
    extra = box.call("view", {"path": "README.md", "colour": "red"})
    assert "colour" in extra.response["error"]
    wrong = box.call("view", {"path": "README.md", "start_line": "first"})
    assert "start_line" in wrong.response["error"]
    assert unknown.terminal is None


def test_every_call_is_recorded(box):
    ticks = iter([10.0, 10.5])
    timed = ToolBox(box.sandbox, box.base_commit, root=box.root, clock=lambda: next(ticks))
    outcome = timed.call("view", {"path": "README.md"})
    record = outcome.record
    assert record.tool == "view" and record.arguments == {"path": "README.md"}
    assert record.ok and record.error is None and record.exit_code == 0
    assert record.seconds == 0.5 and record.truncated is False
    assert record.result_chars == len(outcome.response["output"])
    failed = box.call("view", {"path": "../x"})
    assert failed.record.error and failed.record.result_chars == len(failed.response["error"])
