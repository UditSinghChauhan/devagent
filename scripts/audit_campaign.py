"""Audit the agents' tool use in a finished SWE campaign, with no model calls.

For every scored attempt (``superseded`` records are left out) it reads the
run record, the attempt's final state from the campaign cache and the task's
FAIL_TO_PASS list from the verified dataset copy, and reports per condition:

- **tool errors**: B1 tool calls the harness refused or could not run
  (``ok: false``); B0 observations carrying an ``<exception>`` (a timeout or a
  failed execution) plus format errors (a model turn with no valid action);
- **truncated output**: B1 results cut by the harness (``truncated``); B0
  observations over mini-swe-agent's 10,000-character limit (its
  "output of your last command was too long" warning);
- **test runs**: whether the attempt ever invoked a test runner (``pytest``,
  ``py.test``, ``python -m pytest|unittest``, ``tox``, ``nox`` at command
  position, so ``import pytest`` in a heredoc does not count), whether a run
  named a FAIL_TO_PASS file or test, and whether it ran a whole suite (no
  path or selector). FAIL_TO_PASS tests that the hidden test patch adds do not
  exist at the base commit; they are counted per task, since no agent could
  have run them.

Usage (offline; the dataset copy comes from scripts/snapshot_dataset.py)::

    python scripts/audit_campaign.py --name w2-dev --records experiments/w2/dev_records.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.config import get_settings  # noqa: E402
from devagent.swe.dataset_copy import (  # noqa: E402
    DatasetCopyError,
    open_dataset_copy,
    read_dataset_copy,
)
from devagent.swe.tasks import DATASET_NAME, DATASET_REVISION, tasks_from_splits  # noqa: E402
from devagent.utils.jsonl import json_lines  # noqa: E402

#: A test runner at command position: the start of a line or after a shell
#: separator, past any ``VAR=value``, ``timeout N`` or path prefix.
RUNNER = re.compile(
    r"(?:^|[;&|(\n]|\$\()\s*(?:\w+=\S*\s+)*(?:timeout\s+\S+\s+)?"
    r"(?:\S*/)?(?P<runner>pytest|py\.test|tox|nox|python[\d.]*\s+-m\s+(?:pytest|unittest))"
    r"(?![\w.])(?P<args>[^;&|\n]*)",
    re.MULTILINE,
)
TOO_LONG = "The output of your last command was too long"
_RETURNCODE = re.compile(r"<returncode>(-?\d+)</returncode>")


def runner_invocations(command: str) -> list[tuple[str, str]]:
    """``(runner, arguments)`` for every test runner the command invokes."""
    return [(m["runner"], m["args"].strip()) for m in RUNNER.finditer(command or "")]


def is_whole_suite(args: str) -> bool:
    """A run with no path, node id or ``-k`` selector runs every collected test."""
    try:
        tokens = shlex.split(args)
    except ValueError:
        tokens = args.split()
    for i, token in enumerate(tokens):
        if token == "-k" or token.startswith("-k=") or (i and tokens[i - 1] == "-k"):
            return False
        if not token.startswith("-") and ("/" in token or ".py" in token or "::" in token):
            return False
    return True


def f2p_targets(fail_to_pass: Iterable[str]) -> tuple[set[str], set[str]]:
    """The FAIL_TO_PASS files and bare test names (parameters stripped)."""
    files, names = set(), set()
    for test in fail_to_pass:
        if "::" in test:
            files.add(test.split("::")[0])
        names.add(re.sub(r"\[.*$", "", test.split("::")[-1]).strip())
    return files, {n for n in names if n}


def names_added_by(test_patch: str, names: Iterable[str]) -> set[str]:
    """Test names the test patch defines on added lines: absent at the base commit."""
    added = "\n".join(line[1:] for line in test_patch.splitlines() if line.startswith("+"))
    return {
        n for n in names if re.search(rf"^\s*(?:async\s+)?def\s+{re.escape(n)}\s*\(", added, re.M)
    }


def names_f2p(command: str, files: set[str], names: set[str]) -> bool:
    for path in files:
        if path in command or PurePosixPath(path).name in command:
            return True
    return any(re.search(rf"\b{re.escape(n)}\b", command) for n in names)


def b1_actions(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "tool": t["tool"],
            "command": t["arguments"].get("command") if t["tool"] == "run" else None,
            "error": not t["ok"],
            "truncated": bool(t["truncated"]),
            "nonzero": t["exit_code"] not in (0, None),
        }
        for t in state["tools"]
    ]


def b0_actions(state: dict[str, Any]) -> list[dict[str, Any]]:
    actions, pending = [], []
    for message in state["messages"]:
        content = message.get("content")
        if message.get("role") == "assistant":
            pending = [a["command"] for a in (message.get("extra") or {}).get("actions", [])]
            continue
        if not isinstance(content, str):
            continue
        code = _RETURNCODE.search(content)
        if code is None:
            continue
        actions.append(
            {
                "tool": "bash",
                "command": pending.pop(0) if pending else None,
                "error": "<exception>" in content,
                "truncated": TOO_LONG in content,
                "nonzero": int(code.group(1)) != 0,
            }
        )
    return actions


def audit_attempt(record: dict[str, Any], state: dict[str, Any], task) -> dict[str, Any]:
    b1 = record["condition"] == "B1"
    actions = b1_actions(state) if b1 else b0_actions(state)
    format_errors = 0 if b1 else int(state.get("format_errors") or 0)
    files, names = f2p_targets(task.evaluation.FAIL_TO_PASS)
    new = names_added_by(task.evaluation.test_patch, names)
    runs = [
        (action["command"], runner, args)
        for action in actions
        if action["command"]
        for runner, args in runner_invocations(action["command"])
    ]
    return {
        "attempt_id": record["attempt_id"],
        "task_id": record["task_id"],
        "condition": record["condition"],
        "outcome": record["outcome"],
        "cap_hit": record["cap_hit"],
        "actions": len(actions),
        "tool_errors": sum(a["error"] for a in actions) + format_errors,
        "format_errors": format_errors,
        "truncated": sum(a["truncated"] for a in actions),
        "truncated_by_tool": dict(Counter(a["tool"] for a in actions if a["truncated"])),
        "nonzero_exits": sum(a["nonzero"] for a in actions),
        "test_runs": len(runs),
        "ran_tests": bool(runs),
        "ran_whole_suite": any(is_whole_suite(args) for _, _, args in runs),
        "ran_f2p_file_or_test": any(names_f2p(cmd, files, names) for cmd, _, _ in runs),
        "f2p_tests": len(task.evaluation.FAIL_TO_PASS),
        "f2p_files": sorted(files),
        "f2p_names_added_by_test_patch": len(new),
        "f2p_names": len(names),
    }


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for condition in sorted({r["condition"] for r in rows}):
        mine = [r for r in rows if r["condition"] == condition]
        actions = sum(r["actions"] for r in mine)
        turns = actions + sum(r["format_errors"] for r in mine)
        errors = sum(r["tool_errors"] for r in mine)
        truncated = sum(r["truncated"] for r in mine)
        by_tool: Counter = Counter()
        for r in mine:
            by_tool.update(r["truncated_by_tool"])
        out[condition] = {
            "attempts": len(mine),
            "actions": actions,
            "tool_errors": errors,
            "tool_error_rate": round(errors / turns, 4) if turns else None,
            "truncated": truncated,
            "truncated_rate": round(truncated / actions, 4) if actions else None,
            "truncated_by_tool": dict(sorted(by_tool.items())),
            "nonzero_exits": sum(r["nonzero_exits"] for r in mine),
            "attempts_that_ran_tests": sum(r["ran_tests"] for r in mine),
            "attempts_that_ran_a_whole_suite": sum(r["ran_whole_suite"] for r in mine),
            "attempts_that_ran_an_f2p_file_or_test": sum(r["ran_f2p_file_or_test"] for r in mine),
        }
    return out


def load_records(path: Path) -> list[dict[str, Any]]:
    lines = json_lines(path.read_text(encoding="utf-8"))
    return [r for r in map(json.loads, lines) if not r["superseded"]]


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True, help="campaign name (cache directory)")
    parser.add_argument("--records", required=True, type=Path)
    parser.add_argument("--out", type=Path, help="default: <records stem>_audit.json")
    parser.add_argument("--dataset-dir", type=Path, help="default: <state_dir>/datasets")
    parser.add_argument("--final-dir", type=Path, help="default: the campaign cache's final/")
    args = parser.parse_args(argv)

    # Settings only for default paths: the audit needs no key.
    final = args.final_dir or get_settings().cache_dir / "campaigns" / args.name / "final"
    try:
        copy = open_dataset_copy(
            args.dataset_dir or get_settings().state_dir / "datasets",
            dataset=DATASET_NAME,
            revision=DATASET_REVISION,
        )
    except DatasetCopyError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    records = load_records(args.records)
    wanted = {r["task_id"] for r in records}
    rows = {
        s: [r for r in v if r["instance_id"] in wanted] for s, v in read_dataset_copy(copy).items()
    }
    tasks = {t.instance_id: t for t in tasks_from_splits(rows)}

    audited = []
    for record in sorted(records, key=lambda r: (r["condition"], r["task_id"])):
        state_file = final / f"{record['attempt_id']}.json"
        if not state_file.exists():
            print(f"error: no final state for {record['attempt_id']} in {final}", file=sys.stderr)
            return 2
        state = json.loads(state_file.read_text(encoding="utf-8"))["state"]
        audited.append(audit_attempt(record, state, tasks[record["task_id"]]))

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "records": args.records.as_posix(),
        "dataset": copy.describe(),
        "model_calls": 0,
        "definitions": {
            "tool_error": "B1: tool result ok=false; B0: <exception> observation or format error",
            "truncated": "B1: harness truncation flag; B0: output over 10,000 characters",
            "test_run": RUNNER.pattern,
        },
        "by_condition": summarise(audited),
        "attempts": audited,
    }
    out = args.out or args.records.with_name(
        f"{args.records.stem.removesuffix('_records')}_audit.json"
    )
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["by_condition"], indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
