#!/usr/bin/env python3
"""Apply the T2 patch rule to gold patches and list every file it would drop.

    python scripts/check_gold_patch_rule.py                  # development pool
    python scripts/check_gold_patch_rule.py --out experiments/w2/gold_patch_rule.json

A gold file the rule drops means a correct fix touching that file would be
graded without it, so such a task is flagged. No model and no container is
involved: this reads the gold ``patch`` from the pinned dataset revision.

W2 runs it on the development pool only. W4 runs it on the 50 evaluation
candidates during validation, before the manifest is frozen (DECISIONS,
2026-12-12, "Gold patches under the T2 rule"); ``--pool evaluation`` exists for
that and refuses to run without ``--w4-validation``.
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

from devagent.swe.patch import (  # noqa: E402
    PATCH_RULE,
    PATCH_RULE_VERSION,
    changed_paths,
    is_artifact_path,
    is_test_path,
)
from devagent.swe.tasks import (  # noqa: E402
    DATASET_NAME,
    DATASET_REVISION,
    load_split_rows,
    tasks_from_splits,
)

POOLS = ROOT / "experiments" / "w1" / "swe_pools_draft.json"


def check(instance_id: str, gold_patch: str) -> dict[str, object]:
    files = changed_paths(gold_patch)
    dropped = [
        {"path": f, "why": "test file" if is_test_path(f) else "artifact"}
        for f in files
        if is_test_path(f) or is_artifact_path(f)
    ]
    return {"instance_id": instance_id, "gold_files": files, "dropped": dropped}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pool", choices=("development", "evaluation"), default="development")
    parser.add_argument("--w4-validation", action="store_true")
    parser.add_argument("--pools-file", default=str(POOLS))
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    if args.pool == "evaluation" and not args.w4_validation:
        print("error: the evaluation pool is checked in W4 validation only", file=sys.stderr)
        return 2

    pools = json.loads(Path(args.pools_file).read_text(encoding="utf-8"))
    ids = [e["instance_id"] for e in pools[args.pool]]
    tasks = {t.instance_id: t for t in tasks_from_splits(load_split_rows())}
    results = [check(i, tasks[i].evaluation.patch) for i in ids]
    flagged = [r["instance_id"] for r in results if r["dropped"]]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": DATASET_NAME,
        "revision": DATASET_REVISION,
        "pool": args.pool,
        "pools_manifest_hash": pools.get("manifest_hash"),
        "rule_version": PATCH_RULE_VERSION,
        "rule": PATCH_RULE,
        "tasks": len(results),
        "gold_files_total": sum(len(r["gold_files"]) for r in results),
        "flagged": flagged,
        "results": results,
    }
    text = json.dumps(report, indent=2) + "\n"
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
    print(
        f"{report['tasks']} tasks, {report['gold_files_total']} gold files, "
        f"{len(flagged)} flagged: {flagged}"
    )
    for r in results:
        for d in r["dropped"]:
            print(f"  {r['instance_id']}: {d['path']} ({d['why']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
