"""W3 T5: P's localisation tool (BM25 + identifier boost), run against a local repository."""

from __future__ import annotations

import pytest
from swe_local import LocalShellSandbox, make_repo

from devagent.swe.localise import (
    TOP_K,
    Span,
    all_spans,
    localise,
    localise_script,
    parse_output,
    render_spans,
)
from devagent.swe.sandbox import ExecResult

FILES = {
    "sqlmeta/__init__.py": "",
    "sqlmeta/parser.py": (
        '"""The SQL parser."""\n'
        "\n"
        "\n"
        "class Parser:\n"
        '    """Parses a query into tokens and tables."""\n'
        "\n"
        "    def __init__(self, sql):\n"
        "        self.sql = sql\n"
        "\n"
        "    def tables(self):\n"
        '        """The tables the query reads."""\n'
        "        return resolve_nested(self.sql)\n"
        "\n"
        "    def columns(self):\n"
        "        return []\n"
    ),
    "sqlmeta/nested_resolver.py": (
        "def resolve_nested(sql):\n"
        '    """Resolve tables inside nested sub-queries and bracketed names."""\n'
        '    return [part.strip("[]") for part in sql.split() if part.startswith("[")]\n'
        "\n"
        "\n"
        "def unrelated_helper():\n"
        "    return 42\n"
    ),
    "sqlmeta/broken.py": "def oops(:\n",
    "tests/test_parser.py": (
        "def test_tables_nested_bracketed():\n    assert resolve_nested('[a]') == ['a']\n"
    ),
    "docs/notes.md": "resolve_nested tables bracketed\n",
}

ISSUE = (
    "Parser.tables() drops bracketed table names in nested sub-queries\n\n"
    "Calling `Parser(sql).tables()` on a query with a nested sub-query that uses "
    "bracketed names like [dbo].[t] loses the table. I think resolve_nested is the culprit."
)


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "testbed").resolve()
    make_repo(root, FILES)
    return root


def test_the_function_the_issue_points_at_ranks_first(repo):
    spans, stats = localise(LocalShellSandbox(repo), ISSUE, root=str(repo))

    assert spans[0].path == "sqlmeta/nested_resolver.py" and spans[0].symbol == "resolve_nested"
    assert spans[0].start == 1 and spans[0].end == 3
    assert "resolve_nested" in spans[0].identifiers
    assert "     1\tdef resolve_nested(sql):" in spans[0].code
    symbols = [(s.path, s.symbol) for s in spans[:4]]
    assert ("sqlmeta/parser.py", "Parser.tables") in symbols
    assert {"Parser", "resolve_nested", "tables"} <= set(stats["identifiers"])


def test_tests_and_non_python_files_are_not_indexed_and_bad_files_are_modules(repo):
    spans, stats = localise(LocalShellSandbox(repo), ISSUE, root=str(repo), top_k=50)

    paths = {s.path for s in spans}
    assert "tests/test_parser.py" not in paths and "docs/notes.md" not in paths
    assert stats["files"] == 4  # __init__, parser, nested_resolver, broken
    listing = all_spans(LocalShellSandbox(repo), root=str(repo))
    assert "sqlmeta/broken.py" not in listing  # it does not parse
    assert listing["sqlmeta/parser.py"] == [
        ["Parser", "class", 4, 15], ["Parser.__init__", "function", 7, 8],
        ["Parser.tables", "function", 10, 12], ["Parser.columns", "function", 14, 15],
    ]  # fmt: skip


def test_ranking_is_deterministic_and_bounded(repo):
    box = LocalShellSandbox(repo)
    first, _ = localise(box, ISSUE, root=str(repo))
    second, _ = localise(box, ISSUE, root=str(repo))

    assert first == second and len(first) <= TOP_K
    assert [s.score for s in first] == sorted((s.score for s in first), reverse=True)


def test_a_class_document_is_its_header_so_methods_rank_alone(repo):
    spans, _ = localise(LocalShellSandbox(repo), "Parses a query into tokens", root=str(repo))
    top = spans[0]
    assert (top.symbol, top.kind, top.start, top.end) == ("Parser", "class", 4, 15)


def test_a_statement_with_no_matching_term_returns_no_spans(repo):
    spans, stats = localise(LocalShellSandbox(repo), "zzzz qqqq", root=str(repo))
    assert spans == [] and stats["identifiers"] == []


def test_the_script_leaves_no_file_behind_and_refuses_unknown_modes(repo):
    with pytest.raises(ValueError):
        localise_script("explain")
    script = localise_script()
    assert 'rm -f "$F"' in script and "mktemp" in script


class Failing:
    def exec(self, command, **kwargs):
        return ExecResult(exit_code=1, stdout="", stderr="boom", timed_out=False, truncated=False,
                          seconds=0.1)  # fmt: skip


def test_a_failed_script_is_an_error():
    with pytest.raises(RuntimeError, match="boom"):
        localise(Failing(), ISSUE, root="/testbed")
    with pytest.raises(RuntimeError):
        all_spans(Failing(), root="/testbed")
    with pytest.raises(ValueError):
        parse_output("")


def test_render_spans_shows_place_score_and_code():
    span = Span("a.py", "f", "function", 3, 4, 1.25, ("f",), "     3\tdef f():\n")
    text = render_spans([span], {"documents": 9, "files": 2, "identifiers": ["f"]})
    assert "BM25 over 9 functions" in text and "[1] a.py:3-4 function f (score 1.250)" in text
    assert "def f():" in text
    assert render_spans([]).startswith("Top 0 code spans")
