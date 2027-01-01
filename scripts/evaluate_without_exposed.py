#!/usr/bin/env python3
"""Every table again, without the tasks of the exposed scored attempts (no model calls).

    python scripts/evaluate_without_exposed.py --records experiments/w4/eval_records.jsonl \\
        --tables experiments/w4/eval_tables.md --audit experiments/w4/history_audit.json \\
        --out experiments/w4/eval_tables_without_exposed.md

**An added check** that ``docs/plan/HISTORY_AUDIT.md`` asks for. The pre-registered result,
in ``--tables``, stays primary: it is read, never written.

The tasks come from the audit's ``tasks_left_out_of_the_second_tables``. Each is left out
for every condition, superseded attempts and re-runs included. The numbers and the tables are
made by the frozen functions, ``devagent.swe.evaluation.evaluate`` and
``evaluate_campaign.render``. If no scored attempt is exposed, the file says so.

It refuses whatever ``evaluate_campaign.py`` refuses, because it runs it first, on the whole
campaign, into a temporary folder. It also refuses if ``--tables`` isn't what that gives, or
if the audit is of another campaign, judged no exposure, or doesn't cover every record.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]

import evaluate_campaign as frozen  # noqa: E402

from devagent.swe.campaign import RecordStore  # noqa: E402
from devagent.swe.evaluation import evaluate  # noqa: E402
from devagent.swe.incomplete import load_declared  # noqa: E402
from devagent.swe.metrics import scored  # noqa: E402
from devagent.swe.rerun import rerun_records  # noqa: E402

SCHEMA = "devagent.swe.tables_without_exposed/v1"
AUDIT_SCHEMA = "devagent.swe.history_audit/v1"
LEFT_OUT = "tasks_left_out_of_the_second_tables"
TITLE = "# Added check: the tables without the tasks of exposed attempts"


class ExposedError(ValueError):
    """The second tables can't be made from these files."""


def without(rows: Iterable[Mapping[str, Any]], tasks: set[str]) -> list[Any]:
    return [r for r in rows if r["task_id"] not in tasks]


def left_out(
    audit: Mapping[str, Any], campaigns: Sequence[tuple[Mapping[str, Any], Sequence[Any]]]
) -> set[str]:
    """The audit's tasks, once it is sure to be a full audit of ``(header, records)`` pairs."""
    header = campaigns[0][0]
    if audit.get("schema") != AUDIT_SCHEMA or audit.get("campaign") != header["campaign_id"]:
        raise ExposedError("the audit is not one of this campaign")
    if audit["images"] is None:
        raise ExposedError("the audit did not read the images, so it judged no exposure")
    seen = {(a["campaign"], a["attempt_id"]): a for a in audit["attempts"]}
    for head, records in campaigns:
        final = {r["attempt_id"] for r in scored(records)}
        for r in records:
            found = seen.get((head["campaign_id"], r["attempt_id"]))
            if found is None or found["scored"] != (r["attempt_id"] in final):
                raise ExposedError("the audit doesn't fit the records: run its log part again")
    tasks = set(audit[LEFT_OUT])
    if tasks != {a["task_id"] for a in audit["attempts"] if a["cases"] and a["scored"]}:
        raise ExposedError("the audit's list of tasks doesn't follow from its cases")
    if tasks - set(header["tasks"]):
        raise ExposedError("the audit names a task that is not in the campaign")
    return tasks


def second_tables(records: Path, tasks: set[str]) -> dict[str, Any]:
    """``evaluate_campaign.py``'s result for the campaign as if ``tasks`` were not in it."""
    header = frozen._json(frozen._header(records))
    plan, again = frozen.find_plan(records, header), rerun_records(records)
    header = {**header, "tasks": [t for t in header["tasks"] if t not in tasks]}
    rows = without(RecordStore(records).load(), tasks)
    validity = frozen._validity(records)
    declared = without(load_declared(records), tasks)
    alone = evaluate(header, rows, validity, declared=declared)
    if plan is None:
        return alone
    result = evaluate(
        header, rows, validity, declared=declared,
        planned={k for k in plan.attempts if k[0] not in tasks},
        reruns=without(RecordStore(again).load(), tasks),
        rerun_declared=without(load_declared(again), tasks),
        rerun_validity=frozen._validity(again),
    )  # fmt: skip
    faults = [{**f, "tasks": [t for t in f["tasks"] if t not in tasks]} for f in plan.faults]
    return {**result, "rerun_plan": {"hash": plan.hash, "faults": faults}, "without_reruns": alone}


