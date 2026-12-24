#!/usr/bin/env python3
"""Build the evaluation manifest from the draft pools and the validation report (no model).

    python scripts/build_eval_manifest.py \\
        --pools-file .cache/devagent/r5/r5_pools_draft.json \\
        --validation .cache/devagent/r5/r5_validation_report.json \\
        --out .cache/devagent/r5/r5_eval_manifest.json --status frozen

Batch A is the first 30 valid candidates in draw order, batch B the other valid ones.
An invalid candidate stays in the list, with no batch, so its position is on record; it
is never run. The draft's hash is checked first, and the new one covers the batches.

    python scripts/build_eval_manifest.py --rehearsal <development task> \\
        --pools-file experiments/w1/swe_pools_draft.json --out <file>

writes a manifest marked as a rehearsal instead, with that one task.

Until the freeze the output names evaluation tasks that are not in the repository, so it
is refused there unless git ignores the path. Only counts and hashes are printed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.experiment.errors import ManifestError  # noqa: E402
from devagent.swe.campaign import ids_digest  # noqa: E402
from devagent.swe.dataset_copy import open_dataset_copy, read_dataset_copy  # noqa: E402
from devagent.swe.manifest import (  # noqa: E402
    pools_from_manifest,
    rehearsal_manifest,
    validated_manifest,
)
from devagent.swe.tasks import tasks_from_splits  # noqa: E402


def in_repository_and_tracked(path: Path) -> bool:
    """Whether git would see ``path`` as a file of the repository."""
    if ROOT not in path.resolve().parents:
        return False
    ignored = subprocess.run(["git", "check-ignore", "-q", str(path.resolve())], cwd=ROOT)
    return ignored.returncode != 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--pools-file", required=True)
    parser.add_argument("--validation")
    parser.add_argument("--rehearsal", metavar="TASK", help="a development task, instead")
    parser.add_argument("--out", required=True)
    parser.add_argument("--status", choices=("draft", "frozen"), default="draft")
    parser.add_argument("--dataset-dir", default=str(ROOT / "state" / "devagent" / "datasets"))
    parser.add_argument(
        "--freeze-in-repository",
        action="store_true",
        help="the freeze itself: allow an output path that git tracks",
    )
    args = parser.parse_args(argv)

    if bool(args.validation) == bool(args.rehearsal):
        parser.error("give --validation or --rehearsal")

    out = Path(args.out)
    if not args.rehearsal and in_repository_and_tracked(out) and not args.freeze_in_repository:
        print(f"error: {out} would put evaluation tasks in the repository", file=sys.stderr)
        return 2
    draft = json.loads(Path(args.pools_file).read_text(encoding="utf-8"))
    wanted = {e["instance_id"] for pool in ("evaluation", "development") for e in draft[pool]}
    copy = open_dataset_copy(Path(args.dataset_dir))
    rows = {
        split: [r for r in items if r["instance_id"] in wanted]
        for split, items in read_dataset_copy(copy).items()
    }
    tasks = {t.instance_id: t for t in tasks_from_splits(rows)}
    try:
        if args.rehearsal:
            if args.rehearsal not in tasks:
                raise ManifestError("the task is not in the pools file")
            manifest = rehearsal_manifest(draft, tasks[args.rehearsal])
        else:
            report = json.loads(Path(args.validation).read_text(encoding="utf-8"))
            manifest = validated_manifest(draft, report, tasks, status=args.status)
        if pools_from_manifest(manifest, tasks).manifest_hash != manifest["manifest_hash"]:
            raise ManifestError("the new manifest does not match its own hash")
    except ManifestError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"status: {manifest['status']}; manifest hash: {manifest['manifest_hash']}")
    if args.rehearsal:
        return 0
    for label in ("A", "B"):
        ids = [e["instance_id"] for e in manifest["evaluation"] if e["batch"] == label]
        print(f"batch {label}: {len(ids)} tasks, {ids_digest(ids)}")
    print(f"invalid, never run: positions {manifest['validation']['invalid_positions']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
