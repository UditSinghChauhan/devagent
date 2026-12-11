"""Unit tests for scripts/doctor.py, driven by a fake command runner (no Docker)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "doctor.py"
_spec = importlib.util.spec_from_file_location("devagent_doctor", _SCRIPT)
doctor = importlib.util.module_from_spec(_spec)
sys.modules["devagent_doctor"] = doctor
_spec.loader.exec_module(doctor)

VERSION_OK = json.dumps({"Client": {"Version": "29.9.2"}, "Server": {"Version": "29.9.2"}})
INFO_DESKTOP = json.dumps(
    {
        "OperatingSystem": "Docker Desktop",
        "DockerRootDir": "/nonexistent/docker-root",
        "Driver": "overlayfs",
        "NCPU": 16,
        "MemTotal": 6211403776,
    }
)
DF_OUTPUT = (
    "Filesystem           1024-blocks    Used Available Capacity Mounted on\n"
    "overlay              1055762868 2000000 1000000000   1% /\n"
)


class FakeRunner:
    def __init__(self, responses: dict[str, doctor.CommandResult]):
        self.responses = responses
        self.calls: list[list[str]] = []

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        key = " ".join(argv)
        for prefix, result in self.responses.items():
            if key.startswith(prefix):
                return result
        raise AssertionError(f"unexpected command {argv}")


def ok(stdout: str = "") -> doctor.CommandResult:
    return doctor.CommandResult(0, stdout, "")


def healthy_runner() -> FakeRunner:
    return FakeRunner(
        {
            "docker version": ok(VERSION_OK),
            "docker info": ok(INFO_DESKTOP),
            "docker run --rm hello-world": ok("\nHello from Docker!\n"),
            "docker run --rm --network": ok(DF_OUTPUT),
        }
    )


class TestDocker:
    def test_healthy_daemon_reports_versions_and_hello_world(self):
        report = doctor.check_docker(healthy_runner())

        assert report["client_version"] == "29.9.2"
        assert report["server_version"] == "29.9.2"
        assert report["hello_world"] is True
        assert report["operating_system"] == "Docker Desktop"
        assert "error" not in report

    def test_missing_client_is_an_error(self):
        runner = FakeRunner({"docker version": doctor.CommandResult(127, "", "docker: not found")})

        report = doctor.check_docker(runner)

        assert report["error"] == "docker client not found"
        assert report["hello_world"] is False

    def test_unreachable_daemon_is_an_error(self):
        client_only = json.dumps({"Client": {"Version": "29.9.2"}, "Server": None})
        runner = FakeRunner(
            {
                "docker version": doctor.CommandResult(
                    1, client_only, "Cannot connect to the Docker daemon"
                )
            }
        )

        report = doctor.check_docker(runner)

        assert report["client_version"] == "29.9.2"
        assert report["error"].startswith("docker daemon unreachable: Cannot connect")

    def test_failed_hello_world_is_an_error(self):
        runner = healthy_runner()
        runner.responses["docker run --rm hello-world"] = doctor.CommandResult(
            125, "", "pull denied"
        )

        report = doctor.check_docker(runner)

        assert report["hello_world"] is False
        assert report["error"] == "hello-world failed: pull denied"


class TestDisk:
    def test_unreachable_data_root_is_measured_from_a_container(self):
        runner = healthy_runner()

        disk = doctor.check_docker_disk(runner, "/nonexistent/docker-root")

        assert disk == {
            "method": "container",
            "free_bytes": 1000000000 * 1024,
            "total_bytes": 1055762868 * 1024,
        }
        assert runner.calls[0][:5] == ["docker", "run", "--rm", "--network", "none"]

    def test_local_data_root_is_measured_directly(self, tmp_path):
        disk = doctor.check_docker_disk(FakeRunner({}), str(tmp_path))

        assert disk["method"] == "local"
        assert disk["free_bytes"] > 0

    @pytest.mark.parametrize("output", ["", "header only\n", "h\nfs x y z\n"])
    def test_unparseable_df_is_none(self, output):
        assert doctor.parse_df(output) is None

    def test_container_probe_failure_is_reported(self):
        runner = FakeRunner(
            {"docker run --rm --network": doctor.CommandResult(1, "", "no such image")}
        )

        assert doctor.check_docker_disk(runner, None) == {
            "method": "container",
            "error": "no such image",
        }


class TestHost:
    def test_memory_is_parsed_into_bytes(self):
        meminfo = "MemTotal:       16000000 kB\nMemFree:  100 kB\nMemAvailable:   8000000 kB\n"

        assert doctor.check_memory(meminfo) == {
            "total_bytes": 16000000 * 1024,
            "available_bytes": 8000000 * 1024,
        }

    def test_wsl2_is_detected(self):
        version = "Linux version 6.18.33.2-microsoft-standard-WSL2"

        assert doctor.detect_wsl(version, {"WSL_DISTRO_NAME": "Ubuntu"}) == {
            "is_wsl": True,
            "wsl2": True,
            "distro": "Ubuntu",
        }

    def test_plain_linux_is_not_wsl(self):
        assert doctor.detect_wsl("Linux version 6.8.0-generic", {})["is_wsl"] is False

    def test_old_python_fails(self):
        assert doctor.check_python((3, 9, 18))["ok"] is False
        assert doctor.check_python((3, 10, 12))["ok"] is True


class TestApiKey:
    SECRET = "AIza-not-a-real-key-but-treat-it-as-one"

    def test_key_in_environment_is_reported_as_a_boolean_only(self, tmp_path):
        result = doctor.check_api_key({doctor.KEY_NAME: self.SECRET}, tmp_path / ".env")

        assert result["set"] is True and result["in_environment"] is True
        assert self.SECRET not in json.dumps(result)

    def test_key_in_dotenv_is_detected_without_leaking(self, tmp_path):
        dotenv = tmp_path / ".env"
        dotenv.write_text(f"OTHER=1\n{doctor.KEY_NAME}={self.SECRET}\n")

        result = doctor.check_api_key({}, dotenv)

        assert result == {
            "name": doctor.KEY_NAME,
            "set": True,
            "in_environment": False,
            "in_dotenv": True,
        }

    @pytest.mark.parametrize(
        "line", ["DEVAGENT_PROVIDER_API_KEY=", "DEVAGENT_PROVIDER_API_KEY=''", "# none"]
    )
    def test_empty_or_commented_key_is_not_set(self, tmp_path, line):
        dotenv = tmp_path / ".env"
        dotenv.write_text(line + "\n")

        assert doctor.check_api_key({}, dotenv)["set"] is False


class TestReport:
    def _proc(self, tmp_path: Path) -> Path:
        (tmp_path / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 500 kB\n")
        (tmp_path / "version").write_text("Linux version 6.18-microsoft-standard-WSL2\n")
        return tmp_path

    def test_healthy_machine_passes_with_a_key_warning(self, tmp_path, monkeypatch):
        monkeypatch.setattr(doctor, "REPO_ROOT", tmp_path)

        report = doctor.build_report(healthy_runner(), {}, proc_root=self._proc(tmp_path))

        assert report["ok"] is True
        assert report["failures"] == []
        assert any(doctor.KEY_NAME in warning for warning in report["warnings"])
        assert report["docker_disk"]["method"] == "container"

    def test_low_disk_is_a_warning_not_a_failure(self, tmp_path, monkeypatch):
        monkeypatch.setattr(doctor, "REPO_ROOT", tmp_path)
        runner = healthy_runner()
        runner.responses["docker run --rm --network"] = ok("h\noverlay 100 50 10 50% /\n")

        report = doctor.build_report(runner, {doctor.KEY_NAME: "x"}, proc_root=self._proc(tmp_path))

        assert report["ok"] is True
        assert report["warnings"] == ["only 0.0 GiB free on the Docker data-root"]

    def test_docker_failure_fails_and_skips_the_disk_probe(self, tmp_path, monkeypatch):
        monkeypatch.setattr(doctor, "REPO_ROOT", tmp_path)
        runner = FakeRunner({"docker version": doctor.CommandResult(127, "", "")})

        report = doctor.build_report(runner, {}, proc_root=self._proc(tmp_path))

        assert report["ok"] is False
        assert report["failures"] == ["Docker: docker client not found"]
        assert report["docker_disk"] is None

    def test_main_exits_non_zero_on_hard_failure(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(doctor, "REPO_ROOT", tmp_path)
        failing = FakeRunner({"docker version": doctor.CommandResult(127, "", "")})
        monkeypatch.setattr(doctor, "run_command", failing)
        output = tmp_path / "doctor.json"

        code = doctor.main(["--output", str(output)])

        assert code == 1
        assert json.loads(output.read_text())["ok"] is False
        assert "doctor: FAILED: Docker: docker client not found" in capsys.readouterr().err

    def test_main_succeeds_and_can_skip_writing(self, tmp_path, monkeypatch):
        monkeypatch.setattr(doctor, "REPO_ROOT", tmp_path)  # never read the real .env
        monkeypatch.setattr(doctor, "run_command", healthy_runner())
        output = tmp_path / "doctor.json"

        assert doctor.main(["--output", str(output), "--no-write"]) == 0
        assert not output.exists()


def test_run_command_reports_a_missing_binary():
    result = doctor.run_command(["devagent-no-such-binary-xyz"], 5)

    assert result.returncode == 127
