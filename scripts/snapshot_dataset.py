#!/usr/bin/env python3
"""Write the verified local copy of the pinned SWE-rebench revision.

    python scripts/snapshot_dataset.py                    # to <state_dir>/datasets
    python scripts/snapshot_dataset.py --out DIR --rows-jsonl rows.jsonl

Campaigns load their tasks, and the official grader reads them, from this copy
only (``devagent.swe.dataset_copy``), so a campaign never reaches the Hub.
Writing the copy is the one step that may: the rows come from
``load_split_rows`` at the pinned revision (the Hugging Face cache, or a
download), or from a ``--rows-jsonl`` file.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.dataset_copy import open_dataset_copy, write_dataset_copy  # noqa: E402
from devagent.swe.tasks import (  # noqa: E402
    DATASET_NAME,
    DATASET_REVISION,
    load_split_rows,
    read_rows_jsonl,
)


def default_dir() -> Path:  # pragma: no cover - reads the developer's settings
    from devagent.config import get_settings

    return get_settings().state_dir / "datasets"


def rows(args: argparse.Namespace) -> dict[str, list[dict[str, Any]]]:
    if args.rows_jsonl:
        return read_rows_jsonl(Path(args.rows_jsonl))
    return load_split_rows(revision=args.revision)  # pragma: no cover - network or HF cache


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", help="directory for the copy (default <state_dir>/datasets)")
    parser.add_argument("--revision", default=DATASET_REVISION)
    parser.add_argument("--rows-jsonl", help="read rows from this file instead of the Hub")
    args = parser.parse_args(argv)

    out = Path(args.out) if args.out else default_dir()
    copy = write_dataset_copy(out, rows(args), dataset=DATASET_NAME, revision=args.revision)
    open_dataset_copy(out, dataset=DATASET_NAME, revision=args.revision)  # read it back
    print(f"{copy.dataset}@{copy.revision}: {copy.rows} rows, sha256 {copy.sha256}")
    print(f"  {copy.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
