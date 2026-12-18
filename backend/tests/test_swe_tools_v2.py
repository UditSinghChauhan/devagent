"""W3 T4: tools v2 (view header, minimum window, view_symbol), run against a local repo."""

from __future__ import annotations

import pytest
from swe_local import LocalShellSandbox, make_repo

from devagent.swe.tools import (
    MIN_VIEW_LINES,
    OUTPUT_LIMIT_CHARS,
    TOOL_NAMES,
    TOOLS_VERSION,
    VIEW_CONTEXT_BEFORE,
    VIEW_MAX_LINES,
    ToolBox,
    tool_names,
)

WIDE = "x" * 120
FILES = {
    "pkg/__init__.py": "",
    "pkg/long.py": "".join(f"line_{i} = {i}\n" for i in range(1, 1001)),
    # 400 lines of ~130 characters: about 52,000 characters, over the 16,000 limit.
    "pkg/wide.py": "".join(f"w{i:03d} = '{WIDE}'\n" for i in range(1, 401)),
    "pkg/mod.py": (
        "import functools\n"
        "\n"
        "\n"
        "def helper(x):\n"
        "    return x\n"
        "\n"
        "\n"
        "class Parser:\n"
        '    """Parses things."""\n'
        "\n"
        "    @functools.lru_cache\n"
        "    def parse(self, text):\n"
        "        return text.split()\n"
        "\n"
        "    def tables(self):\n"
        "        return []\n"
        "\n"
        "\n"
        "def parse(text):\n"
        "    return Parser().parse(text)\n"
    ),
    "pkg/broken.py": "def oops(:\n",
    "README.md": "hello\n",
}


def _box(tmp_path, version):
    root = (tmp_path / "testbed").resolve()
    base = make_repo(root, FILES)
    return ToolBox(LocalShellSandbox(root), base, root=str(root), version=version)


@pytest.fixture
def box(tmp_path):
    return _box(tmp_path, "v2")


def out(outcome):
    assert outcome.record.ok, outcome.response
    return outcome.response["output"]


def test_v2_is_the_default_and_adds_view_symbol_only():
    assert TOOLS_VERSION == "v2"
    assert tool_names("v1") == TOOL_NAMES
    assert set(tool_names("v2")) - set(TOOL_NAMES) == {"view_symbol"}
    specs = ToolBox(None, "base").specs()
    assert [s.name for s in specs] == list(tool_names("v2"))
    assert specs[1].parameters["required"] == ["path", "symbol"]
    with pytest.raises(ValueError):
        ToolBox(None, "base", version="v9")


def test_specs_can_name_a_subset_in_order():
    box = ToolBox(None, "base")
    assert [s.name for s in box.specs(["view", "submit"])] == ["view", "submit"]
    with pytest.raises(ValueError):
        box.specs(["localise"])


def test_v1_has_no_view_symbol(tmp_path):
    outcome = _box(tmp_path, "v1").call("view_symbol", {"path": "pkg/mod.py", "symbol": "parse"})
    assert not outcome.record.ok and "unknown tool" in outcome.response["error"]


# --- the view header (fail-first: v1 claims lines it cut) ------------------------------


def _shown_numbers(text):
    return [int(line.split("\t")[0]) for line in text.splitlines()[1:] if "\t" in line]


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_the_header_names_only_the_lines_shown_when_the_output_is_cut(tmp_path, version):
    text = out(_box(tmp_path, version).call("view", {"path": "pkg/wide.py"}))
    header, numbers = text.splitlines()[0], _shown_numbers(text)

    assert len(numbers) < 400  # the middle was cut
    if version == "v1":
        # The W2 bug, kept in v1 for replay: the header claims all 400 lines.
        assert header == "pkg/wide.py: lines 1-400 of 400"
        return
    head_end = max(n for n in numbers if n < 200)
    tail_start = min(n for n in numbers if n > 200)
    assert header.startswith(f"pkg/wide.py: lines 1-{head_end} and {tail_start}-400 of 400"), header
    assert f"lines {head_end + 1}-{tail_start - 1} are not shown" in header
    assert numbers == list(range(1, head_end + 1)) + list(range(tail_start, 401))
    assert len(text) <= OUTPUT_LIMIT_CHARS


