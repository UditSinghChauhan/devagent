#!/usr/bin/env python3
"""Summarise the W3 floor probe (T1) and apply its pre-registered decision rule.

    python scripts/summarise_probe.py

Reads ``experiments/w3/probe_records.jsonl`` and its campaign header, and pairs
each task with W2's ``gemini-3.1-flash-lite`` B1 attempt on it
(``experiments/w2/dev_records.jsonl``). Writes ``probe_summary.md`` and
``probe_summary.json`` beside the records. No model call, no container.

Decision rule (DECISIONS.md, 2026-12-17 pre-registration): >= 2 of 8 resolved
by the official grader is GO; 0-1 is NO-GO. A pre-registered task with no
scored attempt counts as not resolved and is listed as not completed.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

RECORDS = ROOT / "experiments" / "w3" / "probe_records.jsonl"
W2_RECORDS = ROOT / "experiments" / "w2" / "dev_records.jsonl"
GO_THRESHOLD = 2
TITLE = "Development probe: not the evaluation"


def _audit():
    spec = importlib.util.spec_from_file_location(
        "devagent_audit_campaign_probe", ROOT / "scripts" / "audit_campaign.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()
    ]


def _scored(records: list[dict[str, Any]], condition: str) -> dict[str, dict[str, Any]]:
    return {
        r["task_id"]: r
        for r in records
        if r["condition"] == condition and not r.get("superseded") and r.get("outcome")
    }


def tests_run(record: dict[str, Any], runner_invocations) -> int:
    """How many ``run`` tool calls invoked a test runner (the W2 audit's definition)."""
    return sum(
        1
        for t in record.get("tool_calls", [])
        if t["tool"] == "run" and runner_invocations(t["arguments"].get("command") or "")
    )


def _attempt_row(record: Optional[dict[str, Any]], runner_invocations) -> dict[str, Any]:
    if record is None:
        return {"completed": False, "resolved": False}
    usage = record["usage"]
    calls = usage["calls"]
    tokens = usage["input_tokens"] + usage["output_tokens"]
    grading = record.get("grading") or {}
    return {
        "completed": True,
        "resolved": bool((grading.get("official") or {}).get("resolved")),
        "graders_agree": (grading.get("ours") or {}).get("resolved")
        == (grading.get("official") or {}).get("resolved"),
        "outcome": record["outcome"],
        "cap_hit": record.get("cap_hit"),
        "calls": calls,
        "tokens": tokens,
        "tokens_per_call": round(tokens / calls) if calls else None,
        "test_runs": tests_run(record, runner_invocations),
        "model_versions": (record.get("model") or {}).get("model_versions"),
    }


def summarise(
    header: dict[str, Any],
    records: list[dict[str, Any]],
    w2_records: list[dict[str, Any]],
    runner_invocations,
) -> dict[str, Any]:
    probe, w2 = _scored(records, "B1"), _scored(w2_records, "B1")
    rows = []
    for task_id in header["tasks"]:
        rows.append(
            {
                "task_id": task_id,
                "probe": _attempt_row(probe.get(task_id), runner_invocations),
                "w2": _attempt_row(w2.get(task_id), runner_invocations),
            }
        )
    resolved = sum(r["probe"]["resolved"] for r in rows)
    superseded = [r for r in records if r.get("superseded")]
    return {
        "title": TITLE,
        "model": header["model"],
        "tasks": len(rows),
        "resolved": resolved,
        "not_completed": [r["task_id"] for r in rows if not r["probe"]["completed"]],
        "decision": "GO" if resolved >= GO_THRESHOLD else "NO-GO",
        "rule": f">= {GO_THRESHOLD} of {len(rows)} resolved (official grader) proceeds",
        "w2_resolved": sum(r["w2"]["resolved"] for r in rows),
        "superseded_attempts": [
            {
                "attempt_id": r["attempt_id"],
                "reason": r.get("infrastructure_reason"),
                "calls": r["usage"]["calls"],
                "error": (r.get("error") or "")[:160],
            }
            for r in superseded
        ],  # fmt: skip
        "rows": rows,
    }


def _cell(row: dict[str, Any], key: str, fmt: str = "{}") -> str:
    value = row.get(key)
    return "" if value is None else fmt.format(value)


def render(summary: dict[str, Any]) -> str:
    lines = [
        f"# {summary['title']}",
        "",
        f"W3 T1 floor probe: B1 on `{summary['model']}`, the 8 W2 development tasks, one "
        "Pacific day (pre-registered in `docs/DECISIONS.md`, 2026-12-17). Development "
        "tasks only; nothing here is pooled with the evaluation.",
        "",
        f"**Resolved: {summary['resolved']} of {summary['tasks']}** (official grader). "
        f"Rule: {summary['rule']}. **Decision: {summary['decision']}.** "
        f"W2 on `gemini-3.1-flash-lite`, same tasks: {summary['w2_resolved']} of "
        f"{summary['tasks']}.",
        "",
        "| Task | Resolved | Outcome | Calls | Tokens/call | Test runs | W2 3.1 B1: resolved, "
        "outcome, calls, tokens/call |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in summary["rows"]:
        p, w = row["probe"], row["w2"]
        if not p["completed"]:
            probe = "no | not completed | | | "
        else:
            outcome = p["outcome"] + (f" ({p['cap_hit']})" if p.get("cap_hit") else "")
            probe = (
                f"{'**yes**' if p['resolved'] else 'no'} | {outcome} | {p['calls']} | "
                f"{_cell(p, 'tokens_per_call', '{:,}')} | {p['test_runs']}"
            )
        paired = (
            f"{'yes' if w['resolved'] else 'no'}, {w.get('outcome')}, {w.get('calls')}, "
            f"{_cell(w, 'tokens_per_call', '{:,}')}"
            if w["completed"]
            else "none"
        )
        lines.append(f"| `{row['task_id']}` | {probe} | {paired} |")
    lines += [
        "",
        "Test runs: `run` calls that invoked `pytest`, `python -m pytest|unittest`, `tox` or "
        "`nox` at command position (the W2 audit's definition).",
        "",
    ]
    if summary["not_completed"]:
        lines += [
            "Not completed (count as not resolved): "
            + ", ".join(f"`{t}`" for t in summary["not_completed"]),
            "",
        ]
    if summary["superseded_attempts"]:
        lines += ["Superseded attempts (infrastructure endings; re-run, never scored):", ""]
        lines += [
            f"- `{s['attempt_id']}`: {s['reason']} after {s['calls']} calls ({s['error']})"
            for s in summary["superseded_attempts"]
        ]
        lines.append("")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--records", default=str(RECORDS))
    parser.add_argument("--w2-records", default=str(W2_RECORDS))
    args = parser.parse_args(argv)
    records_path = Path(args.records)
    header = json.loads(
        records_path.with_name(f"{records_path.stem}_campaign.json").read_text(encoding="utf-8")
    )
    summary = summarise(
        header, _load(records_path), _load(Path(args.w2_records)), _audit().runner_invocations
    )
    out = records_path.with_name("probe_summary")
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(render(summary), encoding="utf-8")
    print(f"{summary['resolved']}/{summary['tasks']} resolved: {summary['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
