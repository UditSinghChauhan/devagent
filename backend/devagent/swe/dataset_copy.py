"""A pinned, verified local copy of the SWE-rebench dataset (W2 review).

Our task loader and the official grader both read this one file during a
campaign (the grader through a one-row extract, :func:`write_instance_dataset`),
so neither reaches the network and both read exactly the pinned revision. (Offline, ``datasets.load_dataset`` falls back to "the latest cached
version" whatever ``revision`` says, so the Hugging Face cache alone does not
enforce the pin.)

A copy is two files in one directory:

- ``<revision>.jsonl``: every row of every split, verbatim, one JSON object per
  line with a ``_split`` key (the :func:`~devagent.swe.tasks.read_rows_jsonl`
  format, which the official grader also reads as a local ``.jsonl`` dataset);
- ``<revision>.json``: the dataset name, the revision, the row count and the
  ``.jsonl`` file's sha256.

:func:`open_dataset_copy` refuses a revision that is not a commit SHA, a copy
of another revision, and a copy whose bytes no longer match its sha256.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from devagent.swe.tasks import (
    DATASET_NAME,
    DATASET_REVISION,
    SweTaskError,
    UnpinnedRevision,
    read_rows_jsonl,
    require_pinned,
)

__all__ = [
    "DatasetCopy",
    "DatasetCopyError",
    "UnpinnedRevision",
    "open_dataset_copy",
    "read_dataset_copy",
    "require_pinned",
    "write_dataset_copy",
    "write_instance_dataset",
]


class DatasetCopyError(SweTaskError):
    """The local copy is missing, of another revision, or changed since it was written."""


@dataclass(frozen=True)
class DatasetCopy:
    path: Path
    dataset: str
    revision: str
    sha256: str
    rows: int

    def describe(self) -> dict[str, Any]:
        """What a run record and a campaign header keep about the copy."""
        return {
            "name": self.dataset,
            "revision": self.revision,
            "local_copy_sha256": self.sha256,
            "local_copy_rows": self.rows,
        }


def _paths(directory: Path, revision: str) -> tuple[Path, Path]:
    return directory / f"{revision}.jsonl", directory / f"{revision}.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_dataset_copy(
    directory: Path,
    splits: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    dataset: str = DATASET_NAME,
    revision: str = DATASET_REVISION,
) -> DatasetCopy:
    """Write ``splits`` (every row of the pinned revision) as a verified copy.

    The bytes depend only on the rows (splits and keys sorted), so writing the
    same revision twice gives the same sha256.
    """
    require_pinned(revision)
    data, meta_path = _paths(Path(directory), revision)
    lines = [
        json.dumps({**row, "_split": split}, sort_keys=True, ensure_ascii=False)
        for split in sorted(splits)
        for row in splits[split]
    ]
    _write_atomic(data, ("\n".join(lines) + "\n").encode("utf-8"))
    copy = DatasetCopy(
        path=data, dataset=dataset, revision=revision, sha256=_sha256(data), rows=len(lines)
    )
    meta = {"dataset": dataset, "revision": revision, "rows": copy.rows, "sha256": copy.sha256}
    _write_atomic(meta_path, (json.dumps(meta, indent=2) + "\n").encode("utf-8"))
    return copy


def open_dataset_copy(
    directory: Path, *, dataset: str = DATASET_NAME, revision: str = DATASET_REVISION
) -> DatasetCopy:
    """The verified copy of ``revision`` in ``directory``.

    Raises:
        UnpinnedRevision: ``revision`` is not a commit SHA.
        DatasetCopyError: no copy, a copy of another dataset or revision, or
            one whose bytes changed since it was written.
    """
    require_pinned(revision)
    data, meta_path = _paths(Path(directory), revision)
    if not (data.exists() and meta_path.exists()):
        raise DatasetCopyError(
            f"no local copy of {dataset}@{revision} in {directory}; "
            "write one with scripts/snapshot_dataset.py"
        )
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("dataset") != dataset or meta.get("revision") != revision:
        raise DatasetCopyError(
            f"{meta_path} describes {meta.get('dataset')}@{meta.get('revision')}, "
            f"not {dataset}@{revision}"
        )
    actual = _sha256(data)
    if actual != meta.get("sha256"):
        raise DatasetCopyError(f"{data} changed since it was written (sha256 {actual})")
    return DatasetCopy(
        path=data, dataset=dataset, revision=revision, sha256=actual, rows=meta["rows"]
    )


def read_dataset_copy(copy: DatasetCopy) -> dict[str, list[dict[str, Any]]]:
    """Every row of the copy, by split (the shape :func:`load_split_rows` returns)."""
    return read_rows_jsonl(copy.path)


def write_instance_dataset(copy: DatasetCopy, instance_id: str, path: Path) -> Path:
    """Write the one row of ``instance_id`` as the official grader's ``.jsonl`` dataset.

    SWE-rebench lists every task in two splits (its month and ``test``). The
    fork ignores the split for a local file, so given the whole copy it would
    evaluate the instance once per row, under one run ID.

    Raises:
        DatasetCopyError: the instance is not in the copy, or its rows differ.
    """
    needle = json.dumps(instance_id)
    rows = []
    with Path(copy.path).open(encoding="utf-8") as lines:
        for line in lines:
            if needle in line:
                row = json.loads(line)
                if row.get("instance_id") == instance_id:
                    row.pop("_split", None)
                    rows.append(row)
    if not rows:
        raise DatasetCopyError(f"{instance_id} is not in {copy.path}")
    if any(row != rows[0] for row in rows[1:]):
        raise DatasetCopyError(f"the {len(rows)} rows of {instance_id} in {copy.path} differ")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(path, (json.dumps(rows[0], sort_keys=True, ensure_ascii=False) + "\n").encode())
    return path
