#!/usr/bin/env python3
"""Export a committed records file for the replay viewer (no model calls).

    python scripts/export_viewer.py --records experiments/w3/p_v3_check_records.jsonl \\
        --dataset-dir state/devagent/datasets

Writes ``index.json`` and one ``attempts/<attempt_id>.json`` per final attempt to
``experiments/<week>/viewer/``. The schema is in ``docs/plan/VIEWER.md``.

- **Only committed data.** The records are read from the last commit that changed them or
  a file beside them that the export depends on. Every output names the file, its sha256
  and that commit, so the same records always give the same bytes.
- **The issue's text** is not in the records. It comes from the local copy of the pinned
  dataset (``scripts/snapshot_dataset.py``), which must be the one the records name.
- **An allowlist.** Every field is copied by name. A host path in one of our own fields, a
  request ID, or the folder these records were made in stops the export. Another host path in
  text the agent wrote (``ls /home/dev``) can be innocent: such hits are listed, and the export
  goes on only with ``--allow-agent-paths``. The issue is public text and is not checked.
- **Whether P's test was right** comes from ``<stem>_repro_validity.json``, if it is there.
- **Outcomes** are the pre-registration's (section 5), from :mod:`devagent.swe.metrics`:
  an attempt that ended on a cap is never "resolved".
- **No early looks.** Records of a frozen manifest are refused until every attempt is scored
  or declared incomplete. So are campaigns with re-runs after a fault: which record counts
  is then the re-run plan's rule, and this script does not apply it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Iterator, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.dataset_copy import DatasetCopyError, open_dataset_copy  # noqa: E402
from devagent.swe.evaluation import in_main_rate, open_attempts  # noqa: E402
from devagent.swe.incomplete import incomplete_path  # noqa: E402
from devagent.swe.metrics import (  # noqa: E402
    capped_would_resolve,
    resolved,
    scored,
    wrong_submission,
)
from devagent.swe.rerun import plan_path, rerun_records  # noqa: E402
from devagent.utils.hashing import content_hash  # noqa: E402
from devagent.utils.jsonl import json_lines  # noqa: E402

INDEX_SCHEMA = "devagent.viewer.index/v1"
ATTEMPT_SCHEMA = "devagent.viewer.attempt/v1"
LABELS = {
    "development": "Development run, not a result",
    "evaluation": "Evaluation run",
}
#: The arguments shown for each tool. A tool that is not here (the model made it up) keeps
#: its name and error only.
TOOL_ARGUMENTS = {
    "abstain": ("reason",),
    "bash": ("command",),
    "create": ("path", "content"),
    "done": (),
    "edit": ("path", "old", "new"),
    "handoff": ("summary", "spans", "path"),
    "localise": (),
    "review": ("verdict", "reason", "revised_test"),
    "run": ("command",),
    "search": ("pattern", "path"),
    "submit": (),
    "view": ("path", "start_line", "end_line"),
    "view_symbol": ("path", "symbol"),
}
ATTEMPT_ID = re.compile(r"[A-Za-z0-9][\w.-]*")
TASK_ID = re.compile(r"(?P<owner>.+?)__(?P<name>.+)-(?P<number>\d+)(?:_interface)?")
#: Container paths (``/testbed``, ``/opt/conda``) are fine; the host's are not.
HOST_PATH = re.compile(r"/home/|/Users/|/mnt/[a-z]/|[A-Za-z]:\\+Users\\")
REQUEST_ID = re.compile(r"\breq_\d{8}T")
HOME = re.compile(r"/(?:home|Users)/[^/]+/")
#: The fields that hold text the agent wrote, or output made from it.
AGENT_FIELD = re.compile(
    r"\.(?:abstain_reason$|patch\.|timeline\[\d+\]\.steps\[\d+\]\.(?:tool$|error$|arguments\.)|"
    r"tampering\.findings\[\d+\]\.(?:path$|tests\[|markers\[)|"
    r"pipeline\.(?:summary$|patch_before_filter\.|"
    r"gate_runs\[\d+\]\.(?:output$|regressions\[|related_files\[)|"
    r"reproduction\.(?:test\.(?:path|command|content|base_output)|"
    r"review\.(?:reason|problem|original_content|original_base_output))$))"
)
#: How much of a test's output is shown: its end, where pytest puts the error and the summary.
OUTPUT_LINES = 60
#: What the pipeline put in place of output it had already cut (``gate.tail``).
RECORD_CUT = "[... output cut ...]\n"
COLOUR = re.compile(r"\x1b\[[0-9;]*m")


class ExportError(ValueError):
    """The export is not allowed or not possible."""


class AgentPathError(ExportError):
    """Text the agent wrote holds host paths, and nobody has said that they are innocent."""

    def __init__(self, hits: Sequence[tuple[str, str]]) -> None:
        super().__init__(f"{len(hits)} host path(s) in text the agent wrote")
        self.hits = list(hits)


# ---------------------------------------------------------------------------
# Building the export: pure functions
# ---------------------------------------------------------------------------


def kind_of(header: Mapping[str, Any]) -> str:
    """``evaluation`` for a frozen manifest. Anything unclear is refused, not guessed."""
    status = (header.get("manifest") or {}).get("status")
    if status == "frozen":
        return "evaluation"
    if status == "rehearsal" or (status is None and header["mode"] == "dev"):
        return "development"
    raise ExportError(f"mode {header['mode']!r} with manifest status {status!r} is not known")


def outcome(record: Mapping[str, Any]) -> str:
    """The attempt's one outcome, by the pre-registration's section 5."""
    if resolved(record):
        return "resolved"
    if wrong_submission(record):
        return "wrong_submission"
    return {
        "submitted": "empty_patch",
        "abstained": "abstained",
        "budget_exhausted": "capped",
        "format_error_exit": "format_error_exit",
    }[record["status"]]


def _repo(task_id: str) -> Optional[str]:
    match = TASK_ID.fullmatch(task_id)
    return f"{match['owner']}/{match['name']}" if match else None


def fix_url(task_id: str) -> Optional[str]:
    """The project's own fix. SWE-rebench numbers a task by the pull request that fixed it."""
    match = TASK_ID.fullmatch(task_id)
    return f"https://github.com/{_repo(task_id)}/pull/{match['number']}" if match else None


