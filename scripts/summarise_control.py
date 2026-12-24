#!/usr/bin/env python3
"""Summarise the W3 B0 control and apply its pre-registered decision rule.

    python scripts/summarise_control.py \\
        --records experiments/w3/b0_control_31_records.jsonl \\
        [--records experiments/w3/b0_control_35_records.jsonl] [--out summary.md]

The rule is in ``docs/DECISIONS.md`` (2026-12-23, "Pre-registration: B0
control"). A task without a scored attempt (it did not start or finish, because
of quota or infrastructure) counts neither for nor against: while such tasks
could still change the decision, the rule is not applied. No model call is made.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.campaign import RecordStore  # noqa: E402
from devagent.swe.metrics import patch_resolves as resolved  # noqa: E402
from devagent.swe.metrics import scored  # noqa: E402

MODEL_31 = "gemini-3.1-flash-lite"
MODEL_35 = "gemini-3.5-flash-lite"
NEEDED = 2
CAPS = ("calls", "wall_time", "tokens")


def task_row(record: Mapping[str, Any]) -> dict[str, Any]:
    calls = record["calls"]
    return {
        "task": record["task_id"],
        "scored": True,
        "ending": record["status"],
        "cap_hit": record["cap_hit"],
        "resolved": resolved(record),
        "calls": record["usage"]["calls"],
        "requests": sum(c["attempts"] for c in calls),
        "active_s": record["elapsed_s"],
        "limiter_wait_s": record["reliability"]["limiter_wait_s"],
        "input_tokens": record["usage"]["input_tokens"],
        "output_tokens": record["usage"]["output_tokens"],
        "thought_tokens": record["usage"].get("thought_tokens"),
        "truncated_calls": sum(1 for c in calls if c["stop_reason"] == "max_tokens"),
    }


def campaign(records: Sequence[Mapping[str, Any]], header: Mapping[str, Any]) -> dict[str, Any]:
    final = {r["task_id"]: r for r in scored(records)}
    rows = [
        task_row(final[t]) if t in final else {"task": t, "scored": False} for t in header["tasks"]
    ]
    done = [r for r in rows if r["scored"]]
    return {
        "campaign": header["campaign_id"],
        "model": header["model"],
        "tasks": rows,
        "scored": len(done),
        "unscored": len(rows) - len(done),
        "resolved": sum(r["resolved"] for r in done),
        "submitted": sum(r["ending"] == "submitted" for r in done),
        "cap_hits": {cap: sum(r["cap_hit"] == cap for r in done) for cap in CAPS},
        "superseded": sum(bool(r.get("superseded")) for r in records),
    }


def decide(first: Mapping[str, Any], second: Optional[Mapping[str, Any]]) -> str:
    """The decision rule on 3.1's and 3.5's results, or what must finish first."""
    if first["resolved"] >= NEEDED:
        return "proceed: 3.1 resolved at least 2; revision 5 proceeds"
    if first["resolved"] + first["unscored"] >= NEEDED:
        return "undecided: 3.1's unscored tasks could change the decision"
    if second is None:
        return "undecided: 3.5 has not run"
    if second["resolved"] >= NEEDED:
        return (
            "stop and report: only 3.5 resolved at least 2; the harness is considered sound "
            "and the owner chooses the model"
        )
    if second["resolved"] + second["unscored"] >= NEEDED:
        return "undecided: 3.5's unscored tasks could change the decision"
    return "stop: both models resolved 0-1; a harness fault is suspected and investigated"


def render(campaigns: Sequence[Mapping[str, Any]], decision: str) -> str:
    lines = ["# W3 B0 control: development results, not the evaluation", ""]
    for c in campaigns:
        lines += [
            f"## `{c['model']}` (`{c['campaign']}`)",
            "",
            f"- Resolved: {c['resolved']} of {c['scored']} scored; not scored: {c['unscored']}",
            f"- Submitted: {c['submitted']}",
            f"- Ended on the 60-call cap: {c['cap_hits']['calls']}; on the 60-minute cap: "
            f"{c['cap_hits']['wall_time']}; on the token ceiling: {c['cap_hits']['tokens']}",
            f"- Infrastructure endings that were re-run: {c['superseded']}",
            "",
            "| Task | Ending | Cap hit | Resolved | Calls | Requests | Active min "
            "| Input tokens | Output tokens | Thought tokens | Truncated calls |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in c["tasks"]:
            if not r["scored"]:
                lines.append(f"| `{r['task']}` | not scored |" + " – |" * 9)
                continue
            thought = "–" if r["thought_tokens"] is None else f"{r['thought_tokens']:,}"
            lines.append(
                f"| `{r['task']}` | {r['ending']} | {r['cap_hit'] or 'none'} "
                f"| {'yes' if r['resolved'] else 'no'} | {r['calls']} | {r['requests']} "
                f"| {r['active_s'] / 60:.1f} | {r['input_tokens']:,} | {r['output_tokens']:,} "
                f"| {thought} | {r['truncated_calls']} |"
            )
        lines.append("")
    lines += [f"**Decision rule:** {decision}", ""]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--records", action="append", required=True)
    parser.add_argument("--out", help="write Markdown here, and JSON beside it")
    args = parser.parse_args(argv)

    by_model = {}
    for name in args.records:
        path = Path(name)
        header = json.loads(path.with_name(f"{path.stem}_campaign.json").read_text("utf-8"))
        by_model[header["model"]] = campaign(RecordStore(path).load(), header)
    if MODEL_31 not in by_model:
        print(f"error: the rule starts from {MODEL_31}'s records", file=sys.stderr)
        return 2
    decision = decide(by_model[MODEL_31], by_model.get(MODEL_35))
    text = render(list(by_model.values()), decision)
    print(text)
    if args.out:
        out = Path(args.out)
        out.write_text(text, encoding="utf-8")
        payload = {"campaigns": list(by_model.values()), "decision": decision}
        out.with_suffix(".json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
