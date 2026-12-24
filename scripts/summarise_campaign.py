#!/usr/bin/env python3
"""Summarise a campaign's run records as Markdown (W2 T8).

    python scripts/summarise_campaign.py experiments/w2/dev_records.jsonl \\
        --out experiments/w2/dev_summary.md

Every number comes from the records file (and its ``_campaign.json``); the
summary also writes them as JSON next to the Markdown (``.json``). These are
development results, never evaluation results: the heading says so.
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
from devagent.swe.metrics import (  # noqa: E402
    condition_summary,
    outcome_class,
    paired_comparison,
    resolved,
    scored,
)

HEADING = "Development results: not the evaluation"


def _pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def _num(value: Optional[float], digits: int = 1) -> str:
    if value is None:
        return "n/a"
    return f"{value:,.{digits}f}" if isinstance(value, float) else f"{value:,}"


def summarise(records: Sequence[Mapping[str, Any]], header: Mapping[str, Any]) -> dict[str, Any]:
    conditions = sorted({r["condition"] for r in records})
    by_condition = {c: [r for r in records if r["condition"] == c] for c in conditions}
    result: dict[str, Any] = {
        "heading": HEADING,
        "campaign": header.get("campaign_id"),
        "model": header.get("model"),
        "tasks": header.get("tasks"),
        "held_back": header.get("held_back"),
        "records": len(records),
        "conditions": {c: condition_summary(rs) for c, rs in by_condition.items()},
    }
    if set(conditions) >= {"B0", "B1"}:
        result["paired_b1_vs_b0"] = paired_comparison(by_condition["B1"], by_condition["B0"])
    return result


def render(summary: Mapping[str, Any], records: Sequence[Mapping[str, Any]], source: str) -> str:
    conditions = summary["conditions"]
    names = list(conditions)
    lines = [
        f"# {HEADING}",
        "",
        "Development-pool tasks only. These numbers inform prompts and the W4 projection;",
        "they are not results and must not be reported as such.",
        "",
        f"- Records: `{source}` ({summary['records']} lines, superseded included)",
        f"- Campaign: `{summary['campaign']}`, model `{summary['model']}`",
        f"- Tasks: {len(summary['tasks'] or [])}; held back by seed: {summary['held_back'] or []}",
        "",
        "## Per condition",
        "",
        "| | " + " | ".join(names) + " |",
        "|---|" + "---|" * len(names),
    ]

    def row(label: str, cell) -> None:
        lines.append(f"| {label} | " + " | ".join(cell(conditions[n]) for n in names) + " |")

    def ci(s):
        low_high = s["resolved_rate_ci95"]
        return "n/a" if low_high is None else f"{_pct(low_high[0])}–{_pct(low_high[1])}"

    row("Scored attempts", lambda s: str(s["attempts"]))
    row("Resolved", lambda s: f"{s['resolved']} ({_pct(s['resolved_rate'])})")
    row("Resolved rate, Wilson 95% CI", ci)
    row("Submitted (patch not empty)", lambda s: str(s["submissions"]))
    row("Submitted, but empty", lambda s: str(s["empty_submissions"]))
    row("Wrong submissions", lambda s: str(s["wrong_submissions"]))
    row("Abstained", lambda s: str(s["outcomes"]["abstained"]))
    row("No decision (caps, format-error exit)", lambda s: str(s["no_decision"]["attempts"]))
    row(
        "No decision: the diff would resolve (not counted)",
        lambda s: str(s["no_decision"]["would_resolve"]),
    )
    row("No decision: by cause", lambda s: json.dumps(s["no_decision"]["caps"]) or "{}")
    row("Submission rate", lambda s: _pct(s["submission_rate"]))
    row("Precision (resolved / submitted)", lambda s: _pct(s["precision"]))
    row("False-fix rate", lambda s: _pct(s["false_fix_rate"]))
    for key, label in (("calls_per_attempt", "Calls"), ("tokens_per_attempt", "Tokens")):
        row(f"{label} per attempt: median", lambda s, k=key: _num(s[k]["median"]))
        row(f"{label} per attempt: max", lambda s, k=key: _num(s[k]["max"]))
        row(f"{label} per attempt: mean", lambda s, k=key: _num(s[k]["mean"]))
    row(
        "Active seconds per attempt: median",
        lambda s: _num(s["active_seconds_per_attempt"]["median"]),
    )
    row("Active seconds per attempt: max", lambda s: _num(s["active_seconds_per_attempt"]["max"]))
    row("Tokens per resolved", lambda s: _num(s["tokens_per_resolved"]))
    row("Calls per resolved", lambda s: _num(s["calls_per_resolved"]))
    row("Patch did not apply (our grader)", lambda s: str(s["patch_apply_failures"]))
    row("Graders agree", lambda s: f"{s['graders_agree']}/{s['attempts']}")
    lines += ["", "## Reliability", "", "| | " + " | ".join(names) + " |"]
    lines.append("|---|" + "---|" * len(names))
    keys = sorted({k for s in conditions.values() for k in s["reliability"]})
    for key in keys:
        row(key, lambda s, k=key: str(s["reliability"].get(k, 0)))

    paired = summary.get("paired_b1_vs_b0")
    if paired:
        wilcoxon = paired["tokens_wilcoxon"]
        lines += [
            "",
            "## B1 against B0, paired by task",
            "",
            f"- Tasks with a scored attempt in both: {paired['tasks']}",
            f"- Resolved by B1 only: {paired['only_first_resolved']}; "
            f"by B0 only: {paired['only_second_resolved']}; "
            f"exact McNemar p = {_num(paired['mcnemar_p'], 3)}",
            "- Tokens (B1 − B0), Wilcoxon signed-rank: "
            + (
                "n/a"
                if wilcoxon is None
                else f"n = {wilcoxon['n']}, W+ = {wilcoxon['w_plus']}, "
                f"W− = {wilcoxon['w_minus']}, p = {_num(wilcoxon['p'], 3)}"
            ),
            "",
            "With this few tasks these tests have almost no power; they are here to",
            "exercise the analysis, not to compare the conditions.",
        ]

    lines += ["", "## Per task", "", "| Task | " + " | ".join(names) + " |"]
    lines.append("|---|" + "---|" * len(names))
    final = scored(records)
    for task in summary["tasks"] or sorted({r["task_id"] for r in records}):
        cells = []
        for name in names:
            mine = [r for r in final if r["task_id"] == task and r["condition"] == name]
            if not mine:
                cells.append("—")
                continue
            r = mine[0]
            mark = "resolved" if resolved(r) else "unresolved"
            cells.append(
                f"{outcome_class(r['status'])}, {mark}, {r['usage']['calls']} calls, "
                f"{r['usage']['input_tokens'] + r['usage']['output_tokens']:,} tokens"
            )
        lines.append(f"| `{task}` | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("records")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    path = Path(args.records)
    records = RecordStore(path).load()
    header_path = path.with_name(f"{path.stem}_campaign.json")
    header = json.loads(header_path.read_text(encoding="utf-8")) if header_path.exists() else {}
    summary = summarise(records, header)
    out = Path(args.out)
    out.write_text(render(summary, records, args.records), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} and {out.with_suffix('.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
