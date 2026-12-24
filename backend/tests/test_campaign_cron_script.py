"""scripts/campaign_cron.py and run_campaign's status line (W3 T2), offline."""

from __future__ import annotations

import fcntl
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


cron = _load("devagent_campaign_cron", "campaign_cron.py")
runner = _load("devagent_run_campaign_t2", "run_campaign.py")


class Runner:
    def __init__(self, code: int = 0):
        self.code, self.calls = code, []

    def __call__(self, argv):
        self.calls.append(list(argv))
        return self.code


def _argv(tmp_path: Path) -> list[str]:
    return ["--lock", str(tmp_path / "c.lock"), "--status-file", str(tmp_path / "c.status"),
            "--", "--mode", "dev", "--name", "c", "--records", "r.jsonl"]  # fmt: skip


def test_cron_runs_the_campaign_with_its_status_file(tmp_path):
    run = Runner(3)

    assert cron.main(_argv(tmp_path), runner=run) == 3

    assert run.calls == [["--mode", "dev", "--name", "c", "--records", "r.jsonl",
                          "--status-file", str(tmp_path / "c.status")]]  # fmt: skip


@pytest.mark.parametrize("state", ["halted", "done"])
def test_cron_does_not_run_past_a_halt_or_after_the_end(tmp_path, state, capsys):
    (tmp_path / "c.status").write_text(f"2026-12-18T08:07:00+00:00 campaign=c state={state} x\n")
    run = Runner()

    assert cron.main(_argv(tmp_path), runner=run) == 0

    assert run.calls == [] and f"status is {state}" in capsys.readouterr().out


def test_cron_resumes_a_waiting_campaign(tmp_path):
    (tmp_path / "c.status").write_text("t campaign=c state=waiting done=3/90\n")
    run = Runner()

    cron.main(_argv(tmp_path), runner=run)

    assert len(run.calls) == 1


def _outage(when: str, error: str = "provider outage: t B1") -> str:
    return f"{when} campaign=c state=waiting done=3/90 last_error={error}\n"


@pytest.mark.parametrize(
    ("stopped", "error", "runs"),
    [
        ("2026-12-24T11:08:00+00:00", "provider outage: t B1", 0),  # 59 minutes ago
        ("2026-12-24T11:07:00+00:00", "provider outage: t B1", 1),  # 60 minutes ago
        ("2026-12-24T12:06:00+00:00", "preflight: DNS", 1),  # other waits have no cool-down
        ("garbled", "provider outage: t B1", 1),
    ],
)
def test_cron_waits_an_hour_after_a_provider_outage(tmp_path, capsys, stopped, error, runs):
    from datetime import datetime, timezone

    (tmp_path / "c.status").write_text(_outage(stopped, error))
    run = Runner()
    now = datetime(2026, 12, 24, 12, 7, tzinfo=timezone.utc)

    assert cron.main(_argv(tmp_path), runner=run, now=lambda: now) == 0

    assert len(run.calls) == runs
    assert ("cool-down" in capsys.readouterr().out) is (runs == 0)


def test_cron_never_resumes_an_outage_that_halted(tmp_path):
    line = _outage("2026-12-20T00:00:00+00:00", "provider outage over 24 hours: x")
    (tmp_path / "c.status").write_text(line.replace("waiting", "halted"))
    run = Runner()
    assert cron.main(_argv(tmp_path), runner=run) == 0 and run.calls == []


def test_cron_does_not_start_while_another_run_holds_the_lock(tmp_path, capsys):
    run = Runner()
    with (tmp_path / "c.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert cron.main(_argv(tmp_path), runner=run) == 0
    assert run.calls == [] and "holds" in capsys.readouterr().out


def test_cron_needs_the_separator(capsys):
    assert cron.main(["--lock", "x"], runner=Runner()) == 2


def test_the_status_line_counts_finished_attempts_and_names_the_last_error(tmp_path):
    records = [
        {"task_id": "a", "condition": "B1", "status": "infrastructure", "superseded": True},
        {"task_id": "a", "condition": "B1", "status": "submitted", "superseded": False},
        {"task_id": "b", "condition": "B1", "status": "abstained", "superseded": False},
        # Not scored, so never done, superseded (--mode eval) or not (--mode dev).
        {"task_id": "c", "condition": "B1", "status": "error", "superseded": True},
        {"task_id": "d", "condition": "B1", "status": "error", "superseded": False},
    ]

    line = runner.status_line(
        name="w4", state="running", records=records, total=90, model="m", remaining=200,
        usage={"requests": 250, "tokens": 5_000_000}, last_error="preflight: DNS\ncannot",
    )  # fmt: skip

    assert "\n" not in line
    assert " campaign=w4 state=running done=2/90 remaining_today=200 " in line
    assert line.endswith("ledger=m:250req/5000000tok last_error=preflight: DNS cannot")


def test_the_status_file_is_rewritten_after_every_appended_record(tmp_path):
    seen = []
    store = runner.StatusRecordStore(tmp_path / "r.jsonl", seen.append)

    store.append({"task_id": "a", "condition": "B1", "status": "infrastructure",
                  "attempt_id": "a__B1__1", "infrastructure_reason": "provider"})  # fmt: skip
    runner.write_status(tmp_path / "s", "one line")

    assert len(seen) == 1 and store.load()[0]["task_id"] == "a"
    assert runner.last_error_of(seen[0]) == "a__B1__1: infrastructure provider"
    assert runner.last_error_of({"status": "submitted"}) is None
    assert (tmp_path / "s").read_text() == "one line\n"


def test_only_quota_outage_and_container_stops_are_resumable_without_review():
    assert runner.RESUMABLE_STOPS == {
        "daily call floor", "ledger quota", "server quota", "preflight", "sandbox",
        "image download", "provider outage",
    }  # fmt: skip
