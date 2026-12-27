#!/usr/bin/env python3
"""Run (or resume, or replay) a SWE campaign of B0 and B1 attempts (W2 T7).

    # the smoke run: one task, both conditions
    python scripts/run_campaign.py --mode dev --name w2-smoke \\
        --tasks huggingface__huggingface_hub-4056 --records experiments/w2/smoke_records.jsonl

    # T9: the validated development tasks minus the smoke task, one held back by seed
    python scripts/run_campaign.py --mode dev --name w2-dev --select w2-dev \\
        --records experiments/w2/dev_records.jsonl

    # replay a finished campaign from the cache and its exec logs (no model calls)
    python scripts/run_campaign.py --replay --name w2-dev --records experiments/w2/dev_records.jsonl

Re-running the same command resumes: finished attempts are skipped and a
paused or interrupted attempt continues from its checkpoint. The campaign's
configuration is written next to the records (``<records stem>_campaign.json``)
and a resume with a different configuration is refused.

``--mode eval`` needs a frozen manifest (``--manifest``) whose hash matches its
tasks, and HEAD with no change but the campaign's own outputs, checked before the
start and throughout the run. It runs B0, B1 and P together and nothing else.
A resume also needs the locked files (``backend/``, ``scripts/``, ``config/``,
``pyproject.toml``, the manifest and the pre-registration) as they were at the
campaign's start commit; ``--fault-fix REASON`` allows a fix, once, and saves both
commits and the reason in the campaign's header. ``--check-only`` prints what it would select (counts and
hashes, no task names) and stops. A manifest with status ``rehearsal`` takes the same
path with development tasks only, and its campaign's name must say ``rehearsal``.

``--rerun-plan PLAN`` runs a fault's re-runs (pre-registration, decision 9) down the same
path: only the attempts that the committed plan names (:mod:`devagent.swe.rerun`), once the
main campaign is finished and with exactly its last declared fix. They have a campaign name
of their own and go to ``<main records stem>_rerun.jsonl``.

An exception that nothing handles halts the campaign (``state=halted`` and a line in
``<records stem>_halts.jsonl``), so cron does not repeat it. The attempt's checkpoint is
kept. An interrupt or a kill is not one: the next start resumes.

Tasks are loaded, and the official grader reads them, from the verified local
copy of the pinned dataset revision (``scripts/snapshot_dataset.py`` writes it;
``--dataset-dir``, default ``<state_dir>/datasets``). Neither touches the Hub
during a campaign; the copy's revision and sha256 go into every record.
"""

from __future__ import annotations

import argparse
import functools
import json
import shutil
import subprocess
import sys
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.config import get_settings  # noqa: E402
from devagent.llm.gateway import LLMGateway  # noqa: E402
from devagent.llm.providers.gemini import GeminiProvider  # noqa: E402
from devagent.llm.ratelimit import RateLimiter  # noqa: E402
from devagent.swe.baseline import OUTPUT_TOKEN_CAP, THINKING_LEVEL, Caps  # noqa: E402
from devagent.swe.baseline_b0 import (  # noqa: E402
    MINI_SWE_AGENT_VERSION,
    b0_config,
    config_fingerprint,
)
from devagent.swe.campaign import (  # noqa: E402
    CONDITIONS,
    KNOWN_CONDITIONS,
    RECORD_SCHEMA,
    CacheOnlyProvider,
    Campaign,
    CampaignStop,
    ExecLog,
    ModeError,
    RecordStore,
    ReplayDivergence,
    changed_since,
    dev_task_ids,
    eval_task_ids,
    git_revision,
    ids_digest,
    normalise,
    replay_record,
    select_dev_tasks,
    tree_problem,
)
from devagent.swe.dataset_copy import (  # noqa: E402
    DatasetCopy,
    DatasetCopyError,
    open_dataset_copy,
    read_dataset_copy,
)
from devagent.swe.evaluation import open_attempts  # noqa: E402
from devagent.swe.grading import OfficialGrader, grade_ours  # noqa: E402
from devagent.swe.incomplete import (  # noqa: E402
    UNEXPECTED,
    campaign_lock,
    load_declared,
    record_halt,
)
from devagent.swe.metrics import scored  # noqa: E402
from devagent.swe.patch import PATCH_RULE_VERSION  # noqa: E402
from devagent.swe.pipeline import P_BUDGETS, P_GRAPH_VERSION  # noqa: E402
from devagent.swe.pipeline.prompts import role_prompt_fingerprints  # noqa: E402
from devagent.swe.preflight import first_problem  # noqa: E402
from devagent.swe.prompting import SWE_B1_SYSTEM_V2, SWE_TASK_V2  # noqa: E402
from devagent.swe.rerun import (  # noqa: E402
    Plan,
    PlanError,
    load_plan,
    main_records,
    rerun_records,
)
from devagent.swe.sandbox import (  # noqa: E402
    DockerSandbox,
    SandboxError,
    cleanup_campaign,
    pull_image,
    remove_image,
)
from devagent.swe.tasks import tasks_from_splits  # noqa: E402

