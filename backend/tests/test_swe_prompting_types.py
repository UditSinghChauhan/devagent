"""Evaluation material cannot reach the prompt builder: checked by the type checker.

The runtime refusal is tested in ``test_swe_prompting.py``. This file checks
the static side: the two halves of a task are unrelated types, and pyright
(pinned in the ``dev`` extra) rejects a call that passes ``SweTaskEval`` --
or a whole ``SweTask`` -- to ``build_task_prompt`` while accepting
``SweTaskPublic``.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from devagent.swe.tasks import SweTask, SweTaskEval, SweTaskPublic

BACKEND = Path(__file__).resolve().parents[1]

SNIPPET = textwrap.dedent(
    """\
    from devagent.swe.prompting import build_task_prompt
    from devagent.swe.tasks import SweTask, SweTaskEval, SweTaskPublic


    def public_is_accepted(task: SweTaskPublic) -> None:
        build_task_prompt(task)


    def evaluation_is_rejected(task: SweTaskEval) -> None:
        build_task_prompt(task)  # line 10


    def whole_task_is_rejected(task: SweTask) -> None:
        build_task_prompt(task)  # line 14
    """
)


def test_the_halves_are_unrelated_types():
    assert not issubclass(SweTaskEval, SweTaskPublic)
    assert not issubclass(SweTaskPublic, SweTaskEval)
    assert SweTaskPublic not in SweTaskEval.__mro__
    assert not issubclass(SweTask, (SweTaskPublic, SweTaskEval))
    shared = set(SweTaskEval.model_fields) & set(SweTaskPublic.model_fields)
    assert shared == {"instance_id"}


def _pyright() -> list[str]:
    exe = shutil.which("pyright", path=str(Path(sys.executable).parent))
    if exe is None:
        pytest.skip("pyright is not installed (it is in the dev extra)")
    return [exe]


def test_pyright_rejects_evaluation_material(tmp_path):
    (tmp_path / "snippet.py").write_text(SNIPPET, encoding="utf-8")
    (tmp_path / "pyrightconfig.json").write_text(
        json.dumps(
            {
                "include": ["snippet.py"],
                "extraPaths": [str(BACKEND)],
                "pythonVersion": "3.10",
                "typeCheckingMode": "standard",
            }
        ),
        encoding="utf-8",
    )
    done = subprocess.run(
        [*_pyright(), "--outputjson", "--pythonpath", sys.executable],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    report = json.loads(done.stdout)
    errors = [d for d in report["generalDiagnostics"] if d["severity"] == "error"]
    found = sorted((d["range"]["start"]["line"] + 1, d.get("rule")) for d in errors)
    assert found == [(10, "reportArgumentType"), (14, "reportArgumentType")], errors
    messages = " ".join(d["message"] for d in errors)
    assert '"SweTaskEval" is not assignable to "SweTaskPublic"' in messages
    assert '"SweTask" is not assignable to "SweTaskPublic"' in messages
