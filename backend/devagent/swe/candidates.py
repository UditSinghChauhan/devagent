"""W3 T3: validate SWE-rebench tasks with gold and empty runs under both graders.

Pre-registered in ``docs/DECISIONS.md`` (2026-12-17, "T3 validation"). Per task:

* the image is pulled;
* the gold ``patch`` is graded ``gold_runs`` times (3) by our grader and by the
  official SWE-rebench grader, each run in a fresh container;
* the empty check is graded once by both graders. The official grader drops
  an empty prediction without running anything, so both graders are given the
  same one-line *sentinel* patch (:data:`EMPTY_CHECK_PATCH`), which adds a
  non-source file at the repository root and changes no code;
* the patch rule is applied to every gold file (:func:`gold_patch_checks`).

A task is **invalid** if any gold run is unresolved, the empty check resolves
or passes a ``FAIL_TO_PASS`` test, the graders disagree on any run, or the
image cannot be pulled or started. A grader that crashes without a verdict is
an infrastructure ``error``: the task is not classified and is re-run on
resume. No model, agent or prompt is involved.
"""

from __future__ import annotations

import json
import posixpath
import time
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from devagent.swe.patch import changed_paths, is_artifact_path, is_test_path
from devagent.swe.sandbox import ImageInfo, SandboxError
from devagent.swe.tasks import SweTask

__all__ = [
    "EMPTY_CHECK_PATCH",
    "EMPTY_CHECK_PATH",
    "PYTEST_CONFIG_FILES",
    "classify",
    "f2p_passing",
    "gold_patch_checks",
    "validate_candidate",
]

#: The file the empty check adds: not Python, not a test, imported by nothing.
EMPTY_CHECK_PATH = ".devagent-empty-check"
EMPTY_CHECK_PATCH = (
    f"diff --git a/{EMPTY_CHECK_PATH} b/{EMPTY_CHECK_PATH}\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    f"+++ b/{EMPTY_CHECK_PATH}\n"
    "@@ -0,0 +1 @@\n"
    "+empty-patch check: no source change\n"
)
#: File names whose change is a change to pytest's configuration.
PYTEST_CONFIG_FILES = frozenset({"pytest.ini", "setup.cfg", "tox.ini", "conftest.py"})

#: ``(task, patch, label) -> verdict`` with at least ``resolved``.
Grader = Callable[[SweTask, str, str], dict]


def _sections(patch: str) -> dict[str, str]:
    """Each file's part of a git diff, keyed by its new path."""
    out: dict[str, str] = {}
    current: Optional[str] = None
    for line in patch.splitlines(keepends=True):
        if line.startswith("diff --git "):
            parts = line.split()
            current = parts[-1][2:] if len(parts) >= 4 and parts[-1].startswith("b/") else None
            if current is not None:
                out[current] = ""
        if current is not None:
            out[current] += line
    return out


def gold_patch_checks(gold_patch: str) -> dict[str, Any]:
    """Gold files the patch rule would drop, and gold files that touch pytest config.

    ``pyproject.toml`` counts only when its part of the diff mentions
    ``tool.pytest``; ``setup.cfg``, ``tox.ini`` and ``pytest.ini`` count
    whatever they change, because their pytest sections cannot be told apart
    from a diff hunk reliably.
    """
    files = changed_paths(gold_patch)
    sections = _sections(gold_patch)
    dropped = [
        {"path": f, "why": "test file" if is_test_path(f) else "artifact"}
        for f in files
        if is_test_path(f) or is_artifact_path(f)
    ]
    pytest_config = [
        f
        for f in files
        if posixpath.basename(f) in PYTEST_CONFIG_FILES
        or (posixpath.basename(f) == "pyproject.toml" and "tool.pytest" in sections.get(f, ""))
    ]
    return {"gold_files": files, "dropped": dropped, "pytest_config": pytest_config}


