#!/usr/bin/env python3
"""Resume a campaign from cron: one run at a time, never past a halt (W3 T2).

    # crontab -e (inside WSL): every hour at :07
    7 * * * * cd /home/kaal21/Projects/DevAgent && .venv/bin/python scripts/campaign_cron.py \\
        --lock state/devagent/cron/<name>.lock \\
        --status-file state/devagent/campaigns/<name>.status -- <run_campaign.py arguments> \\
        >> .cache/devagent/logs/cron-<name>.log 2>&1

Each invocation runs ``scripts/run_campaign.py`` with the given arguments, which
resumes the campaign where it stopped. Hourly rather than at Pacific midnight:
Ubuntu's cron reads the system time zone (UTC in WSL) and ignores ``CRON_TZ``,
and an hourly run also picks the campaign up after a crash or an outage. On a
day whose quota is spent, a run stops at the daily call floor before any call.

The wrapper does not run when:

* another run holds the lock (the previous hour's run is still going);
* the campaign's status file says ``state=halted``: the last run stopped for a
  reason that needs review (an error, an unexpected exception, a grader
  disagreement, a grading failure, repeated infrastructure endings). The owner
  reviews, then deletes the status file to let cron resume;
* the status file says ``state=done``;
* the last run stopped on ``provider outage`` less than 60 minutes ago. With the
  hourly entry above that is the first run at least an hour later.
"""

from __future__ import annotations

import argparse
import fcntl
import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
#: How long to leave an overloaded provider alone.
OUTAGE_COOL_DOWN = timedelta(minutes=60)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_runner() -> Callable[[Sequence[str]], int]:  # pragma: no cover - the real script
    spec = importlib.util.spec_from_file_location(
        "devagent_run_campaign", ROOT / "scripts" / "run_campaign.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.main


def status_state(path: Path) -> Optional[str]:
    """The ``state=`` field of a status file, or ``None`` if there is none."""
    if not path.exists():
        return None
    for field in path.read_text(encoding="utf-8").split():
        if field.startswith("state="):
            return field[len("state=") :]
    return None


def outage_wait(path: Path, now: datetime) -> Optional[timedelta]:
    """How much of the cool-down after a provider outage is left, or ``None``."""
    if status_state(path) != "waiting":
        return None
    line = path.read_text(encoding="utf-8")
    if " last_error=provider outage:" not in line:
        return None
    try:
        left = OUTAGE_COOL_DOWN - (now - datetime.fromisoformat(line.split()[0]))
    except (ValueError, TypeError):  # not a status line this script knows: run
        return None
    return left if left > timedelta(0) else None


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    runner: Optional[Callable[[Sequence[str]], int]] = None,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" not in argv:
        print("usage: campaign_cron.py --lock PATH [--status-file PATH] -- <run_campaign args>")
        return 2
    split = argv.index("--")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lock", required=True)
    parser.add_argument("--status-file", required=True, help="passed on to run_campaign.py")
    args = parser.parse_args(argv[:split])
    passthrough = argv[split + 1 :]

    status = Path(args.status_file)
    state = status_state(status)
    if state in ("halted", "done"):
        print(f"{_now()} cron: status is {state} ({status}); not running", flush=True)
        return 0
    left = outage_wait(status, now())
    if left is not None:
        minutes = int(left.total_seconds() // 60) + 1
        print(f"{_now()} cron: provider outage, cool-down for {minutes} more min; not running",
              flush=True)  # fmt: skip
        return 0

    lock = Path(args.lock)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"{_now()} cron: another run holds {lock}; not running", flush=True)
            return 0
        print(f"{_now()} cron: run_campaign {' '.join(passthrough)}", flush=True)
        run = runner or _load_runner()
        code = run([*passthrough, "--status-file", str(status)])
        print(f"{_now()} cron: run_campaign exited {code}", flush=True)
        return code


if __name__ == "__main__":
    sys.exit(main())
