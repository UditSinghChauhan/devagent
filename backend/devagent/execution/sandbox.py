"""Controlled local execution of generated Python.

**What this is.** A subprocess launched from an explicit argv list, with a
scrubbed environment, inside a private temporary directory, under a wall-clock
timeout, with bounded output capture and best-effort OS resource limits, in its
own process group so that a timeout kills the whole tree.

**What this is not.** It is not a security sandbox. There is no container, no
namespace, no seccomp filter and no user separation. Code executed here runs as
the invoking user and can read any file that user can read, open network
connections, and consume any resource not covered by an ``rlimit``. Treat it as
protection against *accidents* -- a runaway loop, a stray write, a leaked
credential -- not against a hostile program. Anything genuinely untrusted
belongs behind an OS-level boundary this project does not yet provide.

That limitation is repeated on every result: :class:`SandboxInfo.does_not_isolate`
travels with the data, so a number cannot be quoted without its caveat.
"""

from __future__ import annotations

import os
import platform
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Optional, Sequence

from devagent.execution.environment import build_child_env
from devagent.execution.errors import UnsupportedLanguageError
from devagent.execution.interpreter import Interpreter, resolve_interpreter
from devagent.execution.limits import DEFAULT_LIMITS, build_limit_applier, plan_limits
from devagent.execution.workspace import SandboxWorkspace
from devagent.logging_setup import StructuredLogger, get_logger
from devagent.schemas import (
    AgentRole,
    ExecutionFailureKind,
    ExecutionKind,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    ResourceLimits,
    SandboxInfo,
)
from devagent.utils.ids import new_run_id

__all__ = [
    "LocalPythonSandbox",
    "platform_description",
    "ProcessOutcome",
    "ISOLATES",
    "DOES_NOT_ISOLATE",
    "GRACE_PERIOD_SECONDS",
    "READ_CHUNK_BYTES",
]

#: How long a timed-out process gets to exit after SIGTERM before SIGKILL.
GRACE_PERIOD_SECONDS = 0.25

#: Pipe read size for the bounded capture threads.
READ_CHUNK_BYTES = 65_536

#: Ceiling on how long the parent waits for its reader threads once the child
#: is gone. Reached only if a descendant is still holding the pipe open.
READER_JOIN_SECONDS = 10.0

#: Recorded on every result. Written as claims that are actually true.
ISOLATES = (
    "environment variables: the child gets a fixed allow-list, built from an "
    "empty mapping -- no .env, no API keys, no DevAgent settings",
    "working directory: a fresh temporary directory, deleted after the run",
    "HOME and TMPDIR: redirected into that temporary directory",
    "process group: the child is session-leader, so a timeout kills its "
    "descendants too",
    "wall-clock time: enforced by the parent",
    "captured output: truncated at a configured byte bound",
)

#: Recorded on every result. The limits, stated first rather than buried.
DOES_NOT_ISOLATE = (
    "the filesystem: the child runs as the same OS user and can read any file "
    "that user can read, including the repository and the home directory, via "
    "an absolute path",
    "the network: outbound connections are not blocked",
    "system calls: there is no seccomp filter, container or namespace",
    "installed packages: the child shares the interpreter's site-packages",
    "CPU and memory when the platform provides no setrlimit -- in that case "
    "the limits are reported as requested-but-unenforced",
)

#: Signals that indicate a resource limit rather than an ordinary crash.
_RESOURCE_SIGNALS = {
    getattr(signal, "SIGXCPU", None): "CPU time limit exceeded",
    getattr(signal, "SIGXFSZ", None): "output file size limit exceeded",
}


@lru_cache(maxsize=1)
def platform_description() -> str:
    """The host description recorded on every result.

    Cached: :func:`platform.platform` shells out to ``uname`` on Linux, and a
    sandbox that spawned an extra process per run would both slow a batch down
    and muddy any measurement of what the run itself cost.
    """
    return platform.platform()


@dataclass(frozen=True)
class ProcessOutcome:
    """Raw facts about one child process. No interpretation applied yet."""

    exit_code: Optional[int]
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: float
    stdout_bytes: int
    stderr_bytes: int
    stdout_truncated: bool
    stderr_truncated: bool
    signal_number: Optional[int] = None
    launch_error: Optional[str] = None
    launch_failure_kind: ExecutionFailureKind = ExecutionFailureKind.NONE


