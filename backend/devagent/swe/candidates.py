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

**Pulls** (amendment of 2026-12-18, extended 2026-12-23): only a registry that
answers that the image is missing or refused (:func:`is_image_error`) makes a
task invalid under rule 4. Any other pull failure is the infrastructure's: it is
retried :data:`PULL_RETRIES` times with backoff, and if it still fails the task
is marked ``error`` and re-run on resume.
"""

from __future__ import annotations

import json
import posixpath
import re
import time
from pathlib import Path
from typing import Any, Callable, Optional, Sequence, TypeVar

from devagent.swe.patch import changed_paths, is_artifact_path, is_test_path
from devagent.swe.sandbox import ImageInfo, SandboxError
from devagent.swe.tasks import SweTask

__all__ = [
    "EMPTY_CHECK_PATCH",
    "EMPTY_CHECK_PATH",
    "PULL_BACKOFF_S",
    "PULL_RETRIES",
    "PYTEST_CONFIG_FILES",
    "amend_pull_failures_from_log",
    "classify",
    "f2p_passing",
    "gold_patch_checks",
    "is_image_error",
    "is_transport_error",
    "pull_with_retries",
    "validate_candidate",
]

#: Retries of a pull that failed on a transport error, and the waits before them.
PULL_RETRIES = 3
PULL_BACKOFF_S = (30.0, 60.0, 120.0)

#: A pull error caused by the connection, not by the image. Registry answers
#: such as "manifest unknown", "not found", "denied" or "unauthorized" are not.
_TRANSPORT = re.compile(
    r"unexpected EOF|short read|connection (?:reset|refused|timed out)|i/o timeout|"
    r"TLS handshake timeout|temporary failure in name resolution|no such host|"
    r"network is unreachable|broken pipe|context deadline exceeded|"
    r"server misbehaving|EOF$",
    re.IGNORECASE,
)
_NOT_TRANSPORT = re.compile(r"manifest unknown|not found|denied|unauthorized", re.IGNORECASE)
_AMENDMENT = "2026-12-18"
#: The registry's own answers that the image is missing or refused.
_IMAGE_ANSWER = re.compile(
    r"manifest unknown|not found|pull access denied|access to the resource is denied|"
    r"unauthorized|no matching manifest",
    re.IGNORECASE,
)
_PULL_AMENDMENT = "2026-12-23"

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


def is_transport_error(message: str) -> bool:
    """Whether a pull error message names a connection failure, not the image."""
    return bool(_TRANSPORT.search(message.strip())) and not _NOT_TRANSPORT.search(message)


def is_image_error(message: str) -> bool:
    """Whether the registry answered that the image itself is missing or refused.

    Everything else (an unreachable registry, a daemon fault, a rate limit, an
    unknown message) says nothing about the image.
    """
    return bool(_IMAGE_ANSWER.search(message)) and not _TRANSPORT.search(message.strip())


_Pulled = TypeVar("_Pulled")


def pull_with_retries(
    pull: Callable[[str], _Pulled],
    image: str,
    *,
    retries: int = PULL_RETRIES,
    backoff_s: Sequence[float] = PULL_BACKOFF_S,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[Optional[_Pulled], list[dict[str, Any]]]:
    """``(info, failures)``: ``info`` is ``None`` if every try failed.

    A registry's answer about the image is final at once; anything else is retried.
    """
    failures: list[dict[str, Any]] = []
    for attempt in range(retries + 1):
        try:
            return pull(image), failures
        except Exception as exc:  # noqa: BLE001 - classified below
            message = f"{exc}"[:500]
            image_error = is_image_error(message)
            failures.append({"error": message, "image_error": image_error})
            if image_error or attempt == retries:
                return None, failures
            sleep(backoff_s[min(attempt, len(backoff_s) - 1)])
    return None, failures  # pragma: no cover - the loop always returns


_HEADER = re.compile(r"^\[\d+/\d+\] (\S+)\s*$")


def amend_pull_failures_from_log(records: list[dict[str, Any]], log_text: str) -> list[str]:
    """Apply the 2026-12-18 amendment to records made before it, from the validator's log.

    A record classified invalid for a pull that failed on a transport error, and
    whose result line in the log is followed directly by the next task's failed
    infrastructure check (``stopped before <task>: <problem>``), becomes an
    infrastructure ``error`` and is re-run on resume. Its earlier classification
    is kept under ``amended_from``. Returns the amended task IDs.
    """
    lines = log_text.splitlines()
    last_header: dict[str, int] = {}
    for index, line in enumerate(lines):
        match = _HEADER.match(line)
        if match:
            last_header[match[1]] = index
    amended = []
    for record in records:
        reasons = record.get("reasons") or []
        if record.get("status") != "invalid" or not reasons:
            continue
        if not reasons[0].startswith("image_pull_failed: "):
            continue
        error = reasons[0][len("image_pull_failed: ") :]
        index = last_header.get(record["instance_id"])
        if not is_transport_error(error) or index is None or index + 2 >= len(lines):
            continue
        result, following = lines[index + 1].strip(), lines[index + 2]
        if not result.startswith("invalid ['image_pull_failed") or not following.startswith(
            "stopped before "
        ):
            continue
        problem = following.split(": ", 1)[1] if ": " in following else following
        record["amended_from"] = {
            "status": record["status"],
            "reasons": reasons,
            "evidence": [lines[index], lines[index + 1], following],
        }
        record["status"] = "error"
        record["reasons"] = [
            f"infrastructure (amendment {_AMENDMENT}, from the log): the pull failed on a "
            f"transport error, then the next infrastructure check failed: {problem}"[:500]
        ]
        amended.append(record["instance_id"])
    return amended


def validate_candidate(
    task: SweTask,
    *,
    ours: Grader,
    official: Grader,
    pull: Callable[[str], ImageInfo],
    gold_runs: int = 3,
    clock: Callable[[], float] = time.monotonic,
    infrastructure_check: Callable[[], Optional[str]] = lambda: None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Grade one task's gold and empty checks under both graders. Does not prune.

    ``infrastructure_check`` returns why the infrastructure is down, or ``None``;
    it is asked, for the record, after a pull that still fails without a registry answer.
    """
    image = task.public.docker_image
    record: dict[str, Any] = {
        "instance_id": task.instance_id,
        "image": image,
        "patch_rule": gold_patch_checks(task.evaluation.patch),
        "image_info": {},
        "runs": [],
    }
    info, failures = pull_with_retries(pull, image, sleep=sleep)
    if failures:
        record["pull_failures"] = failures
    if info is None:
        last = failures[-1]
        if not last["image_error"]:
            problem = infrastructure_check()
            record["infrastructure_check_after_pull"] = problem
            record.update(
                status="error",
                reasons=[
                    f"infrastructure (amendment {_PULL_AMENDMENT}): the pull failed without an "
                    f"answer about the image ({last['error'][:300]}); infrastructure check: "
                    f"{problem or 'passed'}"[:500]
                ],
            )
            return record
        # The pre-declared rule 4: the registry answered, so the image failed.
        record.update(status="invalid", reasons=[f"image_pull_failed: {last['error']}"[:500]])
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
