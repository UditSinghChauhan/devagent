#!/usr/bin/env python3
"""Declare that one condition cannot be completed on one task (the owner's decision).

    python scripts/declare_incomplete.py --records experiments/w4/eval_records.jsonl \\
        --task <task> --condition P --reason "why it cannot be completed"

Allowed only if the campaign halted there in two separate starts on repeated infrastructure
endings, an error or an unexpected exception (in any mix), or once on a grading failure or
grader disagreement that cannot be resolved
(docs/plan/PREREGISTRATION.md, decision 5). The attempt's score is never a reason. The
declaration is saved beside the records; the next run skips that condition only, and the
tables report it. To resume a halted campaign, delete its status file as usual.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.config import get_settings  # noqa: E402
from devagent.swe.incomplete import (  # noqa: E402
    IncompleteError,
    campaign_lock,
    declare,
    incomplete_path,
)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--records", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--condition", required=True)
    parser.add_argument("--reason", required=True, help="never the attempt's score")
    args = parser.parse_args(argv)

    records = Path(args.records)
    header = json.loads(
        records.with_name(f"{records.stem}_campaign.json").read_text(encoding="utf-8")
    )
    name = header["campaign_id"]
    with campaign_lock(get_settings().state_dir / "campaigns" / f"{name}.lock") as held:
        if not held:
            print(f"error: {name} is running; declare it once it has stopped", file=sys.stderr)
            return 2
        try:
            entry = declare(records, header, args.task, args.condition, args.reason)
        except IncompleteError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    print(f"declared incomplete: {entry['task_id']} {entry['condition']} ({entry['reason']})")
    print(f"saved in {incomplete_path(records)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
