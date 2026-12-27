"""JSON-lines files are split on newlines only, whatever Unicode their strings hold."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

from devagent.swe.campaign import ExecLog, RecordStore
from devagent.swe.sandbox import ExecResult
from devagent.swe.tasks import read_rows_jsonl

ROOT = Path(__file__).resolve().parents[2]
#: ``str.splitlines`` breaks on these; our writers leave them unescaped.
SEPARATORS = ["\x85", "\u2028", "\u2029"]
each = pytest.mark.parametrize("char", SEPARATORS, ids=["U+0085", "U+2028", "U+2029"])


def _result(text):
    return ExecResult(0, text, "", False, False, 0.1)


@each
def test_an_exec_log_reads_back_and_resumes(tmp_path, char):
    log = ExecLog(tmp_path / "a.jsonl")
    log.exec(f"echo a{char}b", {}, _result(f"a{char}b"))
    log.checkpoint()
    log.exec("lost turn", {}, _result(char))
    assert log.entries()[0]["result"]["stdout"] == f"a{char}b"

    log.resume(1)

    entries = log.entries()
    assert [sorted(e)[0] for e in entries] == ["command", "checkpoint", "resume"]
    assert entries[0]["command"] == f"echo a{char}b"


@each
def test_run_records_read_back_and_a_torn_line_is_still_cut(tmp_path, char):
    store = RecordStore(tmp_path / "r.jsonl")
    store.append({"n": 1, "patch": f"x{char}y"})
    with store.path.open("ab") as handle:
        handle.write(json.dumps({"n": 2, "patch": char}, ensure_ascii=False).encode()[:-1])
    assert store.load() == [{"n": 1, "patch": f"x{char}y"}]
    store.append({"n": 3})
    assert [r["n"] for r in store.load()] == [1, 3]


@each
def test_dataset_rows_read_back(tmp_path, char):
    path = tmp_path / "rows.jsonl"
    path.write_text(json.dumps({"_split": "s", "a": char}, ensure_ascii=False) + "\n")
    assert read_rows_jsonl(path) == {"s": [{"a": char}]}


@each
@pytest.mark.parametrize(
    ("script", "function"),
    [("audit_campaign", "load_records"), ("audit_cache_origins", None), ("summarise_probe", None)],
)
def test_the_scripts_readers(tmp_path, char, script, function):
    spec = importlib.util.spec_from_file_location(f"_jsonl_{script}", ROOT / f"scripts/{script}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    read = (
        getattr(module, function) if function else (getattr(module, "_load", None) or module.load)
    )
    path = tmp_path / "r.jsonl"
    path.write_text(json.dumps({"superseded": False, "a": char}, ensure_ascii=False) + "\n")
    assert read(path)[0]["a"] == char


def test_no_reader_decodes_json_lines_with_splitlines():
    """Every ``json.loads`` or ``model_validate_json`` near a ``splitlines`` is a suspect."""
    found = []
    for path in [*(ROOT / "backend/devagent").rglob("*.py"), *(ROOT / "scripts").glob("*.py")]:
        lines = path.read_text(encoding="utf-8").split("\n")
        for n, line in enumerate(lines):
            if "splitlines()" not in line or "splitlines()[-1]" in line:
                continue
            nearby = "\n".join(lines[max(0, n - 2) : n + 5])
            if re.search(r"json\.loads|model_validate_json", nearby):
                found.append(f"{path.relative_to(ROOT)}:{n + 1}")
    # ``localise.py`` reads what its own script printed, where ``json.dumps`` escaped them.
    assert [f for f in found if not f.startswith("backend/devagent/swe/localise.py:")] == []
