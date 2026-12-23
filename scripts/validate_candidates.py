#!/usr/bin/env python3
"""W3 T3: validate tasks with gold (x3) and empty runs under both graders, no model.

    # the 4 development tasks W1 did not validate
    python scripts/validate_candidates.py --pool development
    # the 50 evaluation candidates, in draw order
    python scripts/validate_candidates.py --pool evaluation --w3-validation

Pre-registered in docs/DECISIONS.md (2026-12-17, "T3 validation"). Results go to
``experiments/w3/validation_report.json`` and ``.md`` after every task; a re-run
resumes, skipping every task already classified valid or invalid. A task left
unclassified (an infrastructure error, such as a download that kept failing) is
run again after the others, for up to ``--passes`` passes. Before each task the
script checks that Docker answers and that DNS resolves the registry; if not, it
waits up to ``--wait-hours``, then stops without recording anything for that task
(an outage is not a validation outcome).

To pause it, create ``<out stem>.pause`` beside the report: the running task is
finished and recorded, then the script exits with code 5. Remove the file and run
the same command to go on.

Images are pulled and removed one at a time. An image that was already on disk
before its task is kept. Batch A = the first 30 valid evaluation candidates in
draw order. No frozen manifest is written.
This is the only code allowed to load evaluation-pool tasks in W3, and only with
``--w3-validation``.
"""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.candidates import (  # noqa: E402
    EMPTY_CHECK_PATCH,
    amend_pull_failures_from_log,
    validate_candidate,
)
from devagent.swe.dataset_copy import (  # noqa: E402
    DatasetCopyError,
    open_dataset_copy,
    read_dataset_copy,
)
from devagent.swe.grading import OfficialGrader, grade_ours  # noqa: E402
from devagent.swe.patch import PATCH_RULE_VERSION  # noqa: E402
from devagent.swe.preflight import DNS_WAIT_S, dns_problems  # noqa: E402
from devagent.swe.sandbox import pull_image, remove_image  # noqa: E402
from devagent.swe.tasks import tasks_from_splits  # noqa: E402

POOLS = ROOT / "experiments" / "w1" / "swe_pools_draft.json"
W1_VALIDATION = ROOT / "experiments" / "w1" / "harness_validation.json"
OUT = ROOT / "experiments" / "w3" / "validation_report.json"
TOOLS = Path.home() / ".cache" / "devagent" / "tools" / "swebench-fork"
OFFICIAL_COMMIT = "e4907b7a90eafaa1f0a6428fd04fe31cdd8b4284"
BATCH_A_SIZE = 30
FINAL = ("valid", "invalid")
DNS_HOST = "registry-1.docker.io"
#: How often a task is tried before it stays unclassified for this run.
PASSES = 3
WAIT_INTERVAL_S = 60.0
#: Exit code when the pause file stopped the run.
PAUSED_EXIT = 5


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def select(pool: str, pools_file: Path, validation_file: Path) -> list[str]:
    """The pool's tasks in draw order; for development, only those W1 did not validate."""
    pools = json.loads(pools_file.read_text(encoding="utf-8"))
    ids = [e["instance_id"] for e in pools[pool]]
    if pool == "development":
        done = {t["instance_id"] for t in json.loads(validation_file.read_text())["tasks"]}
        ids = [i for i in ids if i not in done]
    return ids


def infrastructure_down() -> Optional[str]:
    """Why validation cannot run right now, or ``None``.

    A failed lookup is retried for up to five minutes first
    (:func:`devagent.swe.preflight.dns_problems`).
    """
    dns = dns_problems((DNS_HOST,), resolve=socket.getaddrinfo, wait_s=DNS_WAIT_S)
    if dns:
        return dns[0]
    try:
        done = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"docker is not answering: {exc}"
    if done.returncode != 0:
        return f"docker is not answering: exit {done.returncode}"
    return None


def wait_for_infrastructure(limit_s: float) -> Optional[str]:
    """Wait up to ``limit_s`` for the infrastructure; why it is still down, or ``None``."""
    waited = 0.0
    while (down := infrastructure_down()) and waited < limit_s:
        print(f"waiting: {down}", flush=True)
        time.sleep(WAIT_INTERVAL_S)
        waited += WAIT_INTERVAL_S
    return down


