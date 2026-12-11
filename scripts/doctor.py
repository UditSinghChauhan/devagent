#!/usr/bin/env python3
"""Environment report for DevAgent v1: can this machine run the SWE harness?

Prints a JSON report and writes it to ``experiments/w1/doctor.json``.

Hard failures (exit code 1, each explained on stderr):
  * Python older than 3.10
  * the Docker client is missing, or its daemon is unreachable
  * ``docker run --rm hello-world`` fails

Everything else is reported, and a low reading becomes a warning, not a failure.
The provider key is only ever reported as present or absent: its value is never
read into the report, printed or logged.

Usage:
    python scripts/doctor.py [--output PATH] [--no-write]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = REPO_ROOT / "experiments" / "w1" / "doctor.json"
KEY_NAME = "DEVAGENT_PROVIDER_API_KEY"

MIN_PYTHON = (3, 10)
#: SWE-rebench task images are commonly 1-3 GB each; below this, warn.
LOW_DISK_BYTES = 30 * 1024**3
#: Small image used to measure the data-root's free space from inside Docker
#: (needed under Docker Desktop, whose data-root lives in its own VM).
DF_IMAGE = "busybox:1.37"


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str], float], CommandResult]


def run_command(argv: list[str], timeout: float) -> CommandResult:
    """Run argv without a shell; a missing binary or timeout is a failed result."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError:
        return CommandResult(127, "", f"{argv[0]}: not found")
    except subprocess.TimeoutExpired:
        return CommandResult(124, "", f"timed out after {timeout:.0f}s")
    return CommandResult(proc.returncode, proc.stdout, proc.stderr)


# --------------------------------------------------------------------------- checks


def check_python(version: tuple[int, ...] = tuple(sys.version_info[:3])) -> dict:
    return {
        "version": ".".join(str(part) for part in version),
        "implementation": platform.python_implementation(),
        "ok": tuple(version[:2]) >= MIN_PYTHON,
    }


def check_docker(run: Runner) -> dict:
    """Client and server versions, daemon facts, and a hello-world run."""
    report: dict = {"client_version": None, "server_version": None, "hello_world": False}
    version = run(["docker", "version", "--format", "{{json .}}"], 30)
    if version.returncode == 127:
        report["error"] = "docker client not found"
        return report
    try:
        parsed = json.loads(version.stdout or "{}")
    except json.JSONDecodeError:
        parsed = {}
    report["client_version"] = (parsed.get("Client") or {}).get("Version")
    report["server_version"] = (parsed.get("Server") or {}).get("Version")
    if version.returncode != 0 or not report["server_version"]:
        report["error"] = "docker daemon unreachable: " + _first_line(version.stderr)
        return report

    info = run(["docker", "info", "--format", "{{json .}}"], 30)
    if info.returncode == 0:
        try:
            facts = json.loads(info.stdout)
        except json.JSONDecodeError:
            facts = {}
        report["operating_system"] = facts.get("OperatingSystem")
        report["data_root"] = facts.get("DockerRootDir")
        report["storage_driver"] = facts.get("Driver")
        report["daemon_cpus"] = facts.get("NCPU")
        report["daemon_memory_bytes"] = facts.get("MemTotal")

    hello = run(["docker", "run", "--rm", "hello-world"], 180)
    report["hello_world"] = hello.returncode == 0 and "Hello from Docker!" in hello.stdout
    if not report["hello_world"]:
        report["error"] = "hello-world failed: " + _first_line(hello.stderr or hello.stdout)
    return report


def check_docker_disk(run: Runner, data_root: str | None) -> dict:
    """Free space where Docker keeps images.

    A native daemon's data-root is a local path. Under Docker Desktop it lives
    in Desktop's VM, so measure from inside a container: its overlay root is on
    the data-root filesystem.
    """
    if data_root and Path(data_root).exists():
        usage = shutil.disk_usage(data_root)
        return {"method": "local", "free_bytes": usage.free, "total_bytes": usage.total}

    probe = run(["docker", "run", "--rm", "--network", "none", DF_IMAGE, "df", "-Pk", "/"], 180)
    if probe.returncode != 0:
        return {"method": "container", "error": _first_line(probe.stderr)}
    parsed = parse_df(probe.stdout)
    if parsed is None:
        return {"method": "container", "error": "could not parse df output"}
    return {"method": "container", **parsed}


