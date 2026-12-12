"""A local stand-in for :class:`devagent.swe.sandbox.DockerSandbox`.

It has the same ``exec`` signature and result type, but runs ``bash -c`` on
the host in a temporary git repository instead of a container. The tools and
the patch rule only build shell for ``exec``, so this exercises their real
commands -- git, awk, realpath, grep or rg -- offline and in CI. Environment
activation is not modelled: ``activate`` is recorded and ignored.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Optional

from devagent.swe.sandbox import ExecResult, _cap


class LocalShellSandbox:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.calls: list[dict] = []

    def exec(
        self,
        command: str,
        *,
        timeout: float = 600,
        max_output_bytes: int = 1_000_000,
        activate: bool = True,
        stdin: Optional[bytes] = None,
        keep: str = "head",
    ) -> ExecResult:
        self.calls.append({"command": command, "activate": activate, "timeout": timeout})
        started = time.monotonic()
        try:
            done = subprocess.run(
                ["bash", "-c", command],
                cwd=self.root,
                input=stdin if stdin is not None else b"",
                capture_output=True,
                timeout=timeout,
                check=False,
            )
            code, out, err, timed_out = done.returncode, done.stdout, done.stderr, False
        except subprocess.TimeoutExpired as exc:
            code, out, err, timed_out = 124, exc.stdout or b"", exc.stderr or b"", True
        stdout, cut_out = _cap(out, max_output_bytes, keep=keep)
        stderr, cut_err = _cap(err, max_output_bytes, keep=keep)
        return ExecResult(
            code, stdout, stderr, cut_out or cut_err, timed_out, time.monotonic() - started
        )


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout


def make_repo(root: Path, files: dict[str, str]) -> str:
    """A git repository at ``root`` with ``files`` committed; returns the commit."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "config", "user.name", "Test")
    git(root, "config", "commit.gpgsign", "false")
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return git(root, "rev-parse", "HEAD").strip()
