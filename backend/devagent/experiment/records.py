"""Writing and reading per-item results as JSON Lines.

One row per evaluated item, appended as it completes. Append-as-you-go rather
than write-at-the-end for a plain reason: a pilot that dies on item 27 should
leave 26 real rows behind, not an empty file. Rows are flushed immediately, so
what is on disk is what has actually run.

Rows are never rewritten. A correction is a new file with a new experiment id,
because editing results in place is indistinguishable -- afterwards -- from
inventing them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Iterator, Optional, TextIO

from devagent.schemas import ItemResult

__all__ = ["RESULTS_FILENAME", "ResultWriter", "read_results", "write_results"]

RESULTS_FILENAME = "items.jsonl"


class ResultWriter:
    """Append-only JSONL sink for :class:`ItemResult` rows.

    Usable as a context manager. Opened in exclusive-create mode by default:
    appending to a file from a previous run would silently merge two
    experiments into one results set.
    """

    def __init__(self, path: Path, *, overwrite: bool = False) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._mode = "w" if overwrite else "x"
        self._handle: Optional[TextIO] = None
        self.count = 0

    def __enter__(self) -> "ResultWriter":
        self.open()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def open(self) -> None:
        if self._handle is None:
            self._handle = self.path.open(self._mode, encoding="utf-8")

    def write(self, result: ItemResult) -> None:
        """Append one row and flush it.

        Flushing every row costs a little throughput and buys the guarantee
        that an interrupted run leaves its completed items on disk.
        """
        if self._handle is None:
            self.open()
        assert self._handle is not None
        self._handle.write(result.model_dump_json() + "\n")
        self._handle.flush()
        self.count += 1

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


def write_results(results: Iterable[ItemResult], path: Path, *, overwrite: bool = False) -> Path:
    """Write every row of ``results`` to ``path``."""
    with ResultWriter(path, overwrite=overwrite) as writer:
        for result in results:
            writer.write(result)
    return Path(path)


def read_results(path: Path) -> list[ItemResult]:
    """Read rows back as typed objects.

    Validation on the way in is deliberate: a row that no longer parses against
    the schema is a row whose meaning has changed, and silently accepting it
    would let two incompatible result sets be aggregated together.
    """
    rows: list[ItemResult] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(ItemResult.model_validate_json(line))
    return rows


def iter_results(path: Path) -> Iterator[ItemResult]:
    """Stream rows, for result sets too large to hold in memory."""
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield ItemResult.model_validate_json(line)
