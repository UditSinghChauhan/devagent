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

Each call's tool calls are known by name and order (``calls[i].tool_calls``), so
B1's flat tool log and B0's per-message actions are assigned to calls exactly.
B0's bash commands, and B1's ``run`` commands, are put in a category by the
patterns below (documented in the output), matched against the command with
comment lines, heredoc bodies and quoted text removed; the first matching
category wins in the order edit, test, view, search, script (``python -c``
probes, reproduction scripts, installs), other. ``rm``/``git checkout`` count as
edits: they change the working tree. A call is counted once, by its
highest-ranked action.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shlex
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.patch import changed_paths  # noqa: E402
from devagent.swe.tools import VIEW_MAX_LINES  # noqa: E402

CAMPAIGNS = {
    "w3-probe": ROOT / "experiments" / "w3" / "probe_records.jsonl",
    "w2-dev": ROOT / "experiments" / "w2" / "dev_records.jsonl",
}
OUT = ROOT / "experiments" / "w3" / "budget_analysis.json"
CATEGORIES = ("edit", "test", "view", "search", "script", "other", "submit")

_EDIT = re.compile(
    r"\bsed\s+(?:-\S*\s+)*-i|\bperl\s+(?:-\S*\s+)*-i|\btee\b|\bgit\s+(?:apply|checkout)\b|"
    r"\bpatch\s+-|\b(?:rm|mv|cp)\s|(?<![0-9&<>=-])>{1,2}\s*(?!&|/dev/null)[\w./-]+"
)
_PY_WRITE = re.compile(r"\.write(?:_text)?\(|open\([^)]*['\"][wa]")
# A pager after a pipe (``find . | head``) filters output; it does not view a file.
_VIEW = re.compile(r"(?:^|[;&(]\s*)(?:cat|head|tail|nl|less|more|sed\s+-n|awk)\b", re.M)
_SEARCH = re.compile(
    r"(?:^|[;&|(]\s*)(?:grep|rg|ag|find|ls|tree|git\s+(?:grep|ls-files|log|show|diff|status))\b",
    re.M,
)
_SCRIPT = re.compile(r"(?:^|[;&|(]\s*)(?:python3?|pip|poetry|uv)\b", re.M)
_HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")
_SED_RANGE = re.compile(r"sed\s+-n\s+['\"]?(\d+)\s*,\s*(\d+)\s*p")
_HEAD = re.compile(r"\b(?:head|tail)\s+-n?\s*(\d+)")


def _audit():
    spec = importlib.util.spec_from_file_location(
        "devagent_audit_campaign_budget", ROOT / "scripts" / "audit_campaign.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def norm_path(path: str) -> str:
    path = path.strip().strip("'\"")
    for prefix in ("/testbed/", "./"):
        if path.startswith(prefix):
            path = path[len(prefix) :]
    return path


def shell_skeleton(command: str) -> str:
    """The command's shell structure: comment lines, heredoc bodies and quoted text removed."""
    lines, out, marker = command.splitlines(), [], None
    for line in lines:
        if marker is not None:
            if line.strip() == marker:
                marker = None
            continue
        if line.lstrip().startswith("#"):
            continue
        if m := _HEREDOC.search(line):
            marker = m[1]
        out.append(line)
    text = "\n".join(out)
    return re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", "''", text)


def classify_command(command: str, runner_invocations) -> str:
    """edit > test > view > search > script > other (see the module docstring)."""
    skeleton = shell_skeleton(command)
    if _EDIT.search(skeleton) or (_SCRIPT.search(skeleton) and _PY_WRITE.search(command)):
        return "edit"
    if runner_invocations(command):
        return "test"
    if _VIEW.search(skeleton):
        return "view"
    if _SEARCH.search(skeleton):
        return "search"
    if _SCRIPT.search(skeleton):
        return "script"
    return "other"


def command_files(command: str) -> list[str]:
    """Path-like arguments of a shell command (``a/b.py``, ``/testbed/x.py``)."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()
    return [norm_path(t) for t in tokens if "/" in t or re.search(r"\.\w{1,5}$", t)]


def command_window(command: str) -> Optional[int]:
    """Lines a shell read asks for: ``sed -n a,bp``, ``head/tail -n N``; None if unbounded."""
    if m := _SED_RANGE.search(command):
        return int(m[2]) - int(m[1]) + 1
    if m := _HEAD.search(command):
        return int(m[1])
    return None


def b1_actions(state: dict[str, Any], runner_invocations) -> list[dict[str, Any]]:
    out = []
    for t in state["tools"]:
        args, tool = t.get("arguments") or {}, t["tool"]
        action: dict[str, Any] = {"tool": tool, "files": [], "window": None}
        if tool == "view":
            action["category"] = "view"
            action["files"] = [norm_path(args.get("path", ""))]
            start = int(args.get("start_line") or 1)
            end = args.get("end_line")
            # Lines asked for, as the tool clamps them; no end_line asks for a whole page.
            asked = (int(end) - start + 1) if end else VIEW_MAX_LINES
            action["window"] = max(1, min(asked, VIEW_MAX_LINES))
            action["open_ended"] = end is None
        elif tool in ("edit", "create"):
            action["category"], action["files"] = "edit", [norm_path(args.get("path", ""))]
        elif tool == "search":
            action["category"] = "search"
        elif tool in ("submit", "abstain"):
            action["category"] = "submit"
        else:
            command = args.get("command") or ""
            action["category"] = classify_command(command, runner_invocations)
            action["command"] = command
            action["files"] = command_files(command)
            if action["category"] == "view":
                action["window"] = command_window(command)
        out.append(action)
    return out


def b0_actions_by_call(state: dict[str, Any], runner_invocations) -> list[list[dict[str, Any]]]:
    per_call = []
    for message in state["messages"]:
        if message.get("role") != "assistant":
            continue
        actions = []
        for a in (message.get("extra") or {}).get("actions", []):
            command = a.get("command") or ""
            category = classify_command(command, runner_invocations)
            if "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT" in command:
                category = "submit"
            actions.append(
                {
                    "tool": "bash",
                    "category": category,
                    "command": command,
                    "files": command_files(command),
                    "window": command_window(command) if category == "view" else None,
                }
            )
        per_call.append(actions)
    return per_call


def assign_b1(state: dict[str, Any], actions: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Give each call the tool results it produced, in order."""
    it, per_call = iter(actions), []
    for call in state["calls"]:
        mine = []
        for _ in call.get("tool_calls") or []:
            nxt = next(it, None)
            if nxt is None:
                break
            mine.append(nxt)
        per_call.append(mine)
    return per_call


def _first(per_call: list[list[dict[str, Any]]], test) -> Optional[int]:
    """Calls made before the first call with an action satisfying ``test``."""
    for index, actions in enumerate(per_call):
        if any(test(a) for a in actions):
            return index
    return None


def _median(values: Iterable[float]) -> Optional[float]:
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 1) if values else None


def analyse_attempt(
    record: dict[str, Any], state: dict[str, Any], gold_files: Sequence[str], runner_invocations
) -> dict[str, Any]:
    if record["condition"] == "B1":
        per_call = assign_b1(state, b1_actions(state, runner_invocations))
    else:
        per_call = b0_actions_by_call(state, runner_invocations)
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
        for line in path.read_text(encoding="utf-8").splitlines():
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
            "edit_pattern": _EDIT.pattern,
            "python_write_pattern": _PY_WRITE.pattern,
            "script_pattern": _SCRIPT.pattern,
            "view_pattern": _VIEW.pattern,
            "search_pattern": _SEARCH.pattern,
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
