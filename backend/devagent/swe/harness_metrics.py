"""How an attempt spent its calls: per-call actions and two grading-time metrics (W3).

Shared by the campaign (computed when an attempt is graded, for every
condition) and ``scripts/analyse_budget.py`` (the W3 budget analysis):

- ``calls_before_first_gold_edit``: model calls made before the first call
  with an edit to a file the gold patch changes; ``None`` if there is none;
- ``edit_share``: the share of calls with at least one edit.

The gold patch's file list is used here only, after the attempt, at grading
time. It never reaches a prompt or a tool.

**Actions.** Each call's tool calls are known by name and order
(``calls[i].tool_calls``), so B1's and P's flat tool logs are assigned to calls
exactly; B0's actions are per assistant message. Structured tools map directly
(``view``/``view_symbol`` view, ``search``/``localise`` search, ``edit``/
``create`` edit, ``submit``/``abstain``/``handoff`` end a role or the attempt).
Shell commands (B0's bash, B1's and P's ``run``) are put in a category by
pattern, matched against the command with comment lines, heredoc bodies and
quoted text removed. The first matching category wins, in the order edit, test,
view, search, script, other. ``rm``, ``mv``, ``cp`` and ``git checkout``
count as edits because they change the working tree.
"""

from __future__ import annotations

import re
import shlex
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

__all__ = [
    "CATEGORIES",
    "attempt_actions",
    "classify_command",
    "command_files",
    "command_window",
    "first_call",
    "harness_metrics",
    "norm_path",
    "shell_skeleton",
]

CATEGORIES = ("edit", "test", "view", "search", "script", "other", "submit")

EDIT_PATTERN = re.compile(
    r"\bsed\s+(?:-\S*\s+)*-i|\bperl\s+(?:-\S*\s+)*-i|\btee\b|\bgit\s+(?:apply|checkout)\b|"
    r"\bpatch\s+-|\b(?:rm|mv|cp)\s|(?<![0-9&<>=-])>{1,2}\s*(?!&|/dev/null)[\w./-]+"
)
PY_WRITE_PATTERN = re.compile(r"\.write(?:_text)?\(|open\([^)]*['\"][wa]")
# A pager after a pipe (``find . | head``) filters output; it does not view a file.
VIEW_PATTERN = re.compile(r"(?:^|[;&(]\s*)(?:cat|head|tail|nl|less|more|sed\s+-n|awk)\b", re.M)
SEARCH_PATTERN = re.compile(
    r"(?:^|[;&|(]\s*)(?:grep|rg|ag|find|ls|tree|git\s+(?:grep|ls-files|log|show|diff|status))\b",
    re.M,
)
SCRIPT_PATTERN = re.compile(r"(?:^|[;&|(]\s*)(?:python3?|pip|poetry|uv)\b", re.M)
#: A test-runner command; the analysis script passes the W2 audit's stricter one.
DEFAULT_RUNNER = re.compile(r"\b(?:pytest|py\.test|tox|nox|unittest)\b")
_HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")
_SED_RANGE = re.compile(r"sed\s+-n\s+['\"]?(\d+)\s*,\s*(\d+)\s*p")
_HEAD = re.compile(r"\b(?:head|tail)\s+-n?\s*(\d+)")

_TOOL_CATEGORY = {
    "view": "view",
    "view_symbol": "view",
    "search": "search",
    "localise": "search",
    "edit": "edit",
    "create": "edit",
    "submit": "submit",
    "abstain": "submit",
    "handoff": "submit",
    "review": "submit",
    "done": "submit",
}

Runner = Callable[[str], Any]


def norm_path(path: str) -> str:
    path = path.strip().strip("'\"")
    for prefix in ("/testbed/", "./"):
        if path.startswith(prefix):
            path = path[len(prefix) :]
    return path


def shell_skeleton(command: str) -> str:
    """The command's shell structure: comment lines, heredoc bodies and quoted text removed."""
    out, marker = [], None
    for line in command.splitlines():
        if marker is not None:
            if line.strip() == marker:
                marker = None
            continue
        if line.lstrip().startswith("#"):
            continue
        match = _HEREDOC.search(line)
        if match:
            marker = match[1]
        out.append(line)
    return re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", "''", "\n".join(out))


