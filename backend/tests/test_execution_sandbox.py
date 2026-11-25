"""Tests for the controlled local execution sandbox.

These tests really do launch processes -- that is the point. They stay offline:
a subprocess is not network access, and the suite's socket block remains in
force throughout.
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

from devagent.execution.errors import (
    InterpreterNotFoundError,
    UnsafePathError,
    UnsupportedLanguageError,
)
from devagent.execution.interpreter import resolve_interpreter
from devagent.execution.limits import STRICT_LIMITS
from devagent.execution.sandbox import LocalPythonSandbox
from devagent.execution.workspace import WORKSPACE_PREFIX, SandboxWorkspace
from devagent.schemas import (
    ExecutionFailureKind,
    ExecutionKind,
    ExecutionRequest,
    ExecutionStatus,
)


class TestInterpreterResolution:
    def test_defaults_to_the_running_interpreter(self):
        interpreter = resolve_interpreter()

        assert interpreter.path == sys.executable
        assert interpreter.is_current is True

    def test_reports_both_versions(self):
        interpreter = resolve_interpreter()

        assert interpreter.version is not None
        assert interpreter.pytest_version is not None

    def test_a_missing_interpreter_is_a_typed_failure(self):
        with pytest.raises(InterpreterNotFoundError, match="not found"):
            resolve_interpreter("/nonexistent/bin/python-does-not-exist")

    def test_a_directory_is_not_an_interpreter(self, tmp_path):
        with pytest.raises(InterpreterNotFoundError, match="not a file"):
            resolve_interpreter(str(tmp_path))

    def test_a_non_executable_file_is_rejected(self, tmp_path):
        candidate = tmp_path / "python"
        candidate.write_text("#!/bin/sh\n")
        candidate.chmod(0o644)

        with pytest.raises(InterpreterNotFoundError, match="not executable"):
            resolve_interpreter(str(candidate))

    def test_the_sandbox_validates_its_interpreter_at_construction(self):
        with pytest.raises(InterpreterNotFoundError):
            LocalPythonSandbox(interpreter="/nonexistent/bin/python")


class TestSuccessfulExecution:
    def test_normal_python_runs_and_reports_success(self, sandbox):
        result = sandbox.run_source("print('hello')\n")

        assert result.status is ExecutionStatus.SUCCESS
        assert result.success is True
        assert result.exit_code == 0
        assert result.stdout == "hello\n"
        assert result.stderr == ""
        assert result.failure_kind is ExecutionFailureKind.NONE

    def test_duration_is_recorded(self, sandbox):
        result = sandbox.run_source("pass\n")

        assert result.duration_ms > 0

    def test_stderr_is_captured_separately(self, sandbox):
        result = sandbox.run_source("import sys; sys.stderr.write('warned')\n")

        assert result.stdout == ""
        assert result.stderr == "warned"

    def test_script_arguments_are_passed_through(self, sandbox):
        result = sandbox.run_source(
            "import sys; print('|'.join(sys.argv[1:]))\n", args=["one", "two"]
        )

        assert result.stdout.strip() == "one|two"

    def test_extra_files_are_importable(self, sandbox):
        result = sandbox.run_source(
            "from helper import value\nprint(value)\n",
            files={"helper.py": "value = 41 + 1\n"},
        )

        assert result.stdout.strip() == "42"

    def test_identity_fields_are_carried_onto_the_result(self, sandbox):
        result = sandbox.run_source(
            "pass\n", run_id="run_20260907T120000000000Z_a1b2c3d4", task_id="task-9"
        )

        assert result.run_id == "run_20260907T120000000000Z_a1b2c3d4"
        assert result.task_id == "task-9"
        assert result.language == "python"
        assert result.kind is ExecutionKind.SCRIPT
        assert result.execution_id.startswith("exec_")

    def test_the_command_is_recorded_as_a_list(self, sandbox):
        result = sandbox.run_source("pass\n")

        assert isinstance(result.command, list)
        assert result.command[0] == sys.executable
        assert result.command[-1] == "main.py"


class TestFailureClassification:
    def test_a_non_zero_exit_becomes_a_structured_failure(self, sandbox):
        result = sandbox.run_source("import sys; sys.exit(3)\n")

        assert result.status is ExecutionStatus.FAILURE
        assert result.success is False
        assert result.exit_code == 3
        assert result.failure_kind is ExecutionFailureKind.NONZERO_EXIT
        assert "3" in (result.failure_reason or "")

    def test_an_exception_is_a_failure_with_its_traceback(self, sandbox):
        result = sandbox.run_source("raise ValueError('boom')\n")

        assert result.status is ExecutionStatus.FAILURE
        assert result.exit_code == 1
        assert "ValueError: boom" in result.stderr

    def test_a_syntax_error_is_a_failure_not_an_exception(self, sandbox):
        result = sandbox.run_source("def broken(\n")

        assert result.status is ExecutionStatus.FAILURE
        assert "SyntaxError" in result.stderr

    def test_a_missing_interpreter_at_run_time_is_typed(self, sandbox, monkeypatch):
        monkeypatch.setattr(
            sandbox,
            "interpreter",
            dataclasses.replace(sandbox.interpreter, path="/nonexistent/bin/python"),
        )

        result = sandbox.run_source("print(1)\n")

        assert result.status is ExecutionStatus.ERROR
        assert result.failure_kind is ExecutionFailureKind.INTERPRETER_MISSING
        assert result.exit_code is None

    def test_a_failing_program_never_raises(self, sandbox):
        """The whole point of the contract: bad code is data, not an exception."""
        for source in ("import sys; sys.exit(1)", "raise SystemError()", "1/0"):
            assert sandbox.run_source(source + "\n").success is False


class TestLanguageScope:
    def test_python_is_supported(self, sandbox):
        assert sandbox.supports("python") is True
        assert sandbox.supports("Python") is True

    def test_other_languages_are_refused_explicitly(self, sandbox):
        assert sandbox.supports("javascript") is False

        request = ExecutionRequest(
            request_id="r",
            language="javascript",
            kind=ExecutionKind.SCRIPT,
            files={"main.js": "console.log(1)"},
            entrypoint="main.js",
        )
        with pytest.raises(UnsupportedLanguageError, match="python only"):
            sandbox.run(request)


class TestSandboxMetadata:
    def test_every_result_describes_the_sandbox(self, sandbox):
        info = sandbox.run_source("pass\n").sandbox

        assert info is not None
        assert info.backend == "local_subprocess"
        assert info.isolation_level == "process"
        assert info.interpreter_path == sys.executable

    def test_the_isolation_limits_travel_with_the_result(self, sandbox):
        info = sandbox.run_source("pass\n").sandbox

        assert info.does_not_isolate, "a result must never claim isolation it lacks"
        assert any("network" in item for item in info.does_not_isolate)
        assert any("filesystem" in item for item in info.does_not_isolate)

    def test_reproducibility_fields_are_recorded(self, sandbox):
        result = sandbox.run_source("pass\n")

        assert result.sandbox.interpreter_version is not None
        assert result.sandbox.pytest_version is not None
        assert result.limits is not None
        assert result.limits.timeout_seconds > 0

    def test_the_environment_the_child_saw_is_recorded(self, sandbox):
        info = sandbox.run_source("pass\n").sandbox

        assert "HOME" in info.env_var_names
        assert info.env_var_names == sorted(info.env_var_names)


class TestWorkspaceLifecycle:
    def test_the_workspace_is_removed_after_a_run(self, sandbox):
        result = sandbox.run_source("print(1)\n")

        assert result.sandbox.workspace_removed is True
        assert not Path(result.sandbox.workdir).exists()

    def test_files_written_by_the_child_do_not_survive(self, sandbox):
        result = sandbox.run_source(
            "open('side_effect.txt', 'w').write('data')\nprint('done')\n"
        )

        assert "side_effect.txt" in result.workspace_listing
        assert not (Path(result.sandbox.workdir) / "side_effect.txt").exists()

    def test_the_workspace_is_removed_even_when_the_child_fails(self, sandbox):
        result = sandbox.run_source("raise RuntimeError()\n")

        assert not Path(result.sandbox.workdir).exists()

    def test_workspaces_are_created_outside_the_repository(self, sandbox):
        repo_root = Path(__file__).resolve().parents[2]
        workdir = Path(sandbox.run_source("pass\n").sandbox.workdir)

        assert repo_root not in workdir.parents
        assert workdir.name.startswith(WORKSPACE_PREFIX)

    def test_each_run_gets_a_fresh_workspace(self, sandbox):
        first = sandbox.run_source("pass\n").sandbox.workdir
        second = sandbox.run_source("pass\n").sandbox.workdir

        assert first != second

    def test_keep_workspace_leaves_the_directory_behind(self, fast_limits):
        keeper = LocalPythonSandbox(limits=fast_limits, keep_workspace=True)
        try:
            result = keeper.run_source("print(1)\n")
            workdir = Path(result.sandbox.workdir)

            assert result.sandbox.workspace_removed is False
            assert workdir.exists()
        finally:
            import shutil

            shutil.rmtree(result.sandbox.workdir, ignore_errors=True)


class TestSandboxWorkspaceUnit:
    def test_context_manager_creates_and_removes(self):
        with SandboxWorkspace() as workspace:
            path = workspace.path
            assert path.is_dir()
        assert not path.exists()

    def test_write_and_list(self):
        with SandboxWorkspace() as workspace:
            workspace.write_files({"a.py": "x = 1", "pkg/b.py": "y = 2"})

            assert workspace.listing() == ["a.py", "pkg/b.py"]

    def test_reading_back_a_missing_file_is_none(self):
        with SandboxWorkspace() as workspace:
            assert workspace.read_text("absent.xml") is None

    def test_reads_are_bounded(self):
        with SandboxWorkspace() as workspace:
            workspace.write_files({"big.txt": "x" * 5_000})

            assert len(workspace.read_text("big.txt", limit=100)) == 100

    @pytest.mark.parametrize("name", ["../escape.py", "/etc/passwd", "a/../../b.py"])
    def test_escaping_names_are_refused(self, name):
        with SandboxWorkspace() as workspace:
            with pytest.raises(UnsafePathError):
                workspace.resolve(name)

    def test_a_symlink_out_of_the_workspace_is_refused(self, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir()
        with SandboxWorkspace() as workspace:
            (workspace.path / "link").symlink_to(outside)

            with pytest.raises(UnsafePathError):
                workspace.resolve("link/target.py")


class TestPerRequestLimits:
    def test_a_request_may_override_the_sandbox_policy(self, sandbox):
        request = ExecutionRequest(
            request_id="r",
            kind=ExecutionKind.SCRIPT,
            files={"main.py": "print('x')"},
            entrypoint="main.py",
            limits=STRICT_LIMITS,
        )

        result = sandbox.run(request)

        assert result.limits == STRICT_LIMITS

    def test_without_an_override_the_sandbox_policy_applies(self, sandbox, fast_limits):
        assert sandbox.run_source("pass\n").limits == fast_limits
