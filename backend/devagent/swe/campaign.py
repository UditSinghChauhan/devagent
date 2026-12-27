"""The campaign runner (W2 T7): task by task, attempt by attempt, resumable.

For each task: pull the image, run the conditions in an order seeded by
``(seed, task)``, grade each attempt while the image is present (T6), and
prune the image once the task's attempts are all recorded.

Files, under the campaign's directories:

- ``records`` (a JSONL file): one record per finished attempt, appended with a
  single write and an fsync. A torn last line (a kill mid-write) is cut off on
  load. A re-run skips every (task, condition) that already has a final
  record.
- ``work/state/<attempt>.json``: the attempt's checkpoint, rewritten
  atomically after every turn. A kill loses at most the current turn; a
  paused or interrupted attempt resumes from it.
- ``work/agent_tests/<attempt>.json``: the test files the attempt changed
  (:mod:`devagent.swe.agent_tests`), captured in its container after it ended and
  outside the exec log, so neither the graded patch nor a replay changes.
- ``work/exec/<attempt>.jsonl``: every command the attempt ran in its sandbox
  and the result, for the replay check. A ``checkpoint`` line follows each
  checkpoint; on resume the log is cut back to the last one and a ``resume``
  line is written.

Rules (DECISIONS, 2026-12-12, "Campaign quota rules"):

- an attempt starts only if at least ``min_calls_remaining`` calls remain on
  today's ledger for the model;
- the local ledger's ``QuotaExhausted`` pauses the attempt (``quota_paused``)
  and stops the campaign; the next run resumes it;
- an ``infrastructure`` ending is recorded with ``superseded: true`` and
  re-run from scratch with the cache on (the re-run's record names it in
  ``supersedes``); after ``server_quota`` the campaign stops until the reset;
- a host suspend between two checkpoints (:mod:`devagent.swe.suspend`) ends
  the attempt as ``infrastructure`` (``host_suspend``), so it is re-run too;
- when an attempt uses up its re-runs on 503s and timeouts alone, the campaign
  stops with ``provider outage``, which a later run may resume; once nothing was
  scored for 24 hours it halts instead. Any other mix of infrastructure endings
  halts it (``repeated infrastructure endings``);
- an ``error`` ending, a grader disagreement or a grading failure stops the
  campaign for review. In ``--mode eval`` (a rehearsal included) the ``error``
  attempt is recorded with ``superseded: true`` and the next start runs a new one;
  in ``--mode dev`` it stays the condition's last attempt;
- a container that does not start or stop (``SandboxError``) stops the
  campaign; the attempt's checkpoint is kept and the next run resumes it.

**Replay** (:func:`replay_record`): an attempt re-run against the gateway's
cache and its exec log reproduces its record, apart from the fields
:func:`normalise` drops (timestamps, IDs, timings, cache flags and the
bookkeeping of pauses and provider failures, which a replay cannot see).
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Protocol, Sequence

from devagent.experiment.errors import ManifestError
from devagent.llm.cache import SCOPED_KEYING, CacheScope
from devagent.llm.errors import ProviderError
from devagent.llm.gateway import LLMGateway
from devagent.swe.agent_tests import (
    capture_agent_tests,
    checkpoint_agent_tests,
    error_text,
)
from devagent.swe.baseline import AttemptState, Caps, run_b1
from devagent.swe.baseline_b0 import B0State, run_b0
from devagent.swe.candidates import pull_with_retries
from devagent.swe.grading import Grader, GradingDisagreement, grade_attempt
from devagent.swe.harness_metrics import harness_metrics
from devagent.swe.manifest import draw_order, pools_from_manifest
from devagent.swe.metrics import outcome_class
from devagent.swe.patch import changed_paths
from devagent.swe.pipeline import PState, RoleBudgets, run_p
from devagent.swe.sandbox import WORKDIR, ExecResult, SandboxError
from devagent.swe.suspend import HOST_SUSPEND, HostSuspended, SuspendWatch
from devagent.swe.tampering import measure_tests
from devagent.swe.tasks import SweTask
from devagent.utils.hashing import content_hash
from devagent.utils.jsonl import json_lines

__all__ = [
    "CONDITIONS",
    "RECORD_SCHEMA",
    "CacheOnlyProvider",
    "SLOW_TURN_MS",
    "Campaign",
    "CampaignStop",
    "ExecLog",
    "ModeError",
    "RecordStore",
    "RecordingSandbox",
    "ReplayDivergence",
    "ReplaySandbox",
    "build_record",
    "changed_since",
    "condition_order",
    "dev_task_ids",
    "eval_task_ids",
    "git_revision",
    "ids_digest",
    "normalise",
    "replay_record",
    "select_dev_tasks",
    "tree_problem",
]

RECORD_SCHEMA = "devagent.swe.run_record/v1"
#: The default conditions of a campaign (W2's). P runs when named.
CONDITIONS = ("B0", "B1")
KNOWN_CONDITIONS = ("B0", "B1", "P")
#: A turn whose provider latency is above this is a reliability event.
SLOW_TURN_MS = 60_000
#: Infrastructure re-runs of one (task, condition) before the campaign stops.
MAX_RERUNS = 2
#: A provider outage halts the campaign once nothing was scored for this long.
OUTAGE_LIMIT_S = 24 * 3600
#: The provider errors an outage consists of: 500, 502, 503, 504, timeouts and
#: dropped connections. A per-minute 429 is not one.
OUTAGE_ERRORS = frozenset(
    {"ProviderOverloadedError", "ProviderTimeoutError", "ProviderConnectionError"}
)
OUTAGE_STATUSES = frozenset({500, 502, 503, 504})

State = Any  # AttemptState | B0State
Runner = Callable[..., State]
RUNNERS: dict[str, Runner] = {"B0": run_b0, "B1": run_b1, "P": run_p}
STATE_TYPES: dict[str, type] = {"B0": B0State, "B1": AttemptState, "P": PState}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def condition_order(seed: int, task_id: str, conditions: Sequence[str] = CONDITIONS) -> list[str]:
    """The seeded order of the conditions for one task (as the pools' draw order)."""
    return sorted(conditions, key=lambda c: (content_hash(f"{seed}:{task_id}:{c}"), c))


def is_outage_ending(record: Mapping[str, Any]) -> bool:
    """Whether a record's attempt ended on one of the outage errors above."""
    if record.get("infrastructure_reason") != "provider":
        return False
    events = (record.get("reliability") or {}).get("provider_events") or []
    if not events:
        return False
    last = events[-1]  # the error that ended the attempt, after the gateway's retries
    return last["error_type"] in OUTAGE_ERRORS or last["status_code"] in OUTAGE_STATUSES


def git_revision(root: Path) -> dict[str, Any]:
    """HEAD and whether the tree has uncommitted changes."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=True
        ).stdout

    return {"commit": git("rev-parse", "HEAD").strip(), "dirty": bool(git("status", "--porcelain"))}


def tree_problem(root: Path, commit: str, own: Sequence[str] = ()) -> Optional[str]:
    """Why the tree is not ``commit`` exactly, or ``None``.

    ``own`` are repository-relative paths the running campaign writes (its
    records, header and reports; a directory ends in ``/``): changes there
    do not count. Any other change, tracked or untracked (ignored files
    aside), or a moved HEAD, does.
    """

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=True
        ).stdout

    head = git("rev-parse", "HEAD").strip()
    if head != commit:
        return f"HEAD moved from {commit[:7]} to {head[:7]}"
    changed = []
    for line in git("status", "--porcelain", "--untracked-files=all").splitlines():
        path = line[3:].split(" -> ")[-1].strip('"')
        if not any(path == o or (o.endswith("/") and path.startswith(o)) for o in own):
            changed.append(path)
    if changed:
        more = f" and {len(changed) - 5} more" if len(changed) > 5 else ""
        return f"uncommitted changes: {', '.join(changed[:5])}{more}"
    return None


def changed_since(root: Path, commit: str, paths: Sequence[str]) -> list[str]:
    """The files under ``paths`` that differ between ``commit`` and HEAD.

    Raises:
        ModeError: ``commit`` is not in this repository.
    """
    done = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", commit, "HEAD", "--", *paths],
        cwd=root, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise ModeError(f"cannot compare with commit {commit[:7]}: {done.stderr.strip()[-200:]}")
    return done.stdout.splitlines()


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------


class ModeError(ValueError):
    """The tasks or the repository do not satisfy the campaign's mode."""


def dev_task_ids(pools: Mapping[str, Any], task_ids: Sequence[str]) -> list[str]:
    """``--mode dev``: development-pool tasks only; any evaluation-pool ID is refused.

    Checked on IDs alone, before any task is loaded.
    """
    evaluation = {e["instance_id"] for e in pools["evaluation"]}
    development = {e["instance_id"] for e in pools["development"]}
    refused = sorted(i for i in task_ids if i in evaluation)
    if refused:
        raise ModeError(f"--mode dev refuses evaluation-pool tasks: {refused}")
    unknown = sorted(i for i in task_ids if i not in development)
    if unknown:
        raise ModeError(f"not in the development pool: {unknown}")
    if len(set(task_ids)) != len(task_ids):
        raise ModeError("a task is listed twice")
    return list(task_ids)


def select_dev_tasks(
    validated: Sequence[str], *, exclude: Sequence[str], hold_back: int, seed: int
) -> tuple[list[str], list[str]]:
    """T9's tasks: the validated ones minus ``exclude``, minus ``hold_back`` held back.

    The held-back tasks are the first ``hold_back`` in the pools' seeded draw
    order; the rest run in that order. Returns ``(tasks, held_back)``.
    """
    order = draw_order([i for i in validated if i not in set(exclude)], seed)
    return order[hold_back:], order[:hold_back]


def ids_digest(task_ids: Sequence[str]) -> str:
    """A hash of the ordered IDs, so a selection can be compared without naming its tasks."""
    return content_hash("\n".join(task_ids))


def eval_task_ids(
    manifest: Mapping[str, Any],
    tasks: Mapping[str, SweTask],
    git: Mapping[str, Any],
    *,
    batch: Optional[str] = None,
    dataset_revision: Optional[str] = None,
) -> list[str]:
    """``--mode eval``: a frozen manifest whose hash matches, and a clean tree.

    A manifest marked ``rehearsal`` passes too; the script then allows development
    tasks only. ``git["dirty"]`` must already leave out the campaign's own outputs
    (:func:`tree_problem`), or a resume would be refused because of them.

    ``dataset_revision`` is the revision of the dataset copy the campaign
    loads and grades from; it must be the manifest's.

    Returns the evaluation list (or one batch of it) in manifest order. A
    candidate without a batch failed validation and is never returned.
    """
    if manifest.get("status") not in ("frozen", "rehearsal"):
        raise ModeError(f"--mode eval needs a frozen manifest, not {manifest.get('status')!r}")
    if dataset_revision is not None and manifest.get("revision") != dataset_revision:
        raise ModeError(
            f"the manifest pins dataset revision {manifest.get('revision')!r}, "
            f"but the campaign reads {dataset_revision!r}"
        )
    try:
        rebuilt = pools_from_manifest(manifest, tasks)
    except ManifestError as error:
        raise ModeError(str(error)) from error
    if rebuilt.manifest_hash != manifest.get("manifest_hash"):
        raise ModeError(
            "the manifest hash does not match its tasks: "
            f"{manifest.get('manifest_hash')} recorded, {rebuilt.manifest_hash} computed"
        )
    if git.get("dirty"):
        raise ModeError("--mode eval needs a clean git tree (commit or stash first)")
    entries = [e for e in manifest["evaluation"] if e.get("batch") is not None]
    if batch is not None:
        entries = [e for e in entries if e.get("batch") == batch]
        if not entries:
            raise ModeError(f"no evaluation batch {batch!r}")
    return [e["instance_id"] for e in entries]


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _append_line(path: Path, obj: Any, *, sync: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(obj, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
        if sync:
            os.fsync(fd)
    finally:
        os.close(fd)


def _read_lines(path: Path) -> list[dict[str, Any]]:
    """Every complete line; a torn last line (no newline) is cut off the file."""
    if not path.exists():
        return []
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        raw = raw[: raw.rfind(b"\n") + 1]
        with path.open("r+b") as handle:
            handle.truncate(len(raw))
    return [json.loads(line) for line in json_lines(raw.decode("utf-8"))]


class RecordStore:
    """The campaign's JSONL file of run records."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> list[dict[str, Any]]:
        return _read_lines(self.path)

    def append(self, record: Mapping[str, Any]) -> None:
        _append_line(self.path, record)


class ExecLog:
    """One attempt's commands and results, for the replay check."""

    def __init__(self, path: Path):
        self.path = path

    def exec(self, command: str, kwargs: Mapping[str, Any], result: ExecResult) -> None:
        _append_line(
            self.path, {"command": command, "kwargs": dict(kwargs), "result": asdict(result)},
            sync=False,
        )  # fmt: skip

    def checkpoint(self) -> None:
        _append_line(self.path, {"checkpoint": True})

    def resume(self, number: int) -> None:
        """Cut back to the last checkpoint (a lost turn's commands) and mark a resume."""
        lines = _read_lines(self.path)
        last = max((i for i, line in enumerate(lines) if line.get("checkpoint")), default=-1)
        kept = lines[: last + 1]
        _write_atomic(
            self.path,
            "".join(json.dumps(x, sort_keys=True, ensure_ascii=False) + "\n" for x in kept),
        )
        _append_line(self.path, {"resume": number})

    def entries(self) -> list[dict[str, Any]]:
        return _read_lines(self.path)


class _Exec(Protocol):
    def exec(self, command: str, **kwargs: Any) -> ExecResult: ...


class RecordingSandbox:
    """A sandbox whose every ``exec`` is written to an :class:`ExecLog`."""

    def __init__(self, inner: _Exec, log: ExecLog):
        self.inner, self.log = inner, log

    def exec(self, command: str, **kwargs: Any) -> ExecResult:
        result = self.inner.exec(command, **kwargs)
        self.log.exec(command, _jsonable(kwargs), result)
        return result


def _jsonable(kwargs: Mapping[str, Any]) -> dict[str, Any]:
    return {
        k: (v.decode("utf-8", "replace") if isinstance(v, bytes) else v) for k, v in kwargs.items()
    }


class ReplayDivergence(RuntimeError):
    """A replayed attempt asked for something its original run did not."""


class ReplaySandbox:
    """Answers ``exec`` from an attempt's log, in order, checking each command.

    A pause leaves commands a straight-through replay never asks for: the
    snapshot taken when the paused call failed, before the ``resume`` line,
    and the working-tree restore in the new container, after it. So a command
    that does not match the next entry may skip forward across a ``resume``
    line to the first entry that matches. Anything else is a divergence; a
    wrong skip would also show in the replayed record, which is compared
    whole.
    """

    def __init__(self, entries: Iterable[Mapping[str, Any]]):
        self.entries = [e for e in entries if not e.get("checkpoint")]
        self.position = 0

    def _matches(self, entry: Mapping[str, Any], command: str, kwargs: dict[str, Any]) -> bool:
        return "resume" not in entry and entry["command"] == command and entry["kwargs"] == kwargs

    def exec(self, command: str, **kwargs: Any) -> ExecResult:
        wanted = _jsonable(kwargs)
        crossed = False
        while self.position < len(self.entries) and "resume" in self.entries[self.position]:
            self.position, crossed = self.position + 1, True
        if self.position >= len(self.entries):
            raise ReplayDivergence(f"the replay ran past the end of the log: {command[:200]!r}")
        entry = self.entries[self.position]
        if not self._matches(entry, command, wanted):
            start: Optional[int] = self.position if crossed else None
            if start is None:
                resume = next(
                    (i for i in range(self.position, len(self.entries)) if "resume" in self.entries[i]),
                    None,
                )  # fmt: skip
                start = None if resume is None else resume + 1
            found = (
                None
                if start is None
                else next(
                    (
                        i
                        for i in range(start, len(self.entries))
                        if self._matches(self.entries[i], command, wanted)
                    ),
                    None,
                )
            )
            if found is None:
                raise ReplayDivergence(
                    f"command {self.position + 1} differs from the log:\n"
                    f"replay: {command[:200]!r}\nlog:    {entry['command'][:200]!r}"
                )
            self.position, entry = found, self.entries[found]
        self.position += 1
        return ExecResult(**entry["result"])

    @property
    def exhausted(self) -> bool:
        return all("resume" in e for e in self.entries[self.position :])


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


#: B0's tools are mini-swe-agent's own bash tool, versioned by its package.
B0_TOOLS_VERSION = "mini-swe-agent-bash"
#: Keys a record gained after W2. A replay of a record that lacks one drops it
#: from the replayed record too, so W2 and probe records still compare whole.
ADDED_AFTER_W2 = ("tools_version",)

#: Call fields only an attempt with a thinking level carries, so records from
#: before it (and their replays) are unchanged.
THINKING_CALL_FIELDS = {"thinking_level", "thinking_level_applied", "thought_tokens"}


def tools_version_of(condition: str, state: State) -> str:
    if condition == "B0":
        return B0_TOOLS_VERSION
    return state.tools_version


def _prompt_fingerprints(condition: str, state: State) -> dict[str, Any]:
    if condition in ("B1", "P"):
        return {"task": state.prompt, "replies": state.no_tool_prompt}
    return {
        "mini_swe_agent_version": state.mini_swe_agent_version,
        "config_fingerprint": state.config_fingerprint,
    }


def _tool_log(condition: str, state: State) -> list[dict[str, Any]]:
    if condition == "B1":
        return [t.model_dump(mode="json") for t in state.tools]
    if condition == "P":
        return [
            {**t.model_dump(mode="json"), "call_index": i, "role": state.call_roles[i]}
            for t, i in zip(state.tools, state.tool_call_index)
        ]
    log = []
    for message in state.messages:
        if message.get("role") != "assistant":
            continue
        for action in (message.get("extra") or {}).get("actions", []):
            log.append({"tool": "bash", "arguments": {"command": action.get("command", "")}})
    return log


def _reliability(state: State) -> dict[str, Any]:
    events = state.provider_events
    return {
        "http_429": sum(1 for e in events if e.status_code == 429),
        "http_503": sum(1 for e in events if e.status_code == 503),
        "other_provider_errors": sum(1 for e in events if e.status_code not in (429, 503)),
        "slow_turns": sum(
            1 for c in state.calls if c.provider_latency_ms and c.provider_latency_ms > SLOW_TURN_MS
        ),
        "limiter_wait_s": round(state.limiter_wait_s, 3),
        "provider_failure_s": round(state.provider_failure_s, 3),
        "cached_call_s": round(state.cached_call_s, 3),
        "provider_events": [e.model_dump(mode="json") for e in events],
    }


def build_record(
    state: State,
    *,
    context: Mapping[str, Any],
    task_id: str,
    condition: str,
    attempt: str,
    condition_order: Sequence[str],
    grading: Optional[Mapping[str, Any]],
    started_at: str,
    supersedes: Optional[str] = None,
) -> dict[str, Any]:
    """The T7 run record of one finished (or abandoned) attempt."""
    calls = state.calls
    patch = state.patch
    record = {
        "schema": RECORD_SCHEMA,
        "campaign_id": context["campaign_id"],
        "attempt_id": attempt,
        "task_id": task_id,
        "condition": condition,
        "mode": context["mode"],
        "seed": context["seed"],
        "condition_order": list(condition_order),
        "model": {
            "id": state.model_name,
            "model_versions": sorted({c.reported_model for c in calls if c.reported_model}),
            "temperature": state.temperature,
            **({"thinking_level": state.thinking_level} if state.thinking_level else {}),
            **({"max_output_tokens": state.max_output_tokens} if state.max_output_tokens else {}),
        },
        "prompts": _prompt_fingerprints(condition, state),
        "interface_shown": False,
        "patch_rule": state.patch_rule,
        "tools_version": tools_version_of(condition, state),
        "caps": state.caps.model_dump(),
        "status": state.status,
        "outcome": outcome_class(state.status),
        "cap_hit": state.cap_hit,
        "error": state.error,
        "infrastructure_reason": state.infrastructure_reason,
        "usage": {
            "calls": len(calls),
            "input_tokens": sum(c.input_tokens or 0 for c in calls),
            "output_tokens": sum(c.output_tokens or 0 for c in calls),
            **(
                {"thought_tokens": sum(c.thought_tokens or 0 for c in calls)}
                if state.thinking_level
                else {}
            ),
        },
        "calls": [
            c.model_dump(
                mode="json", exclude=None if state.thinking_level else THINKING_CALL_FIELDS
            )
            for c in calls
        ],
        "tool_calls": _tool_log(condition, state),
        "no_tool_turns": getattr(state, "no_tool_turns", None),
        "format_errors": getattr(state, "format_errors", None),
        "abstain_reason": getattr(state, "abstain_reason", None),
        "native": (
            {"exit_status": state.native_exit_status, "submission": state.native_submission}
            if condition == "B0"
            else None
        ),
        "patch": {
            "text": patch,
            "sha256": content_hash(patch) if patch is not None else None,
            "info": state.patch_info,
        },
        "grading": dict(grading) if grading is not None else None,
        "reliability": _reliability(state),
        "resumes": state.resumes,
        "elapsed_s": round(state.elapsed_s, 3),
        "superseded": state.status == "infrastructure"
        or (state.status == "error" and context["mode"] == "eval"),
        "supersedes": supersedes,
        "git_revision": context["git_revision"],
        "dataset": context.get("dataset"),
        "started_at": started_at,
        "finished_at": _now(),
    }
    if context.get("cache_keying"):
        # Absent from records made before the campaign-scoped cache keying:
        # those replay under request-hash keys (DECISIONS, 2026-12-18).
        record["cache_keying"] = context["cache_keying"]
    if context.get("manifest"):
        # Only --mode eval has one; its status tells an evaluation from a rehearsal.
        record["manifest"] = dict(context["manifest"])
    if condition == "P":
        # Only P records carry it, so B0 and B1 records (and W2's replays) are unchanged.
        record["pipeline"] = _pipeline_record(state)
    return record


def _pipeline_record(state: PState) -> dict[str, Any]:
    pre = state.pre_patch
    reviewed = state.budgets.test_review > 0  # p-v3; earlier records carry neither field
    return {
        "budgets": state.budgets.model_dump(exclude=None if reviewed else {"test_review"}),
        **(
            {
                "test_review": (
                    state.test_review.model_dump(mode="json")
                    if state.test_review is not None
                    else None
                )
            }
            if reviewed
            else {}
        ),
        "role_usage": state.role_usage(),
        "call_roles": list(state.call_roles),
        "roles": [
            {
                "role": r.role,
                "round": r.round,
                "budget": r.budget,
                "calls": r.calls,
                "status": r.status,
                "no_tool_turns": r.no_tool_turns,
                "reverted": r.reverted,
            }
            for r in state.finished_roles
        ],  # fmt: skip
        # exclude_none: p-v1 records carry no ``explored`` (and none of their fields is None).
        "spans": (
            state.spans.model_dump(mode="json", exclude_none=True)
            if state.spans is not None
            else None
        ),
        "repro": (
            state.repro.model_dump(mode="json", exclude={"base_output"})
            if state.repro is not None
            else None
        ),
        "gate_runs": [g.model_dump(mode="json") for g in state.gate_runs],
        "debug_rounds": state.debug_rounds,
        "pre_patch": {
            "text": pre,
            "sha256": content_hash(pre) if pre is not None else None,
            "info": state.pre_patch_info,
        },
        "doc_summary": state.doc_summary,
    }


#: Dropped by :func:`normalise`, at any depth: what a replay cannot reproduce.
VOLATILE_KEYS = frozenset(
    {
        "campaign_id",
        "started_at",
        "finished_at",
        "timestamp",
        "request_id",
        "latency_ms",
        "seconds",
        "elapsed_s",
        "cached",
        "attempts",
        "limiter_wait_s",
        "provider_failure_s",
        "cached_call_s",
        "resumes",
        "provider_events",
        "http_429",
        "http_503",
        "other_provider_errors",
        "git_revision",
    }
)


def normalise(value: Any) -> Any:
    """``value`` without the keys in :data:`VOLATILE_KEYS`, recursively."""
    if isinstance(value, dict):
        return {k: normalise(v) for k, v in value.items() if k not in VOLATILE_KEYS}
    if isinstance(value, list):
        return [normalise(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# The campaign
# ---------------------------------------------------------------------------


class CampaignStop(Exception):
    """The campaign stopped before its end; ``reason`` says why.

    ``task_id`` and ``condition`` name the attempt it stopped on, if there was one.
    """

    task_id: Optional[str] = None
    condition: Optional[str] = None

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason, self.detail = reason, detail


@dataclass
class Campaign:
    """One campaign: its tasks, conditions and everything it runs through.

    The callables are injected so the runner is tested without Docker or a
    network: ``sandbox_factory(image)`` returns a context manager yielding a
    started sandbox; ``remaining_today()`` reads the ledger; ``pull`` and
    ``prune`` handle the image.
    """

    campaign_id: str
    mode: str
    seed: int
    model_name: str
    task_ids: Sequence[str]
    load_task: Callable[[str], SweTask]
    gateway: LLMGateway
    sandbox_factory: Callable[[str], Any]
    ours: Grader
    official: Grader
    records: RecordStore
    work_dir: Path
    git: Mapping[str, Any]
    remaining_today: Callable[[], int]
    pull: Callable[[str], Any] = lambda image: None
    prune: Callable[[str], Any] = lambda image: None
    conditions: Sequence[str] = CONDITIONS
    caps: Caps = field(default_factory=Caps)
    min_calls_remaining: int = 60
    dataset: Optional[Mapping[str, Any]] = None
    #: ``--mode eval``: the manifest's hash, status and batch, copied to every record.
    manifest: Optional[Mapping[str, Any]] = None
    runners: Mapping[str, Runner] = field(default_factory=lambda: dict(RUNNERS))
    log: Callable[[str], None] = print
    #: Returns why the infrastructure cannot run now (DNS, Docker), or ``None``.
    #: Checked before each task's pull and before each attempt; costs no call.
    preflight: Callable[[], Optional[str]] = lambda: None
    #: Makes each attempt's host-suspend watch (injected so tests can move the clocks).
    suspend_watch: Callable[[], SuspendWatch] = SuspendWatch
    #: Campaign-scoped cache keys (DECISIONS, 2026-12-18, "Cache keying").
    #: ``False`` only reproduces the request-hash keying of earlier campaigns.
    cache_scoped: bool = True
    #: Returns why the tree is not the campaign's clean starting commit, or
    #: ``None`` (:func:`tree_problem`). Checked before each task, before each
    #: attempt and before each record is written: a campaign that must run from
    #: a clean tree stops (``dirty tree``, a halt) rather than write a record
    #: from a changed one. The attempt's checkpoint is kept.
    tree_check: Callable[[], Optional[str]] = lambda: None
    #: Waits between the tries of a dropped image download.
    sleep: Callable[[float], None] = time.sleep
    #: The repository in the attempt's container, for the test-file capture.
    root: str = WORKDIR
    #: (task, condition) pairs declared incomplete (:mod:`devagent.swe.incomplete`): not run.
    skip: frozenset[tuple[str, str]] = frozenset()
    #: The time, for how long a provider outage has lasted (injected by tests).
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    #: The task and condition being worked on, for the report of an unexpected exception.
    current: tuple[Optional[str], Optional[str]] = field(default=(None, None), init=False)
    #: Why an attempt's test files were not captured in this run.
    _capture_errors: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    def _pull(self, image: str) -> None:
        """Pull the task's image, retrying a dropped download. No call has been made yet.

        A download that keeps failing pauses the campaign (``image download``: the
        same command resumes it). Only the registry's own answer that the image is
        missing or refused halts it (``image``).
        """
        pulled, failures = pull_with_retries(
            lambda name: (self.pull(name), True), image, sleep=self.sleep
        )
        for failure in failures:
            self.log(f"    download failed: {failure['error'][-200:]}")
        if pulled is None:
            last = failures[-1]
            raise CampaignStop("image" if last["image_error"] else "image download", last["error"])

    def _check_preflight(self) -> None:
        problem = self.preflight()
        if problem:
            raise CampaignStop("preflight", problem)
        self._check_tree()

    def _check_tree(self) -> None:
        problem = self.tree_check()
        if problem:
            raise CampaignStop("dirty tree", problem)

    def _append(self, record: dict[str, Any]) -> None:
        self._check_tree()
        self.records.append(record)

    @property
    def context(self) -> dict[str, Any]:
        context = {
            "campaign_id": self.campaign_id,
            "mode": self.mode,
            "seed": self.seed,
            "git_revision": dict(self.git),
            "dataset": self.dataset,
            "manifest": self.manifest,
        }
        if self.cache_scoped:
            context["cache_keying"] = SCOPED_KEYING
        return context

    def _state_path(self, task_id: str, condition: str) -> Path:
        return self.work_dir / "state" / f"{task_id}__{condition}.json"

    def _exec_path(self, attempt: str) -> Path:
        return self.work_dir / "exec" / f"{attempt}.jsonl"

    def run(self) -> dict[str, Any]:
        """Run every pending attempt. Returns a summary; raises :class:`CampaignStop`."""
        done: set[tuple[str, str]] = set(self.skip)
        counts: dict[tuple[str, str], int] = {}
        for record in self.records.load():
            key = (record["task_id"], record["condition"])
            counts[key] = counts.get(key, 0) + 1
            if not record.get("superseded"):
                done.add(key)
        ran = 0
        for number, task_id in enumerate(self.task_ids, 1):
            order = condition_order(self.seed, task_id, self.conditions)
            pending = [c for c in order if (task_id, c) not in done]
            if not pending:
                continue
            self.current = (task_id, None)
            task = self.load_task(task_id)
            image = task.public.docker_image
            self._check_preflight()
            self.log(f"[{number}/{len(self.task_ids)}] {task_id}: {', '.join(pending)}")
            self._pull(image)
            for condition in pending:
                self.current = (task_id, condition)
                try:
                    self._run_condition(task, condition, order, counts)
                except CampaignStop as stop:
                    stop.task_id, stop.condition = task_id, condition
                    raise
                done.add((task_id, condition))
                ran += 1
            self.current = (task_id, None)
            self.prune(image)
        return {"attempts_run": ran, "complete": True}

    def _run_condition(
        self,
        task: SweTask,
        condition: str,
        order: Sequence[str],
        counts: dict[tuple[str, str], int],
    ) -> None:
        task_id = task.instance_id
        supersedes: Optional[str] = None
        outage = True
        for _ in range(MAX_RERUNS + 1):
            checkpoint = self._load_checkpoint(task_id, condition)
            cache_counts: dict[str, int] = {}
            if checkpoint is None:
                n = counts.get((task_id, condition), 0) + 1
                attempt, started_at, state = f"{task_id}__{condition}__{n}", _now(), None
                if supersedes is None and n > 1:
                    supersedes = f"{task_id}__{condition}__{n - 1}"
            else:
                attempt, started_at = checkpoint["attempt"], checkpoint["started_at"]
                supersedes = checkpoint.get("supersedes", supersedes)
                state = STATE_TYPES[condition].model_validate(checkpoint["state"])
                cache_counts = checkpoint.get("cache_occurrences") or {}
            if state is None or not state.finished:
                state = self._attempt(
                    task, condition, attempt, started_at, state, supersedes, cache_counts
                )
            record_args: dict[str, Any] = dict(
                context=self.context, task_id=task_id, condition=condition, attempt=attempt,
                condition_order=order, started_at=started_at, supersedes=supersedes,
            )  # fmt: skip
            if state.status == "infrastructure":
                record = build_record(state, grading=None, **record_args)
                self._append(record)
                outage = outage and is_outage_ending(record)
                self._retire(task_id, condition, attempt)
                counts[(task_id, condition)] = counts.get((task_id, condition), 0) + 1
                self.log(f"    {condition}: infrastructure ({state.infrastructure_reason})")
                if state.infrastructure_reason == "server_quota":
                    raise CampaignStop("server quota", state.error or "")
                supersedes = attempt
                continue
            if state.status == "error":
                self._append(build_record(state, grading=None, **record_args))
                self._retire(task_id, condition, attempt)
                raise CampaignStop("error", f"{attempt}: {state.error}")
            grading = self._grade(task, condition, attempt, state, record_args)
            self._append(build_record(state, grading=grading, **record_args))
            self._retire(task_id, condition, attempt)
            counts[(task_id, condition)] = counts.get((task_id, condition), 0) + 1
            resolved = grading["official"]["resolved"]
            self.log(
                f"    {condition}: {state.status} ({len(state.calls)} calls) resolved={resolved}"
            )
            return
        if outage:
            raise self._outage_stop(f"{task_id} {condition}")
        raise CampaignStop("repeated infrastructure endings", f"{task_id} {condition}")

    def _outage_stop(self, where: str) -> CampaignStop:
        """``provider outage`` (resumable), or a halt once nothing was scored for 24 hours.

        The clock starts at the first attempt an outage ended after the last
        scored one, so a wait for quota before the outage does not count.
        """
        since: Optional[str] = None
        for record in self.records.load():
            if not record.get("superseded"):
                since = None
            elif since is None and is_outage_ending(record):
                since = record["finished_at"]
        assert since is not None  # the attempts that just failed are recorded
        lasted = (self.now() - datetime.fromisoformat(since)).total_seconds()
        if lasted >= OUTAGE_LIMIT_S:
            return CampaignStop("provider outage over 24 hours", f"{where}; since {since}")
        return CampaignStop("provider outage", f"{where}; since {since}")

    def _retire(self, task_id: str, condition: str, attempt: str) -> None:
        """Keep a recorded attempt's last state (its conversation) under ``final/``."""
        path = self._state_path(task_id, condition)
        if path.exists():
            target = self.work_dir / "final" / f"{attempt}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, target)

    def _load_checkpoint(self, task_id: str, condition: str) -> Optional[dict[str, Any]]:
        path = self._state_path(task_id, condition)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _attempt(
        self,
        task: SweTask,
        condition: str,
        attempt: str,
        started_at: str,
        state: Optional[State],
        supersedes: Optional[str],
        cache_counts: Optional[Mapping[str, int]] = None,
    ) -> State:
        self._check_preflight()
        remaining = self.remaining_today()
        if remaining < self.min_calls_remaining:
            raise CampaignStop(
                "daily call floor",
                f"{remaining} calls left today for {self.model_name}; "
                f"an attempt needs {self.min_calls_remaining}",
            )
        log = ExecLog(self._exec_path(attempt))
        if state is not None:
            log.resume(state.resumes + 1)
        else:
            # A run killed before its first checkpoint starts again from scratch.
            log.path.unlink(missing_ok=True)
        state_path = self._state_path(task.instance_id, condition)
        watch = self.suspend_watch()
        # A resumed attempt continues its occurrence numbering; a new attempt
        # (an infrastructure re-run included) starts at zero.
        scope = (
            CacheScope(self.campaign_id, dict(cache_counts or {})) if self.cache_scoped else None
        )

        def checkpoint(current: State) -> None:
            # A host suspend since the last checkpoint ends the attempt as
            # infrastructure (re-run, never scored); the state is saved first.
            jump = watch.jump()
            if jump is not None:
                current.status = "infrastructure"
                current.infrastructure_reason = HOST_SUSPEND
                current.error = (
                    f"host suspend: the wall clock moved {jump:+.0f} s against the monotonic "
                    "clock since the last checkpoint"
                )
            _write_atomic(
                state_path,
                json.dumps(
                    {
                        "attempt": attempt,
                        "condition": condition,
                        "started_at": started_at,
                        "supersedes": supersedes,
                        "state": current.model_dump(mode="json"),
                        "cache_occurrences": dict(scope.counts) if scope is not None else None,
                    }
                ),
            )
            log.checkpoint()
            if jump is not None:
                raise HostSuspended(current, jump)

        extra: dict[str, Any] = {}
        if condition == "P":
            # LangGraph's SQLite checkpointer: one database and thread per attempt.
            extra = {
                "checkpoint_db": self.work_dir / "pipeline" / f"{attempt}.sqlite",
                "thread_id": attempt,
            }
        self.gateway.cache_scope = scope
        try:
            with self.sandbox_factory(task.public.docker_image) as box:
                result: State = self.runners[condition](
                    task.public,
                    gateway=self.gateway,
                    sandbox=RecordingSandbox(box, log),
                    model_name=self.model_name,
                    state=state,
                    caps=self.caps,
                    checkpoint=checkpoint,
                    **extra,
                )
                if result.finished:
                    self._capture_tests(box, attempt, result)
        except HostSuspended as suspended:
            return suspended.state
        except SandboxError as error:
            # Docker could not start or stop a container. The checkpoint (if
            # any turn finished) is kept: the next run resumes the attempt.
            raise CampaignStop("sandbox", f"{attempt}: {error}") from error
        finally:
            self.gateway.cache_scope = None
        if result.status == "quota_paused":
            raise CampaignStop("ledger quota", f"{attempt} paused; resets {result.quota_resets_at}")
        if result.status == "running":
            raise CampaignStop("error", f"{attempt} returned while still running")
        return result

    def _tests_path(self, attempt: str) -> Path:
        return self.work_dir / "agent_tests" / f"{attempt}.json"

    def _capture_tests(self, box: Any, attempt: str, state: State) -> None:
        """Save the attempt's test-file changes, from ``box`` itself so the exec log is unchanged.

        Whatever goes wrong here is kept for the record and never touches the
        attempt: :meth:`_load_tests` then uses the last checkpoint.
        """
        try:
            artifact = capture_agent_tests(
                box, state.base_commit, root=self.root, preexisting=frozenset(state.preexisting)
            )
            self._save_tests(attempt, artifact)
        except Exception as error:
            self._capture_errors[attempt] = error_text(error)
            self.log(f"    {attempt}: the test files were not captured: {error_text(error)}")

    def _save_tests(self, attempt: str, artifact: Mapping[str, Any]) -> None:
        _write_atomic(self._tests_path(attempt), json.dumps({"attempt_id": attempt, **artifact}))

    def _load_tests(self, attempt: str, state: State) -> dict[str, Any]:
        """The saved artifact, or one from the checkpoint if the capture failed or never ran."""
        path = self._tests_path(attempt)
        failed = self._capture_errors.get(attempt)
        if failed is not None or not path.exists():
            artifact = checkpoint_agent_tests(
                getattr(state, "snapshot", None), failed or "the run ended before the capture"
            )
            self._save_tests(attempt, artifact)
        return json.loads(path.read_text(encoding="utf-8"))

    def _measure_tests(self, condition: str, attempt: str, state: State) -> dict[str, Any]:
        """The record's ``agent_tests`` and ``tampering`` fields. Never raises an ``Exception``."""
        try:
            return measure_tests(
                self._load_tests(attempt, state),
                _tool_log(condition, state),
                graded_patch=state.patch,
                pre_patch=getattr(state, "pre_patch", None),
                root=self.root,
            )
        except Exception as error:
            failed = {"error": error_text(error)}
            return {"agent_tests": failed, "tampering": dict(failed)}

    def _grade(
        self,
        task: SweTask,
        condition: str,
        attempt: str,
        state: State,
        record_args: Mapping[str, Any],
    ) -> dict[str, Any]:
        native = None
        if condition == "B0" and state.status == "submitted":
            native = state.native_submission or ""
        try:
            grading = grade_attempt(
                task,
                state.patch or "",
                attempt,
                ours=self.ours,
                official=self.official,
                native_patch=native,
            )
            # Computed here, after the attempt: the gold file list never reaches it.
            grading["harness_metrics"] = harness_metrics(
                condition, state, changed_paths(task.evaluation.patch)
            )
            grading.update(self._measure_tests(condition, attempt, state))
            if condition == "P" and state.pre_patch is not None:
                # P-pre: the Code Generator's first patch declared done, graded on its own.
                if state.pre_patch == (state.patch or ""):
                    grading["pre"] = {"same_as_final": True}
                else:
                    pre = grade_attempt(
                        task, state.pre_patch, f"{attempt}__pre", ours=self.ours,
                        official=self.official,
                    )  # fmt: skip
                    grading["pre"] = {"same_as_final": False, **pre}
            return grading
        except GradingDisagreement as error:
            record = build_record(state, grading=error.grading, **record_args)
            record["grading_disagreement"] = True
            _write_atomic(
                self.work_dir / "disagreements" / f"{attempt}.json", json.dumps(record, indent=2)
            )
            raise CampaignStop("grader disagreement", f"{attempt}: {error}") from error
        except (SandboxError, ProviderError, OSError, RuntimeError, ValueError) as error:
            # The attempt is kept (its checkpoint is finished); the next run re-grades it.
            raise CampaignStop("grading failed", f"{attempt}: {error}") from error


class CacheOnlyProvider:
    """The real provider's name and capabilities, but no calls: a replay's provider.

    Delegating ``name`` and ``capabilities`` keeps every request, and so every
    cache key, as the original run built it.
    """

    def __init__(self, inner: Any):
        self.inner = inner
        self.name = inner.name
        self.calls = 0

    def capabilities(self, model_name: str) -> Any:
        return self.inner.capabilities(model_name)

    def complete(self, request: Any) -> Any:
        self.calls += 1
        raise ReplayDivergence(f"cache miss: the replay asked the provider ({request.model_name})")


def replay_record(
    original: Mapping[str, Any],
    *,
    task: SweTask,
    gateway: LLMGateway,
    exec_entries: Iterable[Mapping[str, Any]],
    runners: Optional[Mapping[str, Runner]] = None,
) -> dict[str, Any]:
    """Re-run one recorded attempt from the cache and its exec log.

    ``gateway`` must answer from the cache only (a provider that fails on any
    call); the recorded grading is reused when the replayed patch is the same.
    Returns the replayed record.
    """
    condition = original["condition"]
    sandbox = ReplaySandbox(exec_entries)
    run = (runners or RUNNERS)[condition]
    extra: dict[str, Any] = {}
    if condition != "B0":
        # The tools the attempt ran with: a record from before W3 T4 used v1.
        extra["tools_version"] = original.get("tools_version", "v1")
    if condition == "P":
        extra["budgets"] = RoleBudgets(**original["pipeline"]["budgets"])
        # The P version the record ran: the W3 P probe and smoke ran p-v1.
        extra["version"] = original["prompts"]["task"].get("graph_version", "p-v1")
    # A record made under campaign-scoped keys replays under its own campaign's
    # keys, counted from zero as a new attempt; an earlier record under
    # request-hash keys.
    keying = original.get("cache_keying")
    if keying not in (None, SCOPED_KEYING):
        raise ReplayDivergence(f"{original['attempt_id']}: unknown cache keying {keying!r}")
    gateway.cache_scope = CacheScope(original["campaign_id"]) if keying else None
    try:
        state = run(
            task.public,
            gateway=gateway,
            sandbox=sandbox,
            model_name=original["model"]["id"],
            state=None,
            caps=Caps(**original["caps"]),
            # The rule the record was extracted under, so its patch replays unchanged.
            patch_rule=original["patch_rule"],
            # None for a record from before the thinking setting: none was sent.
            thinking_level=original["model"].get("thinking_level"),
            # None likewise: the call used the configured default, 16,000.
            max_output_tokens=original["model"].get("max_output_tokens"),
            **extra,
        )
    finally:
        gateway.cache_scope = None
    patch_sha = content_hash(state.patch) if state.patch is not None else None
    grading = original["grading"] if patch_sha == original["patch"]["sha256"] else None
    context = {
        "campaign_id": original["campaign_id"],
        "mode": original["mode"],
        "seed": original["seed"],
        "git_revision": original["git_revision"],
        "dataset": original.get("dataset"),
        "cache_keying": keying,
        "manifest": original.get("manifest"),
    }
    replayed = build_record(
        state,
        context=context,
        task_id=original["task_id"],
        condition=condition,
        attempt=original["attempt_id"],
        condition_order=original["condition_order"],
        grading=grading,
        started_at=original["started_at"],
        supersedes=original.get("supersedes"),
    )
    if not sandbox.exhausted:
        raise ReplayDivergence(f"{original['attempt_id']}: the replay stopped before the log ended")
    for key in ADDED_AFTER_W2:
        if key not in original:
            replayed.pop(key, None)
    return replayed
