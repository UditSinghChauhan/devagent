"""SWE-rebench rows, normalised into a public half and an evaluation half.

A SWE-rebench row mixes what an agent may read (the issue, the repository and
commit, the image to run) with what only the grader may read (the gold patch,
the test patch and the test ids that decide resolution). The two halves are
separate types, never one model with optional fields, so that "can this reach
a prompt?" is answered by a type, not by remembering to drop a key. This is
the same discipline as :class:`devagent.schemas.PublicTaskMaterial` and
:class:`devagent.schemas.EvaluationOnlyMaterial`.

``install_config`` is public, but its test command is not. In the pinned
dataset revision, ``install_config.test_cmd`` names the files that the
*test patch* adds or changes in 330 of 860 rows, and three rows name the
``FAIL_TO_PASS`` test ids themselves. The test command therefore moves to
:class:`SweTaskEval`, and :class:`SweTaskPublic` refuses an ``install_config``
that still carries it.

The ``datasets`` package is an optional extra (``pip install -e ".[swe]"``)
and is imported only inside :func:`load_split_rows`. Everything else here
works on plain row mappings, so tests run from a fixture file with no network.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from pydantic import BaseModel, ConfigDict, field_validator

__all__ = [
    "DATASET_NAME",
    "DATASET_REVISION",
    "EVAL_ONLY_INSTALL_KEYS",
    "Cutoff",
    "SweTask",
    "SweTaskEval",
    "SweTaskPublic",
    "SweTaskError",
    "UnpinnedRevision",
    "load_split_rows",
    "normalise_row",
    "parse_created_at",
    "parse_cutoff",
    "read_rows_jsonl",
    "require_pinned",
    "tasks_from_splits",
]

DATASET_NAME = "nebius/SWE-rebench-leaderboard"

#: The dataset is "continuously updated", so the revision is pinned: a pool
#: drawn from ``main`` would change under a frozen manifest. This is the
#: ``main`` commit as of 11 Dec 2026 (last modified 28 Jul 2026).
DATASET_REVISION = "34d5a58864acf91613740a09ec5d205228dcfa39"

#: ``install_config`` keys that name test files or test ids, and so belong to
#: the grader. See the module docstring for the measurement behind this.
EVAL_ONLY_INSTALL_KEYS = ("test_cmd", "old_test_cmd")


class SweTaskError(ValueError):
    """A dataset row could not be normalised."""


class UnpinnedRevision(SweTaskError):
    """A dataset revision that is not a full commit SHA (a branch, a tag, nothing)."""


_COMMIT_SHA = re.compile(r"[0-9a-f]{40}")


def require_pinned(revision: Any) -> str:
    """``revision`` if it is a full 40-character commit SHA.

    Raises:
        UnpinnedRevision: anything else, ``"main"`` included: a branch moves.
    """
    if not isinstance(revision, str) or not _COMMIT_SHA.fullmatch(revision):
        raise UnpinnedRevision(
            f"dataset revision {revision!r} is not pinned: a 40-character commit SHA is required"
        )
    return revision


class _SweBase(BaseModel):
    # Verbatim: patches and problem statements are data, whitespace included.
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)


class SweTaskPublic(_SweBase):
    """Everything about a SWE-rebench task that an agent may see."""

    instance_id: str
    repo: str
    base_commit: str
    problem_statement: str
    created_at: datetime
    docker_image: str
    #: The row's ``install_config`` minus :data:`EVAL_ONLY_INSTALL_KEYS`.
    install_config: dict[str, Any]

    @field_validator("instance_id", "repo", "base_commit", "problem_statement", "docker_image")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("created_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        return value.astimezone(timezone.utc)

    @field_validator("install_config")
    @classmethod
    def _no_test_command(cls, value: dict[str, Any]) -> dict[str, Any]:
        leaked = sorted(set(value) & set(EVAL_ONLY_INSTALL_KEYS))
        if leaked:
            raise ValueError(f"install_config carries evaluation-only keys: {leaked}")
        return value


class SweTaskEval(_SweBase):
    """Everything about a SWE-rebench task that only the grader may see."""

    instance_id: str
    patch: str
    test_patch: str
    FAIL_TO_PASS: tuple[str, ...]
    PASS_TO_PASS: tuple[str, ...]
    #: Moved from ``install_config``: it names the test patch's files.
    test_cmd: str = ""

    @field_validator("patch", "test_patch")
    @classmethod
    def _is_a_diff(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("FAIL_TO_PASS")
    @classmethod
    def _has_failing_tests(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("a task with no FAIL_TO_PASS test cannot be graded")
        return value

    def __repr__(self) -> str:
        # Evaluator material must not end up in a log line by accident.
        return (
            f"SweTaskEval(instance_id={self.instance_id!r}, "
            f"FAIL_TO_PASS={len(self.FAIL_TO_PASS)}, PASS_TO_PASS={len(self.PASS_TO_PASS)}, "
            "<redacted>)"
        )

    __str__ = __repr__


@dataclass(frozen=True)
class SweTask:
    """One task: the two halves, kept apart, and where the row came from."""

    public: SweTaskPublic
    evaluation: SweTaskEval
    split: str

    def __post_init__(self) -> None:
        if self.public.instance_id != self.evaluation.instance_id:
            raise SweTaskError(
                "public and evaluation halves describe different tasks: "
                f"{self.public.instance_id!r} vs {self.evaluation.instance_id!r}"
            )

    @property
    def instance_id(self) -> str:
        return self.public.instance_id


@dataclass(frozen=True)
class Cutoff:
    """A model's knowledge cutoff and the first instant a task may be from.

    ``"2026-03"`` (month granularity, as model cards publish it) counts the
    whole month as known, so tasks are eligible from 1 April 2026 00:00 UTC.
    ``"2026-07-21"`` (day granularity) makes them eligible from the next day.
    """

    value: str
    eligible_from: datetime
    source: str = ""

    def admits(self, created_at: datetime) -> bool:
        return created_at >= self.eligible_from

    def describe(self) -> dict[str, str]:
        return {
            "value": self.value,
            "eligible_from": self.eligible_from.isoformat(),
            "rule": "created_at >= eligible_from (UTC)",
            "source": self.source,
        }


def parse_cutoff(value: str, *, source: str = "") -> Cutoff:
    """Parse ``YYYY-MM`` or ``YYYY-MM-DD`` into a :class:`Cutoff`."""
    text = value.strip()
    try:
        if len(text) == 7:
            month = datetime.strptime(text, "%Y-%m").replace(tzinfo=timezone.utc)
            year, mon = (month.year + 1, 1) if month.month == 12 else (month.year, month.month + 1)
            start = month.replace(year=year, month=mon)
        else:
            day = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            start = day + timedelta(days=1)
    except ValueError as exc:
        raise SweTaskError(f"cutoff must be YYYY-MM or YYYY-MM-DD, got {value!r}") from exc
    return Cutoff(value=text, eligible_from=start, source=source)


def parse_created_at(value: Any) -> datetime:
    """Parse a row's ``created_at``.

    The pinned revision mixes ``"2026-03-22 09:18:02"`` with
    ``"2025-07-01 09:01:12+00:00"``. SWE-rebench takes the timestamps from the
    GitHub API, which reports UTC, so a naive value is read as UTC.
    """
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise SweTaskError(f"unparseable created_at {value!r}") from exc
    else:
        raise SweTaskError(f"missing created_at: {value!r}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _as_list(value: Any, field: str) -> tuple[str, ...]:
    # Older SWE-rebench releases store test lists as JSON text.
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else []
        except json.JSONDecodeError as exc:
            raise SweTaskError(f"{field} is neither a list nor JSON text") from exc
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(v, str) for v in value):
        raise SweTaskError(f"{field} must be a list of strings")
    return tuple(value)


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else {}
        except json.JSONDecodeError as exc:
            raise SweTaskError("install_config is neither a mapping nor JSON text") from exc
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise SweTaskError("install_config must be a mapping")
    return dict(value)


def normalise_row(row: Mapping[str, Any], *, split: str = "") -> SweTask:
    """Split one dataset row into its public and evaluation halves."""
    instance_id = row.get("instance_id") or ""
    try:
        install = _as_dict(row.get("install_config"))
        test_cmd = install.pop("test_cmd", None) or ""
        install.pop("old_test_cmd", None)
        public = SweTaskPublic(
            instance_id=instance_id,
            repo=row.get("repo") or "",
            base_commit=row.get("base_commit") or "",
            problem_statement=row.get("problem_statement") or "",
            created_at=parse_created_at(row.get("created_at")),
            docker_image=row.get("docker_image") or row.get("image_name") or "",
            install_config=install,
        )
        evaluation = SweTaskEval(
            instance_id=instance_id,
            patch=row.get("patch") or "",
            test_patch=row.get("test_patch") or "",
            FAIL_TO_PASS=_as_list(row.get("FAIL_TO_PASS"), "FAIL_TO_PASS"),
            PASS_TO_PASS=_as_list(row.get("PASS_TO_PASS"), "PASS_TO_PASS"),
            test_cmd=str(test_cmd),
        )
    except SweTaskError as exc:
        raise SweTaskError(f"{instance_id or '<no instance_id>'}: {exc}") from exc
    except ValueError as exc:  # pydantic.ValidationError is a ValueError
        raise SweTaskError(f"{instance_id or '<no instance_id>'}: {exc}") from exc
    return SweTask(public=public, evaluation=evaluation, split=split)


def tasks_from_splits(
    split_rows: Mapping[str, Iterable[Mapping[str, Any]]],
    *,
    union_split: Optional[str] = "test",
) -> list[SweTask]:
    """Normalise every row once, deduplicated by ``instance_id``.

    In this dataset ``test`` is the union of the monthly splits, so a task
    appears twice. Monthly splits are read first, so each task keeps the
    split it was published in; the union only adds rows no month carries.
    A repeated id whose content differs is an error, not a silent pick.
    """
    order = [s for s in split_rows if s != union_split]
    if union_split in split_rows:
        order.append(union_split)
    seen: dict[str, SweTask] = {}
    for split in order:
        for row in split_rows[split]:
            task = normalise_row(row, split=split)
            prior = seen.get(task.instance_id)
            if prior is None:
                seen[task.instance_id] = task
            elif (prior.public, prior.evaluation) != (task.public, task.evaluation):
                raise SweTaskError(f"{task.instance_id}: differs between splits")
    return sorted(seen.values(), key=lambda t: t.instance_id)


def read_rows_jsonl(path: Path) -> dict[str, list[dict[str, Any]]]:
    """Read rows from a JSON-lines file; each line carries a ``_split`` key."""
    splits: dict[str, list[dict[str, Any]]] = {}
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        split = row.pop("_split", None)
        if not split:
            raise SweTaskError(f"{path}:{number}: row has no _split")
        splits.setdefault(split, []).append(row)
    return splits


def load_split_rows(
    *, name: str = DATASET_NAME, revision: str = DATASET_REVISION
) -> dict[str, list[dict[str, Any]]]:  # pragma: no cover - network
    """Download every split of the pinned revision (needs the ``[swe]`` extra).

    Campaigns read :mod:`devagent.swe.dataset_copy` instead; this is how a copy
    is first written.
    """
    require_pinned(revision)
    try:
        from datasets import load_dataset
    except ImportError as exc:
        raise SweTaskError('the [swe] extra is not installed: pip install -e ".[swe]"') from exc
    dataset = load_dataset(name, revision=revision)
    return {split: [dict(row) for row in dataset[split]] for split in dataset}