def batches(records: list[dict[str, Any]], order: list[str]) -> tuple[list[str], list[str]]:
    """Batch A (first 30 valid in draw order) and batch B (the other valid ones)."""
    status = {r["instance_id"]: r.get("status") for r in records}
    valid = [i for i in order if status.get(i) == "valid"]
    return valid[:BATCH_A_SIZE], valid[BATCH_A_SIZE:]


def summarise(records: list[dict[str, Any]]) -> dict[str, Any]:
    sizes = [r["image_info"].get("size_bytes") or 0 for r in records if r.get("image_info")]
    return {
        "tasks": len(records),
        "valid": sum(r.get("status") == "valid" for r in records),
        "invalid": {
            r["instance_id"]: r["reasons"] for r in records if r.get("status") == "invalid"
        },
        "error": {r["instance_id"]: r["reasons"] for r in records if r.get("status") == "error"},
        "gold_files_dropped": {
            r["instance_id"]: r["patch_rule"]["dropped"]
            for r in records
            if r["patch_rule"]["dropped"]
        },
        "gold_pytest_config": {
            r["instance_id"]: r["patch_rule"]["pytest_config"]
            for r in records
            if r["patch_rule"]["pytest_config"]
        },
        "image_bytes_total": sum(sizes),
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# W3 T3 validation report",
        "",
        f"Generated {report['generated_at']}. No model, agent or prompt was involved. "
        'Rule: docs/DECISIONS.md, 2026-12-17, "T3 validation".',
        "",
    ]
    for pool, section in report["pools"].items():
        s = section["summary"]
        lines += [
            f"## {pool}",
            "",
            f"{s['valid']} valid, {len(s['invalid'])} invalid, {len(s['error'])} not yet "
            f"classified (infrastructure error), of {s['tasks']} validated so far "
            f"(of {len(section['order'])} in the pool).",
            "",
            "| # | Task | Status | Reason | Gold s (ours) | Gold s (official) | Image GB | Kept |",
            "|---|---|---|---|---|---|---|---|",
        ]
        by_id = {r["instance_id"]: r for r in section["tasks"]}
        for n, task_id in enumerate(section["order"], 1):
            r = by_id.get(task_id)
            if r is None:
                lines.append(f"| {n} | `{task_id}` | pending | | | | | |")
                continue
            gold = r.get("gold_seconds", {})
            size = (r.get("image_info") or {}).get("size_bytes") or 0
            lines.append(
                f"| {n} | `{task_id}` | {r.get('status')} | {'; '.join(r.get('reasons', []))} "
                f"| {gold.get('ours', '')} | {gold.get('official', '')} "
                f"| {size / 1e9:.2f} | {'yes' if r.get('image_kept') else 'no'} |"
            )
        lines.append("")
    if "evaluation" in report["pools"]:
        lines += [
            "## Batches (evaluation)",
            "",
            f"Batch A ({len(report['batch_a'])}): "
            + ", ".join(f"`{i}`" for i in report["batch_a"]),
            "",
            f"Batch B ({len(report['batch_b'])}): "
            + ", ".join(f"`{i}`" for i in report["batch_b"]),
            "",
        ]
    return "\n".join(lines) + "\n"


