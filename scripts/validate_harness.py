#!/usr/bin/env python3
"""Validate SWE-rebench tasks in our sandbox and against the official grader (T7).

    python scripts/validate_harness.py --pool dev --n 10

Takes the first ``n`` tasks of a pool from the draft manifest. For each task:
pull the image, run the gold and empty checks in fresh containers, run the
official SWE-rebench grader with the gold patch, then prune the image.
Results are written after every task to ``experiments/w1/harness_validation.json``.

The official grader is the SWE-rebench fork of SWE-bench, installed in its own
venv (see ``--official-python``); it is never imported into this process.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.tasks import (  # noqa: E402
    DATASET_NAME,
    DATASET_REVISION,
    load_split_rows,
    read_rows_jsonl,
    tasks_from_splits,
)
from devagent.swe.validation import summarise, validate_task  # noqa: E402

POOLS = ROOT / "experiments" / "w1" / "swe_pools_draft.json"
OUT = ROOT / "experiments" / "w1" / "harness_validation.json"
TOOLS = Path.home() / ".cache" / "devagent" / "tools" / "swebench-fork"
OFFICIAL_COMMIT = "e4907b7a90eafaa1f0a6428fd04fe31cdd8b4284"
POOL_KEYS = {"dev": "development", "eval": "evaluation"}


def select(pools_file: Path, pool: str, n: int) -> list[str]:
    entries = json.loads(pools_file.read_text(encoding="utf-8"))[POOL_KEYS[pool]]
    return [e["instance_id"] for e in entries[:n]]


def official_grader(python: Path, workdir: Path, run_id: str, timeout: int):
    """Run the fork on one instance with the gold patch; return its report."""

    def grade(instance_id: str) -> dict:
        workdir.mkdir(parents=True, exist_ok=True)
        argv = [
            str(python), "-m", "swebench.harness.run_evaluation",
            "--dataset_name", DATASET_NAME,
            "--predictions_path", "gold",
            "--instance_ids", instance_id,
            "--cache_level", "instance",
            "--namespace", "swerebench",
            "--max_workers", "1",
            "--timeout", str(timeout),
            "--run_id", run_id,
            "--report_dir", str(workdir / "reports"),
        ]  # fmt: skip
        done = subprocess.run(
            argv, cwd=workdir, capture_output=True, text=True, timeout=timeout + 1800, check=False
        )
        report_path = workdir / "logs" / "run_evaluation" / run_id / "gold" / instance_id
        report_path = report_path / "report.json"
        if not report_path.exists():
            tail = (done.stderr or done.stdout).strip()[-500:]
            raise RuntimeError(f"no official report (exit {done.returncode}): {tail}")
        entry = json.loads(report_path.read_text(encoding="utf-8"))[instance_id]
        return {
            "resolved": bool(entry.get("resolved")),
            "patch_successfully_applied": entry.get("patch_successfully_applied"),
            "report_path": str(report_path),
        }

    return grade


def hub_main_sha() -> Optional[str]:  # pragma: no cover - network
    try:
        from huggingface_hub import HfApi

        return HfApi().dataset_info(DATASET_NAME).sha
    except Exception:  # noqa: BLE001
        return None


def main(argv: Optional[Sequence[str]] = None, *, validate=validate_task) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pool", choices=sorted(POOL_KEYS), default="dev")
    parser.add_argument("--n", type=int, default=10)
    parser.add_argument("--pools-file", default=str(POOLS))
    parser.add_argument("--rows-jsonl", help="read rows from this file instead of the Hub")
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--no-prune", action="store_true")
    parser.add_argument("--run-install", action="store_true")
    parser.add_argument("--no-official", action="store_true")
    parser.add_argument("--official-python", default=str(TOOLS / "venv" / "bin" / "python"))
    parser.add_argument("--official-workdir", default=str(TOOLS / "runs"))
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args(argv)

    if args.pool != "dev":
        print("error: T7 validates development-pool tasks only", file=sys.stderr)
        return 2
    ids = select(Path(args.pools_file), args.pool, args.n)
    rows = read_rows_jsonl(Path(args.rows_jsonl)) if args.rows_jsonl else load_split_rows()
    by_id = {t.instance_id: t for t in tasks_from_splits(rows)}
    missing = [i for i in ids if i not in by_id]
    if missing:
        print(f"error: not in the dataset: {missing}", file=sys.stderr)
        return 2

    run_id = "w1-validate-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    official = None
    if not args.no_official:
        official = official_grader(
            Path(args.official_python), Path(args.official_workdir), run_id, args.timeout
        )
    header = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "pool": args.pool,
        "n": args.n,
        "dataset": DATASET_NAME,
        "revision": DATASET_REVISION,
        "hub_main_sha": None if args.rows_jsonl else hub_main_sha(),
        "official_harness": None if args.no_official else {
            "repo": "github.com/SWE-rebench/SWE-bench-fork",
            "commit": OFFICIAL_COMMIT,
            "network": "default (the official harness does not isolate)",
        },
        "prune": not args.no_prune,
        "run_install": args.run_install,
        "sandbox": {"network": "none", "cpus": 2.0, "memory": "4g"},
    }  # fmt: skip
    records = []
    for number, instance_id in enumerate(ids, 1):
        print(f"[{number}/{len(ids)}] {instance_id}", flush=True)
        record = validate(
            by_id[instance_id],
            official=official,
            prune=not args.no_prune,
            run_install=args.run_install,
        )
        records.append(record)
        print(
            f"    valid={record.valid} gold={record.gold_resolved} "
            f"empty_all_fail={record.empty_all_fail} official={record.official.get('resolved')} "
            f"agrees={record.agrees} error={record.error}",
            flush=True,
        )
        payload = {
            **header,
            "summary": summarise(records),
            "tasks": [r.describe() for r in records],
        }
        Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    summary = summarise(records)
    print(json.dumps(summary, indent=2))
    return 0 if summary["valid"] == len(records) and not summary["official_disagree"] else 1


if __name__ == "__main__":
    sys.exit(main())
