#!/usr/bin/env python3
"""Summarise P v3's development check and apply its pre-registered rule (no model calls).

    python scripts/check_repro_tests.py --records experiments/w3/p_v3_check_records.jsonl
    python scripts/summarise_p_v3_check.py --records experiments/w3/p_v3_check_records.jsonl \\
        --out experiments/w3/p_v3_check_summary.md

The rule (``docs/DECISIONS.md``, 2026-12-24 pre-registration): stop and report if P
submits on 0 of the tasks, or ever submits without a valid test; otherwise go on to
the freeze steps, whatever the resolved count. "Valid" is p-v3's own rule: the test
fails on the base commit for the right reason, survives the review, and passes at
the gate. A valid test that fails with the gold patch is reported as wrong; it does
not trigger the rule.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.campaign import RecordStore  # noqa: E402
from devagent.swe.metrics import patch_resolves as resolved  # noqa: E402
from devagent.swe.metrics import scored  # noqa: E402

CONDITIONS = ("B1", "P")
CAPS = ("calls", "wall_time", "tokens")
B0_RECORDS = ROOT / "experiments" / "w3" / "b0_control_31_records.jsonl"
#: Review outcomes after which P has a test it may submit with (plan revision 5, section 6).
USABLE_REVIEWS = ("kept", "revised", "out_of_calls")
BATCH_A = 30
REQUESTS_PER_DAY = 450


def requests(record: Mapping[str, Any]) -> int:
    return sum(c["attempts"] for c in record["calls"])


def pre_resolved(record: Mapping[str, Any]) -> Optional[bool]:
    """P-pre: P's patch from before the gate, graded on its own."""
    pre = record["grading"].get("pre")
    if pre is None:
        return None
    return resolved(record) if pre.get("same_as_final") else bool(pre["official"]["resolved"])


def test_result(record: Mapping[str, Any], validity: Mapping[str, Any]) -> Optional[str]:
    """The result of the test P ended with; ``None`` if it had none."""
    if not record["pipeline"].get("repro"):
        return None
    for row in validity["attempts"].get(record["attempt_id"], []):
        if row["final"]:
            return row["result"]
    raise ValueError(f"no validity result for {record['attempt_id']}: run check_repro_tests.py")


def submitted_without_valid_test(record: Mapping[str, Any], result: Optional[str]) -> bool:
    if record["status"] != "submitted":
        return False
    pipeline = record["pipeline"]
    review, gates = pipeline.get("test_review") or {}, pipeline["gate_runs"]
    gated = bool(gates) and gates[-1]["passed"] and gates[-1]["repro_exit_code"] == 0
    return not (result in ("right", "wrong") and review.get("outcome") in USABLE_REVIEWS and gated)


def attempt_row(record: Mapping[str, Any], validity: Mapping[str, Any]) -> dict[str, Any]:
    row = {
        "task": record["task_id"],
        "condition": record["condition"],
        "scored": True,
        "ending": record["status"],
        "abstain_reason": record.get("abstain_reason"),
        "resolved": resolved(record),
        "cap_hit": record["cap_hit"],
        "calls": record["usage"]["calls"],
        "requests": requests(record),
        "active_s": record["elapsed_s"],
        "thought_tokens": record["usage"].get("thought_tokens"),
    }
    if record["condition"] == "P":
        pipeline = record["pipeline"]
        pre = pipeline["pre_patch"]
        result = test_result(record, validity)
        row.update(
            pre_resolved=pre_resolved(record),
            pre_empty=pre["text"] is not None and not pre["text"].strip(),
            codegen_ran="codegen" in pipeline["role_usage"],
            codegen_abstained=bool((pre["info"] or {}).get("codegen_abstained")),
            last_role=pipeline["roles"][-1]["role"] if pipeline["roles"] else None,
            test=result,
            versions=[
                {k: v[k] for k in ("version", "final", "result")}
                for v in validity["attempts"].get(record["attempt_id"], [])
            ],
            review=(pipeline.get("test_review") or {}).get("outcome"),
            calls_by_role={k: v["calls"] for k, v in pipeline["role_usage"].items()},
            submitted_without_valid_test=submitted_without_valid_test(record, result),
        )
    return row


def wrong_and_held_back(row: Mapping[str, Any]) -> bool:
    """A wrong patch the Code Generator made and stood by, which P did not submit.

    Left out: an empty P-pre, one from a Code Generator that abstained, and a diff
    from a cap that ended the attempt before the Code Generator ran.
    """
    return (
        row["ending"] != "submitted"
        and row["pre_resolved"] is False
        and not row["pre_empty"]
        and row["codegen_ran"]
        and not row["codegen_abstained"]
    )


