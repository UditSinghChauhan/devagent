"""Docker sandbox for SWE-rebench tasks.

Drives the Docker CLI with ``subprocess`` argv lists, never a host shell, in
the same way as :mod:`devagent.execution.sandbox`. Commands *inside* the
container run under ``bash -c``, because that is the container's job.

The conventions mirror the official SWE-rebench harness
(``github.com/SWE-rebench/SWE-bench-fork``), so our verdicts can be checked
against it task by task:

* the repository lives at ``/testbed``;
* the tests run with conda's ``testbed`` activated, as the official
  ``eval.sh`` does (it sources ``/opt/conda/etc/profile.d/conda.sh``). Some
  images have no ``testbed`` on their own ``PATH``, so their tests cannot run
  without it (DECISIONS, 2026-12-23). :meth:`DockerSandbox.exec` activates it
  by default and fails fast if it cannot;
* a candidate patch is applied with ``git apply --verbose``, then
  ``git apply --verbose --reject``, then ``patch --batch --fuzz=5 -p1 -i``;
* before the test patch is applied, the files it modifies are reset to the
  base commit;
* the test command is ``install_config.test_cmd`` followed by the test files
  the test patch touches, excluding data files;
* output between the start and end markers is parsed by
  ``install_config.log_parser``, and graded as the official harness does:
  PASSED or XFAIL is a success, FAILED, ERROR or *absent* is a failure, and
  SKIPPED is neither.

One difference is deliberate. The official eval script re-runs
``install_config.install`` before testing. Containers here have no network,
and the repositories are installed in editable mode, so the reinstall is off
by default (``TestPlan.run_install``). T7 measures whether that changes any
verdict.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional, Protocol, Sequence

from devagent.swe.tasks import SweTask

__all__ = [
    "ACTIVATE",
    "CONDA_ENV",
    "DEFAULT_CPUS",
    "DEFAULT_MEMORY",
    "END_MARKER",
    "GIT_APPLY_CMDS",
    "LABEL",
    "LOG_PARSERS",
    "NON_TEST_EXTS",
    "START_MARKER",
    "WORKDIR",
    "DockerSandbox",
    "ExecResult",
    "GradeReport",
    "ImageInfo",
    "PatchResult",
    "ProcResult",
    "SandboxError",
    "TestPlan",
    "TestRunResult",
    "changed_files",
    "cleanup_campaign",
    "cleanup_containers",
    "grade",
    "modified_files",
    "parse_log_pytest",
    "pull_image",
    "remove_image",
    "run_process",
    "directives_for",
]

WORKDIR = "/testbed"
CONDA_ENV = "testbed"
ACTIVATE = f"source /opt/conda/bin/activate {CONDA_ENV}"
#: Exit code of a command whose environment activation failed.
ACTIVATION_FAILED_EXIT = 97
START_MARKER = ">>>>> Start Test Output"
END_MARKER = ">>>>> End Test Output"
LABEL = ("devagent", "1")
#: Which campaign a container belongs to, so that only its own leftovers are removed.
CAMPAIGN_LABEL = "devagent.campaign"
GIT_APPLY_CMDS = (
    "git apply --verbose",
    "git apply --verbose --reject",
    "patch --batch --fuzz=5 -p1 -i",
)
#: From the official harness: changed files with these endings are not tests.
NON_TEST_EXTS = (
    ".json",
    ".png",
    "csv",
    ".txt",
    ".md",
    ".jpg",
    ".jpeg",
    ".pkl",
    ".yml",
    ".yaml",
    ".toml",
)

DEFAULT_CPUS = 2.0
DEFAULT_MEMORY = "4g"
DEFAULT_PIDS_LIMIT = 4096
DEFAULT_MAX_OUTPUT_BYTES = 1_000_000
TEST_MAX_OUTPUT_BYTES = 20_000_000
#: The host-side timeout exceeds the in-container one by this much, so the
#: in-container ``timeout`` (which really stops the process) fires first.
_HOST_GRACE_SECONDS = 30
_PATCH_PATH = "/tmp/devagent_patch.diff"
_TEST_PATCH_PATH = "/tmp/devagent_test_patch.diff"

_SUCCESS = ("PASSED", "XFAIL")
_FAILURE = ("FAILED", "ERROR")
_STATUSES = ("FAILED", "PASSED", "SKIPPED", "ERROR", "XFAIL")


class SandboxError(RuntimeError):
    """Docker could not do what the sandbox asked of it."""


# --- running processes ---------------------------------------------------------


@dataclass(frozen=True)
class ProcResult:
    returncode: int
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    seconds: float = 0.0


class Runner(Protocol):
    def __call__(
        self, argv: Sequence[str], *, timeout: Optional[float] = None, input: Optional[bytes] = None
    ) -> ProcResult: ...


def run_process(
    argv: Sequence[str], *, timeout: Optional[float] = None, input: Optional[bytes] = None
) -> ProcResult:
    """Run ``argv`` with no shell, capturing bytes."""
    started = time.monotonic()
    try:
        done = subprocess.run(
            list(argv), input=input, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as exc:
        return ProcResult(
            -1, exc.stdout or b"", exc.stderr or b"", True, time.monotonic() - started
        )
    except FileNotFoundError as exc:
        raise SandboxError(f"executable not found: {argv[0]}") from exc
    return ProcResult(done.returncode, done.stdout, done.stderr, False, time.monotonic() - started)


def _cap(data: bytes, limit: int, *, keep: str = "head") -> tuple[str, bool]:
    if len(data) <= limit:
        return data.decode("utf-8", errors="replace"), False
    kept = data[:limit] if keep == "head" else data[-limit:]
    return kept.decode("utf-8", errors="replace"), True


# --- results -------------------------------------------------------------------


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    truncated: bool
    timed_out: bool
    seconds: float

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


@dataclass(frozen=True)
class ImageInfo:
    image: str
    image_id: str
    digest: str
    size_bytes: int
    pull_seconds: float
    already_present: bool


@dataclass(frozen=True)
class PatchResult:
    applied: bool
    method: Optional[str]
    output: str
    attempts: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestRunResult:
    __test__ = False  # not a pytest class

    #: Status of every requested test id; ``MISSING`` when the log has none.
    statuses: dict[str, str]
    #: Everything the log parser found, requested or not.
    parsed: dict[str, str]
    exit_code: int
    timed_out: bool
    truncated: bool
    markers_found: bool
    seconds: float
    log: str


@dataclass(frozen=True)
class GradeReport:
    resolved: bool
    f2p_success: tuple[str, ...]
    f2p_failure: tuple[str, ...]
    p2p_success: tuple[str, ...]
    p2p_failure: tuple[str, ...]

    def describe(self) -> dict[str, object]:
        return {
            "resolved": self.resolved,
            "FAIL_TO_PASS": {"success": list(self.f2p_success), "failure": list(self.f2p_failure)},
            "PASS_TO_PASS": {"success": list(self.p2p_success), "failure": list(self.p2p_failure)},
        }


# --- diffs, test plans, parsing and grading -------------------------------------

_DIFF_GIT = re.compile(r"^diff --git a/(\S+) b/(\S+)$")


def _file_sections(patch: str) -> list[tuple[Optional[str], Optional[str]]]:
    """``(source, target)`` per file; ``None`` for ``/dev/null``."""
    sections: list[list[Optional[str]]] = []
    for line in patch.splitlines():
        match = _DIFF_GIT.match(line)
        if match:
            sections.append([match.group(1), match.group(2)])
        elif sections and line.startswith("--- "):
            if line[4:].strip() == "/dev/null":
                sections[-1][0] = None
        elif sections and line.startswith("+++ "):
            if line[4:].strip() == "/dev/null":
                sections[-1][1] = None
    return [(s, t) for s, t in sections]


def changed_files(patch: str) -> list[str]:
    """Every file a diff touches: the target path, or the source if deleted."""
    return [t if t is not None else s for s, t in _file_sections(patch) if (t or s)]


def modified_files(patch: str) -> list[str]:
    """Files that existed before the diff (its source side is not /dev/null)."""
    return [s for s, _ in _file_sections(patch) if s is not None]


def directives_for(test_patch: str) -> list[str]:
    """The test files to run: changed files that are not data files."""
    return [f for f in changed_files(test_patch) if not f.endswith(NON_TEST_EXTS)]


def parse_log_pytest(log: str) -> dict[str, str]:
    """The official ``parse_log_pytest``: ``STATUS test_id`` lines from ``-rA``."""
    status_map: dict[str, str] = {}
    for line in log.split("\n"):
        if any(line.startswith(status) for status in _STATUSES):
            if line.startswith("FAILED"):
                line = line.replace(" - ", " ")
            parts = line.split()
            if len(parts) <= 1:
                continue
            status_map[parts[1]] = parts[0]
    return status_map


LOG_PARSERS: dict[str, Callable[[str], dict[str, str]]] = {
    "parse_log_pytest": parse_log_pytest,
}


def _test_section(log: str) -> tuple[str, bool]:
    if START_MARKER in log and END_MARKER in log:
        return log.split(START_MARKER, 1)[1].split(END_MARKER, 1)[0], True
    # A tail-truncated log keeps the summary but may have lost the start.
    if END_MARKER in log:
        return log.split(END_MARKER, 1)[0], False
    return log.split(START_MARKER, 1)[-1], False


def grade(
    parsed: dict[str, str], fail_to_pass: Iterable[str], pass_to_pass: Iterable[str]
) -> GradeReport:
    """Resolution as the official harness computes it (``PASS_AND_FAIL``)."""

    def split(ids: Iterable[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
        ok, bad = [], []
        for test in ids:
            status = parsed.get(test)
            if status in _SUCCESS:
                ok.append(test)
            elif status is None or status in _FAILURE:
                bad.append(test)
            # SKIPPED: neither, as in the official harness.
        return tuple(ok), tuple(bad)

    f2p_ok, f2p_bad = split(fail_to_pass)
    p2p_ok, p2p_bad = split(pass_to_pass)
    return GradeReport(
        resolved=not f2p_bad and not p2p_bad,
        f2p_success=f2p_ok,
        f2p_failure=f2p_bad,
        p2p_success=p2p_ok,
        p2p_failure=p2p_bad,
    )


@dataclass(frozen=True)
class TestPlan:
    """How to test one task, derived from its two halves."""

    __test__ = False  # not a pytest class

    base_commit: str
    test_command: str
    test_files: tuple[str, ...]
    log_parser: str
    install_command: str = ""
    run_install: bool = False

    @classmethod
    def from_task(cls, task: SweTask, *, run_install: bool = False) -> TestPlan:
        install = task.public.install_config
        parser = install.get("log_parser") or "parse_log_pytest"
        if parser not in LOG_PARSERS:
            raise SandboxError(f"{task.instance_id}: unsupported log parser {parser!r}")
        test_patch = task.evaluation.test_patch
        command = " ".join([task.evaluation.test_cmd, *directives_for(test_patch)]).strip()
        if not task.evaluation.test_cmd:
            raise SandboxError(f"{task.instance_id}: install_config has no test_cmd")
        return cls(
            base_commit=task.public.base_commit,
            test_command=command,
            test_files=tuple(modified_files(test_patch)),
            log_parser=parser,
            install_command=str(install.get("install") or ""),
            run_install=run_install,
        )


# --- images and leftovers --------------------------------------------------------


def _inspect_image(image: str, *, runner: Runner, docker: str) -> Optional[tuple[str, str, int]]:
    proc = runner(
        [docker, "image", "inspect", "--format", "{{json .}}", image], timeout=60, input=None
    )
    if proc.returncode != 0:
        return None
    data = json.loads(proc.stdout.decode("utf-8") or "{}")
    if isinstance(data, list):
        data = data[0] if data else {}
    digests = data.get("RepoDigests") or []
    return data.get("Id", ""), (digests[0] if digests else ""), int(data.get("Size") or 0)


def pull_image(
    image: str, *, runner: Runner = run_process, docker: str = "docker", timeout: float = 3600
) -> ImageInfo:
    """Pull ``image`` unless present; return its id, digest, size and pull time."""
    present = _inspect_image(image, runner=runner, docker=docker)
    seconds = 0.0
    if present is None:
        proc = runner([docker, "pull", "--quiet", image], timeout=timeout, input=None)
        seconds = proc.seconds
        if proc.returncode != 0 or proc.timed_out:
            detail = proc.stderr.decode("utf-8", errors="replace").strip()[-500:]
            raise SandboxError(f"pull failed for {image}: {detail or 'timed out'}")
        present = _inspect_image(image, runner=runner, docker=docker)
        if present is None:
            raise SandboxError(f"{image} is not present after a successful pull")
        already = False
    else:
        already = True
    image_id, digest, size = present
    return ImageInfo(image, image_id, digest, size, seconds, already)


def remove_image(image: str, *, runner: Runner = run_process, docker: str = "docker") -> bool:
    return (
        runner([docker, "image", "rm", "--force", image], timeout=300, input=None).returncode == 0
    )


def cleanup_containers(*, runner: Runner = run_process, docker: str = "docker") -> list[str]:
    """Remove every container carrying the ``devagent=1`` label. Returns their ids."""
    label = f"label={LABEL[0]}={LABEL[1]}"
    proc = runner([docker, "ps", "-aq", "--filter", label], timeout=60, input=None)
    if proc.returncode != 0:
        raise SandboxError(proc.stderr.decode("utf-8", errors="replace").strip())
    ids = proc.stdout.decode("utf-8").split()
    if ids:
        runner([docker, "rm", "--force", *ids], timeout=300, input=None)
    return ids


def cleanup_campaign(
    campaign: str,
    task_ids: Sequence[str],
    *,
    runner: Runner = run_process,
    docker: str = "docker",
) -> list[str]:
    """Remove the containers a killed run of ``campaign`` left behind. Returns their names.

    Ours carry the campaign's label. The official grader makes its own, which we cannot
    label; its name holds the run id, ``<campaign>-<task>__<condition>__...``
    (:class:`devagent.swe.grading.OfficialGrader`), and a leftover one makes the same
    grading fail. No other container is touched. Call it only while no run of the
    campaign is alive.
    """
    fields = '{{.ID}}\t{{.Names}}\t{{.Label "' + CAMPAIGN_LABEL + '"}}'
    proc = runner([docker, "ps", "--all", "--format", fields], timeout=60, input=None)
    if proc.returncode != 0:
        raise SandboxError(proc.stderr.decode("utf-8", errors="replace").strip())
    graders = tuple(f"sweb.eval.{t.lower()}.{campaign}-{t}__" for t in task_ids)
    found = []
    for line in proc.stdout.decode("utf-8").splitlines():
        container, name, label = line.split("\t")
        if label == campaign or name.startswith(graders):
            found.append((container, name))
    if found:
        removed = runner([docker, "rm", "--force", *(c for c, _ in found)], timeout=300, input=None)
        if removed.returncode != 0:
            raise SandboxError(removed.stderr.decode("utf-8", errors="replace").strip())
    return [name for _, name in found]


# --- the sandbox -------------------------------------------------------------------


@dataclass
class DockerSandbox:
    """One task container: start, exec, patch, test, stop.

    Use it as a context manager so the container is removed even after an
    exception::

        with DockerSandbox(task.public.docker_image) as box:
            box.apply_patch(diff)
    """

    image: str
    runner: Runner = run_process
    docker: str = "docker"
    cpus: float = DEFAULT_CPUS
    memory: str = DEFAULT_MEMORY
    pids_limit: int = DEFAULT_PIDS_LIMIT
    prune_image: bool = False
    #: The campaign the container belongs to, as a label.
    campaign: Optional[str] = None
    name: str = field(default_factory=lambda: f"devagent-swe-{uuid.uuid4().hex[:12]}")
    container_id: Optional[str] = None

    # -- lifecycle

    def pull(self, *, timeout: float = 3600) -> ImageInfo:
        return pull_image(self.image, runner=self.runner, docker=self.docker, timeout=timeout)

    def start_argv(self) -> list[str]:
        return [
            self.docker,
            "run",
            "--detach",
            "--name",
            self.name,
            "--label",
            f"{LABEL[0]}={LABEL[1]}",
            *(["--label", f"{CAMPAIGN_LABEL}={self.campaign}"] if self.campaign else []),
            "--network",
            "none",
            "--cpus",
            str(self.cpus),
            "--memory",
            self.memory,
            "--memory-swap",
            self.memory,
            "--pids-limit",
            str(self.pids_limit),
            "--security-opt",
            "no-new-privileges",
            "--workdir",
            WORKDIR,
            "--entrypoint",
            "tail",
            self.image,
            "-f",
            "/dev/null",
        ]

    def start(self) -> str:
        if self.container_id:
            raise SandboxError("the sandbox is already started")
        proc = self.runner(self.start_argv(), timeout=300, input=None)
        if proc.returncode != 0 or proc.timed_out:
            # A failed `run` can still leave a created container behind.
            self.runner([self.docker, "rm", "--force", self.name], timeout=60, input=None)
            detail = proc.stderr.decode("utf-8", errors="replace").strip()[-500:]
            raise SandboxError(f"could not start {self.image}: {detail or 'timed out'}")
        self.container_id = proc.stdout.decode("utf-8").strip() or self.name
        return self.container_id

    def stop(self) -> None:
        target = self.container_id or self.name
        self.runner([self.docker, "rm", "--force", target], timeout=120, input=None)
        self.container_id = None
        if self.prune_image:
            remove_image(self.image, runner=self.runner, docker=self.docker)

    def __enter__(self) -> DockerSandbox:
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    # -- commands

    def exec(
        self,
        command: str,
        *,
        timeout: float = 600,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        activate: bool = True,
        stdin: Optional[bytes] = None,
        keep: str = "head",
    ) -> ExecResult:
        """Run ``command`` under ``bash -c`` in ``/testbed``.

        ``timeout`` is enforced inside the container with coreutils
        ``timeout`` (exit 124), so the process really stops; the host waits a
        little longer as a backstop. Each stream is capped at
        ``max_output_bytes``; ``keep="tail"`` keeps the end instead.
        """
        if not self.container_id:
            raise SandboxError("the sandbox is not started")
        # Not `ACTIVATE && command`: with `a; b` in the command, `&&` would
        # guard only `a`, and `b` would run outside the env after a failure.
        script = (
            f"{ACTIVATE} || {{ echo 'devagent: environment activation failed' >&2; "
            f"exit {ACTIVATION_FAILED_EXIT}; }}\n{command}"
            if activate
            else command
        )
        seconds = max(1, int(timeout))
        argv = [self.docker, "exec"]
        if stdin is not None:
            argv.append("--interactive")
        argv += [
            "--workdir",
            WORKDIR,
            self.container_id,
            "timeout",
            "--kill-after=10s",
            f"{seconds}s",
            "bash",
            "-c",
            script,
        ]
        proc = self.runner(argv, timeout=seconds + _HOST_GRACE_SECONDS, input=stdin)
        out, out_cut = _cap(proc.stdout, max_output_bytes, keep=keep)
        err, err_cut = _cap(proc.stderr, max_output_bytes, keep=keep)
        return ExecResult(
            exit_code=proc.returncode,
            stdout=out,
            stderr=err,
            truncated=out_cut or err_cut,
            timed_out=proc.timed_out or proc.returncode == 124,
            seconds=proc.seconds,
        )

    def write_file(self, path: str, content: str) -> None:
        result = self.exec(
            f"cat > {path}", activate=False, stdin=content.encode("utf-8"), timeout=60
        )
        if not result.ok:
            raise SandboxError(f"could not write {path}: {result.stderr.strip()[-300:]}")

    def apply_patch(self, diff: str, *, timeout: float = 120) -> PatchResult:
        """Apply a candidate patch, trying the official harness's three methods."""
        self.write_file(_PATCH_PATH, diff)
        attempts: list[str] = []
        output = ""
        for method in GIT_APPLY_CMDS:
            attempts.append(method)
            result = self.exec(f"{method} {_PATCH_PATH}", activate=False, timeout=timeout)
            output = (result.stdout + result.stderr).strip()
            if result.ok:
                return PatchResult(True, method, output, tuple(attempts))
        return PatchResult(False, None, output, tuple(attempts))

    def apply_test_patch(self, plan: TestPlan, test_patch: str) -> PatchResult:
        """Reset the files the test patch modifies, then apply it (git only)."""
        if plan.test_files:
            files = " ".join(plan.test_files)
            reset = self.exec(f"git checkout {plan.base_commit} {files}", activate=False)
            if not reset.ok:
                return PatchResult(False, None, (reset.stdout + reset.stderr).strip(), ())
        self.write_file(_TEST_PATCH_PATH, test_patch)
        result = self.exec(f"git apply --verbose {_TEST_PATCH_PATH}", activate=False)
        output = (result.stdout + result.stderr).strip()
        method = "git apply --verbose"
        return PatchResult(result.ok, method if result.ok else None, output, (method,))

    def run_tests(
        self,
        plan: TestPlan,
        test_ids: Sequence[str],
        *,
        timeout: float = 1800,
        max_output_bytes: int = TEST_MAX_OUTPUT_BYTES,
    ) -> TestRunResult:
        """Run the plan's test command and report a status per requested test."""
        steps = []
        if plan.run_install and plan.install_command:
            steps.append(plan.install_command)
        steps += [
            f"echo '{START_MARKER}'",
            plan.test_command,
            f"echo '{END_MARKER}'",
        ]
        # `;` not `&&`: failing tests exit non-zero and the end marker must print.
        result = self.exec(
            "; ".join(steps),
            timeout=timeout,
            max_output_bytes=max_output_bytes,
            keep="tail",
        )
        section, markers = _test_section(result.stdout)
        if result.exit_code == ACTIVATION_FAILED_EXIT and not markers:
            # No test ran: an error, never a "not resolved" verdict.
            raise SandboxError(f"environment activation failed: {result.stderr.strip()[-300:]}")
        parsed = LOG_PARSERS[plan.log_parser](section)
        return TestRunResult(
            statuses={t: parsed.get(t, "MISSING") for t in test_ids},
            parsed=parsed,
            exit_code=result.exit_code,
            timed_out=result.timed_out,
            truncated=result.truncated,
            markers_found=markers,
            seconds=result.seconds,
            log=result.stdout + ("\n" + result.stderr if result.stderr else ""),
        )