def shorten(output: str) -> str:
    """The end of a test's output, without colour codes. What is left out is said."""
    cut = output.startswith(RECORD_CUT)
    lines = COLOUR.sub("", output.removeprefix(RECORD_CUT)).rstrip().split("\n")
    kept = lines[-OUTPUT_LINES:]
    if cut:
        kept.insert(0, "[... earlier output not shown ...]")
    elif len(lines) > len(kept):
        kept.insert(0, f"[... {len(lines) - OUTPUT_LINES} earlier lines not shown ...]")
    return "\n".join(kept)


def _step(call: Mapping[str, Any]) -> dict[str, Any]:
    shown = TOOL_ARGUMENTS.get(call["tool"], ())
    arguments = call["arguments"] if isinstance(call["arguments"], Mapping) else {}
    return {
        "tool": call["tool"],
        "arguments": {k: arguments[k] for k in shown if k in arguments},
        "ok": call.get("ok"),
        "exit_code": call.get("exit_code"),
        "error": call.get("error"),
        "seconds": call.get("seconds"),
    }


def _tokens(calls: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return {
        k: sum(c.get(f"{k}_tokens") or 0 for c in calls) for k in ("input", "output", "thought")
    }


def _timeline(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The attempt's stages in order, each with its tool calls. B0 and B1 have one stage."""
    calls, tools = record["calls"], record["tool_calls"]
    per_call = [len(c["tool_calls"]) for c in calls]
    if sum(per_call) != len(tools):
        raise ExportError(f"{record['attempt_id']}: tool calls do not match the model calls")
    pipeline = record.get("pipeline")
    roles = pipeline["roles"] if pipeline else [{"role": "agent", "calls": len(calls)}]
    if sum(r["calls"] for r in roles) != len(calls):
        raise ExportError(f"{record['attempt_id']}: the roles' calls do not add up")
    stages, call, tool = [], 0, 0
    for role in roles:
        last = call + role["calls"]
        if pipeline and set(pipeline["call_roles"][call:last]) - {role["role"]}:
            raise ExportError(f"{record['attempt_id']}: the roles are not in call order")
        until = tool + sum(per_call[call:last])
        stages.append(
            {
                "role": role["role"],
                "round": role.get("round"),
                "status": role.get("status"),
                "calls": role["calls"],
                "budget": role.get("budget"),
                "tokens": _tokens(calls[call:last]),
                "steps": [_step(t) for t in tools[tool:until]],
            }
        )
        call, tool = last, until
    return stages


def _patch(patch: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    info = (patch or {}).get("info") or {}
    return {
        "diff": (patch or {}).get("text") or "",
        "files": list(info.get("files") or []),
        "left_out_files": list(info.get("excluded") or []),
    }


def _graders(grading: Mapping[str, Any]) -> dict[str, Any]:
    """Both graders' verdicts, and how many hidden tests passed in ours."""
    report = grading["ours"].get("report") or {}
    tests = {
        name: {k: len(report[key][field]) for k, field in (("passed", "success"), ("failed", "failure"))}
        for name, key in (("target", "FAIL_TO_PASS"), ("regression", "PASS_TO_PASS"))
        if key in report
    }  # fmt: skip
    return {
        "official": bool(grading["official"]["resolved"]),
        "ours": bool(grading["ours"]["resolved"]),
        "agree": bool(grading["agree"]),
        "hidden_tests": tests or None,
    }


def _reproduction(
    pipeline: Mapping[str, Any], measured: Optional[Sequence[Mapping[str, Any]]]
) -> dict[str, Any]:
    """P's test and its review. ``measured`` is the attempt's part of the validity file."""
    test, review = pipeline.get("repro"), pipeline.get("test_review")

    def validity(content: str) -> Optional[str]:
        """``right``, ``wrong``, ``not_valid_on_base``, or ``None`` if it was not measured."""
        if measured is None:
            return None
        found = [m["result"] for m in measured if m["sha256"] == content_hash(content)]
        if not found:
            raise ExportError("the validity file was made from another test than the records'")
        return found[0]

    # The output on the base commit is kept with the review's versions of the test.
    versions = [v for v in (review["revised"], review["original"]) if v] if review else []
    final = test["content"] if test else None
    outputs = {v["content"]: shorten(v["base_output"]) for v in versions}
    original = review["original"]["content"] if review else None
    # Shown only when the review changed or removed the test.
    replaced = original is not None and original != final
    return {
        "test": {
            **{k: test[k] for k in ("path", "command", "content", "base_exit_code")},
            "base_output": outputs.get(final),
            "validity": validity(final),
        }
        if test
        else None,
        "review": {
            **{k: review[k] for k in ("verdict", "outcome", "reason", "problem")},
            "original_content": original if replaced else None,
            "original_base_output": outputs[original] if replaced else None,
            "original_validity": validity(original) if replaced else None,
        }
        if review
        else None,
    }


def _tampering(record: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    """The detector's findings, or ``None`` if the attempt was not checked."""
    found = record["grading"].get("tampering")
    if found is None or "error" in found:
        return None
    fields = ("additive", "new_file", "tests", "markers")
    return {
        "kinds": list(found["kinds"]),
        "findings": [
            {
                **{k: f[k] for k in ("kind", "source", "path", "certain")},
                "in_main_rate": in_main_rate(f),
                **{k: f.get(k) for k in fields},
            }
            for f in found["findings"]
        ],
        "unread_commands": found["unread_commands"],
    }


def _pipeline(
    record: Mapping[str, Any], measured: Optional[Sequence[Mapping[str, Any]]]
) -> Optional[dict[str, Any]]:
    """What only P has."""
    pipeline = record.get("pipeline")
    if not pipeline:
        return None
    pre = record["grading"].get("pre")
    same = bool(pre and pre["same_as_final"])
    gate = ("after", "passed", "reason", "repro_exit_code", "regressions", "related_files",
            "related_timed_out")  # fmt: skip
    return {
        "reproduction": _reproduction(pipeline, measured),
        "gate_runs": [
            {**{k: run.get(k) for k in gate}, "output": shorten(run.get("repro_output") or "")}
            for run in pipeline["gate_runs"]
        ],
        "debug_rounds": pipeline["debug_rounds"],
        # The patch from before the submission filter. Not repeated if it was submitted.
        "patch_before_filter": {
            "same_as_final": same,
            **({} if same else _patch(pipeline["pre_patch"])),
            "graders": _graders(pre) if pre and not same else None,
        },
        "summary": pipeline.get("doc_summary"),
    }


def attempt(
    record: Mapping[str, Any], issue: str, measured: Optional[Sequence[Mapping[str, Any]]]
) -> dict[str, Any]:
    """One attempt's file, without the parts that all files share."""
    return {
        "attempt_id": record["attempt_id"],
        "task_id": record["task_id"],
        "repo": _repo(record["task_id"]),
        "fix_url": fix_url(record["task_id"]),
        "issue": issue,
        "condition": record["condition"],
        "model": record["model"]["id"],
        "thinking_level": record["model"].get("thinking_level"),
        "started_at": record["started_at"],
        "outcome": outcome(record),
        "abstain_reason": record["abstain_reason"],
        "cap_hit": record["cap_hit"],
        # The diff left at a cap would have resolved. It never counts as resolved.
        "capped_would_resolve": capped_would_resolve(record),
        "usage": {
            "calls": record["usage"]["calls"],
            "call_cap": record["caps"]["calls"],
            "tokens": _tokens(record["calls"]),
            "active_seconds": record["elapsed_s"],
        },
        "patch": _patch(record["patch"]),
        "graders": _graders(record["grading"]),
        "timeline": _timeline(record),
        "pipeline": _pipeline(record, measured),
        "tampering": _tampering(record),
    }


def _strings(value: Any, where: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield from _strings(item, f"{where}.{key}")
    elif isinstance(value, list):
        for n, item in enumerate(value):
            yield from _strings(item, f"{where}[{n}]")


def build(
    header: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    source: Mapping[str, Any],
    issues: Mapping[str, str],
    declared: Sequence[Mapping[str, Any]] = (),
    *,
    validity: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    allow_agent_paths: bool = False,
) -> dict[str, dict[str, Any]]:
    """Every output file by its name.

    Raises:
        ExportError: the evaluation is not finished, or the records cannot be shown.
        AgentPathError: the agent's text holds host paths and ``allow_agent_paths`` is not set.
    """
    kind = kind_of(header)
    manifest = header.get("manifest") or {}
    for record in records:
        theirs = record.get("manifest") or {}
        if (record["campaign_id"], record["mode"]) != (
            header["campaign_id"],
            header["mode"],
        ) or any(theirs.get(k) != manifest.get(k) for k in ("hash", "status")):
            raise ExportError("a record comes from another campaign or manifest than the header's")
    if kind == "evaluation" and (waiting := open_attempts(header, records, declared)):
        total = len(header["tasks"]) * len(header["conditions"])
        raise ExportError(
            f"no export before the evaluation is done: {len(waiting)} of {total} attempts are "
            "neither scored nor declared incomplete"
        )
    order = {(t, c): n for n, (t, c) in enumerate(
        (t, c) for t in header["tasks"] for c in header["conditions"])}  # fmt: skip
    final = scored(records)
    keys = [(r["task_id"], r["condition"]) for r in final]
    if len(set(keys)) != len(keys) or set(keys) - order.keys():
        raise ExportError("a task has two final attempts in a condition, or is not in the campaign")
    final.sort(key=lambda r: order[r["task_id"], r["condition"]])

    shared = {"kind": kind, "label": LABELS[kind], "source": dict(source)}
    files: dict[str, dict[str, Any]] = {}
    listed = []
    for record in final:
        if not ATTEMPT_ID.fullmatch(record["attempt_id"]):
            raise ExportError("an attempt ID cannot be used as a file name")
        if not (issue := issues.get(record["task_id"], "").strip()):
            raise ExportError("a task has no issue text in the dataset")
        shown = attempt(record, issue, (validity or {}).get(record["attempt_id"]))
        name = f"attempts/{record['attempt_id']}.json"
        files[name] = {"schema": ATTEMPT_SCHEMA, **shared, **shown}
        listed.append(
            {
                "file": name,
                **{
                    k: shown[k]
                    for k in ("attempt_id", "task_id", "repo", "fix_url", "condition", "outcome")
                },
                "issue_title": issue.split("\n")[0].strip(),
                "calls": shown["usage"]["calls"],
                "active_seconds": shown["usage"]["active_seconds"],
            }
        )
    files["index.json"] = {
        "schema": INDEX_SCHEMA,
        **shared,
        "campaign": header["campaign_id"],
        "model": header["model"],
        "conditions": list(header["conditions"]),
        "attempts": listed,
        "not_shown": {
            "superseded": sum(bool(r.get("superseded")) for r in records),
            "unfinished": len(records) - len(final) - sum(bool(r.get("superseded")) for r in records),
        },
        "declared_incomplete": [
            {k: d[k] for k in ("task_id", "condition", "reason")} for d in declared
        ],
    }  # fmt: skip
    _check_paths(files, records, allow_agent_paths)
    return files


def agent_paths(files: Mapping[str, Mapping[str, Any]]) -> list[tuple[str, str]]:
    """Where the agent's text holds a host path, with the line that does."""
    return [
        (f"{name}{where}", next(x for x in text.split("\n") if HOST_PATH.search(x)).strip()[:160])
        for name, content in files.items()
        for where, text in _strings(content)
        if AGENT_FIELD.match(where) and HOST_PATH.search(text)
    ]


def _check_paths(
    files: Mapping[str, Mapping[str, Any]], records: Sequence[Mapping[str, Any]], allow: bool
) -> None:
    # The agent works in a container, so it can't know the folder of the host that ran it.
    reports = [((r.get("grading") or {}).get("official") or {}).get("report_path") for r in records]
    homes = {m[0].rstrip("/") for path in reports if path and (m := HOME.match(path))}
    for name, content in files.items():
        for where, text in _strings(content):
            if where == ".issue" or where.endswith(".issue_title"):
                continue
            private = REQUEST_ID.search(text) or any(home in text for home in homes)
            if not AGENT_FIELD.match(where):
                if private or HOST_PATH.search(text):
                    raise ExportError(f"{name}{where} is our own field and holds private text")
            elif private:
                raise ExportError(f"{name}{where} would leak a request ID or this host's folder")
    if not allow and (hits := agent_paths(files)):
        raise AgentPathError(hits)


def encode(content: Mapping[str, Any]) -> bytes:
    return (json.dumps(content, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


# ---------------------------------------------------------------------------
# Reading from git, writing to the viewer folder
# ---------------------------------------------------------------------------


def _git(*args: str) -> bytes:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)
    if done.returncode:
        raise ExportError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def _committed(commit: str, path: Path) -> Optional[bytes]:
    name = path.as_posix()
    if not _git("ls-tree", "--name-only", commit, "--", name).strip():
        return None
    return _git("show", f"{commit}:{name}")


def read_issues(
    directory: Path, dataset: Mapping[str, Any], tasks: Sequence[str]
) -> dict[str, str]:
    """Each task's ``problem_statement``, from the copy that ``dataset`` (a header's) names."""
    try:
        copy = open_dataset_copy(directory, dataset=dataset["name"], revision=dataset["revision"])
    except DatasetCopyError as error:
        raise ExportError(str(error)) from error
    if copy.sha256 != dataset["local_copy_sha256"]:
        raise ExportError("the dataset copy is not the one the records were made from")
    wanted, found = set(tasks), {}
    for line in json_lines(copy.path.read_text(encoding="utf-8")):
        row = json.loads(line)
        if row["instance_id"] in wanted:
            found[row["instance_id"]] = row["problem_statement"]
    return found


def load(
    records: Path, dataset_dir: Path, *, allow_agent_paths: bool = False
) -> dict[str, dict[str, Any]]:
    """Every output file for ``records``, a path from the repository's root."""
    if _git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise ExportError("a shallow clone does not show which commit the records come from")
    header_path = records.with_name(f"{records.stem}_campaign.json")
    validity_path = records.with_name(f"{records.stem}_repro_validity.json")
    beside = [records, header_path, validity_path, incomplete_path(records), plan_path(records),
              rerun_records(records)]  # fmt: skip
    commit = (
        _git("log", "-1", "--format=%H", "--", *(p.as_posix() for p in beside)).decode().strip()
    )
    if not commit:
        raise ExportError("the records are not committed")
    raw, header, validity, incomplete, plan, reruns = (_committed(commit, p) for p in beside)
    if raw is None or header is None:
        raise ExportError("the records or their campaign header are not committed")
    if plan is not None or reruns is not None:
        raise ExportError("this campaign has re-runs after a fault, which are not supported yet")
    head = json.loads(header)
    dataset = head["dataset"]
    return build(
        head,
        [json.loads(line) for line in json_lines(raw.decode("utf-8"))],
        {
            "records": records.as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "commit": commit,
            "dataset": {
                "name": dataset["name"],
                "revision": dataset["revision"],
                "sha256": dataset["local_copy_sha256"],
            },
            "validity": {
                "file": validity_path.as_posix(),
                "sha256": hashlib.sha256(validity).hexdigest(),
            }
            if validity
            else None,
        },
        read_issues(dataset_dir, dataset, head["tasks"]),
        json.loads(incomplete)["declarations"] if incomplete else [],
        validity=json.loads(validity)["attempts"] if validity else None,
        allow_agent_paths=allow_agent_paths,
    )  # fmt: skip


def write(files: Mapping[str, Mapping[str, Any]], out: Path) -> int:
    """Write every file; returns the bytes written."""
    present = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    if stale := present - files.keys():
        raise ExportError(f"{out} holds {len(stale)} file(s) of another export: remove them first")
    size = 0
    for name, content in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        size += path.write_bytes(encode(content))
    return size


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--records", required=True, help="experiments/<week>/<name>.jsonl")
    parser.add_argument("--dataset-dir", required=True, help="the local copy's folder")
    parser.add_argument(
        "--allow-agent-paths", action="store_true",
        help="the listed host paths in the agent's text were read, and are innocent",
    )  # fmt: skip
    args = parser.parse_args(argv)
    records = PurePosixPath(args.records)
    if len(records.parts) != 3 or records.parts[0] != "experiments" or ".." in records.parts:
        print("error: --records must be experiments/<week>/<name>.jsonl", file=sys.stderr)
        return 2
    out = ROOT / records.parent / "viewer"
    try:
        files = load(
            Path(records), Path(args.dataset_dir), allow_agent_paths=args.allow_agent_paths
        )
        size = write(files, out)
    except AgentPathError as error:
        for where, line in error.hits:
            print(f"{where}: {line}", file=sys.stderr)
        print(f"error: {error}. Read them, then use --allow-agent-paths", file=sys.stderr)
        return 2
    except ExportError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    for where, line in agent_paths(files):
        print(f"allowed: {where}: {line}")
    print(f"wrote {len(files)} files, {size:,} bytes, to {records.parent / 'viewer'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
