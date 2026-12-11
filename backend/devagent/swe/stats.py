"""Counts over the SWE-rebench rows, for ``scripts/swe_tasks.py stats``.

Besides the counts the brief asks for, this reports two things a reader needs
to trust the eligible number:

* how many eligible tasks sit within 14 hours of the cutoff boundary, the
  widest timezone offset there is, because naive ``created_at`` values are
  read as UTC;
* a leakage audit of ``install_config``: which of its keys name a file that
  the test patch touches or a ``FAIL_TO_PASS`` id, before and after the
  evaluation-only keys are moved out of the public half.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import timedelta
from typing import Any, Iterable, Mapping, Sequence

from devagent.swe.tasks import (
    EVAL_ONLY_INSTALL_KEYS,
    Cutoff,
    SweTask,
    normalise_row,
    parse_cutoff,
)

__all__ = ["BOUNDARY_WINDOW", "REQUIRED_ELIGIBLE", "compute_stats", "patch_files"]

#: Batch A + batch B + the minimum development pool.
REQUIRED_ELIGIBLE = 65

#: The widest UTC offset in use (UTC+14), for the boundary sensitivity count.
BOUNDARY_WINDOW = timedelta(hours=14)

_DIFF_HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.MULTILINE)


def patch_files(test_patch: str) -> set[str]:
    """Every path a unified diff touches, on either side."""
    files: set[str] = set()
    for before, after in _DIFF_HEADER.findall(test_patch or ""):
        files.update((before, after))
    return files


#: Shorter needles are not searched for. Two rows of the pinned revision list
#: ``"["`` as a FAIL_TO_PASS id, which would "match" every JSON value.
MIN_NEEDLE_LENGTH = 4


def _mentions(value: Any, needles: Iterable[str]) -> bool:
    blob = json.dumps(value, default=str)
    return any(len(n) >= MIN_NEEDLE_LENGTH and n in blob for n in needles)


def _audit_install_config(rows: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    by_key_files: Counter[str] = Counter()
    by_key_ids: Counter[str] = Counter()
    public_after = 0
    for row in rows:
        task = normalise_row(row)
        files = patch_files(task.evaluation.test_patch)
        ids = task.evaluation.FAIL_TO_PASS
        raw = row.get("install_config") or {}
        if isinstance(raw, str):
            raw = json.loads(raw) if raw.strip() else {}
        for key, value in raw.items():
            if _mentions(value, files):
                by_key_files[key] += 1
            if _mentions(value, ids):
                by_key_ids[key] += 1
        if _mentions(task.public.install_config, files) or _mentions(
            task.public.install_config, ids
        ):
            public_after += 1
    return {
        "rows": len(rows),
        "moved_to_evaluation": list(EVAL_ONLY_INSTALL_KEYS),
        "keys_naming_test_patch_files": dict(sorted(by_key_files.items())),
        "keys_naming_fail_to_pass_ids": dict(sorted(by_key_ids.items())),
        "public_install_config_still_naming_tests": public_after,
    }


def _count(tasks: Iterable[SweTask], key, cutoff: Cutoff) -> dict[str, dict[str, int]]:
    totals: Counter[str] = Counter()
    eligible: Counter[str] = Counter()
    for task in tasks:
        k = key(task)
        totals[k] += 1
        if cutoff.admits(task.public.created_at):
            eligible[k] += 1
    return {k: {"tasks": totals[k], "eligible": eligible[k]} for k in sorted(totals)}


def compute_stats(
    split_rows: Mapping[str, Sequence[Mapping[str, Any]]],
    tasks: Sequence[SweTask],
    cutoff: Cutoff,
    *,
    dataset: str,
    revision: str,
    alternative_cutoffs: Sequence[str] = (),
    required: int = REQUIRED_ELIGIBLE,
) -> dict[str, object]:
    """Counts by split, month and repo; images; eligibility; leakage audit.

    ``tasks`` is the deduplicated set from
    :func:`devagent.swe.tasks.tasks_from_splits`; ``split_rows`` gives the
    per-split row counts, where a task can appear in more than one split.
    """
    eligible = [t for t in tasks if cutoff.admits(t.public.created_at)]
    by_split = {}
    for split, rows in split_rows.items():
        dated = [normalise_row(r, split=split) for r in rows]
        by_split[split] = {
            "rows": len(dated),
            "eligible": sum(cutoff.admits(t.public.created_at) for t in dated),
        }

    images = [t.public.docker_image for t in tasks]
    boundary = sum(
        abs(t.public.created_at - cutoff.eligible_from) <= BOUNDARY_WINDOW for t in tasks
    )
    alternatives = {}
    for value in alternative_cutoffs:
        alt = parse_cutoff(value)
        alternatives[value] = {
            "eligible_from": alt.eligible_from.isoformat(),
            "eligible": sum(alt.admits(t.public.created_at) for t in tasks),
        }

    # Audit one row per task: the union split repeats every monthly row.
    seen: set[str] = set()
    unique_rows = []
    for rows in split_rows.values():
        for row in rows:
            if row.get("instance_id") not in seen:
                seen.add(row.get("instance_id"))
                unique_rows.append(row)
    # Some tasks ship an ``interface`` spec (the API names the tests call)
    # that SweTaskPublic has no field for; counted so the owner can decide.
    eligible_ids = {t.instance_id for t in eligible}
    with_interface = sorted(
        row["instance_id"]
        for row in unique_rows
        if row.get("interface") and row.get("instance_id") in eligible_ids
    )

    return {
        "dataset": dataset,
        "revision": revision,
        "cutoff": cutoff.describe(),
        "tasks": len(tasks),
        "by_split": by_split,
        "by_month": _count(tasks, lambda t: t.public.created_at.strftime("%Y-%m"), cutoff),
        "by_repo": _count(tasks, lambda t: t.public.repo, cutoff),
        "images": {
            "unique": len(set(images)),
            "missing": sum(not i for i in images),
            "registries": dict(Counter(i.split("/", 1)[0] for i in images)),
            "tags": dict(Counter(i.rsplit(":", 1)[-1] for i in images)),
            "eligible": sorted(t.public.docker_image for t in eligible),
        },
        "eligible": {
            "count": len(eligible),
            "required": required,
            "meets_requirement": len(eligible) >= required,
            "shortfall": max(0, required - len(eligible)),
            "within_14h_of_boundary": boundary,
            "with_interface_spec": len(with_interface),
            "with_interface_spec_ids": with_interface,
            "instance_ids": sorted(t.instance_id for t in eligible),
        },
        "eligible_under_other_cutoffs": alternatives,
        "install_config_audit": _audit_install_config(unique_rows),
    }
