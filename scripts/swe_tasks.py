#!/usr/bin/env python3
"""SWE-rebench task statistics and pools.

    python scripts/swe_tasks.py stats --cutoff 2026-03 --cutoff-source URL
    python scripts/swe_tasks.py pools --cutoff 2026-03 --seed 0 [--allow-shortfall]

Both read the pinned revision of ``nebius/SWE-rebench-leaderboard`` (needs
``pip install -e ".[swe]"``), or a JSON-lines file of rows with
``--rows-jsonl`` (each row carries a ``_split`` key), which is how the tests
run it offline.

``pools`` refuses when fewer than 65 tasks are eligible. ``--allow-shortfall``
writes the draft anyway, with the gap recorded in it; that is for drafting
only, and the decision on the gap belongs to the owner.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.experiment.errors import ManifestError  # noqa: E402
from devagent.swe.manifest import build_pools  # noqa: E402
from devagent.swe.stats import compute_stats  # noqa: E402
from devagent.swe.tasks import (  # noqa: E402
    DATASET_NAME,
    DATASET_REVISION,
    SweTaskError,
    load_split_rows,
    parse_cutoff,
    read_rows_jsonl,
    tasks_from_splits,
)

STATS_OUT = ROOT / "experiments" / "w1" / "swe_stats.json"
POOLS_OUT = ROOT / "experiments" / "w1" / "swe_pools_draft.json"

#: Month cutoffs reported next to the real one, so the owner can weigh options
#: from one file. They do not change eligibility.
ALTERNATIVE_CUTOFFS = ("2025-12", "2026-01", "2026-02", "2026-03", "2026-04")


def _load(args: argparse.Namespace):
    if args.rows_jsonl:
        return read_rows_jsonl(Path(args.rows_jsonl))
    return load_split_rows(revision=args.revision)  # pragma: no cover - network


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def cmd_stats(args: argparse.Namespace) -> int:
    cutoff = parse_cutoff(args.cutoff, source=args.cutoff_source)
    split_rows = _load(args)
    tasks = tasks_from_splits(split_rows)
    stats = compute_stats(
        split_rows,
        tasks,
        cutoff,
        dataset=DATASET_NAME,
        revision=args.revision,
        alternative_cutoffs=ALTERNATIVE_CUTOFFS,
    )
    stats = {"generated_at": datetime.now(timezone.utc).isoformat(), **stats}
    _write(Path(args.out), stats)
    eligible = stats["eligible"]
    print(
        f"{stats['tasks']} tasks; {eligible['count']} eligible after cutoff {cutoff.value} "
        f"(need {eligible['required']}); wrote {args.out}"
    )
    if not eligible["meets_requirement"]:
        print(f"SHORTFALL: {eligible['shortfall']} task(s) short of {eligible['required']}")
    return 0


def cmd_pools(args: argparse.Namespace) -> int:
    cutoff = parse_cutoff(args.cutoff, source=args.cutoff_source)
    tasks = tasks_from_splits(_load(args))
    try:
        pools = build_pools(
            tasks,
            cutoff,
            seed=args.seed,
            allow_shortfall=args.allow_shortfall,
            revision=args.revision,
        )
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _write(Path(args.out), pools.describe())
    print(
        f"draft {pools.manifest_hash}: evaluation {len(pools.evaluation)} "
        f"(A {len(pools.batch('A'))}, B {len(pools.batch('B'))}), "
        f"development {len(pools.development)}; wrote {args.out}"
    )
    if pools.shortfall:
        print(f"SHORTFALL: {pools.shortfall} task(s) short; draft written for review only")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func, out in (("stats", cmd_stats, STATS_OUT), ("pools", cmd_pools, POOLS_OUT)):
        p = sub.add_parser(name)
        p.add_argument("--cutoff", required=True, help="YYYY-MM or YYYY-MM-DD")
        p.add_argument("--cutoff-source", default="", help="URL the cutoff was taken from")
        p.add_argument("--revision", default=DATASET_REVISION)
        p.add_argument("--rows-jsonl", help="read rows from this file instead of the Hub")
        p.add_argument("--out", default=str(out))
        if name == "pools":
            p.add_argument("--seed", type=int, required=True)
            p.add_argument("--allow-shortfall", action="store_true")
        p.set_defaults(func=func)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except SweTaskError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
