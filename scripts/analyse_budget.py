#!/usr/bin/env python3
"""Where the 60-call budget goes: a per-attempt analysis with no model call (W3).

    python scripts/analyse_budget.py

Reads the scored attempts of the W3 probe (B1 on gemini-3.5-flash-lite) and of
W2's development run (B0 and B1 on gemini-3.1-flash-lite), each with its final
state in the campaign cache (``.cache/devagent/campaigns/<name>/final``), and
writes ``experiments/w3/budget_analysis.json`` and ``.md``.

Per attempt: actions and calls by category, calls before the first edit, calls
before the first view of a file the gold patch changes, repeated views of a
file, view-window sizes, test runs, and input tokens per call (context growth).

The gold patch is read from the pinned local dataset copy for these
development tasks only, to locate the files a fix touches. It is used for this
analysis and never reaches a prompt or a tool.

Actions per call and their categories come from :mod:`devagent.swe.harness_metrics`
(shared with the campaign's grading-time metrics); the patterns are copied into
the output. Test runs use the W2 audit's runner pattern. A call is counted
once, by its highest-ranked action.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.harness_metrics import (  # noqa: E402
    CATEGORIES,
    EDIT_PATTERN,
    PY_WRITE_PATTERN,
    SCRIPT_PATTERN,
    SEARCH_PATTERN,
    VIEW_PATTERN,
    attempt_actions,
    classify_command,
    command_files,
    command_window,
    first_call,
    shell_skeleton,
)
from devagent.swe.patch import changed_paths  # noqa: E402
from devagent.swe.tools import VIEW_MAX_LINES  # noqa: E402
from devagent.utils.jsonl import json_lines  # noqa: E402

#: Re-exported: the analysis's categories are the shared module's.
__all__ = ["classify_command", "command_files", "command_window", "shell_skeleton"]

CAMPAIGNS = {
    "w3-probe": ROOT / "experiments" / "w3" / "probe_records.jsonl",
    "w2-dev": ROOT / "experiments" / "w2" / "dev_records.jsonl",
}
OUT = ROOT / "experiments" / "w3" / "budget_analysis.json"


def _audit():
    spec = importlib.util.spec_from_file_location(
        "devagent_audit_campaign_budget", ROOT / "scripts" / "audit_campaign.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_first = first_call


def _median(values: Iterable[float]) -> Optional[float]:
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 1) if values else None


def analyse_attempt(
    record: dict[str, Any], state: dict[str, Any], gold_files: Sequence[str], runner_invocations
) -> dict[str, Any]:
    per_call = attempt_actions(record["condition"], state, runner_invocations, VIEW_MAX_LINES)
    actions = [a for call in per_call for a in call]
    gold = set(gold_files)
    views = [f for a in actions if a["category"] == "view" for f in a["files"] if f]
    windows = [a["window"] for a in actions if a["category"] == "view"]
    tokens = [c["input_tokens"] for c in state["calls"] if c.get("input_tokens") is not None]
    calls_by_category = {c: 0 for c in CATEGORIES}
    for call in per_call:
        cats = [a["category"] for a in call]
        key = next((c for c in CATEGORIES if c in cats), "other") if cats else "no_tool"
        calls_by_category[key] = calls_by_category.get(key, 0) + 1
    first_edit = _first(per_call, lambda a: a["category"] == "edit")
    return {
        "attempt_id": record["attempt_id"],
        "task_id": record["task_id"],
        "condition": record["condition"],
        "model": record["model"]["id"],
        "outcome": record["outcome"],
        "cap_hit": record.get("cap_hit"),
        "resolved": bool(((record.get("grading") or {}).get("official") or {}).get("resolved")),
        "calls": len(state["calls"]),
        "actions": len(actions),
        "actions_by_category": {c: sum(a["category"] == c for a in actions) for c in CATEGORIES},
        "calls_by_category": calls_by_category,
        "calls_before_first_edit": first_edit,
        "calls_before_first_gold_view": _first(
            per_call, lambda a: a["category"] == "view" and gold & set(a["files"])
        ),
        "calls_before_first_gold_mention": _first(
            per_call,
            lambda a: (
                bool(gold & set(a["files"])) or any(g in (a.get("command") or "") for g in gold)
            ),
        ),
        "calls_before_first_gold_edit": _first(
            per_call, lambda a: a["category"] == "edit" and gold & set(a["files"])
        ),
        "gold_files": sorted(gold),
        "edited_a_gold_file": any(
            a["category"] == "edit" and gold & set(a["files"]) for a in actions
        ),
        "views": len(views),
        "distinct_files_viewed": len(set(views)),
        "repeated_views": len(views) - len(set(views)),
        "max_views_of_one_file": max((views.count(f) for f in set(views)), default=0),
        "view_windows": {
            "bounded": len([w for w in windows if w is not None]),
            "unbounded": len([w for w in windows if w is None]),
            "whole_page": sum(
                bool(a.get("open_ended")) for a in actions if a["category"] == "view"
            ),
            "at_most_30_lines": len([w for w in windows if w is not None and w <= 30]),
            "median_lines": _median(windows),
            "max_lines": max((w for w in windows if w is not None), default=None),
        },
        "test_runs": sum(a["category"] == "test" for a in actions),
        "input_tokens": {
            "first": tokens[0] if tokens else None,
            "at_call_30": tokens[29] if len(tokens) >= 30 else None,
            "last": tokens[-1] if tokens else None,
            "growth_per_call": round((tokens[-1] - tokens[0]) / (len(tokens) - 1))
            if len(tokens) > 1
            else None,
            "total": sum(tokens),
        },
    }


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out = {}
    for key in sorted({(r["condition"], r["model"]) for r in rows}):
        mine = [r for r in rows if (r["condition"], r["model"]) == key]
        never_edited = [r for r in mine if r["calls_before_first_edit"] is None]
        out[f"{key[0]} {key[1]}"] = {
            "attempts": len(mine),
            "resolved": sum(r["resolved"] for r in mine),
            "ended_at_call_cap": sum(r["cap_hit"] == "calls" for r in mine),
            "median_calls_before_first_edit": _median(r["calls_before_first_edit"] for r in mine),
            "attempts_that_never_edited": len(never_edited),
            "median_calls_before_first_gold_view": _median(
                r["calls_before_first_gold_view"] for r in mine
            ),
            "attempts_that_never_viewed_a_gold_file": sum(
                r["calls_before_first_gold_view"] is None for r in mine
            ),
            "attempts_that_edited_a_gold_file": sum(r["edited_a_gold_file"] for r in mine),
            "median_calls_before_first_gold_edit": _median(
                r["calls_before_first_gold_edit"] for r in mine
            ),
            "share_of_calls": {
                c: round(
                    sum(r["calls_by_category"].get(c, 0) for r in mine)
                    / max(1, sum(r["calls"] for r in mine)),
                    3,
                )
                for c in (*CATEGORIES, "no_tool")
            },  # fmt: skip
            "median_repeated_views": _median(r["repeated_views"] for r in mine),
            "median_view_window_lines": _median(r["view_windows"]["median_lines"] for r in mine),
            "attempts_with_test_runs": sum(r["test_runs"] > 0 for r in mine),
            "median_input_tokens_first_call": _median(r["input_tokens"]["first"] for r in mine),
            "median_input_tokens_at_call_30": _median(
                r["input_tokens"]["at_call_30"] for r in mine
            ),
            "median_input_tokens_last_call": _median(r["input_tokens"]["last"] for r in mine),
            "median_growth_per_call": _median(r["input_tokens"]["growth_per_call"] for r in mine),
        }
    return out


def _dash(value: Any) -> str:
    return "never" if value is None else str(value)


def render(report: dict[str, Any]) -> str:
    groups = report["by_group"]
    names = list(groups)
    rows = [
        ("Attempts", "attempts"), ("Resolved", "resolved"), ("Ended at the call cap", "ended_at_call_cap"),
        ("Median calls before first edit (any file; editors only)", "median_calls_before_first_edit"),
        ("Attempts that never edited", "attempts_that_never_edited"),
        ("Median calls before first view of a gold file (viewers only)", "median_calls_before_first_gold_view"),
        ("Attempts that never viewed a gold file", "attempts_that_never_viewed_a_gold_file"),
        ("Attempts that edited a gold file", "attempts_that_edited_a_gold_file"),
        ("Median calls before first gold-file edit (editors only)", "median_calls_before_first_gold_edit"),
        ("Median repeated views (per attempt)", "median_repeated_views"),
        ("Median view window (lines)", "median_view_window_lines"),
        ("Attempts with a test run", "attempts_with_test_runs"),
        ("Median input tokens, first call", "median_input_tokens_first_call"),
        ("Median input tokens, call 30", "median_input_tokens_at_call_30"),
        ("Median input tokens, last call", "median_input_tokens_last_call"),
        ("Median growth per call (tokens)", "median_growth_per_call"),
    ]  # fmt: skip
    lines = [
        "# Budget-exhaustion analysis (development tasks; 0 model calls)",
        "",
        f"Generated {report['generated_at']}. Sources: "
        + ", ".join(f"`{p}`" for p in report["sources"].values())
        + ". The gold patch is used only to locate the files a fix touches; it never reaches "
        "a prompt or a tool. Definitions are in `budget_analysis.json`.",
        "",
        "| | " + " | ".join(names) + " |",
        "|---|" + "---|" * len(names),
    ]
    for label, key in rows:
        lines.append(f"| {label} | " + " | ".join(_dash(groups[n][key]) for n in names) + " |")
    lines += ["", "Share of calls, by the call's main action:", "",
              "| | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]  # fmt: skip
    for c in (*CATEGORIES, "no_tool"):
        lines.append(
            f"| {c} | " + " | ".join(f"{groups[n]['share_of_calls'][c]:.0%}" for n in names) + " |"
        )
    lines += [
        "",
        "## Per attempt",
        "",
        "| Attempt | Model | Outcome | Calls | Before 1st edit | Before 1st gold view | "
        "Before 1st gold edit | Repeated views | Tests | Tokens first → last |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report["attempts"]:
        t = r["input_tokens"]
        lines.append(
            f"| `{r['task_id']}` {r['condition']} | {r['model'].replace('gemini-', '')} | "
            f"{r['outcome']}{' (' + r['cap_hit'] + ')' if r['cap_hit'] else ''} | {r['calls']} | "
            f"{_dash(r['calls_before_first_edit'])} | {_dash(r['calls_before_first_gold_view'])} | "
            f"{_dash(r['calls_before_first_gold_edit'])} | {r['repeated_views']} | "
            f"{r['test_runs']} | {t['first']:,} → {t['last']:,} |"
        )
    return "\n".join(lines) + "\n"


def gold_files_for(task_ids: Iterable[str], dataset_dir: Optional[Path]) -> dict[str, list[str]]:
    from devagent.swe.dataset_copy import open_dataset_copy, read_dataset_copy
    from devagent.swe.tasks import tasks_from_splits

    if dataset_dir is None:  # pragma: no cover - the developer's settings
        from devagent.config import get_settings

        dataset_dir = get_settings().state_dir / "datasets"
    wanted = set(task_ids)
    rows = read_dataset_copy(open_dataset_copy(dataset_dir))
    rows = {s: [r for r in items if r["instance_id"] in wanted] for s, items in rows.items()}
    return {t.instance_id: changed_paths(t.evaluation.patch) for t in tasks_from_splits(rows)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--cache-dir", default=str(ROOT / ".cache" / "devagent" / "campaigns"))
    parser.add_argument("--dataset-dir", type=Path)
    args = parser.parse_args(argv)
    runner_invocations = _audit().runner_invocations

    pairs = []
    for name, path in CAMPAIGNS.items():
        for line in json_lines(path.read_text(encoding="utf-8")):
            record = json.loads(line)
            if record.get("superseded") or not record.get("outcome"):
                continue
            final = Path(args.cache_dir) / name / "final" / f"{record['attempt_id']}.json"
            pairs.append((record, json.loads(final.read_text(encoding="utf-8"))["state"]))
    gold = gold_files_for({r["task_id"] for r, _ in pairs}, args.dataset_dir)
    rows = [analyse_attempt(r, s, gold[r["task_id"]], runner_invocations) for r, s in pairs]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_calls": 0,
        "sources": {
            k: (v.relative_to(ROOT) if v.is_relative_to(ROOT) else v).as_posix()
            for k, v in CAMPAIGNS.items()
        },
        "definitions": {
            "categories": "edit > test > view > search > script > other; B1 tools map directly "
            "(view, search, edit/create, submit/abstain); B0 bash and B1 run commands by pattern "
            "on the command with comments, heredoc bodies and quoted text removed",
            "edit_pattern": EDIT_PATTERN.pattern,
            "python_write_pattern": PY_WRITE_PATTERN.pattern,
            "script_pattern": SCRIPT_PATTERN.pattern,
            "view_pattern": VIEW_PATTERN.pattern,
            "search_pattern": SEARCH_PATTERN.pattern,
            "test_pattern": "the W2 audit's runner pattern (scripts/audit_campaign.py)",
            "calls_before_first_X": "number of calls made before the first call containing X; "
            "null if never",
            "gold_view": "a view action (B1 view, or a cat/head/sed -n/... command) naming a file "
            "the gold patch changes",
            "gold_mention": "any action whose arguments or command name a gold file",
            "view_window": "lines asked for: B1 view end_line-start_line+1 clamped to the "
            f"tool's {VIEW_MAX_LINES}-line page (no end_line asks for a whole page, counted "
            "as whole_page); shell sed -n a,bp or head/tail -n N; unbounded for cat and the like",
            "calls_by_category": "each call counted once, by its highest-ranked action",
        },
        "by_group": summarise(rows),
        "attempts": rows,
    }
    out = Path(args.out)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(render(report), encoding="utf-8")
    print(json.dumps(report["by_group"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
