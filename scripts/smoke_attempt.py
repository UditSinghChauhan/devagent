#!/usr/bin/env python3
"""One mini-swe-agent attempt on one development-pool task (T8).

    python scripts/smoke_attempt.py --instance <instance_id>

Uses the development model only (``gemini/gemini-3.1-flash-lite``); there is no
fallback. mini-swe-agent runs in its own venv through
``scripts/_mini_bootstrap.py``, which logs every API attempt. The image is
pulled first (mini-swe-agent's own pull timeout is 120 s), the resulting patch
is graded by the official SWE-rebench grader and by our sandbox, and the
numbers go to ``experiments/w1/smoke_attempt.json``.

These calls go through litellm directly, not through the DevAgent gateway, so
they are not in the DevAgent rate-limit ledger; the attempt log counts them.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.config import get_settings  # noqa: E402
from devagent.swe.sandbox import DockerSandbox, TestPlan, grade, pull_image  # noqa: E402
from devagent.swe.smoke import summarise_attempts, summarise_trajectory  # noqa: E402
from devagent.swe.tasks import (  # noqa: E402
    DATASET_NAME,
    DATASET_REVISION,
    load_split_rows,
    tasks_from_splits,
)
from devagent.swe.validation import remove_image, run_official_grader  # noqa: E402
from devagent.utils.jsonl import json_lines  # noqa: E402

MODEL = "gemini/gemini-3.1-flash-lite"
AGENT_NAME = "mini-swe-agent_gemini-3.1-flash-lite"
TOOLS = Path.home() / ".cache" / "devagent" / "tools"
POOLS = ROOT / "experiments" / "w1" / "swe_pools_draft.json"
OUT = ROOT / "experiments" / "w1" / "smoke_attempt.json"


def child_env(api_key: str, call_limit: int) -> dict[str, str]:
    """The agent's environment: the key under litellm's name, nothing of ours."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("DEVAGENT_")}
    env.update(
        GEMINI_API_KEY=api_key,
        MSWEA_CONFIGURED="true",
        MSWEA_COST_TRACKING="ignore_errors",  # free tier: no price to track
        MSWEA_GLOBAL_CALL_LIMIT=str(call_limit),
        HF_HUB_DISABLE_PROGRESS_BARS="1",
    )
    return env


def our_grade(task, patch: str) -> dict:
    plan = TestPlan.from_task(task)
    ev = task.evaluation
    with DockerSandbox(task.public.docker_image) as box:
        applied = box.apply_patch(patch)
        test_patch = box.apply_test_patch(plan, ev.test_patch)
        if not (applied.applied and test_patch.applied):
            return {"resolved": False, "patch_applied": applied.applied, "method": applied.method}
        run = box.run_tests(plan, [*ev.FAIL_TO_PASS, *ev.PASS_TO_PASS])
    report = grade(run.parsed, ev.FAIL_TO_PASS, ev.PASS_TO_PASS)
    return {
        "resolved": report.resolved,
        "patch_applied": True,
        "method": applied.method,
        "report": report.describe(),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--instance", required=True)
    parser.add_argument("--pools-file", default=str(POOLS))
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--call-limit", type=int, default=150)
    parser.add_argument("--mini-python", default=str(TOOLS / "mini-swe-agent/venv/bin/python"))
    parser.add_argument("--official-python", default=str(TOOLS / "swebench-fork/venv/bin/python"))
    parser.add_argument("--timeout", type=int, default=3 * 3600)
    args = parser.parse_args(argv)

    dev = json.loads(Path(args.pools_file).read_text(encoding="utf-8"))["development"]
    if args.instance not in {e["instance_id"] for e in dev}:
        print("error: T8 uses development-pool tasks only", file=sys.stderr)
        return 2
    task = {t.instance_id: t for t in tasks_from_splits(load_split_rows())}[args.instance]
    api_key = get_settings().provider_api_key.get_secret_value()

    run_id = "w1-smoke-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    work = TOOLS.parent / "runs" / run_id
    work.mkdir(parents=True, exist_ok=True)
    events_path, traj_path = work / "attempts.jsonl", work / "trajectory.traj.json"

    image = pull_image(task.public.docker_image)
    argv_agent = [
        args.mini_python, str(ROOT / "scripts" / "_mini_bootstrap.py"), str(events_path), "--",
        "--subset", DATASET_NAME, "--split", "test", "-i", args.instance,
        "-m", MODEL, "-y", "--exit-immediately", "-l", "0", "-o", str(traj_path),
    ]  # fmt: skip
    started = time.monotonic()
    done = subprocess.run(
        argv_agent,
        env=child_env(api_key, args.call_limit),
        capture_output=True,
        text=True,
        timeout=args.timeout,
        check=False,
    )
    wall = time.monotonic() - started
    (work / "agent_stdout.log").write_text(done.stdout, encoding="utf-8")
    (work / "agent_stderr.log").write_text(done.stderr, encoding="utf-8")

    events = []
    if events_path.exists():
        events = [json.loads(x) for x in json_lines(events_path.read_text())]
    traj = json.loads(traj_path.read_text()) if traj_path.exists() else {}
    trajectory = summarise_trajectory(traj)
    patch = trajectory.pop("patch")

    grading: dict = {"official": None, "ours": None}
    if patch.strip():
        preds = work / "preds.json"
        preds.write_text(
            json.dumps(
                [
                    {
                        "instance_id": args.instance,
                        "model_name_or_path": AGENT_NAME,
                        "model_patch": patch,
                    }
                ]
            )
        )
        try:
            grading["official"] = run_official_grader(
                args.instance,
                python=Path(args.official_python),
                workdir=work / "official",
                run_id=run_id,
                dataset=DATASET_NAME,
                predictions=str(preds),
                model_name=AGENT_NAME,
            )
        except Exception as exc:  # noqa: BLE001 - recorded
            grading["official"] = {"error": f"{type(exc).__name__}: {exc}"}
        try:
            grading["ours"] = our_grade(task, patch)
        except Exception as exc:  # noqa: BLE001 - recorded
            grading["ours"] = {"error": f"{type(exc).__name__}: {exc}"}
    resolved = bool(grading["official"] and grading["official"].get("resolved"))
    remove_image(task.public.docker_image)

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "instance_id": args.instance,
        "dataset": DATASET_NAME,
        "revision": DATASET_REVISION,
        "agent": {"tool": "mini-swe-agent", "config": "swebench.yaml (default)", "model": MODEL},
        "limits": {"global_call_limit": args.call_limit, "cost_limit": "disabled (free tier)"},
        "agent_network": "docker default (mini-swe-agent's standard environment)",
        "ledger_note": "litellm calls bypass the DevAgent gateway and its ledger",
        "image": {
            "size_bytes": image.size_bytes,
            "pull_seconds": round(image.pull_seconds, 2),
            "already_present": image.already_present,
        },
        "agent_exit_code": done.returncode,
        "wall_seconds": round(wall, 1),
        "trajectory": trajectory,
        "attempts": summarise_attempts(events),
        "resolved": resolved,
        "grading": grading,
        "patch": patch,
        "work_dir": str(work),
    }
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    a = result["attempts"]
    print(
        f"exit={trajectory['exit_status']} calls={a['successful_calls']} attempts={a['attempts']} "
        f"tokens in/out={a['input_tokens']}/{a['output_tokens']} 429={a['http_429']} "
        f"503={a['http_503']} wall={result['wall_seconds']}s resolved={resolved}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