POOLS = ROOT / "experiments" / "w1" / "swe_pools_draft.json"
VALIDATION = ROOT / "experiments" / "w1" / "harness_validation.json"
TOOLS = Path.home() / ".cache" / "devagent" / "tools" / "swebench-fork"
OFFICIAL_COMMIT = "e4907b7a90eafaa1f0a6428fd04fe31cdd8b4284"
SMOKE_TASK = "huggingface__huggingface_hub-4056"
DEV_MODEL = "gemini-3.1-flash-lite"
#: W3 T1 (DECISIONS.md, 2026-12-17 pre-registration): B1 on the evaluation model,
#: on the 8 W2 development tasks in W2's order. The only way this script sends a
#: request to gemini-3.5; the date allowance in config/rate_limits.json does the rest.
PROBE_SELECTION = "w3-probe"
PROBE_MODEL = "gemini-3.5-flash-lite"
PROBE_CONDITIONS = ["B1"]
#: W3 P probe (DECISIONS.md, 2026-12-18 pre-registration): P on the evaluation
#: model, on the same 8 tasks in the same order; the 2026-12-18 allowance applies.
P_PROBE_SELECTION = "w3-p-probe"
P_PROBE_CONDITIONS = ["P"]
#: W3 P model-selection probe (DECISIONS.md, 2026-12-19 pre-registration): P v2 on
#: both models, on the same 8 tasks in the same order; the 2026-12-22 allowances apply.
P_SELECT_SELECTION = "w3-p-select"
#: W3 B0 control (DECISIONS.md, 2026-12-23 pre-registration): B0 on both models,
#: on the first 8 valid tasks of revision 5's development draw, in draw order.
CONTROL_SELECTION = "w3-b0-control"
CONTROL_CONDITIONS = ["B0"]
R5_DEVELOPMENT = ROOT / "experiments" / "w3" / "r5_development_pool.json"
CONTROL_VALIDATION = ROOT / "experiments" / "w3" / "r5_control_validation.json"
#: P v3's one development check (DECISIONS.md, 2026-12-24 pre-registration): B1 and P
#: on 3.1, on the first 5 valid development tasks the control did not use.
P_V3_CHECK_SELECTION = "w3-p-v3-check"
P_V3_CHECK_CONDITIONS = ["B1", "P"]
P_V3_CHECK_VALIDATION = ROOT / "experiments" / "w3" / "r5_p_v3_check_validation.json"
#: Per-attempt timeout of a provider call. Thinking makes calls longer, and a
#: timed-out call is retried, which spends another request (plan revision 5).
CALL_TIMEOUT_S = 300.0
#: Every pre-registered W3 selection, with its conditions. Only these can reach
#: gemini-3.5, on the models below.
EVAL_MODEL_SELECTIONS = {
    PROBE_SELECTION: PROBE_CONDITIONS,
    P_PROBE_SELECTION: P_PROBE_CONDITIONS,
    P_SELECT_SELECTION: P_PROBE_CONDITIONS,
    CONTROL_SELECTION: CONTROL_CONDITIONS,
    P_V3_CHECK_SELECTION: P_V3_CHECK_CONDITIONS,
}
#: The models each of those selections may run on.
SELECTION_MODELS = {
    PROBE_SELECTION: (PROBE_MODEL,),
    P_PROBE_SELECTION: (PROBE_MODEL,),
    P_SELECT_SELECTION: (PROBE_MODEL, DEV_MODEL),
    CONTROL_SELECTION: (PROBE_MODEL, DEV_MODEL),
    P_V3_CHECK_SELECTION: (DEV_MODEL,),
}
#: Selections that run only from a clean, committed tree, and stop rather than
#: write a record from a changed one (owner, 18 Dec 2026).
CLEAN_TREE_SELECTIONS = frozenset({P_SELECT_SELECTION, CONTROL_SELECTION, P_V3_CHECK_SELECTION})
W2_DEV_HEADER = ROOT / "experiments" / "w2" / "dev_records_campaign.json"
#: The manifest status of a rehearsal of ``--mode eval`` on development tasks.
REHEARSAL = "rehearsal"
#: ``--mode eval`` compares these three and nothing else (pre-registration).
EVAL_CONDITIONS = ["B0", "B1", "P"]
#: Files a resumed ``--mode eval`` campaign needs unchanged since its start commit, with
#: its manifest. Records and other documents may be committed in between.
LOCKED_PATHS = (
    "backend",
    "scripts",
    "config",
    "pyproject.toml",
    "docs/plan/PREREGISTRATION.md",
)
#: The keys a resumed campaign must not change.
FIXED = (
    "mode",
    "seed",
    "model",
    "conditions",
    "tasks",
    "caps",
    "thinking_level",
    "max_output_tokens",
    "call_timeout_s",
    "prompts",
    "patch_rule",
    "dataset",
    "manifest",
    "rerun",
)