def test_a_short_view_is_not_cut(box):
    text = out(box.call("view", {"path": "pkg/long.py", "start_line": 1, "end_line": 400}))
    assert text.splitlines()[0] == "pkg/long.py: lines 1-400 of 1000"
    assert _shown_numbers(text) == list(range(1, 401))


# --- the minimum window -----------------------------------------------------------------


def test_a_narrow_view_is_widened_with_context_before(box):
    text = out(box.call("view", {"path": "pkg/long.py", "start_line": 120, "end_line": 130}))

    start = 120 - VIEW_CONTEXT_BEFORE
    assert text.splitlines()[0] == (
        f"pkg/long.py: lines {start}-{start + MIN_VIEW_LINES - 1} of 1000 "
        f"(widened to at least {MIN_VIEW_LINES} lines)"
    )
    assert _shown_numbers(text) == list(range(start, start + MIN_VIEW_LINES))


def test_widening_stops_at_the_file_start_and_end(box):
    text = out(box.call("view", {"path": "pkg/long.py", "start_line": 3, "end_line": 5}))
    assert _shown_numbers(text)[0] == 1 and len(_shown_numbers(text)) == MIN_VIEW_LINES
    text = out(box.call("view", {"path": "pkg/long.py", "start_line": 990, "end_line": 995}))
    assert text.splitlines()[0].startswith("pkg/long.py: lines 980-1000 of 1000")


def test_v2_view_keeps_the_cap_and_the_errors(box):
    text = out(box.call("view", {"path": "pkg/long.py", "start_line": 10, "end_line": 900}))
    assert f"(at most {VIEW_MAX_LINES} lines per call)" in text
    assert _shown_numbers(text)[-1] == 409
    assert "past the end" in out(box.call("view", {"path": "pkg/long.py", "start_line": 5000}))
    bad = box.call("view", {"path": "pkg/long.py", "start_line": 9, "end_line": 3})
    assert not bad.record.ok and "before start_line" in bad.response["error"]
    missing = box.call("view", {"path": "pkg/none.py"})
    assert not missing.record.ok and "not a file" in missing.response["error"]


# --- view_symbol ------------------------------------------------------------------------


def test_view_symbol_shows_a_whole_method_with_its_decorator(box):
    text = out(box.call("view_symbol", {"path": "pkg/mod.py", "symbol": "Parser.parse"}))

    assert text.splitlines()[0].startswith("pkg/mod.py: lines 11-13 of 20 (function Parser.parse)")
    assert _shown_numbers(text) == [11, 12, 13]
    assert "@functools.lru_cache" in text


def test_view_symbol_prefers_an_exact_name_and_names_the_others(box):
    text = out(box.call("view_symbol", {"path": "pkg/mod.py", "symbol": "parse"}))
    assert "(function parse)" in text.splitlines()[0]
    assert _shown_numbers(text) == [19, 20]

    text = out(box.call("view_symbol", {"path": "pkg/mod.py", "symbol": "tables"}))
    assert "Parser.tables" in text and _shown_numbers(text) == [15, 16]


def test_view_symbol_shows_a_whole_class(box):
    text = out(box.call("view_symbol", {"path": "pkg/mod.py", "symbol": "Parser"}))
    assert _shown_numbers(text) == list(range(8, 17))


def test_an_unknown_symbol_lists_the_files_symbols(box):
    outcome = box.call("view_symbol", {"path": "pkg/mod.py", "symbol": "nope"})

    text = out(outcome)
    assert outcome.record.exit_code == 1
    assert "'nope' is not defined in pkg/mod.py" in text
    assert "Parser.parse (function, lines 11-13)" in text and "helper (function" in text


@pytest.mark.parametrize(
    "path, error",
    [
        ("README.md", "Python files only"),
        ("pkg/broken.py", "does not parse"),
        ("pkg/none.py", "not a file"),
        ("../x.py", "outside the repository"),
    ],
)
def test_view_symbol_errors(box, path, error):
    outcome = box.call("view_symbol", {"path": path, "symbol": "x"})
    assert not outcome.record.ok and error in outcome.response["error"]