@dataclass
class _BoundedReader:
    """Drains a pipe completely while keeping at most ``limit`` bytes.

    Draining matters as much as bounding: a child that fills its pipe buffer
    blocks forever, so the parent must keep reading even after it has stopped
    storing. Bounding matters because a generated program printing in a loop
    would otherwise exhaust the parent's memory before the timeout fires.
    """

    stream: object
    limit: int
    data: bytearray = field(default_factory=bytearray)
    total: int = 0

    def run(self) -> None:
        read = self.stream.read  # type: ignore[attr-defined]
        while True:
            try:
                chunk = read(READ_CHUNK_BYTES)
            except (ValueError, OSError):  # pipe closed under us
                break
            if not chunk:
                break
            self.total += len(chunk)
            remaining = self.limit - len(self.data)
            if remaining > 0:
                self.data.extend(chunk[:remaining])

    @property
    def truncated(self) -> bool:
        return self.total > len(self.data)

    def text(self) -> str:
        return bytes(self.data).decode("utf-8", errors="replace")


class LocalPythonSandbox:
    """Execute Python source in a controlled local subprocess.

    Args:
        interpreter: Explicit interpreter path. Defaults to the interpreter
            running DevAgent (the project virtual environment), which is the
            only one guaranteed to have the test framework available.
        limits: Default resource policy for requests that do not carry one.
        keep_workspace: Leave temporary directories behind for debugging.
        logger: Structured logger; defaults to ``devagent.execution.sandbox``.

    Raises:
        InterpreterNotFoundError: The interpreter does not exist or is not
            executable. Raised here, at construction, so a batch fails before
            it starts rather than on its hundredth task.
    """

    backend_name = "local_subprocess"
    isolation_level = "process"
    language = "python"

    def __init__(
        self,
        *,
        interpreter: Optional[str] = None,
        limits: Optional[ResourceLimits] = None,
        keep_workspace: bool = False,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self.interpreter: Interpreter = resolve_interpreter(interpreter)
        self.limits = limits or DEFAULT_LIMITS
        self.keep_workspace = keep_workspace
        self.log = logger or get_logger("devagent.execution.sandbox")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"LocalPythonSandbox(interpreter={self.interpreter.path!r}, "
            f"timeout={self.limits.timeout_seconds})"
        )

    # ---- capability ------------------------------------------------------
    def supports(self, language: str) -> bool:
        """True only for Python. Other languages are a later milestone."""
        return (language or "").strip().lower() == self.language

    # ---- argv construction ----------------------------------------------
    def build_argv(self, request: ExecutionRequest) -> list[str]:
        """Build the exact argv for ``request``.

        Every element is either a constant written here, a validated relative
        file name, or a caller-supplied argument passed as its own list entry.
        No string is ever concatenated into a command line, so a value like
        ``"; rm -rf ~"`` is one ordinary argument to one program.
        """
        argv = [self.interpreter.path]
        if request.kind is ExecutionKind.SCRIPT:
            argv.append(str(request.entrypoint))
        else:
            argv.extend(["-m", "pytest"])
            argv.extend(request.test_paths)
        argv.extend(str(arg) for arg in request.script_args)
        return argv

    # ---- execution -------------------------------------------------------
    def run(self, request: ExecutionRequest) -> ExecutionResult:
        """Execute ``request`` in a fresh workspace and return the result.

        A failing program is not an error: a non-zero exit, a timeout or a
        crash comes back as a structured result. Exceptions are reserved for
        refusals (unsupported language, unsafe path, credential-shaped
        variable) and for a workspace that could not be created.
        """
        if not self.supports(request.language):
            raise UnsupportedLanguageError(
                f"{self.backend_name} executes {self.language} only; "
                f"got {request.language!r}",
                detail="Additional languages are a later milestone.",
            )

        execution_id = new_run_id(prefix="exec")
        limits = request.limits or self.limits
        argv: list[str] = []
        workspace = SandboxWorkspace(keep=self.keep_workspace)
        workspace.create()
        try:
            workspace.write_files(request.files)
            argv = self.build_argv(request)
            env = build_child_env(workspace.path, extra=request.env_extra)
            outcome = self._run_process(argv, workspace.path, env, limits)
            collected = {
                name: text
                for name in request.collect_files
                if (text := workspace.read_text(name)) is not None
            }
            listing = workspace.listing()
            sandbox_info = self._sandbox_info(workspace.path, env, limits)
        finally:
            removed = workspace.cleanup()

        sandbox_info.workspace_removed = removed
        status, failure_kind, reason = self._classify(outcome, limits)

        result = ExecutionResult(
            execution_id=execution_id,
            status=status,
            run_id=request.run_id,
            task_id=request.task_id,
            role=request.role,
            language=request.language,
            kind=request.kind,
            command=argv,
            exit_code=outcome.exit_code,
            signal=outcome.signal_number,
            stdout=outcome.stdout,
            stderr=outcome.stderr,
            stdout_truncated=outcome.stdout_truncated,
            stderr_truncated=outcome.stderr_truncated,
            stdout_bytes=outcome.stdout_bytes,
            stderr_bytes=outcome.stderr_bytes,
            duration_ms=outcome.duration_ms,
            timed_out=outcome.timed_out,
            failure_kind=failure_kind,
            failure_reason=reason,
            sandbox=sandbox_info,
            limits=limits,
            artifact_hash=request.artifact_hash,
            test_hash=request.test_hash,
            mutation_id=request.mutation_id,
            collected_files=collected,
            workspace_listing=listing,
        )
        self.log.info(
            "execution.completed",
            execution_id=execution_id,
            run_id=request.run_id,
            task_id=request.task_id,
            kind=request.kind.value,
            status=status.value,
            exit_code=outcome.exit_code,
            timed_out=outcome.timed_out,
            duration_ms=round(outcome.duration_ms, 3),
            failure_kind=failure_kind.value,
        )
        return result

    def run_source(
        self,
        source: str,
        *,
        filename: str = "main.py",
        files: Optional[Mapping[str, str]] = None,
        args: Sequence[str] = (),
        limits: Optional[ResourceLimits] = None,
        run_id: Optional[str] = None,
        task_id: Optional[str] = None,
        role: Optional[AgentRole] = None,
        env_extra: Optional[Mapping[str, str]] = None,
    ) -> ExecutionResult:
        """Convenience wrapper: execute one snippet as a script."""
        payload = {filename: source}
        if files:
            payload.update(files)
        request = ExecutionRequest(
            request_id=new_run_id(prefix="exreq"),
            run_id=run_id,
            task_id=task_id,
            role=role,
            language=self.language,
            kind=ExecutionKind.SCRIPT,
            files=payload,
            entrypoint=filename,
            script_args=list(args),
            limits=limits,
            env_extra=dict(env_extra or {}),
        )
        return self.run(request)

    # ---- internals -------------------------------------------------------
    def _run_process(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        limits: ResourceLimits,
    ) -> ProcessOutcome:
        """Launch, capture, time and (if necessary) kill one child process."""
        started = time.monotonic()
        try:
            process = subprocess.Popen(
                list(argv),
                # No shell, ever. argv is a list, so nothing is re-parsed and
                # metacharacters in an argument stay inside that argument.
                shell=False,
                cwd=str(cwd),
                env=dict(env),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                close_fds=True,
                # Its own session: os.killpg on timeout reaches grandchildren,
                # which a plain terminate() would leave running.
                start_new_session=True,
                preexec_fn=build_limit_applier(limits),
            )
        except FileNotFoundError as exc:
            return self._launch_failure(
                started, ExecutionFailureKind.INTERPRETER_MISSING, str(exc)
            )
        except (PermissionError, OSError) as exc:
            return self._launch_failure(
                started, ExecutionFailureKind.SANDBOX_ERROR, str(exc)
            )

        out_reader = _BoundedReader(process.stdout, limits.max_stdout_bytes)
        err_reader = _BoundedReader(process.stderr, limits.max_stderr_bytes)
        threads = [
            threading.Thread(target=reader.run, daemon=True)
            for reader in (out_reader, err_reader)
        ]
        for thread in threads:
            thread.start()

        timed_out = False
        try:
            process.wait(timeout=limits.timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._terminate_group(process)
        finally:
            for thread in threads:
                thread.join(timeout=READER_JOIN_SECONDS)
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:  # pragma: no cover - already closed
                        pass

        duration_ms = (time.monotonic() - started) * 1000.0
        exit_code = process.returncode
        signal_number = -exit_code if exit_code is not None and exit_code < 0 else None
        return ProcessOutcome(
            exit_code=exit_code,
            stdout=out_reader.text(),
            stderr=err_reader.text(),
            timed_out=timed_out,
            duration_ms=duration_ms,
            stdout_bytes=out_reader.total,
            stderr_bytes=err_reader.total,
            stdout_truncated=out_reader.truncated,
            stderr_truncated=err_reader.truncated,
            signal_number=signal_number,
        )

    @staticmethod
    def _terminate_group(process: "subprocess.Popen[bytes]") -> None:
        """Kill the whole process group: SIGTERM, a short grace, then SIGKILL.

        The group, not the process. A generated program that spawned a helper
        would otherwise leave that helper running after the timeout -- which is
        exactly the leak a research batch cannot afford to accumulate.
        """
        try:
            group = os.getpgid(process.pid)
        except (ProcessLookupError, OSError):  # pragma: no cover - already gone
            group = None

        def _signal_all(sig: int) -> None:
            if group is not None:
                try:
                    os.killpg(group, sig)
                    return
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            try:
                process.send_signal(sig)
            except (ProcessLookupError, OSError):  # pragma: no cover
                pass

        _signal_all(signal.SIGTERM)
        try:
            process.wait(timeout=GRACE_PERIOD_SECONDS)
            return
        except subprocess.TimeoutExpired:
            pass
        _signal_all(signal.SIGKILL)
        try:
            process.wait(timeout=GRACE_PERIOD_SECONDS)
        except subprocess.TimeoutExpired:  # pragma: no cover - unkillable child
            pass

    @staticmethod
    def _launch_failure(
        started: float, kind: ExecutionFailureKind, message: str
    ) -> ProcessOutcome:
        return ProcessOutcome(
            exit_code=None,
            stdout="",
            stderr=message,
            timed_out=False,
            duration_ms=(time.monotonic() - started) * 1000.0,
            stdout_bytes=0,
            stderr_bytes=len(message.encode("utf-8")),
            stdout_truncated=False,
            stderr_truncated=False,
            launch_error=message,
            launch_failure_kind=kind,
        )

    @staticmethod
    def _classify(
        outcome: ProcessOutcome, limits: ResourceLimits
    ) -> tuple[ExecutionStatus, ExecutionFailureKind, Optional[str]]:
        """Turn raw process facts into a status and a reason. One place only."""
        if outcome.launch_error is not None:
            return (
                ExecutionStatus.ERROR,
                outcome.launch_failure_kind,
                f"could not start the process: {outcome.launch_error}",
            )
        if outcome.timed_out:
            return (
                ExecutionStatus.TIMEOUT,
                ExecutionFailureKind.TIMEOUT,
                f"exceeded the {limits.timeout_seconds:g}s wall-clock limit",
            )
        if outcome.signal_number is not None:
            reason = _RESOURCE_SIGNALS.get(outcome.signal_number)
            if reason is not None:
                return (
                    ExecutionStatus.FAILURE,
                    ExecutionFailureKind.RESOURCE_LIMIT,
                    reason,
                )
            return (
                ExecutionStatus.FAILURE,
                ExecutionFailureKind.KILLED_BY_SIGNAL,
                f"killed by signal {outcome.signal_number}",
            )
        if outcome.exit_code == 0:
            return ExecutionStatus.SUCCESS, ExecutionFailureKind.NONE, None
        return (
            ExecutionStatus.FAILURE,
            ExecutionFailureKind.NONZERO_EXIT,
            f"exited with status {outcome.exit_code}",
        )

    def _sandbox_info(
        self, workdir: Path, env: Mapping[str, str], limits: ResourceLimits
    ) -> SandboxInfo:
        enforced, unenforced = plan_limits(limits)
        return SandboxInfo(
            backend=self.backend_name,
            isolation_level=self.isolation_level,
            language=self.language,
            workdir=str(workdir),
            interpreter_path=self.interpreter.path,
            interpreter_version=self.interpreter.version,
            pytest_version=self.interpreter.pytest_version,
            platform=platform_description(),
            resource_limits_enforced=bool(enforced),
            enforced_limits=enforced,
            requested_but_unenforced=unenforced,
            env_var_names=sorted(env),
            isolates=list(ISOLATES),
            does_not_isolate=list(DOES_NOT_ISOLATE),
        )