def classify_command(command: str, runner_invocations: Optional[Runner] = None) -> str:
    """edit > test > view > search > script > other."""
    skeleton = shell_skeleton(command)
    if EDIT_PATTERN.search(skeleton) or (
        SCRIPT_PATTERN.search(skeleton) and PY_WRITE_PATTERN.search(command)
    ):
        return "edit"
    is_test = (
        runner_invocations(command)
        if runner_invocations is not None
        else DEFAULT_RUNNER.search(skeleton)
    )
    if is_test:
        return "test"
    if VIEW_PATTERN.search(skeleton):
        return "view"
    if SEARCH_PATTERN.search(skeleton):
        return "search"
    if SCRIPT_PATTERN.search(skeleton):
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
    match = _SED_RANGE.search(command)
    if match:
        return int(match[2]) - int(match[1]) + 1
    match = _HEAD.search(command)
    if match:
        return int(match[1])
    return None


def _shell_action(command: str, runner: Optional[Runner], tool: str) -> dict[str, Any]:
    category = classify_command(command, runner)
    if "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT" in command:
        category = "submit"
    return {
        "tool": tool,
        "category": category,
        "command": command,
        "files": command_files(command),
        "window": command_window(command) if category == "view" else None,
    }


def _tool_action(
    tool: str, args: Mapping[str, Any], runner: Optional[Runner], view_max: int
) -> dict[str, Any]:
    if tool == "run":
        return _shell_action(args.get("command") or "", runner, "run")
    action: dict[str, Any] = {
        "tool": tool,
        "category": _TOOL_CATEGORY.get(tool, "other"),
        "files": [],
        "window": None,
    }
    if "path" in args and tool in ("view", "view_symbol", "edit", "create"):
        action["files"] = [norm_path(args.get("path") or "")]
    if tool == "view":
        start = int(args.get("start_line") or 1)
        end = args.get("end_line")
        asked = (int(end) - start + 1) if end else view_max
        action["window"] = max(1, min(asked, view_max))
        action["open_ended"] = end is None
    return action


def _as_dict(state: Any) -> Mapping[str, Any]:
    return state.model_dump(mode="json") if hasattr(state, "model_dump") else state


def attempt_actions(
    condition: str, state: Any, runner: Optional[Runner] = None, view_max: int = 400
) -> list[list[dict[str, Any]]]:
    """The actions of each model call, in call order."""
    state = _as_dict(state)
    if condition == "B0":
        per_call = []
        for message in state.get("messages", []):
            if message.get("role") != "assistant":
                continue
            per_call.append(
                [
                    _shell_action(a.get("command") or "", runner, "bash")
                    for a in (message.get("extra") or {}).get("actions", [])
                ]
            )
        return per_call
    if "tool_call_index" in state:
        # P: a role's handoff ends its step with calls of the same turn unrun, and
        # later roles go on, so each tool record names the call that ran it.
        by_call: list[list[dict[str, Any]]] = [[] for _ in state.get("calls", [])]
        for record, index in zip(state.get("tools", []), state["tool_call_index"]):
            by_call[index].append(
                _tool_action(record["tool"], record.get("arguments") or {}, runner, view_max)
            )
        return by_call
    tools = iter(state.get("tools", []))
    per_call = []
    for call in state.get("calls", []):
        mine = []
        for _ in call.get("tool_calls") or []:
            record = next(tools, None)
            if record is None:
                break
            mine.append(
                _tool_action(record["tool"], record.get("arguments") or {}, runner, view_max)
            )
        per_call.append(mine)
    return per_call


def first_call(per_call: Sequence[Sequence[Mapping[str, Any]]], test) -> Optional[int]:
    """Calls made before the first call with an action satisfying ``test``; None if none."""
    for index, actions in enumerate(per_call):
        if any(test(a) for a in actions):
            return index
    return None


def harness_metrics(condition: str, state: Any, gold_files: Iterable[str]) -> dict[str, Any]:
    """The two grading-time metrics, for any condition's final state."""
    gold = set(gold_files)
    per_call = attempt_actions(condition, state)
    calls = len(per_call)
    edit_calls = sum(1 for actions in per_call if any(a["category"] == "edit" for a in actions))
    return {
        "calls": calls,
        "edit_calls": edit_calls,
        "edit_share": round(edit_calls / calls, 4) if calls else None,
        "calls_before_first_gold_edit": first_call(
            per_call, lambda a: a["category"] == "edit" and bool(gold & set(a["files"]))
        ),
        "gold_files": sorted(gold),
    }
