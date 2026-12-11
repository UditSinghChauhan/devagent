"""Summaries for the smoke attempt, and the bootstrap's model guard."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from devagent.swe.smoke import summarise_attempts, summarise_trajectory

BOOTSTRAP = Path(__file__).resolve().parents[2] / "scripts" / "_mini_bootstrap.py"


def ok(seconds=1.0, pin=100, pout=10, model="gemini-3.1-flash-lite"):
    return {
        "ok": True,
        "seconds": seconds,
        "prompt_tokens": pin,
        "completion_tokens": pout,
        "total_tokens": pin + pout,
        "model_reported": model,
        "started": 1.0,
    }


def err(status, seconds=0.5, error="ServiceUnavailableError", message="overloaded"):
    return {
        "ok": False,
        "seconds": seconds,
        "status": status,
        "error": error,
        "message": message,
        "started": 2.0,
    }


class TestAttempts:
    def test_counts_tokens_and_statuses(self):
        s = summarise_attempts(
            [ok(), ok(2.0, 200, 20), err(429), err(503), err(None, error="Boom")]
        )
        assert s["attempts"] == 5 and s["successful_calls"] == 2 and s["failed_attempts"] == 3
        assert s["http_429"] == 1 and s["http_503"] == 1
        assert s["by_status"] == {"429": 1, "503": 1, "Boom": 1, "ok": 2}
        assert (s["input_tokens"], s["output_tokens"], s["total_tokens"]) == (300, 30, 330)
        assert s["models_reported"] == ["gemini-3.1-flash-lite"]
        assert s["latency_seconds"] == {"median": 2.0, "max": 2.0}

    def test_every_503_and_every_slow_turn_is_a_reliability_event(self):
        s = summarise_attempts([ok(90.2), ok(59.9), err(503), err(503, seconds=61), err(429)])
        reasons = [e["reasons"] for e in s["reliability_events"]]
        assert reasons == [
            ["turn_over_60s"],
            ["http_503"],
            ["http_503", "turn_over_60s"],
        ]
        assert s["reliability_events"][0]["ok"] is True

    def test_no_events(self):
        s = summarise_attempts([])
        assert s["attempts"] == 0 and s["latency_seconds"] == {"median": None, "max": None}
        assert s["reliability_events"] == []


class TestTrajectory:
    def test_reads_the_mini_swe_agent_format(self):
        traj = {
            "info": {
                "exit_status": "Submitted",
                "mini_version": "2.4.6",
                "submission": "diff --git a/x b/x\n",
                "model_stats": {"api_calls": 3, "instance_cost": 0.0},
            },
            "messages": [
                {"role": "system"},
                {"role": "user"},
                {"role": "assistant"},
                {"role": "tool"},
                {"role": "assistant"},
            ],
        }
        s = summarise_trajectory(traj)
        assert s["exit_status"] == "Submitted" and s["api_calls"] == 3 and s["steps"] == 2
        assert s["patch"] == "diff --git a/x b/x\n" and s["patch_bytes"] == 19

    def test_an_empty_trajectory(self):
        s = summarise_trajectory({})
        assert s["exit_status"] is None and s["patch"] == "" and s["steps"] == 0


class TestBootstrapGuard:
    def test_any_model_but_the_development_model_is_refused(self, tmp_path):
        done = subprocess.run(
            [sys.executable, str(BOOTSTRAP), str(tmp_path / "e.jsonl"), "--", "-m",
             "gemini/gemini-3.5-flash-lite", "-i", "x"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert done.returncode != 0 and "refusing to run" in done.stderr
        assert not (tmp_path / "e.jsonl").exists()

    def test_a_missing_model_is_refused(self, tmp_path):
        done = subprocess.run(
            [sys.executable, str(BOOTSTRAP), str(tmp_path / "e.jsonl"), "--", "-i", "x"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert done.returncode != 0 and "refusing to run" in done.stderr
