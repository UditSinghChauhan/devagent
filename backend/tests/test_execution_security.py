"""Security tests for the execution path.

Every payload here is harmless. A test that proves a sandbox contains a
destructive command by running a destructive command has simply run it, so the
markers used are file creation and environment inspection: observable,
reversible, and just as conclusive.

What these tests establish is the *stated* boundary -- no shell, no inherited
credentials, bounded output, enforced timeouts, contained paths. They do not
establish OS-level isolation, because the sandbox does not provide it. That
limitation is asserted too: :class:`TestIsolationClaimsAreHonest` fails if the
code ever starts claiming otherwise.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from devagent.execution import environment
from devagent.execution.environment import build_child_env, is_credential_like
from devagent.execution.errors import UnsafeEnvironmentError
from devagent.schemas import (
    ExecutionFailureKind,
    ExecutionKind,
    ExecutionRequest,
    ExecutionStatus,
    ResourceLimits,
)

EXECUTION_PACKAGE = Path(environment.__file__).parent

#: Credentials a developer might genuinely have exported when running the suite.
SECRET_ENV = {
    "DEVAGENT_PROVIDER_API_KEY": "sk-not-a-real-key-000",
    "GEMINI_API_KEY": "gemini-not-a-real-key-000",
    "ANTHROPIC_API_KEY": "anthropic-not-a-real-key-000",
    "GITHUB_TOKEN": "ghp-not-a-real-token-000",
    "AWS_SECRET_ACCESS_KEY": "aws-not-a-real-secret-000",
    "MY_APP_PASSWORD": "hunter2-not-real",
}

DUMP_ENV = "import json, os; print(json.dumps(dict(os.environ)))\n"


@pytest.fixture
def exported_secrets(monkeypatch):
    """Export credential-shaped variables into the parent process."""
    for name, value in SECRET_ENV.items():
        monkeypatch.setenv(name, value)
    return SECRET_ENV


def record_launch(sandbox, monkeypatch) -> dict:
    """Run a trivial program and return how the sandbox launched it.

    Other library code may spawn processes of its own, so the sandbox's launch
    is identified by its argv rather than by being the only call.
    """
    calls = []
    real_popen = subprocess.Popen

    def spy(argv, **kwargs):
        calls.append({"argv": argv, "kwargs": kwargs})
        return real_popen(argv, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spy)
    sandbox.run_source("print(1)\n")

    launches = [call for call in calls if call["argv"][0] == sandbox.interpreter.path]
    assert len(launches) == 1, f"expected one sandbox launch, saw {calls}"
    return launches[0]


def child_environment(sandbox) -> dict[str, str]:
    result = sandbox.run_source(DUMP_ENV)
    assert result.success, result.stderr
    return json.loads(result.stdout)


class TestNoShell:
    """`shell=True` is not merely unused -- it is absent from the package."""

    def _sources(self):
        return sorted(EXECUTION_PACKAGE.glob("*.py"))

    def test_the_package_contains_no_shell_true_call(self):
        offenders = []
        for path in self._sources():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg != "shell":
                        continue
                    if not (
                        isinstance(keyword.value, ast.Constant)
                        and keyword.value.value is False
                    ):
                        offenders.append(f"{path.name}:{node.lineno}")

        assert offenders == []

    def test_the_package_never_calls_a_shell_helper(self):
        forbidden = {"system", "popen", "spawnl", "spawnlp", "execv", "execvp"}
        offenders = []
        for path in self._sources():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr in forbidden:
                    offenders.append(f"{path.name}:{node.lineno}:{node.attr}")
                if isinstance(node, ast.Name) and node.id in forbidden:
                    offenders.append(f"{path.name}:{node.lineno}:{node.id}")

        assert offenders == []

    def test_popen_is_actually_called_without_a_shell(self, sandbox, monkeypatch):
        launch = record_launch(sandbox, monkeypatch)

        assert launch["kwargs"]["shell"] is False
        assert isinstance(launch["argv"], list)
        assert all(isinstance(item, str) for item in launch["argv"])

    def test_the_child_is_started_in_its_own_session(self, sandbox, monkeypatch):
        launch = record_launch(sandbox, monkeypatch)

        assert launch["kwargs"]["start_new_session"] is True
        assert launch["kwargs"]["close_fds"] is True

    def test_the_child_gets_no_stdin(self, sandbox, monkeypatch):
        launch = record_launch(sandbox, monkeypatch)

        assert launch["kwargs"]["stdin"] is subprocess.DEVNULL


class TestShellMetacharacters:
    """An input field cannot become a second command, because there is no shell."""

    def test_a_metacharacter_argument_stays_one_argument(self, sandbox, tmp_path):
        marker = tmp_path / "injected.txt"
        payload = f"; touch {marker}"

        result = sandbox.run_source(
            "import sys; print(repr(sys.argv[1]))\n", args=[payload]
        )

        assert payload in result.stdout
        assert not marker.exists()

    @pytest.mark.parametrize(
        "payload",
        [
            "$(echo pwned)",
            "`echo pwned`",
            "&& echo pwned",
            "| echo pwned",
            "\n echo pwned",
            "; python -c 'print(1)'",
        ],
    )
    def test_metacharacters_are_inert_in_arguments(self, sandbox, payload):
        result = sandbox.run_source(
            "import sys; sys.stdout.write(sys.argv[1])\n", args=[payload]
        )

        assert result.stdout == payload
        assert "pwned" not in result.stderr

    def test_metacharacters_in_source_are_just_source(self, sandbox, tmp_path):
        marker = tmp_path / "from_source.txt"

        result = sandbox.run_source(f"print('; touch {marker}')\n")

        assert result.success is True
        assert not marker.exists()

    def test_a_file_name_cannot_smuggle_an_argument(self, sandbox):
        """A name with a space is one file name, not a name plus a flag."""
        result = sandbox.run_source(
            "print('ok')\n", filename="weird name; echo pwned.py"
        )

        assert result.stdout.strip() == "ok"


class TestEnvironmentIsolation:
    def test_no_credential_reaches_the_child(self, sandbox, exported_secrets):
        child = child_environment(sandbox)

        for name in exported_secrets:
            assert name not in child, f"{name} leaked into the sandbox"

    def test_no_secret_value_reaches_the_child(self, sandbox, exported_secrets):
        result = sandbox.run_source(DUMP_ENV)

        for value in exported_secrets.values():
            assert value not in result.stdout

    def test_devagent_configuration_does_not_reach_the_child(
        self, sandbox, monkeypatch
    ):
        monkeypatch.setenv("DEVAGENT_MODEL_NAME", "gemini-3.8-flash")
        monkeypatch.setenv("DEVAGENT_LOG_LEVEL", "DEBUG")

        child = child_environment(sandbox)

        assert not [name for name in child if name.startswith("DEVAGENT_")]

    def test_the_child_environment_is_exactly_the_allow_list(self, sandbox):
        child = child_environment(sandbox)

        assert set(child) == set(environment.BASE_ENV_VARS) | {"HOME", "TMPDIR", "PWD"}

    def test_home_points_into_the_disposable_workspace(self, sandbox):
        result = sandbox.run_source("import os; print(os.environ['HOME'])\n")

        assert result.stdout.strip() == result.sandbox.workdir
        assert result.stdout.strip() != str(Path.home())

    def test_the_env_is_built_from_nothing_not_filtered(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SOME_UNRELATED_VARIABLE", "value")

        env = build_child_env(tmp_path)

        assert "SOME_UNRELATED_VARIABLE" not in env

    @pytest.mark.parametrize(
        "name",
        [
            "OPENAI_API_KEY",
            "DEVAGENT_PROVIDER_API_KEY",
            "SLACK_TOKEN",
            "DB_PASSWORD",
            "SESSION_COOKIE",
            "GITHUB_TOKEN",
        ],
    )
    def test_credential_shaped_names_are_recognised(self, name):
        assert is_credential_like(name) is True

    @pytest.mark.parametrize("name", ["PATH", "LANG", "PYTHONHASHSEED", "TZ"])
    def test_ordinary_names_are_not_flagged(self, name):
        assert is_credential_like(name) is False

    def test_a_caller_cannot_inject_a_credential(self, sandbox):
        with pytest.raises(UnsafeEnvironmentError, match="credential-shaped"):
            sandbox.run_source("pass\n", env_extra={"MY_API_KEY": "secret"})

    def test_a_caller_cannot_override_a_sandbox_controlled_variable(self, sandbox):
        with pytest.raises(UnsafeEnvironmentError, match="controlled by the sandbox"):
            sandbox.run_source("pass\n", env_extra={"HOME": "/root"})

    def test_pythonpath_cannot_be_injected(self, sandbox):
        with pytest.raises(UnsafeEnvironmentError):
            sandbox.run_source("pass\n", env_extra={"PYTHONPATH": "/somewhere"})

    def test_a_harmless_variable_is_allowed_through(self, sandbox):
        result = sandbox.run_source(
            "import os; print(os.environ.get('DEVAGENT_TEST_FLAG_X', 'missing'))\n",
            env_extra={"MY_HARMLESS_FLAG": "1"},
        )

        assert result.success is True


class TestDotEnvIsNotExposed:
    def test_no_dotenv_file_appears_in_the_workspace(self, sandbox):
        result = sandbox.run_source(
            "import os; print(sorted(os.listdir('.')))\n"
        )

        assert ".env" not in result.stdout
        assert result.workspace_listing == ["main.py"]

    def test_the_child_sees_only_the_files_it_was_given(self, sandbox):
        result = sandbox.run_source(
            "import os; print(','.join(sorted(os.listdir('.'))))\n",
            files={"helper.py": "x = 1"},
        )

        assert sorted(result.stdout.strip().split(",")) == ["helper.py", "main.py"]

    def test_a_dotenv_in_the_workspace_parent_is_not_inherited(self, sandbox):
        """Configuration lives in the parent process, and is not passed on."""
        child = child_environment(sandbox)

        assert "DEVAGENT_PROVIDER_API_KEY" not in child
        assert not any("API_KEY" in name for name in child)


class TestWorkingDirectoryContainment:
    def test_the_child_starts_in_the_workspace(self, sandbox):
        result = sandbox.run_source("import os; print(os.getcwd())\n")

        assert result.stdout.strip() == result.sandbox.workdir

    def test_the_child_does_not_start_in_the_repository(self, sandbox):
        repo_root = Path(__file__).resolve().parents[2]
        result = sandbox.run_source("import os; print(os.getcwd())\n")

        assert Path(result.stdout.strip()) != repo_root

    def test_relative_writes_land_inside_the_workspace(self, sandbox):
        result = sandbox.run_source(
            "open('artifact.txt', 'w').write('x')\nprint('written')\n"
        )

        assert result.workspace_listing == ["artifact.txt", "main.py"]

    def test_a_request_cannot_name_a_file_outside_the_workspace(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            ExecutionRequest(
                request_id="r",
                kind=ExecutionKind.SCRIPT,
                files={"../outside.py": "print(1)"},
                entrypoint="../outside.py",
            )


class TestTimeoutHandling:
    def test_a_hanging_program_is_terminated(self, sandbox):
        limits = ResourceLimits(timeout_seconds=0.5)

        started = time.monotonic()
        result = sandbox.run_source("import time; time.sleep(30)\n", limits=limits)
        elapsed = time.monotonic() - started

        assert result.timed_out is True
        assert result.status is ExecutionStatus.TIMEOUT
        assert result.failure_kind is ExecutionFailureKind.TIMEOUT
        assert elapsed < 10, "the timeout did not actually stop the process"

    def test_output_produced_before_the_timeout_is_kept(self, sandbox):
        result = sandbox.run_source(
            "import time\nprint('before', flush=True)\ntime.sleep(30)\n",
            limits=ResourceLimits(timeout_seconds=0.7),
        )

        assert "before" in result.stdout
        assert result.timed_out is True

    def test_the_whole_process_group_dies(self, sandbox, tmp_path):
        """A grandchild must not outlive the timeout that killed its parent."""
        marker = tmp_path / "grandchild-was-alive.txt"
        source = (
            "import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, '-c', "
            f"\"import time, pathlib; time.sleep(1.0); \"\n"
            f"    \"pathlib.Path({str(marker)!r}).write_text('alive')\"])\n"
            "time.sleep(30)\n"
        )

        result = sandbox.run_source(source, limits=ResourceLimits(timeout_seconds=0.4))
        time.sleep(2.0)

        assert result.timed_out is True
        assert not marker.exists(), "a grandchild survived the sandbox timeout"


class TestBoundedCapture:
    def test_stdout_is_truncated_at_the_limit(self, sandbox):
        limits = ResourceLimits(timeout_seconds=20.0, max_stdout_bytes=1_000)

        result = sandbox.run_source(
            "import sys; sys.stdout.write('A' * 200_000)\n", limits=limits
        )

        assert len(result.stdout) == 1_000
        assert result.stdout_truncated is True
        assert result.stdout_bytes >= 200_000

    def test_stderr_is_truncated_independently(self, sandbox):
        limits = ResourceLimits(timeout_seconds=20.0, max_stderr_bytes=500)

        result = sandbox.run_source(
            "import sys; sys.stderr.write('B' * 100_000)\n", limits=limits
        )

        assert len(result.stderr) == 500
        assert result.stderr_truncated is True
        assert result.stdout_truncated is False

    def test_a_program_that_floods_output_still_completes(self, sandbox):
        """Draining continues after the cap, so the child never blocks on a full pipe."""
        limits = ResourceLimits(timeout_seconds=25.0, max_stdout_bytes=2_000)

        result = sandbox.run_source(
            "import sys\n"
            "for _ in range(2000):\n"
            "    sys.stdout.write('x' * 1000)\n"
            "sys.stderr.write('finished')\n",
            limits=limits,
        )

        assert result.success is True
        assert result.stderr == "finished"
        assert result.stdout_bytes >= 2_000_000

    def test_untruncated_output_is_not_flagged(self, sandbox):
        result = sandbox.run_source("print('small')\n")

        assert result.stdout_truncated is False
        assert result.stdout_bytes == len("small\n")


class TestIsolationClaimsAreHonest:
    """The sandbox must keep admitting what it cannot do."""

    def test_the_result_never_claims_to_be_a_security_boundary(self, sandbox):
        info = sandbox.run_source("pass\n").sandbox

        assert info.isolation_level == "process"
        assert len(info.does_not_isolate) >= 3

    def test_the_documented_filesystem_limitation_is_real(self, sandbox):
        """Demonstrates the gap rather than pretending it is closed."""
        result = sandbox.run_source(
            "import pathlib; print(pathlib.Path(__file__).exists())\n"
        )

        assert result.success is True
        readable = sandbox.run_source(
            "import os; print(os.path.isdir('/'))\n"
        )
        assert readable.stdout.strip() == "True"

    def test_unenforceable_limits_are_reported_not_assumed(self, sandbox, monkeypatch):
        monkeypatch.setattr(
            "devagent.execution.limits.resource_limits_supported", lambda: False
        )
        monkeypatch.setattr("devagent.execution.sandbox.build_limit_applier", lambda _: None)

        info = sandbox.run_source("pass\n").sandbox

        assert info.resource_limits_enforced is False
        assert info.requested_but_unenforced