#: Stops a later run may resume without review (quota, outage, container); any
#: other stop (an error, a grader disagreement, grading failure, repeated
#: infrastructure endings, a provider outage of 24 hours) halts the campaign until the owner has looked.
RESUMABLE_STOPS = frozenset(
    {
        "daily call floor",
        "ledger quota",
        "server quota",
        "preflight",
        "sandbox",
        "image download",
        "provider outage",
    }  # fmt: skip
)
#: Exit code when the preflight finds DNS or Docker down before anything runs.
PREFLIGHT_EXIT = 4
#: Exit code when another run of the same campaign holds its lock.
LOCKED_EXIT = 5


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _one_line(text: str) -> str:
    return " ".join(text.split())[:300]


def status_line(
    *,
    name: str,
    state: str,
    records: Sequence[dict[str, Any]],
    total: int,
    model: str,
    remaining: Optional[int],
    usage: dict[str, int],
    last_error: Optional[str],
) -> str:
    """One line: when, state, attempts done, today's room and ledger, last error."""
    done = len({(r["task_id"], r["condition"]) for r in scored(records)})
    error = _one_line(last_error or "-")
    return (
        f"{_now()} campaign={name} state={state} done={done}/{total} "
        f"remaining_today={remaining} ledger={model}:{usage.get('requests', 0)}req/"
        f"{usage.get('tokens', 0)}tok last_error={error}"
    )


def status_file(args: argparse.Namespace, settings) -> Path:
    if args.status_file:
        return Path(args.status_file)
    return settings.state_dir / "campaigns" / f"{args.name}.status"


