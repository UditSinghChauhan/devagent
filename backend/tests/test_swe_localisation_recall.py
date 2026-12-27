"""The localisation recall script: gold targets, scoring, the run loop (no Docker)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def recall():
    spec = importlib.util.spec_from_file_location(
        "devagent_localisation_recall", ROOT / "scripts" / "localisation_recall.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


PATCH = """\
diff --git a/pkg/core.py b/pkg/core.py
--- a/pkg/core.py
+++ b/pkg/core.py
@@ -10,4 +10,4 @@ class Parser:
     def parse(self):
-        return 1
+        return 2

     def other(self):
@@ -40,2 +40,3 @@ def helper():
     x = 1
+    y = 2
     return x
diff --git a/pkg/util.py b/pkg/util.py
--- a/pkg/util.py
+++ b/pkg/util.py
@@ -1,2 +1,2 @@
-VERSION = 1
+VERSION = 2
 import os
diff --git a/pkg/new.py b/pkg/new.py
new file mode 100644
--- /dev/null
+++ b/pkg/new.py
@@ -0,0 +1 @@
+X = 1
diff --git a/tests/test_core.py b/tests/test_core.py
--- a/tests/test_core.py
+++ b/tests/test_core.py
@@ -1 +1,2 @@
 import pkg
+assert pkg
diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1 +1 @@
-old
+new
"""

SPANS = {
    "pkg/core.py": [
        [
            "Parser",
            "class",
            5,
            30,
        ],
        ["Parser.parse", "function", 10, 11],
        ["Parser.other", "function", 13, 20],
        ["helper", "function", 38, 45],
    ],
    "pkg/util.py": [],
}


def test_gold_targets_base_lines(recall):
    targets = recall.gold_targets(PATCH)
    assert targets["pkg/core.py"] == {"new": False, "lines": [11, 40]}
    assert targets["pkg/util.py"]["lines"] == [1]
    assert targets["pkg/new.py"]["new"] is True


def test_innermost_prefers_the_nested_symbol(recall):
    assert recall.innermost(SPANS["pkg/core.py"], 11) == "Parser.parse"
    assert recall.innermost(SPANS["pkg/core.py"], 25) == "Parser"
    assert recall.innermost(SPANS["pkg/core.py"], 50) is None


def test_score_counts_only_existing_non_test_python(recall):
    ranked = [
        {"path": "pkg/other.py", "symbol": "f"},
        {"path": "pkg/core.py", "symbol": "Parser.parse"},
    ]
    row = recall.score_task(PATCH, ranked, SPANS)
    assert row["gold_files"] == ["pkg/core.py", "pkg/util.py"]
    assert row["gold_symbols"] == ["pkg/core.py::Parser.parse", "pkg/core.py::helper"]
    assert row["module_level_lines"] == 1
    assert {u["why"] for u in row["uncounted_gold_files"]} == {
        "new file",
        "test file",
        "not Python",
    }
    assert row["file_recall@5"] == 0.5 and row["symbol_recall@5"] == 0.5
    assert row["file_hit@5"] is True and row["symbol_hit@5"] is True
    assert row["first_gold_rank"] == 2


def test_score_beyond_five_counts_at_ten_only(recall):
    ranked = [{"path": f"pkg/x{i}.py", "symbol": "f"} for i in range(5)]
    ranked.append({"path": "pkg/core.py", "symbol": "helper"})
    row = recall.score_task(PATCH, ranked, SPANS)
    assert row["symbol_recall@5"] == 0.0 and row["symbol_recall@10"] == 0.5
    assert row["file_hit@5"] is False and row["file_hit@10"] is True


def test_validated_dev_tasks_refuses_evaluation_ids(recall, tmp_path):
    pools = tmp_path / "pools.json"
    pools.write_text(json.dumps({
        "development": [{"instance_id": "d1"}, {"instance_id": "d2"}],
        "evaluation": [{"instance_id": "e1"}],
    }))  # fmt: skip
    w1 = tmp_path / "w1.json"
    w1.write_text(json.dumps({"tasks": [
        {"instance_id": "d1", "valid": True}, {"instance_id": "d2", "valid": False},
    ]}))  # fmt: skip
    t3 = tmp_path / "t3.json"
    t3.write_text(json.dumps({"pools": {"development": {"tasks": [
        {"instance_id": "d2", "status": "valid"},
    ]}}}))  # fmt: skip
    assert recall.validated_dev_tasks(pools, w1, t3) == ["d1", "d2"]
    t3.write_text(json.dumps({"pools": {"development": {"tasks": [
        {"instance_id": "e1", "status": "valid"},
    ]}}}))  # fmt: skip
    with pytest.raises(SystemExit):
        recall.validated_dev_tasks(pools, w1, t3)


class FakeBox:
    def __init__(self, image):
        self.image = image

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def exec(self, command, **kwargs):
        if "localise.XXXXXX" not in command:
            raise AssertionError(command)
        assert "diff --git" not in command and b"diff --git" not in (kwargs.get("stdin") or b"")
        if '"$F" spans ' in command:
            out = {"files": 2, "spans": SPANS}
        else:
            out = {
                "files": 2, "documents": 7, "query_terms": 3, "identifiers": [],
                "spans": [{"path": "pkg/core.py", "symbol": "Parser.parse", "kind": "function",
                           "start": 10, "end": 11, "score": 1.0, "identifiers": [], "code": ""}],
            }  # fmt: skip
        return SimpleNamespace(exit_code=0, timed_out=False, stdout=json.dumps(out), stderr="")


def _task(task_id):
    return SimpleNamespace(
        instance_id=task_id,
        public=SimpleNamespace(docker_image=f"img/{task_id}", problem_statement="parse is wrong"),
        evaluation=SimpleNamespace(patch=PATCH),
    )


def test_main_scores_removes_pulled_images_and_writes(recall, tmp_path, monkeypatch):
    monkeypatch.setattr(recall, "validated_dev_tasks", lambda *a: ["a", "b"])
    removed = []

    def pull(image):
        if image == "img/b":
            raise RuntimeError("manifest unknown")
        return SimpleNamespace(already_present=False)

    deps = {
        "load_tasks": lambda ids: {i: _task(i) for i in ids},
        "pull": pull, "sandbox": FakeBox, "remove": removed.append,
        "infrastructure_check": lambda: None,
    }  # fmt: skip
    out = tmp_path / "recall.json"
    assert recall.main(["--out", str(out)], deps=deps) == 0
    report = json.loads(out.read_text())
    assert report["model_calls"] == 0
    a, b = report["tasks"]
    assert a["symbol_recall@5"] == 0.5 and a["file_recall@5"] == 0.5
    assert b["error"].startswith("pull failed")
    assert removed == ["img/a"]
    assert report["summary"]["tasks"] == 1
    assert "Localisation recall" in out.with_suffix(".md").read_text()


def test_main_stops_when_infrastructure_is_down(recall, tmp_path, monkeypatch):
    monkeypatch.setattr(recall, "validated_dev_tasks", lambda *a: ["a"])
    deps = {
        "load_tasks": lambda ids: {i: _task(i) for i in ids},
        "pull": None, "sandbox": None, "remove": None,
        "infrastructure_check": lambda: "DNS down",
    }  # fmt: skip
    out = tmp_path / "recall.json"
    assert recall.main(["--out", str(out)], deps=deps) == 3
    assert not out.exists()


def test_main_refuses_unknown_subset(recall, tmp_path, monkeypatch):
    monkeypatch.setattr(recall, "validated_dev_tasks", lambda *a: ["a"])
    assert recall.main(["--out", str(tmp_path / "x.json"), "--tasks", "zzz"], deps={}) == 2