def write(out: Path, report: dict[str, Any]) -> None:
    report["generated_at"] = _now()
    for section in report["pools"].values():
        section["summary"] = summarise(section["tasks"])
    if "evaluation" in report["pools"]:
        section = report["pools"]["evaluation"]
        report["batch_a"], report["batch_b"] = batches(section["tasks"], section["order"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--pool", choices=("development", "evaluation"), required=True)
    parser.add_argument("--w3-validation", action="store_true")
    parser.add_argument("--pools-file", default=str(POOLS))
    parser.add_argument("--w1-validation-file", default=str(W1_VALIDATION))
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--gold-runs", type=int, default=3)
    parser.add_argument("--passes", type=int, default=PASSES)
    parser.add_argument(
        "--wait-hours", type=float, default=0.0,
        help="wait this long for DNS or Docker to come back before stopping (default: stop)",
    )  # fmt: skip
    parser.add_argument("--official-python", default=str(TOOLS / "venv" / "bin" / "python"))
    parser.add_argument("--official-workdir", default=str(TOOLS / "runs"))
    parser.add_argument(
        "--dataset-dir", help="the pinned dataset copy (default <state_dir>/datasets)"
    )
    parser.add_argument(
        "--amend-from-log",
        metavar="LOG",
        help="apply the 2026-12-18 pull amendment to earlier records from the validator's "
        "log, write the report, and exit without validating anything",
    )
    args = parser.parse_args(argv)

    if args.amend_from_log:
        out = Path(args.out)
        report = json.loads(out.read_text(encoding="utf-8"))
        log_text = Path(args.amend_from_log).read_text(encoding="utf-8")
        amended = {
            pool: amend_pull_failures_from_log(section["tasks"], log_text)
            for pool, section in report["pools"].items()
        }
        write(out, report)
        print(json.dumps({"amended": amended}, indent=2), flush=True)
        return 0

    if args.pool == "evaluation" and not args.w3_validation:
        print("error: the evaluation pool needs --w3-validation (T3 only)", file=sys.stderr)
        return 2
    order = select(args.pool, Path(args.pools_file), Path(args.w1_validation_file))
    try:
        if args.dataset_dir:
            copy = open_dataset_copy(Path(args.dataset_dir))
        else:  # pragma: no cover - the developer's settings
            from devagent.config import get_settings

            copy = open_dataset_copy(get_settings().state_dir / "datasets")
    except DatasetCopyError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    rows = read_dataset_copy(copy)
    wanted = set(order)
    rows = {s: [r for r in items if r["instance_id"] in wanted] for s, items in rows.items()}
    tasks = {t.instance_id: t for t in tasks_from_splits(rows)}

    out = Path(args.out)
    report: dict[str, Any] = (
        json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"pools": {}}
    )
    report.update(
        dataset=copy.describe(),
        official_harness={
            "repo": "github.com/SWE-rebench/SWE-bench-fork",
            "commit": OFFICIAL_COMMIT,
        },
        gold_runs=args.gold_runs,
        empty_check_patch=EMPTY_CHECK_PATCH,
        patch_rule=PATCH_RULE_VERSION,
        sandbox={"network": "none", "cpus": 2.0, "memory": "4g"},
    )
    section = report["pools"].setdefault(args.pool, {"order": order, "tasks": []})
    section["order"] = order
    run_prefix = f"w3-validate-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    official = OfficialGrader(
        python=Path(args.official_python),
        workdir=Path(args.official_workdir),
        run_prefix=run_prefix,
        dataset=copy,
    )
    numbered = list(enumerate(order, 1))
    for number, task_id in numbered * args.passes:
        previous = next((r for r in section["tasks"] if r["instance_id"] == task_id), None)
        if previous is not None and previous.get("status") in FINAL:
            continue
        if out.with_suffix(".pause").exists():
            print(f"paused before {task_id}", flush=True)
            write(out, report)
            return PAUSED_EXIT
        down = wait_for_infrastructure(args.wait_hours * 3600)
        if down:
            print(f"stopped before {task_id}: {down}", flush=True)
            write(out, report)
            return 3
        print(f"[{number}/{len(order)}] {task_id}", flush=True)
        record = validate_candidate(
            tasks[task_id], ours=grade_ours, official=official, pull=pull_image,
            gold_runs=args.gold_runs, infrastructure_check=infrastructure_down,
        )  # fmt: skip
        record["validated_at"], record["run_prefix"] = _now(), run_prefix
        if previous is not None:
            # An unclassified earlier try (an infrastructure error) is kept, not lost.
            earlier = previous.pop("earlier_tries", [])
            record["earlier_tries"] = [*earlier, previous]
        section["tasks"] = [r for r in section["tasks"] if r["instance_id"] != task_id]
        section["tasks"].append(record)
        keep = bool(record["image_info"].get("already_present"))
        if not keep:
            remove_image(record["image"])
        record["image_kept"] = keep
        print(f"    {record['status']} {record.get('reasons')}", flush=True)
        write(out, report)
    write(out, report)
    print(json.dumps(section["summary"], indent=2), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
