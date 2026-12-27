#!/usr/bin/env python3
"""Compute a campaign's ``agent_tests`` and ``tampering`` fields again (no model calls, no Docker).

    python scripts/recompute_agent_tests.py --records experiments/w4/eval_records.jsonl

For every scored attempt, from the saved artifact (``agent_tests/<attempt>.json``)
and the record's tool log. An attempt whose capture failed uses its kept final
state (``final/<attempt>.json``), so its source is ``checkpoint``. The records are
never edited: the result goes to ``<records stem>_agent_tests.json``, with the
attempts whose fields differ from the record's under ``changed``. Exits 1 if any
field still cannot be computed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.agent_tests import checkpoint_agent_tests, error_text  # noqa: E402
from devagent.swe.campaign import RecordStore  # noqa: E402
from devagent.swe.metrics import scored  # noqa: E402
from devagent.swe.sandbox import WORKDIR  # noqa: E402
from devagent.swe.tampering import measure_tests  # noqa: E402

FIELDS = ("agent_tests", "tampering")


def artifact_of(work: Path, attempt: str) -> dict[str, Any]:
    saved = work / "agent_tests" / f"{attempt}.json"
    if saved.exists():
        return json.loads(saved.read_text(encoding="utf-8"))
    final = json.loads((work / "final" / f"{attempt}.json").read_text(encoding="utf-8"))
    return checkpoint_agent_tests(final["state"].get("snapshot"), "recomputed without an artifact")


def recompute(record: Mapping[str, Any], work: Path, root: str) -> dict[str, Any]:
    try:
        artifact = artifact_of(work, record["attempt_id"])
    except Exception as error:
        return {name: {"error": error_text(error)} for name in FIELDS}
    return measure_tests(
        artifact,
        record["tool_calls"],
        graded_patch=record["patch"]["text"],
        pre_patch=((record.get("pipeline") or {}).get("pre_patch") or {}).get("text"),
        root=root,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--records", required=True)
    parser.add_argument(
        "--work-dir", help="the campaign's directory (default .cache/devagent/campaigns/<name>)"
    )
    parser.add_argument("--root", default=WORKDIR, help="the repository's path in the containers")
    parser.add_argument("--out", help="default <records stem>_agent_tests.json")
    args = parser.parse_args(argv)

    path = Path(args.records)
    out = Path(args.out) if args.out else path.with_name(f"{path.stem}_agent_tests.json")
    attempts: dict[str, Any] = {}
    changed = []
    for record in scored(RecordStore(path).load()):
        name = record["attempt_id"]
        campaigns = ROOT / ".cache" / "devagent" / "campaigns"
        work = Path(args.work_dir) if args.work_dir else campaigns / record["campaign_id"]
        attempts[name] = recompute(record, work, args.root)
        if any(attempts[name][f] != (record["grading"] or {}).get(f) for f in FIELDS):
            changed.append(name)
    failed = [
        a for a, fields in attempts.items() if any(set(fields[f]) == {"error"} for f in FIELDS)
    ]
    report = {"records": path.name, "changed": changed, "failed": failed, "attempts": attempts}
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{len(attempts)} attempts, {len(changed)} changed, {len(failed)} failed; {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
