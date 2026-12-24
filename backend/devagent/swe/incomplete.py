"""Halts, tasks declared incomplete, and the campaign's lock (pre-registration, decision 5).

A condition that cannot be completed on a task may be declared incomplete by the owner.
Only two things allow it, and neither is a score:

- in two separate starts the campaign halted there on ``repeated infrastructure endings``,
  an ``error`` ending or an ``unexpected exception``, in any mix;
- it halted there on a grading failure or a grader disagreement that cannot be resolved
  (the owner's judgement, stated in the reason).

Both files sit beside the records and are the campaign's own outputs, so they do not make
its tree dirty: ``<stem>_halts.jsonl`` (written by the runner at every halt) and
``<stem>_incomplete.json`` (written by ``scripts/declare_incomplete.py``).
"""

from __future__ import annotations

import fcntl
import json
import os
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

from devagent.swe.metrics import scored
from devagent.utils.jsonl import json_lines

__all__ = [
    "UNEXPECTED",
    "IncompleteError",
    "campaign_lock",
    "declare",
    "halts_path",
    "incomplete_path",
    "load_declared",
    "load_halts",
    "record_halt",
]

REPEATED = "repeated infrastructure endings"
#: The halt of a run that ended on an exception nothing handled.
UNEXPECTED = "unexpected exception"
CANNOT_RUN = frozenset({REPEATED, "error", UNEXPECTED})
GRADING = frozenset({"grading failed", "grader disagreement"})
#: Separate starts that must have halted on one of :data:`CANNOT_RUN`.
STARTS_NEEDED = 2
#: The innermost frames of an unexpected exception that a halt keeps.
FRAMES = 6


class IncompleteError(ValueError):
    """The declaration is not allowed."""


def halts_path(records: Path) -> Path:
    return records.with_name(f"{records.stem}_halts.jsonl")


def incomplete_path(records: Path) -> Path:
    return records.with_name(f"{records.stem}_incomplete.json")


def _lines(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in json_lines(path.read_text(encoding="utf-8"))]


def load_halts(records: Path) -> list[dict[str, Any]]:
    return _lines(halts_path(records))


def record_halt(
    records: Path,
    *,
    started_at: str,
    commit: str,
    reason: str,
    detail: str,
    task_id: Optional[str],
    condition: Optional[str],
    exception: Optional[BaseException] = None,
) -> None:
    """One line per halt. ``started_at`` identifies the start of the runner that halted."""
    line = {
        "started_at": started_at, "halted_at": _now(), "commit": commit, "reason": reason,
        "detail": detail, "task_id": task_id, "condition": condition,
    }  # fmt: skip
    if exception is not None:
        frames = traceback.extract_tb(exception.__traceback__)[-FRAMES:]
        line["exception"] = type(exception).__name__
        line["traceback"] = [f"{f.filename}:{f.lineno} in {f.name}" for f in frames]
    halts_path(records).parent.mkdir(parents=True, exist_ok=True)
    with halts_path(records).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def load_declared(records: Path) -> list[dict[str, Any]]:
    path = incomplete_path(records)
    if not path.exists():
        return []
    return list(json.loads(path.read_text(encoding="utf-8"))["declarations"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def declare(
    records: Path, header: Mapping[str, Any], task_id: str, condition: str, reason: str
) -> dict[str, Any]:
    """Save that ``condition`` on ``task_id`` cannot be completed.

    Raises:
        IncompleteError: the rule above does not allow it.
    """
    if not reason.strip():
        raise IncompleteError("a reason is needed")
    if task_id not in header["tasks"] or condition not in header["conditions"]:
        raise IncompleteError(f"{task_id} {condition} is not in the campaign")
    key = (task_id, condition)
    if any((r["task_id"], r["condition"]) == key for r in scored(_lines(records))):
        raise IncompleteError(f"{task_id} {condition} has a scored attempt")
    declared = load_declared(records)
    if any((d["task_id"], d["condition"]) == key for d in declared):
        raise IncompleteError(f"{task_id} {condition} is already declared")
    halts = [h for h in load_halts(records) if (h["task_id"], h["condition"]) == key]
    halts = [h for h in halts if h["reason"] in CANNOT_RUN | GRADING]
    starts = {h["started_at"] for h in halts if h["reason"] in CANNOT_RUN}
    if len(starts) < STARTS_NEEDED and not any(h["reason"] in GRADING for h in halts):
        raise IncompleteError(
            f"it needs halts on {REPEATED}, an error or an {UNEXPECTED} in two separate starts "
            f"({len(starts)} so far), or a grading failure or grader disagreement"
        )
    entry = {
        "task_id": task_id, "condition": condition, "reason": reason.strip(),
        "declared_at": _now(), "halts": halts,
    }  # fmt: skip
    path = incomplete_path(records)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"declarations": [*declared, entry]}, indent=2) + "\n", "utf-8")
    tmp.replace(path)
    return entry


@contextmanager
def campaign_lock(path: Path) -> Iterator[bool]:
    """Hold the campaign's lock; yields ``False`` if another process has it.

    The kernel drops it when the process ends, however it ends.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
