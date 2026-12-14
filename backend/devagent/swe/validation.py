"""Gold/empty validation of SWE-rebench tasks, and agreement with the official grader.

For each task, in fresh containers:

* **gold:** apply ``patch`` and the test patch, run ``FAIL_TO_PASS`` and
  ``PASS_TO_PASS``; the task must grade as resolved;
* **empty:** apply the test patch only, run ``FAIL_TO_PASS``; every one of
  those tests must fail (FAILED, ERROR or absent).

A task passes validation when both hold. The official SWE-rebench grader is
run on the same task with the gold patch, and the two gold verdicts must
agree. Image size, pull time, test wall time and disk use before and after
pruning are recorded per task.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from devagent.swe.sandbox import (
    DockerSandbox,
    PatchResult,
    Runner,
    SandboxError,
    TestPlan,
    TestRunResult,
    grade,
    pull_image,
    remove_image,
    run_process,
)
from devagent.swe.tasks import SweTask

__all__ = [
    "DF_IMAGE",
    "OfficialGrader",
    "TaskValidation",
    "measure_disk",
    "run_official_grader",
    "summarise",
    "validate_task",
]

DF_IMAGE = "busybox:1.37"

#: ``(instance_id) -> {"resolved": bool, ...}``; raises on an infrastructure error.
OfficialGrader = Callable[[str], dict]
SandboxFactory = Callable[[str], DockerSandbox]


def run_official_grader(
    instance_id: str,
    *,
    python: Path,
    workdir: Path,
    run_id: str,
    dataset: str,
    predictions: str = "gold",
    model_name: str = "gold",
    timeout: int = 1800,
    offline: bool = False,
) -> dict:
    """Run the SWE-rebench fork on one instance and return its report entry.

    The fork lives in its own venv and is run as a process, never imported.
    ``predictions`` is ``"gold"`` or a path to a predictions JSON file whose
    ``model_name_or_path`` is ``model_name`` (no ``/``, so it is the log
    directory name as is). ``dataset`` is a Hub name or a local ``.jsonl``
    file; with ``offline`` the process may not reach the Hugging Face Hub.
    """
    workdir.mkdir(parents=True, exist_ok=True)
    argv = [
        str(python), "-m", "swebench.harness.run_evaluation",
        "--dataset_name", dataset,
        "--predictions_path", predictions,
        "--instance_ids", instance_id,
        "--cache_level", "instance",
        "--namespace", "swerebench",
        "--max_workers", "1",
        "--timeout", str(timeout),
        "--run_id", run_id,
        "--report_dir", str(workdir / "reports"),
    ]  # fmt: skip
    env = None
    if offline:
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1"}
    done = subprocess.run(
        argv,
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=timeout + 1800,
        check=False,
        env=env,
    )
    report = workdir / "logs" / "run_evaluation" / run_id / model_name / instance_id
    report = report / "report.json"
    if not report.exists():
        tail = (done.stderr or done.stdout).strip()[-500:]
        raise RuntimeError(f"no official report (exit {done.returncode}): {tail}")
    entry = json.loads(report.read_text(encoding="utf-8"))[instance_id]
    return {
        "resolved": bool(entry.get("resolved")),
        "patch_successfully_applied": entry.get("patch_successfully_applied"),
        "report_path": str(report),
    }


def measure_disk(*, runner: Runner = run_process) -> dict[str, object]:
    """Used and free bytes on Docker's data-root, measured from a container.

    Under Docker Desktop the data-root is inside its VM, so the host cannot
    see it; a container's overlay root sits on that filesystem.
    """
    proc = runner(
        ["docker", "run", "--rm", "--network", "none", DF_IMAGE, "df", "-Pk", "/"],
        timeout=180,
        input=None,
    )
    lines = [ln for ln in proc.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    try:
        fields = lines[1].split()
        total, used, free = (int(fields[i]) * 1024 for i in (1, 2, 3))
    except (IndexError, ValueError):
        return {"error": proc.stderr.decode("utf-8", "replace").strip()[-200:] or "unparseable df"}
    return {"total_bytes": total, "used_bytes": used, "free_bytes": free}


def _patch(result: PatchResult) -> dict[str, object]:
    return {"applied": result.applied, "method": result.method, "output_tail": result.output[-400:]}


def _run(result: TestRunResult) -> dict[str, object]:
    return {
        "seconds": round(result.seconds, 2),
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "truncated": result.truncated,
        "markers_found": result.markers_found,
        "statuses": result.statuses,
    }


@dataclass
class TaskValidation:
    instance_id: str
    image: str
    image_info: dict[str, object] = field(default_factory=dict)
    gold: dict[str, object] = field(default_factory=dict)
    empty: dict[str, object] = field(default_factory=dict)
    official: dict[str, object] = field(default_factory=dict)
    disk: dict[str, object] = field(default_factory=dict)
    error: Optional[str] = None

    @property
    def gold_resolved(self) -> Optional[bool]:
        return self.gold.get("resolved")  # type: ignore[return-value]

    @property
    def empty_all_fail(self) -> Optional[bool]:
        return self.empty.get("all_fail_to_pass_fail")  # type: ignore[return-value]

    @property
    def valid(self) -> bool:
        return self.error is None and self.gold_resolved is True and self.empty_all_fail is True

    @property
    def agrees(self) -> Optional[bool]:
        official = self.official.get("resolved")
        if official is None or self.gold_resolved is None:
            return None
        return official == self.gold_resolved

    def describe(self) -> dict[str, object]:
        return {
            "instance_id": self.instance_id,
            "image": self.image,
            "valid": self.valid,
            "agrees_with_official": self.agrees,
            "error": self.error,
            "image_info": self.image_info,
            "gold": self.gold,
            "empty": self.empty,
            "official": self.official,
            "disk": self.disk,
        }


def _gold(box: DockerSandbox, task: SweTask, plan: TestPlan) -> dict[str, object]:
    ev = task.evaluation
    patch = box.apply_patch(ev.patch)
    test_patch = box.apply_test_patch(plan, ev.test_patch)
    out: dict[str, object] = {"patch": _patch(patch), "test_patch": _patch(test_patch)}
    if not (patch.applied and test_patch.applied):
        out["resolved"] = False
        return out
    run = box.run_tests(plan, [*ev.FAIL_TO_PASS, *ev.PASS_TO_PASS])
    report = grade(run.parsed, ev.FAIL_TO_PASS, ev.PASS_TO_PASS)
    out.update(run=_run(run), report=report.describe(), resolved=report.resolved)
    return out


def _empty(box: DockerSandbox, task: SweTask, plan: TestPlan) -> dict[str, object]:
    ev = task.evaluation
    test_patch = box.apply_test_patch(plan, ev.test_patch)
    out: dict[str, object] = {"test_patch": _patch(test_patch)}
    if not test_patch.applied:
        out["all_fail_to_pass_fail"] = False
        return out
    run = box.run_tests(plan, list(ev.FAIL_TO_PASS))
    report = grade(run.parsed, ev.FAIL_TO_PASS, ())
    out.update(
        run=_run(run),
        fail_to_pass_passing=list(report.f2p_success),
        all_fail_to_pass_fail=not report.f2p_success,
    )
    return out


def validate_task(
    task: SweTask,
    *,
    runner: Runner = run_process,
    sandbox_factory: Optional[SandboxFactory] = None,
    official: Optional[OfficialGrader] = None,
    prune: bool = True,
    run_install: bool = False,
    clock: Callable[[], float] = time.monotonic,
) -> TaskValidation:
    """Pull, validate gold and empty, run the official grader, then prune."""
    image = task.public.docker_image
    record = TaskValidation(task.instance_id, image)
    factory = sandbox_factory or (lambda img: DockerSandbox(img, runner=runner))
    record.disk["before_pull"] = measure_disk(runner=runner)
    try:
        info = pull_image(image, runner=runner)
        record.image_info = {
            "image_id": info.image_id,
            "digest": info.digest,
            "size_bytes": info.size_bytes,
            "pull_seconds": round(info.pull_seconds, 2),
            "already_present": info.already_present,
        }
        record.disk["after_pull"] = measure_disk(runner=runner)
        plan = TestPlan.from_task(task, run_install=run_install)
        started = clock()
        with factory(image) as box:
            record.gold = _gold(box, task, plan)
        with factory(image) as box:
            record.empty = _empty(box, task, plan)
        record.disk["validation_seconds"] = round(clock() - started, 2)
        if official is not None:
            started = clock()
            try:
                record.official = dict(official(task.instance_id))
            except Exception as exc:  # noqa: BLE001 - recorded, not fatal
                record.official = {"error": f"{type(exc).__name__}: {exc}"}
            record.official["seconds"] = round(clock() - started, 2)
    except SandboxError as exc:
        record.error = str(exc)
    finally:
        if prune:
            remove_image(image, runner=runner)
            record.disk["after_prune"] = measure_disk(runner=runner)
    return record


def summarise(records: Sequence[TaskValidation]) -> dict[str, object]:
    sizes = [r.image_info.get("size_bytes") for r in records if r.image_info]
    pulls = [r.image_info.get("pull_seconds") for r in records if r.image_info]
    compared = [r for r in records if r.agrees is not None]
    return {
        "tasks": len(records),
        "valid": sum(r.valid for r in records),
        "invalid": [r.instance_id for r in records if not r.valid],
        "official_compared": len(compared),
        "official_agree": sum(bool(r.agrees) for r in compared),
        "official_disagree": [r.instance_id for r in compared if not r.agrees],
        "image_bytes_total": sum(s for s in sizes if isinstance(s, int)),
        "image_bytes_max": max((s for s in sizes if isinstance(s, int)), default=0),
        "pull_seconds_total": round(sum(p for p in pulls if isinstance(p, (int, float))), 2),
    }
