#!/usr/bin/env python3
"""Summarise a P probe and apply its pre-registered decision rule.

    python scripts/summarise_p_probe.py [--records experiments/w3/p_probe_records.jsonl]

Reads the P records and their campaign header, and pairs each task with B1's
attempt on it from ``--paired`` (by default the W3 T1 probe: B1 on
``gemini-3.5-flash-lite``). Writes ``<records stem>_summary.md`` and ``.json``
beside the records. No model call, no container.

The heading and rule come from the campaign ID (:data:`PROBES`):

* the P probe (DECISIONS.md, 2026-12-18 pre-registration): >= 2 of 8 is GO,
  0-1 NO-GO;
* the P v2 model-selection probe (2026-12-19 pre-registration, amended to
  2026-12-22): >= 2 of 8 selects the model (3.5 first, then 3.1), and 0-1
  does not.

Either way **P resolved** means the final P attempt, a gated patch the official
grader resolves. A pre-registered task with no scored attempt counts as not
resolved and is listed as not completed. P-pre is reported, never counted.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

RECORDS = ROOT / "experiments" / "w3" / "p_probe_records.jsonl"
PAIRED = ROOT / "experiments" / "w3" / "probe_records.jsonl"
GO_THRESHOLD = 2
TITLE = "Development probe: not the evaluation"
ROLES = ("explainer", "testgen", "codegen", "debugger", "docwriter")

#: Campaign-ID prefix -> how the summary is headed and what the rule decides.
#: The first entry whose prefix matches wins; "" is the 2026-12-18 P probe.
PROBES: tuple[tuple[str, dict[str, str]], ...] = (
    (
        "w3-p-select",
        {
            "name": "W3 P v2 model-selection probe",
            "registered": "2026-12-19, date amended to 2026-12-22",
            "rule": ">= {go} of {n} resolved (official grader) selects this model "
            "(3.5 first, then 3.1)",
            "yes": "selects `{model}`",
            "no": "does not select `{model}`",
        },
    ),
    (
        "",
        {
            "name": "W3 P probe",
            "registered": "2026-12-18",
            "rule": ">= {go} of {n} resolved (official grader) proceeds",
            "yes": "GO",
            "no": "NO-GO",
        },
    ),
)


def probe_for(campaign_id: str) -> dict[str, str]:
    return next(spec for prefix, spec in PROBES if campaign_id.startswith(prefix))


def _paired_model(paired: list[dict[str, Any]]) -> str:
    """The model the paired B1 records ran on, from their own records."""
    for record in paired:
        versions = (record.get("model") or {}).get("model_versions") or []
        if versions:
            return versions[0]
    return "unknown model"


def _module(name: str):
    spec = importlib.util.spec_from_file_location(
        f"devagent_{name}_p", ROOT / "scripts" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_b1 = _module("summarise_probe")


def _pre_resolved(record: dict[str, Any]) -> Optional[bool]:
    """P-pre (the Code Generator's first declared patch), graded on its own."""
    pre = (record.get("grading") or {}).get("pre")
    if pre is None:
        return None
    if pre.get("same_as_final"):
        return bool(((record.get("grading") or {}).get("official") or {}).get("resolved"))
    return bool((pre.get("official") or {}).get("resolved"))


def p_row(record: Optional[dict[str, Any]], runner_invocations) -> dict[str, Any]:
    row = _b1._attempt_row(record, runner_invocations)
    if record is None:
        return row
    pipeline = record.get("pipeline") or {}
    roles = pipeline.get("call_roles") or []
    calls = Counter(roles)
    cached = Counter(role for role, c in zip(roles, record["calls"]) if c.get("cached"))
    edits = Counter(
        t.get("role") for t in record.get("tool_calls", []) if t["tool"] in ("edit", "create")
    )
    gates = pipeline.get("gate_runs") or []
    row.update(
        {
            "pre_resolved": _pre_resolved(record),
            "calls_by_role": {r: calls.get(r, 0) for r in ROLES},
            "cached_calls_by_role": {r: cached[r] for r in ROLES if cached.get(r)},
            "edit_calls_by_role": {r: edits[r] for r in ROLES if edits.get(r)},
            "gate_runs": len(gates),
            "gates_passed": sum(1 for g in gates if g.get("passed")),
            "gate_reasons": sorted({g.get("reason") or "" for g in gates if not g.get("passed")}),
            "debug_rounds": pipeline.get("debug_rounds"),
            "repro_test": bool(pipeline.get("repro")),
            "abstain_reason": record.get("abstain_reason"),
        }
    )
    return row


def summarise(
    header: dict[str, Any],
    records: list[dict[str, Any]],
    paired: list[dict[str, Any]],
    runner_invocations,
    paired_source: str = "",
) -> dict[str, Any]:
    probe = probe_for(header.get("campaign_id", ""))
    p, b1 = _b1._scored(records, "P"), _b1._scored(paired, "B1")
    rows = [
        {
            "task_id": task_id,
            "p": p_row(p.get(task_id), runner_invocations),
            "b1": _b1._attempt_row(b1.get(task_id), runner_invocations),
        }
        for task_id in header["tasks"]
    ]
    resolved = sum(r["p"]["resolved"] for r in rows)
    superseded = [r for r in records if r.get("superseded")]
    return {
        "title": TITLE,
        "probe": probe["name"],
        "registered": probe["registered"],
        "condition": "P",
        "model": header["model"],
        "tasks": len(rows),
        "completed": sum(r["p"]["completed"] for r in rows),
        "resolved": resolved,
        "not_completed": [r["task_id"] for r in rows if not r["p"]["completed"]],
        "decision": probe["yes" if resolved >= GO_THRESHOLD else "no"].format(
            model=header["model"]
        ),
        "rule": probe["rule"].format(go=GO_THRESHOLD, n=len(rows)),
        "paired_model": _paired_model(paired),
        "paired_source": paired_source,
        "paired_resolved": sum(r["b1"]["resolved"] for r in rows),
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


def _roles(counts: dict[str, int]) -> str:
    return " / ".join(str(counts.get(r, 0)) for r in ROLES)


def render(summary: dict[str, Any]) -> str:
    lines = [
        f"# {summary['title']}",
        "",
        f"{summary['probe']}: P on `{summary['model']}`, the 8 W2 development tasks, one "
        f"Pacific day (pre-registered in `docs/DECISIONS.md`, {summary['registered']}). "
        "Development tasks only; nothing here is pooled with the evaluation.",
        "",
        f"**Resolved: {summary['resolved']} of {summary['tasks']}** (official grader; "
        f"{summary['completed']} completed). Rule: {summary['rule']}. "
        f"**Decision: {summary['decision']}.** B1 on `{summary['paired_model']}`, same tasks"
        + (f" (`{summary['paired_source']}`)" if summary["paired_source"] else "")
        + f": {summary['paired_resolved']} of {summary['tasks']}.",
        "",
        "| Task | P resolved | P-pre resolved | Outcome | Calls (Explainer / Test Generator / "
        "Code Generator / Debugger / Documentation Writer) | Of which from the cache | Gate runs "
        f"(passed) | Debugger rounds | B1 on `{summary['paired_model']}`: resolved, outcome, "
        "calls |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in summary["rows"]:
        p, b = row["p"], row["b1"]
        if not p["completed"]:
            cells = "no | | not completed | | | | "
        else:
            pre = {None: "", True: "**yes**", False: "no"}[p["pre_resolved"]]
            cached = ", ".join(f"{k} {v}" for k, v in p["cached_calls_by_role"].items())
            cells = (
                f"{'**yes**' if p['resolved'] else 'no'} | {pre} | {p['outcome']} | "
                f"{p['calls']} ({_roles(p['calls_by_role'])}) | {cached} | "
                f"{p['gate_runs']} ({p['gates_passed']}) | {p['debug_rounds']}"
            )
        paired = (
            f"{'yes' if b['resolved'] else 'no'}, {b.get('outcome')}, {b.get('calls')}"
            if b["completed"]
            else "not completed"
        )
        lines.append(f"| `{row['task_id']}` | {cells} | {paired} |")
    reasons = Counter(
        reason for row in summary["rows"] for reason in row["p"].get("gate_reasons", [])
    )
    edits = Counter()
    for row in summary["rows"]:
        edits.update(row["p"].get("edit_calls_by_role", {}))
    lines += [
        "",
        "Gate failure reasons (tasks): "
        + ("; ".join(f"{r} ({n})" for r, n in reasons.items()) or "none"),
        "",
        "`edit`/`create` calls by role, all completed tasks: "
        + (", ".join(f"{r} {n}" for r, n in edits.items()) or "none"),
        "",
        "Calls from the cache: a request identical to an earlier one is answered from the "
        "response cache, not sampled again.",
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


def _relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.name


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--records", default=str(RECORDS))
    parser.add_argument("--paired", default=str(PAIRED), help="B1 records to pair with")
    args = parser.parse_args(argv)
    records_path = Path(args.records)
    header = json.loads(
        records_path.with_name(f"{records_path.stem}_campaign.json").read_text(encoding="utf-8")
    )
    summary = summarise(
        header,
        _b1._load(records_path),
        _b1._load(Path(args.paired)),
        _b1._audit().runner_invocations,
        paired_source=_relative(Path(args.paired)),
    )
    out = records_path.with_name(f"{records_path.stem.removesuffix('_records')}_summary")
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(render(summary), encoding="utf-8")
    print(f"{summary['resolved']}/{summary['tasks']} resolved: {summary['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
