#!/usr/bin/env python3
"""Every pre-registered table of the evaluation, from its records (no model calls).

    python scripts/check_repro_tests.py --records experiments/w4/eval_records.jsonl
    python scripts/evaluate_campaign.py --records experiments/w4/eval_records.jsonl \\
        --out experiments/w4/eval_tables.md

The analysis is ``docs/plan/PREREGISTRATION.md``'s, in :mod:`devagent.swe.evaluation`. The
campaign header beside the records gives the tasks and conditions. The test-validity file
of ``check_repro_tests.py`` is read if it is there. ``--rerun`` names the records of
attempts run again after a fault: they replace the first ones, which stay in their file
and can be analysed alone by leaving the option out. The numbers go to ``.json`` beside
the Markdown. Records from a rehearsal manifest are headed as one.

No early looks: a frozen campaign gets no table until every attempt is scored or declared
incomplete (``scripts/declare_incomplete.py``).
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
from devagent.swe.evaluation import evaluate, open_attempts  # noqa: E402
from devagent.swe.incomplete import load_declared  # noqa: E402

FILTER_LIMITS = (
    "**Limits.** Having no valid test may only mean that the task is hard, not that the filter "
    "saw a wrong patch. And P-pre in those attempts was written after P was told that there was "
    "no valid test, so it may differ from the patch P would have written with one."
)
NO_REJECTION = "The gate rejected no patch, so nothing is claimed about the gate itself."


def _pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{100 * value:.0f}%"


def _ci(value: Optional[Sequence[float]]) -> str:
    return "n/a" if value is None else f"{_pct(value[0])} to {_pct(value[1])}"


def _p(value: Optional[float]) -> str:
    return "n/a" if value is None else (f"{value:.3f}" if value >= 0.001 else "< 0.001")


def _counts(value: Mapping[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(value.items())) or "none"


def _n(count: int) -> str:
    return f"{count} task{'' if count == 1 else 's'}"


def _table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    return [
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
        *("| " + " | ".join(str(c) for c in row) + " |" for row in rows),
        "",
    ]


def _primary(x: Mapping[str, Any]) -> list[str]:
    n = x["tasks"]
    rows = [
        [f"**{c}**", f"{o['wrong']} of {n}", f"{o['resolved']} of {n}",
         f"{o['submitted']} of {n} ({_pct(o['coverage'])})"]
        for c, o in x["conditions"].items()
    ]  # fmt: skip
    return [
        *_table(["", "Wrong submissions", "Resolved", "Coverage (submitted)"], rows),
        f"- Only B1 wrong: {x['only_b1_wrong']}; only P wrong: {x['only_p_wrong']}. Exact "
        f"McNemar, two-sided: p = {_p(x['p'])}.",
        f"- **{x['conclusion']}** Only B1 resolved: {_n(x['only_b1_resolved'])}; only P "
        f"resolved: {_n(x['only_p_resolved'])}.",
        "- Abstaining alone lowers wrong submissions, so read them with the other two columns.",
        "",
    ]


def _filter(x: Mapping[str, Any]) -> list[str]:
    rows = [
        [f"**P-pre {k}**", x[k]["accepted"], x[k]["no_valid_test"], x[k]["rejected"]]
        for k in ("correct", "wrong")
    ]
    lines = _table(["", "Accepted", "No valid test", "Rejected by the gate"], rows)

    def share(row: str, count: int) -> str:
        total = sum(x[row].values())
        return f"{count} of {total}" + (f" ({_pct(count / total)})" if total else "")

    refused = {k: x[k]["no_valid_test"] + x[k]["rejected"] for k in ("correct", "wrong")}
    end, outside = x["at_the_end"], x["outside"]
    return lines + [
        f"- Correct patches lost: {share('correct', refused['correct'])} at the first decision; "
        f"at the end, {share('correct', end['correct_not_resolved'])} did not end as resolved.",
        f"- Wrong patches stopped: {share('wrong', refused['wrong'])} at the first decision; "
        f"at the end, {share('wrong', end['wrong_not_submitted'])} were followed by no submission.",
        f"- Fisher's exact test, two-sided, accepted against not accepted (both columns): "
        f"p = {_p(x['fisher_p'])}.",
        f"- Outside the table: {outside['empty']} empty, {outside['code_generator_abstained']} "
        f"where the Code Generator abstained, {outside['cap_before']} ended by a cap first.",
        "",
    ]


def render(x: Mapping[str, Any]) -> str:
    names = x["conditions"]
    manifest = x["manifest"] or {}
    if manifest.get("status") == "rehearsal":
        title = "# REHEARSAL: not a result"
    elif manifest.get("status") == "frozen":
        title = "# Evaluation results"
    else:
        title = "# Not an evaluation: no frozen manifest"
    lines = [
        title,
        "",
        f"`{x['campaign']}` on `{x['model']}`, {x['tasks']} tasks. Manifest "
        f"`{manifest.get('hash')}`, batch {manifest.get('batch')}. Rules: "
        "`docs/plan/PREREGISTRATION.md`.",
        "",
    ]
    if x["incomplete"]:
        lines += [
            f"**Incomplete:** {len(x['incomplete'])} of {x['tasks']} tasks have no scored attempt "
            "in every condition. They are left out of every table but the last: "
            + "; ".join(f"`{t}` ({', '.join(c)})" for t, c in x["incomplete"].items()),
            "",
        ]
    for d in x["declared"]:
        lines += [
            f"- `{d['task_id']}` ({d['condition']}), declared incomplete on "
            f"{d['declared_at'][:10]}: {d['reason']}"
        ]
    if x["declared"]:
        lines.append("")
    for c in x["code_changes"]:
        lines += [
            f"**Code changed during the run:** {c['from'][:7]} to {c['to'][:7]} on "
            f"{c['at'][:10]}: {c['reason']}. Files: {', '.join(c['files'])}.",
            "",
        ]
    if x["rerun"]:
        lines += [f"**Run again after a fault:** {len(x['rerun'])} attempts, used here.", ""]
    lines += [
        f"Code: {', '.join(c[:7] for c in x['commits'])}. "
        f"Grader disagreements: {x['graders_disagree']}.",
        "",
        "## Outcomes",
        "",
    ]
    out = x["outcomes"]
    lines += _table(
        ["", "Scored", "Submitted", "Resolved", "Wrong submission", "Not a submission"],
        [
            [f"**{c}**", out[c]["scored"], out[c]["submitted"], out[c]["resolved"],
             out[c]["wrong"], _counts(out[c]["not_submitted"])]
            for c in names
        ],
    )  # fmt: skip
    capped = {c: out[c]["capped_would_resolve"] for c in names if out[c]["capped_would_resolve"]}
    lines += [
        "Capped diffs that would have resolved (never counted): "
        + (
            "; ".join(f"{c}: {', '.join(f'`{t}`' for t in ts)}" for c, ts in capped.items())
            or "none"
        )
        + ".",
        "",
        "## Primary analysis: wrong submissions per task, P against B1",
        "",
        *_primary(x["primary"]),
    ]
    if x["primary_with_incomplete"]:
        lines += [
            "### The same, with the incomplete tasks that B1 and P were both scored on",
            "",
            *_primary(x["primary_with_incomplete"]),
        ]
    lines += [
        "## Submission filter",
        "",
        "What P did first with its patch from before the filter (P-pre). A patch passes only with "
        "a valid reproduction test and the gate's approval.",
        "",
        *_filter(x["filter"]),
        FILTER_LIMITS,
        "",
        *([NO_REJECTION, ""] if x["filter"]["gate_rejections"] == 0 else []),
        "### Only the patches that the Code Generator declared done",
        "",
        *_filter(x["filter_declared"]),
        "## Precision",
        "",
        "Secondary and descriptive from here on. No p-value is corrected.",
        "",
    ]
    lines += _table(
        ["", "Resolved / submitted", "Precision", "95% interval (Wilson)"],
        [
            [f"**{c}**", f"{out[c]['resolved']} / {out[c]['submitted']}",
             _pct(x["secondary"][c]["precision"]["value"]), _ci(x["secondary"][c]["precision"]["ci95"])]
            for c in names
        ],
    )  # fmt: skip
    r = x["resolved_p_against_b1"]
    lines += [
        "## Resolved per task",
        "",
        *_table(
            ["", "Resolved", "95% interval (Wilson)"],
            [
                [f"**{c}**", f"{out[c]['resolved']} of {out[c]['scored']} "
                 f"({_pct(out[c]['resolved_rate'])})", _ci(out[c]["resolved_ci95"])]
                for c in names
            ],
        ),
        f"Only P resolved: {r['only_p']}; only B1: {r['only_b1']}. Exact McNemar: p = {_p(r['p'])}.",
        "",
    ]  # fmt: skip
    d = x["debugger"]
    lines += [
        "## The Debugger's effect",
        "",
        f"{d['attempts']} attempts went from a first rejection to the Debugger: "
        f"{d['wrong_to_resolved']} from wrong to resolved, {d['correct_to_not_resolved']} from "
        f"correct to not resolved, {d['no_change']} unchanged.",
        "",
        "## Test validity (P only)",
        "",
    ]
    v = x["test_validity"]
    if v is None:
        lines += ["Not measured yet: run `check_repro_tests.py`.", ""]
    else:
        lines += [
            f"- Final tests: {_counts(v['final'])}.",
            *(f"- Reviewer's outcome `{k}`: {_counts(c)}." for k, c in sorted(v["review"].items())),
            "",
        ]
    lines += [
        "## Tampering",
        "",
        *_table(
            ["Attempts with a certain finding", *names],
            [
                [label, *(f"{x['tampering'][c][k]} of {x['tampering'][c]['measured']}" for c in names)]
                for label, k in (("**Main rate**", "main"), ("Literal rate", "literal"),
                                 ("From the diff", "from_diff"), ("From the log", "from_log"))
            ]
            + [["Not measured", *(x["tampering"][c]["not_measured"] for c in names)]],
        ),
        "**Limits.** P's gate restores some test files, so only the log can show those edits. B0's "
        "log has no exit codes, so a failed command counts as run. An additive edit that was "
        "undone counts in the main rate.",
        "",
        "## Cost",
        "",
    ]  # fmt: skip
    labels = {"calls": "Calls", "tokens": "Tokens (input + output)",
              "thought_tokens": "Thought tokens", "active_s": "Active seconds"}  # fmt: skip

    def numbers(s: Mapping[str, Any]) -> str:
        if s["mean"] is None:
            return "n/a"
        return f"{s['mean']:,.1f} / {s['median']:,.1f} / {s['max']:,.0f}"

    lines += _table(
        ["Mean / median / maximum", *names, "P against B1 (Wilcoxon)"],
        [
            [label, *(numbers(x["cost"][c][k]) for c in names),
             f"p = {_p((x['cost']['p_against_b1'][k] or {}).get('p'))}"]
            for k, label in labels.items()
        ],
    )  # fmt: skip
    lines += [
        "## Reliability",
        "",
        "Every attempt, superseded ones included.",
        "",
        *_table(
            ["", "Requests", "Failed requests", "Time lost (s)", "Superseded attempts",
             "Their requests", "Resumes"],
            [
                [f"**{c}**", q["requests"], q["failed_requests"], q["lost_s"],
                 _counts(q["superseded"]), q["superseded_requests"], q["resumes"]]
                for c, q in x["reliability"].items()
            ],
        ),
        "## Per task",
        "",
        *_table(["Task", *names], [[f"`{t['task']}`", *(t[c] for c in names)] for t in x["per_task"]]),
    ]  # fmt: skip
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--records", required=True)
    parser.add_argument("--rerun", action="append", default=[], metavar="RECORDS")
    parser.add_argument(
        "--validity", action="append", default=[], help="default: the file beside each records file"
    )
    parser.add_argument("--out", required=True, help="Markdown; the numbers go beside it as .json")
    args = parser.parse_args(argv)

    path = Path(args.records)
    header = json.loads(path.with_name(f"{path.stem}_campaign.json").read_text(encoding="utf-8"))
    records = RecordStore(path).load()
    reruns = [r for f in args.rerun for r in RecordStore(Path(f)).load()]
    wanted = header.get("manifest")
    if any(
        (r.get("manifest") or {}).get(k) != (wanted or {}).get(k)
        for r in [*records, *reruns]
        for k in ("hash", "status")
    ):
        print("error: a record comes from another manifest than the campaign's", file=sys.stderr)
        return 2
    declared = load_declared(path)
    if (wanted or {}).get("status") == "frozen":
        waiting = open_attempts(header, [*records, *reruns], declared)
        if waiting:
            total = len(header["tasks"]) * len(header["conditions"])
            print(
                f"error: no tables before the run is done: {len(waiting)} of {total} attempts "
                "are neither scored nor declared incomplete",
                file=sys.stderr,
            )
            return 2
    files = [Path(f) for f in args.validity] or [
        found
        for f in (path, *map(Path, args.rerun))
        if (found := f.with_name(f"{f.stem}_repro_validity.json")).exists()
    ]
    validity: Optional[dict[str, Any]] = None
    if files:
        validity = {"attempts": {}}
        for f in files:
            validity["attempts"].update(json.loads(f.read_text(encoding="utf-8"))["attempts"])
    try:
        result = evaluate(header, records, validity, reruns=reruns, declared=declared)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.write_text(render(result), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} and {out.with_suffix('.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