def condition_totals(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    done = [r for r in rows if r["scored"]]
    calls = [r["calls"] for r in done]
    submitted = [r for r in done if r["ending"] == "submitted"]
    out: dict[str, Any] = {
        "scored": len(done),
        "unscored": len(rows) - len(done),
        "resolved": sum(r["resolved"] for r in done),
        "submitted": len(submitted),
        "wrong_submissions": sum(not r["resolved"] for r in submitted),
        "abstained": sum(r["ending"] == "abstained" for r in done),
        "cap_hits": {cap: sum(r["cap_hit"] == cap for r in done) for cap in CAPS},
        "calls": {
            "mean": statistics.fmean(calls) if calls else None,
            "median": statistics.median(calls) if calls else None,
            "max": max(calls) if calls else None,
        },
        "requests": sum(r["requests"] for r in done),
    }
    if rows and rows[0]["condition"] == "P":
        held = [r for r in done if r["ending"] != "submitted"]
        out.update(
            pre_resolved=sum(bool(r["pre_resolved"]) for r in done),
            pre_correct_not_submitted=sum(r["pre_resolved"] is True for r in held),
            pre_wrong_held_back=sum(wrong_and_held_back(r) for r in held),
            pre_empty=sum(r["pre_empty"] for r in done),
            codegen_abstained=sum(r["codegen_abstained"] for r in done),
            submitted_with_a_wrong_test=sum(r["test"] == "wrong" for r in submitted),
        )
    return out


def decide(rows: Sequence[Mapping[str, Any]]) -> str:
    """The owner's rule; a breach is final at once, the rest waits for every attempt."""
    p = [r for r in rows if r["condition"] == "P"]
    breaches = [r["task"] for r in p if r["scored"] and r["submitted_without_valid_test"]]
    if breaches:
        return f"stop and report: submitted without a valid test: {', '.join(breaches)}"
    missing = sum(not r["scored"] for r in rows)
    if missing:
        return f"undecided: {missing} attempt(s) not scored yet"
    if not any(r["ending"] == "submitted" for r in p):
        return f"stop and report: P submitted on 0 of {len(p)}"
    return "go on to the freeze steps (the resolved count plays no part)"


def summarise(
    header: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    validity: Mapping[str, Any],
    *,
    b0_requests: Sequence[int],
) -> dict[str, Any]:
    final = {(r["task_id"], r["condition"]): r for r in scored(records)}
    rows = [
        attempt_row(final[(t, c)], validity)
        if (t, c) in final
        else {"task": t, "condition": c, "scored": False}
        for t in header["tasks"]
        for c in CONDITIONS
    ]
    totals = {c: condition_totals([r for r in rows if r["condition"] == c]) for c in CONDITIONS}
    projection = None
    if b0_requests and all(totals[c]["scored"] for c in CONDITIONS):
        per_task = statistics.fmean(b0_requests) + sum(
            totals[c]["requests"] / totals[c]["scored"] for c in CONDITIONS
        )
        total = math.ceil(per_task * BATCH_A)
        projection = {
            "requests_per_task": round(per_task, 1),
            "tasks": BATCH_A,
            "requests": total,
            "days": math.ceil(total / REQUESTS_PER_DAY),
        }
    return {
        "campaign": header["campaign_id"],
        "model": header["model"],
        "rows": rows,
        "conditions": totals,
        "superseded": sum(bool(r.get("superseded")) for r in records),
        "projection": projection,
        "decision": decide(rows),
    }


def _yes(value: Optional[bool]) -> str:
    return "–" if value is None else ("yes" if value else "no")


def render(s: Mapping[str, Any]) -> str:
    lines = [
        "# P v3's development check: not the evaluation",
        "",
        f"`{s['campaign']}` on `{s['model']}`. Five development tasks, one attempt each: too few "
        "to compare the conditions.",
        "",
        f"**Rule:** {s['decision']}",
        "",
        "| Task | Condition | Ending | Resolved | P-pre resolved | Test | Review | Calls "
        "| Requests | Active min | Thought tokens | Cap hit |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in s["rows"]:
        if not r["scored"]:
            lines.append(f"| `{r['task']}` | {r['condition']} | not scored |" + " – |" * 9)
            continue
        thought = "–" if r["thought_tokens"] is None else f"{r['thought_tokens']:,}"
        is_p = r["condition"] == "P"
        test = (r["test"] or "none").replace("_", " ") if is_p else "–"
        lines.append(
            f"| `{r['task']}` | {r['condition']} | {r['ending']} | {_yes(r['resolved'])} "
            f"| {_yes(r.get('pre_resolved'))} | {test} | {(r.get('review') or 'none') if is_p else '–'} "
            f"| {r['calls']} | {r['requests']} | {r['active_s'] / 60:.1f} | {thought} "
            f"| {r['cap_hit'] or 'none'} |"
        )
    lines += [
        "",
        "Test: the one P ended with. *right* fails on base and passes with the gold patch; "
        "*wrong* also fails with the gold patch; *none* means P had no valid test.",
        "",
    ]
    for c, t in s["conditions"].items():
        lines += [
            f"## {c}",
            "",
            f"- Scored: {t['scored']}; not scored: {t['unscored']}",
            f"- Resolved: {t['resolved']}; submitted: {t['submitted']}, of which wrong: "
            f"{t['wrong_submissions']}; abstained: {t['abstained']}",
            f"- Ended on a cap: calls {t['cap_hits']['calls']}, time {t['cap_hits']['wall_time']}, "
            f"tokens {t['cap_hits']['tokens']}",
        ]
        if t["scored"]:
            k = t["calls"]
            lines.append(
                f"- Calls per attempt: mean {k['mean']:.1f}, median {k['median']:g}, max {k['max']}; "
                f"requests: {t['requests']}"
            )
        if c == "P":
            lines += [
                f"- P-pre resolved: {t['pre_resolved']}; correct but not submitted: "
                f"{t['pre_correct_not_submitted']}; wrong and held back: {t['pre_wrong_held_back']}",
                f"- P-pre empty: {t['pre_empty']}; Code Generator abstained: "
                f"{t['codegen_abstained']} (an attempt can be in both; neither counts as wrong and "
                "held back)",
                f"- Submitted with a test that fails with the gold patch: "
                f"{t['submitted_with_a_wrong_test']}",
            ]
        lines.append("")
    capped = [
        r
        for r in s["rows"]
        if r["scored"] and r["condition"] == "P" and r["ending"] == "budget_exhausted"
    ]
    lines += ["## P attempts that ended on a cap", "", "These are not submissions.", ""]
    lines += [
        f"- `{r['task']}`: {r['cap_hit']}, in {r['last_role']}; {r['calls']} calls, "
        f"{r['active_s'] / 60:.1f} active min; P-pre "
        + ("empty" if r["pre_empty"] else f"resolved: {_yes(r['pre_resolved'])}")
        for r in capped
    ] or ["None."]
    lines += ["", "## P in detail", ""]
    for r in s["rows"]:
        if r["scored"] and r["condition"] == "P":
            versions = ", ".join(
                f"{v['version']} {v['result'].replace('_', ' ')}" for v in r["versions"]
            )
            roles = ", ".join(f"{k} {v}" for k, v in r["calls_by_role"].items())
            lines.append(
                f"- `{r['task']}`: tests: {versions or 'none'}; calls: {roles}"
                + (f"; abstained: {r['abstain_reason']}" if r["abstain_reason"] else "")
            )
    lines.append("")
    if s["projection"]:
        p = s["projection"]
        lines += [
            "## Main-run projection",
            "",
            f"{p['requests_per_task']} requests per task for B0, B1 and P; {p['requests']:,} for "
            f"batch A ({p['tasks']} tasks), {p['days']} days at {REQUESTS_PER_DAY} a day. B0 is from "
            "the control, on other tasks. Attempts re-run after an outage are not included "
            f"({s['superseded']} here).",
            "",
        ]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--records", required=True)
    parser.add_argument("--validity", help="default <records stem>_repro_validity.json")
    parser.add_argument("--b0-records", default=str(B0_RECORDS))
    parser.add_argument("--out", help="write Markdown here, and JSON beside it")
    args = parser.parse_args(argv)

    path = Path(args.records)
    validity = (
        Path(args.validity) if args.validity else path.with_name(f"{path.stem}_repro_validity.json")
    )
    if not validity.exists():
        print(f"error: {validity} is missing: run check_repro_tests.py first", file=sys.stderr)
        return 2
    s = summarise(
        json.loads(path.with_name(f"{path.stem}_campaign.json").read_text("utf-8")),
        RecordStore(path).load(),
        json.loads(validity.read_text("utf-8")),
        b0_requests=[requests(r) for r in scored(RecordStore(Path(args.b0_records)).load())],
    )
    text = render(s)
    print(text)
    if args.out:
        out = Path(args.out)
        out.write_text(text, encoding="utf-8")
        out.with_suffix(".json").write_text(json.dumps(s, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