def f2p_passing(grader: str, verdict: dict, instance_id: str) -> Optional[list[str]]:
    """``FAIL_TO_PASS`` tests the run passed, or ``None`` if the verdict does not say."""
    if grader == "ours":
        report = verdict.get("report")
        return list(report["FAIL_TO_PASS"]["success"]) if report else None
    path = verdict.get("report_path")
    if not path or not Path(path).exists():
        return None
    entry = json.loads(Path(path).read_text(encoding="utf-8")).get(instance_id, {})
    status = entry.get("tests_status") or {}
    f2p = status.get("FAIL_TO_PASS")
    return list(f2p.get("success", [])) if f2p is not None else None


def classify(runs: Sequence[dict]) -> tuple[str, list[str]]:
    """``(status, reasons)`` from a task's runs, under the pre-declared rule."""
    errors = [r for r in runs if r.get("error")]
    if errors:
        return "error", [f"{r['grader']} {r['label']}: {r['error']}" for r in errors]
    reasons: list[str] = []
    for run in runs:
        resolved = run["verdict"].get("resolved")
        if run["kind"] == "gold" and resolved is not True:
            reasons.append(f"gold_unresolved: {run['grader']} {run['label']}")
        if run["kind"] == "empty":
            if resolved is True:
                reasons.append(f"empty_resolves: {run['grader']}")
            if run.get("f2p_passing"):
                reasons.append(f"empty_passes_fail_to_pass: {run['grader']}")
    by_label: dict[str, dict[str, Any]] = {}
    for run in runs:
        by_label.setdefault(run["label"], {})[run["grader"]] = run["verdict"].get("resolved")
    for label, verdicts in by_label.items():
        if len(verdicts) == 2 and verdicts["ours"] != verdicts["official"]:
            reasons.append(f"graders_disagree: {label}")
    return ("invalid" if reasons else "valid"), reasons


def validate_candidate(
    task: SweTask,
    *,
    ours: Grader,
    official: Grader,
    pull: Callable[[str], ImageInfo],
    gold_runs: int = 3,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Grade one task's gold and empty checks under both graders. Does not prune."""
    image = task.public.docker_image
    record: dict[str, Any] = {
        "instance_id": task.instance_id,
        "image": image,
        "patch_rule": gold_patch_checks(task.evaluation.patch),
        "image_info": {},
        "runs": [],
    }
    try:
        info = pull(image)
    except Exception as exc:  # noqa: BLE001 - the pre-declared rule 4
        record.update(status="invalid", reasons=[f"image_pull_failed: {exc}"[:500]])
        return record
    record["image_info"] = {
        "image_id": info.image_id,
        "digest": info.digest,
        "size_bytes": info.size_bytes,
        "pull_seconds": round(info.pull_seconds, 2),
        "already_present": info.already_present,
    }
    plan = [("gold", f"gold-{i}", task.evaluation.patch) for i in range(1, gold_runs + 1)]
    plan.append(("empty", "empty", EMPTY_CHECK_PATCH))
    for kind, label, patch in plan:
        for name, grader in (("ours", ours), ("official", official)):
            started = clock()
            run: dict[str, Any] = {"kind": kind, "label": label, "grader": name}
            try:
                verdict = dict(grader(task, patch, label))
            except SandboxError as exc:
                # The container would not start or stop: the pre-declared rule 4.
                run["verdict"] = {}
                run["seconds"] = round(clock() - started, 2)
                record["runs"].append(run)
                record.update(status="invalid", reasons=[f"container_failed: {exc}"[:500]])
                return record
            except Exception as exc:  # noqa: BLE001 - an infrastructure error, re-run later
                run.update(verdict={}, error=f"{type(exc).__name__}: {exc}"[:500])
            else:
                run["verdict"] = verdict
                run["f2p_passing"] = f2p_passing(name, verdict, task.instance_id)
            run["seconds"] = round(clock() - started, 2)
            record["runs"].append(run)
    record["status"], record["reasons"] = classify(record["runs"])
    record["gold_seconds"] = {
        name: [r["seconds"] for r in record["runs"] if r["kind"] == "gold" and r["grader"] == name]
        for name in ("ours", "official")
    }
    return record
