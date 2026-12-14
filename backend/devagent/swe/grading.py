"""Grading an attempt's patch with both graders (W2 T6).

Every scored attempt's uniform (T2) patch is graded twice, while the task's
image is still present:

- **ours** (W1): a fresh :class:`~devagent.swe.sandbox.DockerSandbox`, the
  official apply commands, the test patch, the official log parser and the
  official resolution rule (``devagent.swe.sandbox.grade``);
- **official**: the SWE-rebench fork of SWE-bench (W1's isolated venv), run as
  a process on a one-entry ``preds.json``; never imported. It reads the task
  from the verified local copy of the pinned dataset revision
  (:mod:`devagent.swe.dataset_copy`), offline: an unpinned revision is
  refused, so the grader can no longer follow the Hub's moving ``main``.

The two verdicts must agree. A disagreement is a hard error
(:class:`GradingDisagreement`): the campaign records it and stops.

An empty patch is not run through either grader: it resolves nothing, and the
official harness has no defined behaviour for an empty ``model_patch``. Both
verdicts are recorded as ``resolved: false`` with ``empty_patch: true``.

B0's native submission (the ``patch.txt`` its agent printed) is graded the
same way, beside the uniform patch, and the two verdicts are compared
(owner decision 2, 2026-12-12).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Optional

from devagent.swe.dataset_copy import DatasetCopy, write_instance_dataset
from devagent.swe.sandbox import DockerSandbox, TestPlan, grade
from devagent.swe.tasks import SweTask, require_pinned
from devagent.swe.validation import run_official_grader

__all__ = [
    "Grader",
    "GradingDisagreement",
    "OfficialGrader",
    "grade_attempt",
    "grade_ours",
    "write_predictions",
]

#: ``(task, patch, label) -> verdict``; a verdict has at least ``resolved``.
Grader = Callable[[SweTask, str, str], dict]


class GradingDisagreement(RuntimeError):
    """Our grader and the official grader disagree on a patch."""

    def __init__(self, message: str, grading: dict[str, Any]):
        super().__init__(message)
        self.grading = grading


def _empty(patch: str) -> bool:
    return not patch.strip()


def _sha(patch: str) -> str:
    return hashlib.sha256(patch.encode("utf-8")).hexdigest()


def grade_ours(
    task: SweTask,
    patch: str,
    label: str = "",
    *,
    sandbox_factory: Callable[[str], DockerSandbox] = DockerSandbox,
) -> dict[str, Any]:
    """Our W1 grader on ``patch`` in a fresh container."""
    if _empty(patch):
        return {"resolved": False, "empty_patch": True, "patch_applied": None}
    ev = task.evaluation
    plan = TestPlan.from_task(task)
    with sandbox_factory(task.public.docker_image) as box:
        applied = box.apply_patch(patch)
        if not applied.applied:
            return {
                "resolved": False,
                "empty_patch": False,
                "patch_applied": False,
                "apply_output_tail": applied.output[-400:],
            }
        test_patch = box.apply_test_patch(plan, ev.test_patch)
        if not test_patch.applied:
            # e.g. the agent created a file at a path the test patch adds.
            return {
                "resolved": False,
                "empty_patch": False,
                "patch_applied": True,
                "apply_method": applied.method,
                "test_patch_applied": False,
                "test_patch_output_tail": test_patch.output[-400:],
            }
        run = box.run_tests(plan, [*ev.FAIL_TO_PASS, *ev.PASS_TO_PASS])
    report = grade(run.parsed, ev.FAIL_TO_PASS, ev.PASS_TO_PASS)
    return {
        "resolved": report.resolved,
        "empty_patch": False,
        "patch_applied": True,
        "apply_method": applied.method,
        "test_patch_applied": True,
        "tests_seconds": round(run.seconds, 2),
        "tests_timed_out": run.timed_out,
        "tests_log_truncated": run.truncated,
        "tests_markers_found": run.markers_found,
        "report": report.describe(),
    }


def write_predictions(path: Path, instance_id: str, model_name: str, patch: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"model_name_or_path": model_name, "instance_id": instance_id, "model_patch": patch}
    path.write_text(json.dumps([entry], indent=2), encoding="utf-8")
    return path


class OfficialGrader:
    """The official SWE-rebench grader on one patch, as a process.

    Raises:
        UnpinnedRevision: ``dataset`` is not of a pinned commit SHA.
    """

    def __init__(
        self,
        *,
        python: Path,
        workdir: Path,
        run_prefix: str,
        dataset: DatasetCopy,
        timeout: int = 1800,
    ):
        require_pinned(dataset.revision)
        self.python, self.workdir, self.run_prefix, self.timeout = (
            python,
            workdir,
            run_prefix,
            timeout,
        )
        self.dataset = dataset

    def __call__(self, task: SweTask, patch: str, label: str) -> dict[str, Any]:
        if _empty(patch):
            return {"resolved": False, "empty_patch": True}
        # The model name is the log directory name: no "/".
        model = f"devagent-{label}".replace("/", "-")
        run_id = f"{self.run_prefix}-{label}-{_sha(patch)[:12]}".replace("/", "-")
        preds = write_predictions(
            self.workdir / "preds" / f"{run_id}.json", task.instance_id, model, patch
        )
        # One row: the dataset lists each task twice, and the fork would run both.
        rows = write_instance_dataset(
            self.dataset, task.instance_id, self.workdir / "instances" / f"{run_id}.jsonl"
        )
        out = run_official_grader(
            task.instance_id,
            python=self.python,
            workdir=self.workdir,
            run_id=run_id,
            dataset=str(rows),
            predictions=str(preds),
            model_name=model,
            timeout=self.timeout,
            offline=True,
        )
        return {
            **out,
            "empty_patch": False,
            "run_id": run_id,
            "dataset_revision": self.dataset.revision,
            "dataset_sha256": self.dataset.sha256,
        }


def grade_attempt(
    task: SweTask,
    patch: str,
    label: str,
    *,
    ours: Grader,
    official: Grader,
    native_patch: Optional[str] = None,
) -> dict[str, Any]:
    """Both verdicts on the uniform patch (and on B0's native submission).

    Raises:
        GradingDisagreement: the graders disagree on either patch. The
            exception carries everything graded so far, for the record.
    """
    grading: dict[str, Any] = {
        "patch_sha256": _sha(patch),
        "ours": ours(task, patch, label),
        "official": official(task, patch, label),
    }
    grading["agree"] = grading["ours"]["resolved"] == grading["official"]["resolved"]
    if native_patch is not None:
        native = {
            "patch_sha256": _sha(native_patch),
            "same_as_uniform": native_patch == patch,
        }
        if native_patch == patch:
            native["ours"], native["official"] = grading["ours"], grading["official"]
        else:
            native["ours"] = ours(task, native_patch, f"{label}-native")
            native["official"] = official(task, native_patch, f"{label}-native")
        native["agree"] = native["ours"]["resolved"] == native["official"]["resolved"]
        native["verdict_differs_from_uniform"] = (
            native["official"]["resolved"] != grading["official"]["resolved"]
        )
        grading["native"] = native
    if not grading["agree"] or (native_patch is not None and not grading["native"]["agree"]):
        raise GradingDisagreement(
            f"{task.instance_id} ({label}): our grader and the official grader disagree", grading
        )
    return grading