def write_status(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(line + "\n", encoding="utf-8")
    tmp.replace(path)


def last_error_of(record: dict[str, Any]) -> Optional[str]:
    if record.get("status") in ("infrastructure", "error"):
        why = record.get("infrastructure_reason") or record.get("error") or ""
        return f"{record.get('attempt_id')}: {record['status']} {why}".strip()
    return None


class StatusRecordStore(RecordStore):
    """A record store that reports after every appended attempt."""

    def __init__(self, path: Path, on_append):
        super().__init__(path)
        self.on_append = on_append

    def append(self, record) -> None:
        super().append(record)
        self.on_append(dict(record))


def dataset_copy(args: argparse.Namespace, settings) -> DatasetCopy:
    """The verified copy of the pinned revision (no network)."""
    directory = Path(args.dataset_dir) if args.dataset_dir else settings.state_dir / "datasets"
    return open_dataset_copy(directory)


def load_tasks(ids: Sequence[str], copy: DatasetCopy) -> dict[str, Any]:
    """Only the rows of ``ids`` are normalised; nothing else is kept."""
    wanted = set(ids)
    rows = read_dataset_copy(copy)
    rows = {s: [r for r in items if r["instance_id"] in wanted] for s, items in rows.items()}
    tasks = {t.instance_id: t for t in tasks_from_splits(rows)}
    missing = sorted(wanted - set(tasks))
    if missing:
        raise ModeError(f"not in the dataset: {missing}")
    return tasks


def prompts(conditions: Sequence[str] = ()) -> dict[str, Any]:
    out: dict[str, Any] = {
        "B1": {
            SWE_B1_SYSTEM_V2.key: SWE_B1_SYSTEM_V2.fingerprint,
            SWE_TASK_V2.key: SWE_TASK_V2.fingerprint,
        },
        "B0": {
            "mini_swe_agent": MINI_SWE_AGENT_VERSION,
            "config": config_fingerprint(b0_config()),
        },
    }
    if "P" in conditions:
        # Only campaigns that run P carry it, so earlier campaign headers still match.
        out["P"] = {
            "roles": {r: v["fingerprint"] for r, v in role_prompt_fingerprints().items()},
            "graph_version": P_GRAPH_VERSION,
            "budgets": P_BUDGETS[P_GRAPH_VERSION].model_dump(),
        }
    return out


def select(args: argparse.Namespace) -> tuple[list[str], list[str]]:
    pools = json.loads(Path(args.pools_file).read_text(encoding="utf-8"))
    held: list[str] = []
    if args.select in (CONTROL_SELECTION, P_V3_CHECK_SELECTION):
        # Checked against revision 5's development pool; the W1 evaluation list
        # stays refused.
        r5 = json.loads(R5_DEVELOPMENT.read_text(encoding="utf-8"))
        path, key = (
            (CONTROL_VALIDATION, "control_set")
            if args.select == CONTROL_SELECTION
            else (P_V3_CHECK_VALIDATION, "check_set")
        )
        ids = list(json.loads(path.read_text(encoding="utf-8"))[key])
        pools = {"evaluation": pools["evaluation"], "development": r5["development"]}
        return dev_task_ids(pools, ids), held
    if args.select == "w2-dev":
        validation = json.loads(Path(args.validation_file).read_text(encoding="utf-8"))
        validated = [t["instance_id"] for t in validation["tasks"] if t["valid"]]
        ids, held = select_dev_tasks(validated, exclude=[SMOKE_TASK], hold_back=1, seed=args.seed)
    elif args.select in EVAL_MODEL_SELECTIONS:
        ids = list(json.loads(W2_DEV_HEADER.read_text(encoding="utf-8"))["tasks"])
    else:
        ids = list(args.tasks)
    return dev_task_ids(pools, ids), held


def with_report_copy(grader: OfficialGrader, reports: Path):
    """Keep a copy of every official report beside the records."""

    def grade(task, patch, label):
        verdict = grader(task, patch, label)
        source = verdict.get("report_path")
        if source and Path(source).exists():
            reports.mkdir(parents=True, exist_ok=True)
            target = reports / f"{verdict['run_id']}.json"
            shutil.copyfile(source, target)
            verdict["report_copy"] = target.as_posix()
        return verdict

    return grade


def header_path(records: Path) -> Path:
    return records.with_name(f"{records.stem}_campaign.json")


def check_header(
    path: Path, header: dict[str, Any], change: Optional[dict[str, Any]] = None
) -> None:
    """Write the header at the first start; later, refuse another configuration.

    ``change`` is a fault fix that :func:`code_lock` allowed; it is added to the header.
    """
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        changed = [k for k in FIXED if old.get(k) != header.get(k)]
        if changed:
            raise ModeError(f"the campaign's configuration changed since it started: {changed}")
        if change is None:
            return
        header = {**old, "code_changes": [*old.get("code_changes", []), change]}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(header, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def path_in_head(file: Path) -> Optional[str]:
    """The file's path in HEAD, or ``None`` if git does not have it there."""
    try:
        path = file.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return None
    tracked = subprocess.run(
        ["git", "cat-file", "-e", f"HEAD:{path}"], cwd=ROOT, capture_output=True, check=False
    )
    return path if tracked.returncode == 0 else None


def locked_paths(args: argparse.Namespace) -> list[str]:
    manifest = path_in_head(Path(args.manifest))
    return [*LOCKED_PATHS, *([manifest] if manifest else [])]


def check_rerun(
    args: argparse.Namespace, manifest: dict[str, Any], batch_tasks: Sequence[str]
) -> tuple[Plan, dict[str, Any]]:
    """The plan and the main campaign's header, if decision 9 allows the re-runs now."""
    file = Path(args.rerun_plan)
    main = main_records(file)
    plan = load_plan(file)
    path = path_in_head(file)
    if path is None:
        raise PlanError(f"commit the plan first: {file} is not in HEAD")
    locked = locked_paths(args)
    if any(path == p or path.startswith(f"{p}/") for p in locked):
        raise PlanError(f"the plan must lie outside the locked paths: {path}")
    if not header_path(main).exists():
        raise PlanError(f"no main campaign at {header_path(main)}")
    header = json.loads(header_path(main).read_text(encoding="utf-8"))
    if Path(args.records).resolve() != rerun_records(main).resolve():
        raise PlanError(f"the re-runs of {main.name} go to {rerun_records(main)}")
    if args.name == header["campaign_id"]:
        raise PlanError("the re-runs need a campaign name of its own, not the main campaign's")
    plan.check_against(header)
    if header.get("manifest") != manifest or header["tasks"] != list(batch_tasks):
        raise PlanError("the re-runs need the main campaign's manifest and batch")
    if list(args.conditions) != plan.conditions:
        raise PlanError(f"this plan runs only --conditions {' '.join(plan.conditions)}")
    waiting = open_attempts(header, RecordStore(main).load(), load_declared(main))
    if waiting:
        total = len(header["tasks"]) * len(header["conditions"])
        raise PlanError(
            f"{header['campaign_id']} is not finished: {len(waiting)} of {total} attempts are "
            "neither scored nor declared incomplete"
        )
    # The last fix holds the earlier ones too, so the code must equal that one.
    last = header["code_changes"][-1]["to"]
    changed = changed_since(ROOT, last, locked)
    if changed:
        raise PlanError(
            f"locked files differ from the declared fix {last[:7]}: {', '.join(changed[:5])}"
        )
    for fault in plan.faults:
        if not changed_since(ROOT, fault["fix_commit"], [path]):
            raise PlanError(f"commit the plan after the fix {fault['fix_commit'][:7]}")
    return plan, header


def describe_plan(plan: Plan, header: dict[str, Any]) -> str:
    """Counts and changed files, never a task."""
    files = {c["to"]: c["files"] for c in header["code_changes"]}
    n = len(plan.attempts)
    lines = [f"re-run plan {plan.hash}: {n} attempt{'s' if n != 1 else ''} of {plan.campaign}"]
    for fault in plan.faults:
        shared = "touches" if fault["touches_shared_code"] else "does not touch"
        lines += [
            f"  fix {fault['fix_commit'][:7]}, {len(fault['tasks'])} task(s), "
            f"{' '.join(fault['conditions'])}. It {shared} code the conditions share, "
            f"confirmed by {fault['confirmed_by']}. Changed files:",
            *(f"    {f}" for f in files[fault["fix_commit"]]),
        ]
    return "\n".join(lines)


def check_same_settings(main: dict[str, Any], header: dict[str, Any]) -> None:
    """The re-runs differ from the main campaign in nothing but their attempts."""
    own = {"conditions", "tasks", "prompts", "rerun"}
    keys = [k for k in (*FIXED, "official_harness") if k not in own]
    changed = [k for k in keys if main.get(k) != header.get(k)]
    if any(main["prompts"].get(c) != header["prompts"][c] for c in header["conditions"]):
        changed.append("prompts")
    if changed:
        raise PlanError(f"the re-runs differ from the main campaign in: {changed}")


def code_lock(args: argparse.Namespace, commit: str) -> Optional[dict[str, Any]]:
    """The fault fix to save in the header, if the locked files changed and one was declared.

    The tree is already known to match ``commit`` (HEAD), so comparing commits is enough.
    """
    reason = args.fault_fix
    if reason is not None and not reason.strip():
        raise ModeError("--fault-fix needs a reason")
    records = Path(args.records)
    path = header_path(records)
    if not path.exists():
        if records.exists():
            raise ModeError(f"there are records but no campaign header at {path}")
        if reason is not None:
            raise ModeError("--fault-fix is for a resume: the campaign has not started")
        return None
    header = json.loads(path.read_text(encoding="utf-8"))
    changes = header.get("code_changes") or []
    base = changes[-1]["to"] if changes else header["git_revision_at_start"]["commit"]
    files = changed_since(ROOT, base, locked_paths(args))
    if not files:
        if reason is not None:
            raise ModeError(f"--fault-fix: nothing changed in the locked files since {base[:7]}")
        return None
    if reason is None:
        more = f" and {len(files) - 5} more" if len(files) > 5 else ""
        raise ModeError(
            f"locked files changed since commit {base[:7]}: {', '.join(files[:5])}{more}. "
            "Only a fault fix may change them during a campaign (--fault-fix REASON)"
        )
    return {"from": base, "to": commit, "reason": reason.strip(), "files": files, "at": _now()}


def gateway(settings, *, replay: bool) -> tuple[LLMGateway, Optional[RateLimiter], Any]:
    provider = GeminiProvider(
        api_key=settings.provider_api_key.get_secret_value(),
        base_url=settings.provider_base_url,
        timeout_seconds=CALL_TIMEOUT_S,
    )
    if replay:
        offline = CacheOnlyProvider(provider)
        return (
            LLMGateway(settings, primary=offline, fallback=None, rate_limiter=None),
            None,
            offline,
        )
    limiter = RateLimiter.from_settings(settings)
    built = LLMGateway(settings, primary=provider, fallback=None, rate_limiter=limiter)
    return built, limiter, provider


def no_tree_problem() -> Optional[str]:
    return None


def refuse_dirty(args: argparse.Namespace, problem: str) -> int:
    what = "--mode eval" if args.mode == "eval" else f"--select {args.select}"
    print(f"error: {what} runs only from a clean, committed tree: {problem}", file=sys.stderr)
    return 2


def needs_clean_tree(args: argparse.Namespace) -> bool:
    return args.mode == "eval" or args.select in CLEAN_TREE_SELECTIONS


def own_outputs(records: Path) -> list[str]:
    """The repository paths a campaign writing ``records`` creates itself."""
    try:
        rel = records.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        raise ModeError(f"the records must be inside the repository, not at {records}") from None
    stem = rel[: -len(".jsonl")] if rel.endswith(".jsonl") else rel
    return [
        rel,
        f"{stem}_campaign.json",
        f"{stem}_official_reports/",
        f"{stem}_replay.json",
        f"{stem}_halts.jsonl",
        f"{stem}_incomplete.json",
    ]


def check_rehearsal(manifest: dict[str, Any], name: str) -> None:
    """A rehearsal is named as one and uses development tasks only; an evaluation is neither."""
    rehearsal = manifest.get("status") == REHEARSAL
    if rehearsal != (REHEARSAL in name):
        raise ModeError(
            f"a {REHEARSAL} manifest needs a campaign name with {REHEARSAL!r} in it"
            if rehearsal
            else f"the campaign name says {REHEARSAL!r}, but the manifest is not a {REHEARSAL}"
        )
    if rehearsal:
        w1 = json.loads(POOLS.read_text(encoding="utf-8"))
        r5 = json.loads(R5_DEVELOPMENT.read_text(encoding="utf-8"))
        pools = {
            "evaluation": w1["evaluation"],
            "development": w1["development"] + r5["development"],
        }
        listed = [e["instance_id"] for p in ("evaluation", "development") for e in manifest[p]]
        dev_task_ids(pools, listed)


@dataclass
class Start:
    """One start of the runner: what the report of an unexpected exception needs."""

    started_at: str
    commit: str = "unknown"
    campaign: Optional[Campaign] = None
    #: Writes the status file with a state, once everything it counts is known.
    report: Optional[Callable[[str], None]] = None
    last_error: Optional[str] = None


def guarded_run(args: argparse.Namespace, settings, ids: list[str], held: list[str]) -> int:
    """:func:`run`, with any unexpected exception turned into a halt."""
    start = Start(started_at=_now())
    try:
        return run(args, settings, ids, held, start)
    except (ModeError, DatasetCopyError):
        raise  # a refusal, not a crash
    except Exception as error:
        traceback.print_exc()
        halt_on_crash(args, settings, start, error)
        return 3


def halt_on_crash(args: argparse.Namespace, settings, start: Start, error: Exception) -> None:
    """``state=halted`` first (it is what stops cron), then the halt's line."""
    task_id, condition = start.campaign.current if start.campaign else (None, None)
    where = f" on {task_id} {condition}" if condition else ""
    start.last_error = f"{UNEXPECTED}{where}: {type(error).__name__}: {error}"
    try:
        if start.report is None:
            raise LookupError("the run stopped before it could count its attempts")
        start.report("halted")
    except Exception:  # what crashed the run may break its report too
        write_status(
            status_file(args, settings),
            f"{_now()} campaign={args.name} state=halted last_error={_one_line(start.last_error)}",
        )
    record_halt(
        Path(args.records), started_at=start.started_at, commit=start.commit, reason=UNEXPECTED,
        detail=str(error)[:500], task_id=task_id, condition=condition, exception=error,
    )  # fmt: skip
    print(f"stopped: {start.last_error}", flush=True)


def run(args: argparse.Namespace, settings, ids: list[str], held: list[str], start: Start) -> int:
    git = git_revision(ROOT)
    start.commit = git["commit"]
    change: Optional[dict[str, Any]] = None
    plan: Optional[Plan] = None
    main_header: dict[str, Any] = {}
    tree_check: Callable[[], Optional[str]] = no_tree_problem
    if needs_clean_tree(args):
        # Clean means HEAD with no change but this campaign's own outputs (which
        # a resumed campaign already has); the record's ``dirty`` says the same.
        own = own_outputs(Path(args.records))
        problem = tree_problem(ROOT, git["commit"], own)
        if problem:
            return refuse_dirty(args, problem)
        git = {"commit": git["commit"], "dirty": False}
        tree_check = functools.partial(tree_problem, ROOT, git["commit"], own)
    copy = dataset_copy(args, settings)
    manifest_record: Optional[dict[str, Any]] = None
    if args.mode == "dev":
        tasks = load_tasks(ids, copy)
    else:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        check_rehearsal(manifest, args.name)
        every = [e["instance_id"] for p in ("evaluation", "development") for e in manifest[p]]
        tasks = load_tasks(every, copy)
        ids = eval_task_ids(manifest, tasks, git, batch=args.batch, dataset_revision=copy.revision)
        manifest_record = {
            "hash": manifest["manifest_hash"],
            "status": manifest["status"],
            "batch": args.batch,
        }
        if args.rerun_plan:
            plan, main_header = check_rerun(args, manifest_record, ids)
            ids = [t for t in ids if t in plan.tasks]
            print(describe_plan(plan, main_header), flush=True)
        change = code_lock(args, git["commit"])
        if args.check_only:
            print(
                f"--mode eval selects {len(ids)} task{'s' if len(ids) != 1 else ''}: "
                f"{ids_digest(ids)}\nmanifest ({manifest['status']}, batch {args.batch}): "
                f"{manifest['manifest_hash']}, matches its tasks"
            )
            return 0
        if path_in_head(Path(args.manifest)) is None:
            raise ModeError(f"commit the manifest first: {args.manifest} is not in HEAD")

    official_python = Path(args.official_python)
    if not official_python.exists():
        print(f"error: no official grader at {official_python}", file=sys.stderr)
        return 2

    built, limiter, _ = gateway(settings, replay=False)
    assert limiter is not None
    if limiter.remaining_today(args.model) is None:
        print(f"error: no daily request limit is configured for {args.model}", file=sys.stderr)
        return 2

    records = Path(args.records)
    status_path = status_file(args, settings)
    declared = {(d["task_id"], d["condition"]) for d in load_declared(records)}
    for task_id, condition in sorted(declared):
        print(f"skipped, declared incomplete: {task_id} {condition}", flush=True)
    every_attempt = {(t, c) for t in ids for c in args.conditions}
    unplanned = every_attempt - plan.attempts if plan else set()
    total = len(every_attempt) - len(unplanned) - len(declared)

    def report(state: str) -> None:
        write_status(
            status_path,
            status_line(
                name=args.name, state=state, records=RecordStore(records).load(), total=total,
                model=args.model, remaining=limiter.remaining_today(args.model),
                usage=limiter.usage(args.model), last_error=start.last_error,
            ),
        )  # fmt: skip

    start.report = report

    problem = first_problem()
    if problem:
        start.last_error = f"preflight: {problem}"
        report("waiting")
        print(f"error: preflight: {problem} (no call was made)", file=sys.stderr)
        return PREFLIGHT_EXIT

    def on_append(record: dict[str, Any]) -> None:
        start.last_error = last_error_of(record) or start.last_error
        report("running")

    caps = Caps()
    header = {
        "schema": RECORD_SCHEMA,
        "campaign_id": args.name,
        "created_at": _now(),
        "mode": args.mode,
        "seed": args.seed,
        "model": args.model,
        "temperature": "provider default",
        "thinking_level": THINKING_LEVEL,
        "max_output_tokens": OUTPUT_TOKEN_CAP,
        "call_timeout_s": CALL_TIMEOUT_S,
        "conditions": list(args.conditions),
        "tasks": ids,
        "held_back": held,
        "caps": caps.model_dump(),
        "prompts": prompts(args.conditions),
        "interface_shown": False,
        "patch_rule": PATCH_RULE_VERSION,
        "dataset": copy.describe(),
        "official_harness": {
            "repo": "github.com/SWE-rebench/SWE-bench-fork",
            "commit": OFFICIAL_COMMIT,
        },
        "git_revision_at_start": git,
        "min_calls_remaining": args.min_calls,
        **({"manifest": manifest_record} if manifest_record else {}),
        **({"rerun": {"campaign": plan.campaign, "plan_hash": plan.hash}} if plan else {}),
    }
    if plan:
        check_same_settings(main_header, header)
    check_header(header_path(records), header, change)
    try:
        leftovers = cleanup_campaign(args.name, ids)
    except SandboxError as error:
        start.last_error = f"leftover containers: {error}"
        report("waiting")
        print(f"error: leftover containers: {error} (no call was made)", file=sys.stderr)
        return PREFLIGHT_EXIT
    if leftovers:
        print(f"removed leftover containers: {', '.join(leftovers)}", flush=True)
    sandbox = functools.partial(DockerSandbox, campaign=args.name)

    official = OfficialGrader(
        python=official_python,
        workdir=Path(args.official_workdir),
        run_prefix=args.name,
        dataset=copy,
    )
    reports = records.parent / f"{records.stem}_official_reports"
    campaign = Campaign(
        campaign_id=args.name,
        mode=args.mode,
        seed=args.seed,
        model_name=args.model,
        task_ids=ids,
        load_task=tasks.__getitem__,
        gateway=built,
        sandbox_factory=sandbox,
        ours=functools.partial(grade_ours, sandbox_factory=sandbox),
        official=with_report_copy(official, reports),
        records=StatusRecordStore(records, on_append),
        work_dir=Path(args.work_dir) / args.name,
        git=git,
        remaining_today=lambda: limiter.remaining_today(args.model) or 0,
        pull=lambda image: print(f"    pulled {pull_image(image).image}", flush=True),
        prune=(lambda image: None) if args.no_prune else remove_image,
        conditions=list(args.conditions),
        caps=caps,
        min_calls_remaining=args.min_calls,
        dataset=header["dataset"],
        log=functools.partial(print, flush=True),
        preflight=first_problem,
        tree_check=tree_check,
        manifest=manifest_record,
        skip=frozenset(declared | unplanned),
    )
    start.campaign = campaign
    try:
        result = campaign.run()
    except CampaignStop as stop:
        start.last_error = f"{stop.reason}: {stop.detail}"
        halted = stop.reason not in RESUMABLE_STOPS
        if halted:
            record_halt(
                records, started_at=start.started_at, commit=git["commit"], reason=stop.reason,
                detail=stop.detail, task_id=stop.task_id, condition=stop.condition,
            )  # fmt: skip
        report("halted" if halted else "waiting")
        print(f"stopped: {stop}", flush=True)
        print(f"ledger: {args.model} {limiter.usage(args.model)}", flush=True)
        return 3
    report("done")
    print(f"done: {result}; ledger: {args.model} {limiter.usage(args.model)}", flush=True)
    return 0


def replay(args: argparse.Namespace, settings) -> int:
    records = RecordStore(Path(args.records)).load()
    final = [r for r in records if not r.get("superseded") and r.get("outcome")]
    tasks = load_tasks(sorted({r["task_id"] for r in final}), dataset_copy(args, settings))
    built, _, offline = gateway(settings, replay=True)
    work = Path(args.work_dir) / args.name
    results = []
    for record in final:
        entry: dict[str, Any] = {"attempt_id": record["attempt_id"]}
        if record.get("cap_hit") == "wall_time":
            entry["result"] = "not replayable: ended on the time cap"
        else:
            try:
                replayed = replay_record(
                    record,
                    task=tasks[record["task_id"]],
                    gateway=built,
                    exec_entries=ExecLog(work / "exec" / f"{record['attempt_id']}.jsonl").entries(),
                )
                same = normalise(replayed) == normalise(record)
                entry["result"] = "identical" if same else "different"
                if not same:
                    a, b = normalise(record), normalise(replayed)
                    entry["fields"] = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
            except ReplayDivergence as error:
                entry["result"], entry["detail"] = "diverged", str(error)[:500]
        print(f"  {entry['attempt_id']}: {entry['result']}", flush=True)
        results.append(entry)
    report = {
        "generated_at": _now(),
        "records": args.records,
        "attempts": len(final),
        "identical": sum(1 for r in results if r["result"] == "identical"),
        "provider_calls": offline.calls,
        "results": results,
    }
    out = Path(args.records)
    out = out.with_name(f"{out.stem}_replay.json")
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    replayable = [r for r in results if not r["result"].startswith("not replayable")]
    ok = all(r["result"] == "identical" for r in replayable) and offline.calls == 0
    print(f"replay: {report['identical']}/{len(replayable)} identical; {out}", flush=True)
    return 0 if ok else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("dev", "eval"), default="dev")
    parser.add_argument("--name", required=True, help="campaign id (also the work directory)")
    parser.add_argument("--records", required=True)
    chosen = parser.add_mutually_exclusive_group()
    chosen.add_argument("--tasks", nargs="+")
    chosen.add_argument("--select", choices=("w2-dev", *EVAL_MODEL_SELECTIONS))
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--model", default=DEV_MODEL)
    parser.add_argument(
        "--conditions", nargs="+", choices=KNOWN_CONDITIONS, default=list(CONDITIONS)
    )
    parser.add_argument("--pools-file", default=str(POOLS))
    parser.add_argument("--validation-file", default=str(VALIDATION))
    parser.add_argument("--manifest", help="--mode eval: the frozen manifest")
    parser.add_argument("--batch", help="--mode eval: one batch of the evaluation list")
    parser.add_argument(
        "--check-only", action="store_true", help="--mode eval: check the selection and stop"
    )
    parser.add_argument(
        "--fault-fix", metavar="REASON", help="--mode eval: resume once over a fix of a fault "
        "(pre-registration, decision 9); saved in the campaign's header"
    )  # fmt: skip
    parser.add_argument(
        "--rerun-plan", metavar="PLAN", help="--mode eval: run a fault's re-runs from this "
        "committed plan, <main records stem>_rerun_plan.json"
    )  # fmt: skip
    parser.add_argument("--min-calls", type=int, default=60)
    parser.add_argument("--no-prune", action="store_true")
    parser.add_argument("--work-dir", default=str(ROOT / ".cache" / "devagent" / "campaigns"))
    parser.add_argument("--official-python", default=str(TOOLS / "venv" / "bin" / "python"))
    parser.add_argument("--official-workdir", default=str(TOOLS / "runs"))
    parser.add_argument(
        "--dataset-dir", help="the pinned dataset copy (default <state_dir>/datasets)"
    )
    parser.add_argument("--replay", action="store_true")
    parser.add_argument(
        "--status-file", help="one-line status, rewritten after every attempt "
        "(default <state_dir>/campaigns/<name>.status)"
    )  # fmt: skip
    args = parser.parse_args(argv)

    if args.select in EVAL_MODEL_SELECTIONS:
        wanted = EVAL_MODEL_SELECTIONS[args.select]
        models = SELECTION_MODELS[args.select]
        if args.mode != "dev" or args.model not in models or list(args.conditions) != wanted:
            print(
                f"error: --select {args.select} runs only {' '.join(wanted)} on "
                f"{' or '.join(models)} in --mode dev (DECISIONS.md, W3 probe pre-registrations)",
                file=sys.stderr,
            )
            return 2
    elif args.model.startswith("gemini-3.5"):
        print("error: no requests to gemini-3.5 before W4", file=sys.stderr)
        return 2
    if not args.replay:
        if args.mode == "dev" and not (args.tasks or args.select):
            parser.error("--mode dev needs --tasks or --select")
        if args.mode == "eval" and not args.manifest:
            parser.error("--mode eval needs --manifest")
        if args.check_only and args.mode != "eval":
            parser.error("--check-only is for --mode eval")
        if args.fault_fix is not None and args.mode != "eval":
            parser.error("--fault-fix is for --mode eval")
        if args.rerun_plan and args.mode != "eval":
            parser.error("--rerun-plan is for --mode eval")
        if args.rerun_plan and args.fault_fix is not None:
            print("error: --fault-fix is for the main campaign, not its re-runs", file=sys.stderr)
            return 2
        if args.mode == "eval" and not args.rerun_plan and args.conditions != EVAL_CONDITIONS:
            print(
                f"error: --mode eval runs only --conditions {' '.join(EVAL_CONDITIONS)}",
                file=sys.stderr,
            )
            return 2
    try:
        if needs_clean_tree(args) and not args.replay:
            # Refused before anything is read; run() checks again and keeps checking.
            own = own_outputs(Path(args.records))
            problem = tree_problem(ROOT, git_revision(ROOT)["commit"], own)
            if problem:
                return refuse_dirty(args, problem)
        # Task IDs are checked against the pools before anything else is read.
        ids, held = select(args) if args.mode == "dev" and not args.replay else ([], [])
        settings = get_settings()
        if not (settings.cache_enabled and settings.cache_persist):
            print("error: the response cache must be on and persistent (replay)", file=sys.stderr)
            return 2
        if args.replay:
            return replay(args, settings)
        if args.check_only:
            return run(args, settings, ids, held, Start(started_at=_now()))
        with campaign_lock(settings.state_dir / "campaigns" / f"{args.name}.lock") as held_lock:
            if not held_lock:
                print(f"error: another run of {args.name} is alive", file=sys.stderr)
                return LOCKED_EXIT
            return guarded_run(args, settings, ids, held)
    except (ModeError, DatasetCopyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