def parse_df(output: str) -> dict | None:
    """Parse POSIX ``df -Pk`` output (second line) into bytes."""
    lines = [line for line in output.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    fields = lines[1].split()
    try:
        total_kb, available_kb = int(fields[1]), int(fields[3])
    except (IndexError, ValueError):
        return None
    return {"free_bytes": available_kb * 1024, "total_bytes": total_kb * 1024}


def check_memory(meminfo: str) -> dict:
    """Total and available RAM from /proc/meminfo text."""
    values: dict[str, int] = {}
    for line in meminfo.splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[name.strip()] = int(parts[0]) * 1024
    return {
        "total_bytes": values.get("MemTotal"),
        "available_bytes": values.get("MemAvailable"),
    }


def detect_wsl(proc_version: str, environ: dict[str, str]) -> dict:
    is_wsl = "microsoft" in proc_version.lower() or "WSL_DISTRO_NAME" in environ
    return {
        "is_wsl": is_wsl,
        "wsl2": is_wsl and "wsl2" in proc_version.lower(),
        "distro": environ.get("WSL_DISTRO_NAME"),
    }


def check_api_key(environ: dict[str, str], dotenv_path: Path) -> dict:
    """Whether the key is set, as booleans only. The value is never returned."""
    in_env = bool(environ.get(KEY_NAME, "").strip())
    in_dotenv = False
    if dotenv_path.is_file():
        for line in dotenv_path.read_text(encoding="utf-8", errors="replace").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name.strip() == KEY_NAME and value.strip().strip("'\""):
                in_dotenv = True
    return {
        "name": KEY_NAME,
        "set": in_env or in_dotenv,
        "in_environment": in_env,
        "in_dotenv": in_dotenv,
    }


# --------------------------------------------------------------------------- report


def build_report(run: Runner, environ: dict[str, str], proc_root: Path = Path("/proc")) -> dict:
    docker = check_docker(run)
    docker_ready = docker.get("hello_world", False)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": check_python(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "cpu_count": os.cpu_count(),
        "memory": check_memory(_read(proc_root / "meminfo")),
        "wsl": detect_wsl(_read(proc_root / "version"), environ),
        "docker": docker,
        "docker_disk": check_docker_disk(run, docker.get("data_root")) if docker_ready else None,
        "provider_api_key": check_api_key(environ, REPO_ROOT / ".env"),
    }
    report["failures"], report["warnings"] = assess(report)
    report["ok"] = not report["failures"]
    return report


def assess(report: dict) -> tuple[list[str], list[str]]:
    failures: list[str] = []
    warnings: list[str] = []
    if not report["python"]["ok"]:
        failures.append(f"Python {report['python']['version']} is older than 3.10")
    docker = report["docker"]
    if docker.get("error"):
        failures.append(f"Docker: {docker['error']}")
    disk = report.get("docker_disk") or {}
    if disk.get("error"):
        warnings.append(f"could not measure Docker disk space: {disk['error']}")
    elif disk.get("free_bytes") is not None and disk["free_bytes"] < LOW_DISK_BYTES:
        warnings.append(f"only {disk['free_bytes'] / 1024**3:.1f} GiB free on the Docker data-root")
    if not report["provider_api_key"]["set"]:
        warnings.append(f"{KEY_NAME} is not set; real-model calls will fail")
    return failures, warnings


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ""


def _first_line(text: str) -> str:
    stripped = (text or "").strip()
    return stripped.splitlines()[0] if stripped else "no output"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--no-write", action="store_true", help="print only; do not write the file")
    args = parser.parse_args(argv)

    report = build_report(run_command, dict(os.environ))
    text = json.dumps(report, indent=2, sort_keys=True)
    print(text)
    if not args.no_write:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")

    for warning in report["warnings"]:
        print(f"doctor: warning: {warning}", file=sys.stderr)
    if report["failures"]:
        for failure in report["failures"]:
            print(f"doctor: FAILED: {failure}", file=sys.stderr)
        return 1
    print("doctor: all hard checks passed", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