def render(result: Mapping[str, Any]) -> str:
    gone, tables = result["left_out"], result["tables"]
    total = len(gone) + result["tasks_left"]
    lines = [
        TITLE,
        "",
        "**The pre-registered result stays primary.** It is in "
        f"`{result['main_tables']['file']}`, with all {total} tasks.",
        "",
    ]
    if not gone:
        return "\n".join(
            [*lines, "**No scored attempt is exposed,** so no task is left out. The tables would be "
             "the same as the pre-registered ones and are not repeated here.", ""]
        )  # fmt: skip
    names = ", ".join(tables["conditions"]) if tables else "every condition"
    lines += [
        f"**{result['tasks_left']} of {total} tasks are left.** {len(gone)} had a scored attempt "
        f"that the git history audit (`{result['audit']['file']}`) counts as exposed. They are left "
        f"out for {names}, whichever of them was exposed: "
        + ", ".join(f"`{t}`" for t in gone)
        + ".",
        "",
    ]
    if not tables:
        return "\n".join([*lines, "No task is left, so there are no tables.", ""])
    texts = [frozen.render(tables)]
    if "without_reruns" in tables:
        texts.append(frozen.render(tables["without_reruns"], alone=True))
    for text in texts:
        title, _, body = text.partition("\n")
        if text is not texts[0]:
            lines += ["", title, ""]
        elif title != "# Evaluation results":
            lines += [f"**{title.lstrip('# ')}**", ""]
        lines.append(body.lstrip("\n"))
    return "\n".join(lines)


def _source(path: Path) -> dict[str, str]:
    return {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _may_write(out: Path) -> bool:
    """Only a new file, or an earlier one of this script."""
    if out.suffix != ".md":
        return False
    data = out.with_suffix(".json")
    if out.exists() and not out.read_text(encoding="utf-8").startswith(TITLE + "\n"):
        return False
    return not data.exists() or frozen._json(data).get("schema") == SCHEMA


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--records", required=True, type=Path)
    parser.add_argument("--tables", required=True, type=Path, help="the pre-registered tables, .md")
    parser.add_argument("--audit", required=True, type=Path, help="history_audit.json")
    parser.add_argument("--out", required=True, type=Path, help="Markdown, a file of its own")
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="tables-") as tmp:
        again = Path(tmp) / "tables.md"
        with contextlib.redirect_stdout(io.StringIO()):
            code = frozen.main(["--records", str(args.records), "--out", str(again)])
        if code != 0:
            return code
        same = all(
            args.tables.with_suffix(s).exists()
            and args.tables.with_suffix(s).read_bytes() == again.with_suffix(s).read_bytes()
            for s in (".md", ".json")
        )
    try:
        if not same:
            raise ExposedError(
                f"{args.tables} is missing, or is not what evaluate_campaign.py makes of the records"
            )
        if not _may_write(args.out):
            raise ExposedError(f"{args.out} is another file: give this check one of its own (.md)")
        campaigns = [
            (frozen._json(frozen._header(p)), RecordStore(p).load())
            for p in (args.records, rerun_records(args.records))
            if p.exists()
        ]
        tasks = left_out(frozen._json(args.audit), campaigns)
        left = len(campaigns[0][0]["tasks"]) - len(tasks)
        result = {
            "schema": SCHEMA, "added_check": "the pre-registered result stays primary",
            "main_tables": _source(args.tables), "audit": _source(args.audit),
            "left_out": sorted(tasks), "tasks_left": left,
            "tables": second_tables(args.records, tasks) if left else None,
        }  # fmt: skip
    except (ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    args.out.write_text(render(result), encoding="utf-8")
    data = args.out.with_suffix(".json")
    data.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out} and {data}: {len(tasks)} tasks left out, {left} left")
    return 0


if __name__ == "__main__":
    sys.exit(main())
