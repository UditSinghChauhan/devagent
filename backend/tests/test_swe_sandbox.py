"""The SWE-rebench Docker sandbox, driven by a fake runner (no Docker)."""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from devagent.swe import sandbox as sb
from devagent.swe.sandbox import (
    ACTIVATE,
    ACTIVATION_FAILED_EXIT,
    END_MARKER,
    GIT_APPLY_CMDS,
    START_MARKER,
    DockerSandbox,
    ProcResult,
    SandboxError,
    TestPlan,
    changed_files,
    cleanup_campaign,
    cleanup_containers,
    directives_for,
    grade,
    modified_files,
    parse_log_pytest,
    pull_image,
    run_process,
)
from devagent.swe.tasks import normalise_row, read_rows_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"
IMAGE = "swerebench/sweb.eval.x86_64.alpha_1776_alpha-1:latest"

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "swe_sandbox.py"
_spec = importlib.util.spec_from_file_location("devagent_swe_sandbox_script", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_swe_sandbox_script"] = script
_spec.loader.exec_module(script)


def ok(stdout: str = "", stderr: str = "", code: int = 0, **kw) -> ProcResult:
    return ProcResult(code, stdout.encode(), stderr.encode(), **kw)


class FakeRunner:
    """Answers by the first rule whose needle occurs in the joined argv."""

    def __init__(self, *rules):
        self.rules = list(rules)
        self.calls: list[dict] = []

    def __call__(self, argv, *, timeout=None, input=None):
        self.calls.append({"argv": list(argv), "timeout": timeout, "input": input})
        joined = " ".join(argv)
        for needle, result in self.rules:
            if needle in joined:
                return result(argv) if callable(result) else result
        return ok()

    def argvs(self, needle=""):
        return [c["argv"] for c in self.calls if needle in " ".join(c["argv"])]


@pytest.fixture
def task():
    row = copy.deepcopy(read_rows_jsonl(FIXTURE)["2026_02"][0])
    return normalise_row(row)


def started(runner) -> DockerSandbox:
    box = DockerSandbox(IMAGE, runner=runner, name="devagent-swe-test")
    box.start()
    return box


# --- start / stop -----------------------------------------------------------------


class TestLifecycle:
    def test_start_isolates_and_labels_the_container(self):
        runner = FakeRunner(("docker run", ok("cid123\n")))
        box = started(runner)
        argv = runner.argvs("docker run")[0]
        assert box.container_id == "cid123"
        assert argv[argv.index("--network") + 1] == "none"
        assert argv[argv.index("--cpus") + 1] == "2.0"
        assert argv[argv.index("--memory") + 1] == "4g"
        assert argv[argv.index("--memory-swap") + 1] == "4g"
        assert argv[argv.index("--label") + 1] == "devagent=1"
        assert "--pids-limit" in argv and "no-new-privileges" in argv
        assert not any("privileged" in a and a != "no-new-privileges" for a in argv)
        assert argv[argv.index("--workdir") + 1] == "/testbed"
        assert argv[-3:] == [IMAGE, "-f", "/dev/null"]

    def test_limits_are_configurable(self):
        runner = FakeRunner(("docker run", ok("c")))
        DockerSandbox(IMAGE, runner=runner, cpus=1.5, memory="2g", pids_limit=64).start()
        argv = runner.argvs("docker run")[0]
        assert argv[argv.index("--cpus") + 1] == "1.5"
        assert argv[argv.index("--memory") + 1] == "2g"
        assert argv[argv.index("--pids-limit") + 1] == "64"

    def test_every_call_is_an_argv_list(self):
        runner = FakeRunner(("docker run", ok("c")))
        with DockerSandbox(IMAGE, runner=runner) as box:
            box.exec("ls; echo $HOME")
        for call in runner.calls:
            assert isinstance(call["argv"], list) and all(isinstance(a, str) for a in call["argv"])

    def test_a_failed_start_removes_what_it_created(self):
        runner = FakeRunner(("docker run", ok(stderr="no space left", code=125)))
        box = DockerSandbox(IMAGE, runner=runner, name="devagent-swe-x")
        with pytest.raises(SandboxError, match="no space left"):
            box.start()
        assert runner.argvs("rm --force devagent-swe-x")

    def test_starting_twice_is_refused(self):
        box = started(FakeRunner(("docker run", ok("c"))))
        with pytest.raises(SandboxError, match="already started"):
            box.start()

    def test_the_context_manager_removes_the_container_after_an_error(self):
        runner = FakeRunner(("docker run", ok("cid9")))
        with pytest.raises(RuntimeError, match="boom"):
            with DockerSandbox(IMAGE, runner=runner):
                raise RuntimeError("boom")
        assert runner.argvs("rm --force cid9")

    def test_stop_without_prune_keeps_the_image(self):
        runner = FakeRunner(("docker run", ok("c")))
        with DockerSandbox(IMAGE, runner=runner):
            pass
        assert not runner.argvs("image rm")

    def test_prune_removes_the_image_on_stop(self):
        runner = FakeRunner(("docker run", ok("c")))
        with DockerSandbox(IMAGE, runner=runner, prune_image=True):
            pass
        assert runner.argvs(f"image rm --force {IMAGE}")

    def test_container_names_are_unique(self):
        assert DockerSandbox(IMAGE).name != DockerSandbox(IMAGE).name


# --- exec -------------------------------------------------------------------------


class TestExec:
    def test_exec_runs_bash_in_the_testbed_with_the_env_and_a_timeout(self):
        runner = FakeRunner(("docker run", ok("cid")), ("docker exec", ok("hi\n")))
        result = started(runner).exec("echo hi", timeout=42)
        argv = runner.argvs("docker exec")[0]
        assert argv[:5] == ["docker", "exec", "--workdir", "/testbed", "cid"]
        assert argv[5:9] == ["timeout", "--kill-after=10s", "42s", "bash"]
        assert argv[-1].startswith(f"{ACTIVATE} || {{")
        assert argv[-1].endswith("exit 97; }\necho hi")
        assert runner.calls[-1]["timeout"] == 42 + 30
        assert result.ok and result.stdout == "hi\n" and not result.truncated

    def test_a_failed_activation_stops_the_whole_command(self, monkeypatch):
        # Regression: `ACTIVATE && a; b` ran `b` outside the env when activation
        # failed, which is what happened on every SWE-rebench image in T7.
        monkeypatch.setattr(sb, "ACTIVATE", "false")
        runner = FakeRunner(("docker run", ok("c")))
        started(runner).exec("echo ran; echo again")
        script = runner.argvs("docker exec")[0][-1]
        done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
        assert done.stdout == ""
        assert done.returncode == 97 and "activation failed" in done.stderr

    def test_a_successful_activation_runs_every_part_of_the_command(self, monkeypatch):
        monkeypatch.setattr(sb, "ACTIVATE", "true")
        runner = FakeRunner(("docker run", ok("c")))
        started(runner).exec("echo ran; echo again")
        script = runner.argvs("docker exec")[0][-1]
        done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
        assert done.stdout == "ran\nagain\n" and done.returncode == 0

    def test_exec_without_activation_runs_the_command_bare(self):
        runner = FakeRunner(("docker run", ok("cid")))
        started(runner).exec("git status", activate=False)
        assert runner.argvs("docker exec")[0][-1] == "git status"

    def test_an_in_container_timeout_is_reported(self):
        runner = FakeRunner(("docker run", ok("c")), ("docker exec", ok(code=124)))
        result = started(runner).exec("sleep 99", timeout=1)
        assert result.timed_out and not result.ok

    def test_a_host_timeout_is_reported(self):
        runner = FakeRunner(("docker run", ok("c")), ("docker exec", ok(code=-1, timed_out=True)))
        assert started(runner).exec("sleep 99").timed_out

    def test_output_is_capped_and_flagged(self):
        runner = FakeRunner(("docker run", ok("c")), ("docker exec", ok("x" * 100, "e" * 5)))
        result = started(runner).exec("yes", max_output_bytes=10)
        assert result.stdout == "x" * 10 and result.stderr == "e" * 5 and result.truncated

    def test_tail_keeping_preserves_the_end(self):
        runner = FakeRunner(("docker run", ok("c")), ("docker exec", ok("a" * 50 + "END")))
        result = started(runner).exec("x", max_output_bytes=5, keep="tail")
        assert result.stdout == "aaEND" and result.truncated

    def test_invalid_utf8_is_replaced_not_raised(self):
        bad = ProcResult(0, b"\xff\xfeok", b"")
        runner = FakeRunner(("docker run", ok("c")), ("docker exec", bad))
        assert "ok" in started(runner).exec("x").stdout

    def test_exec_before_start_is_refused(self):
        with pytest.raises(SandboxError, match="not started"):
            DockerSandbox(IMAGE, runner=FakeRunner()).exec("ls")

    def test_stdin_is_passed_with_interactive(self):
        runner = FakeRunner(("docker run", ok("c")))
        started(runner).write_file("/tmp/f", "body")
        call = runner.calls[-1]
        assert "--interactive" in call["argv"] and call["input"] == b"body"
        assert call["argv"][-1] == "cat > /tmp/f"

    def test_a_failed_write_raises(self):
        runner = FakeRunner(("docker run", ok("c")), ("cat >", ok(stderr="read-only", code=1)))
        with pytest.raises(SandboxError, match="read-only"):
            started(runner).write_file("/x", "y")


# --- patches ------------------------------------------------------------------------


class TestPatches:
    def test_the_first_method_that_works_is_used(self):
        runner = FakeRunner(
            ("docker run", ok("c")),
            ("git apply --verbose --reject", ok("Applied")),
            ("git apply --verbose /tmp", ok(stderr="does not apply", code=1)),
        )
        result = started(runner).apply_patch("diff --git a/x b/x\n")
        assert result.applied and result.method == "git apply --verbose --reject"
        assert result.attempts == GIT_APPLY_CMDS[:2]
        assert runner.calls[1]["input"] == b"diff --git a/x b/x\n"

    def test_all_methods_failing_is_reported(self):
        runner = FakeRunner(
            ("docker run", ok("c")),
            ("cat >", ok()),
            ("devagent_patch.diff", ok(stderr="hunk FAILED", code=1)),
        )
        result = started(runner).apply_patch("bad")
        assert not result.applied and result.method is None
        assert result.attempts == GIT_APPLY_CMDS and "hunk FAILED" in result.output

    def test_the_test_patch_resets_modified_files_first(self, task):
        runner = FakeRunner(("docker run", ok("c")))
        plan = TestPlan.from_task(task)
        result = started(runner).apply_test_patch(plan, task.evaluation.test_patch)
        scripts = [a[-1] for a in runner.argvs("docker exec")]
        assert scripts[0] == f"git checkout {task.public.base_commit} tests/test_alpha.py"
        assert scripts[-1].startswith("git apply --verbose /tmp/devagent_test_patch.diff")
        assert result.applied

    def test_a_failed_reset_stops_before_applying(self, task):
        runner = FakeRunner(("docker run", ok("c")), ("git checkout", ok(stderr="bad", code=1)))
        result = started(runner).apply_test_patch(TestPlan.from_task(task), "x")
        assert not result.applied and "bad" in result.output
        assert not runner.argvs("git apply")

    def test_a_test_patch_that_only_adds_files_resets_nothing(self, task):
        plan = TestPlan.from_task(task)
        plan = TestPlan(**{**plan.__dict__, "test_files": ()})
        runner = FakeRunner(("docker run", ok("c")))
        started(runner).apply_test_patch(plan, "diff")
        assert not runner.argvs("git checkout")


# --- tests and grading ----------------------------------------------------------------

PYTEST_LOG = f"""noise before
{START_MARKER}
============ short test summary info ============
PASSED tests/test_alpha.py::test_basic
FAILED tests/test_alpha.py::test_issue_1 - AssertionError: 1 != 0
SKIPPED tests/test_alpha.py::test_skipped
XFAIL tests/test_alpha.py::test_xfail
ERROR tests/test_alpha.py::test_error
PASSED
{END_MARKER}
PASSED tests/after_marker.py::ignored
"""


class TestRunTests:
    def test_the_plan_mirrors_the_official_eval_script(self, task):
        plan = TestPlan.from_task(task)
        assert plan.test_command == (
            "pytest --no-header -rA --tb=line --color=no -p no:cacheprovider "
            "tests/test_alpha.py tests/test_alpha.py"
        )
        assert plan.test_files == ("tests/test_alpha.py",)
        assert plan.log_parser == "parse_log_pytest"
        assert plan.base_commit == task.public.base_commit
        assert not plan.run_install

    def test_an_unknown_parser_is_refused(self, task):
        bad = task.public.model_copy(
            update={"install_config": {**task.public.install_config, "log_parser": "parse_x"}}
        )
        with pytest.raises(SandboxError, match="unsupported log parser"):
            TestPlan.from_task(type(task)(public=bad, evaluation=task.evaluation, split=""))

    def test_a_task_without_a_test_command_is_refused(self, task):
        ev = task.evaluation.model_copy(update={"test_cmd": ""})
        with pytest.raises(SandboxError, match="no test_cmd"):
            TestPlan.from_task(type(task)(public=task.public, evaluation=ev, split=""))

    def test_run_tests_parses_between_the_markers(self, task):
        runner = FakeRunner(("docker run", ok("c")), ("docker exec", ok(PYTEST_LOG, code=1)))
        ids = ["tests/test_alpha.py::test_issue_1", "tests/test_alpha.py::test_basic", "nope"]
        result = started(runner).run_tests(TestPlan.from_task(task), ids)
        assert result.statuses == {
            "tests/test_alpha.py::test_issue_1": "FAILED",
            "tests/test_alpha.py::test_basic": "PASSED",
            "nope": "MISSING",
        }
        assert "tests/after_marker.py::ignored" not in result.parsed
        assert result.markers_found and result.exit_code == 1

    def test_the_markers_print_even_when_tests_fail(self, task):
        runner = FakeRunner(("docker run", ok("c")))
        started(runner).run_tests(TestPlan.from_task(task), [])
        script = runner.argvs("docker exec")[0][-1]
        assert f"\necho '{START_MARKER}'; pytest" in script
        assert script.endswith(f"; echo '{END_MARKER}'")

    def test_tests_run_with_testbed_activated(self, task):
        # As the official eval.sh does (DECISIONS, 2026-12-23). Some images have
        # no testbed on their own PATH, so pytest is not found without it.
        runner = FakeRunner(("docker run", ok("c")))
        started(runner).run_tests(TestPlan.from_task(task), [])
        script = runner.argvs("docker exec")[0][-1]
        assert script.startswith(ACTIVATE)
        assert script.index(ACTIVATE) < script.index(START_MARKER)

    def test_a_failed_activation_is_an_error_not_a_verdict(self, task):
        runner = FakeRunner(
            ("docker run", ok("c")), ("docker exec", ok("", code=ACTIVATION_FAILED_EXIT))
        )
        with pytest.raises(SandboxError, match="activation"):
            started(runner).run_tests(TestPlan.from_task(task), ["a::b"])

    def test_install_is_off_by_default_and_runs_when_asked(self, task):
        runner = FakeRunner(("docker run", ok("c")))
        box = started(runner)
        box.run_tests(TestPlan.from_task(task), [])
        box.run_tests(TestPlan.from_task(task, run_install=True), [])
        first, second = (a[-1] for a in runner.argvs("docker exec"))
        assert "pip install" not in first
        assert 'pip install -e ".[tests]"; echo' in second

    def test_a_tail_truncated_log_still_parses_the_summary(self, task):
        log = "x" * 50 + "\nPASSED tests/test_alpha.py::test_basic\n" + END_MARKER + "\n"
        runner = FakeRunner(("docker run", ok("c")), ("docker exec", ok(log)))
        result = started(runner).run_tests(
            TestPlan.from_task(task), ["tests/test_alpha.py::test_basic"], max_output_bytes=70
        )
        assert result.truncated and not result.markers_found
        assert result.statuses["tests/test_alpha.py::test_basic"] == "PASSED"

    def test_a_log_without_markers_is_parsed_whole(self, task):
        runner = FakeRunner(("docker run", ok("c")), ("docker exec", ok("PASSED a::b\n")))
        result = started(runner).run_tests(TestPlan.from_task(task), ["a::b"])
        assert result.statuses == {"a::b": "PASSED"} and not result.markers_found


class TestParsingAndGrading:
    def test_parse_log_pytest_matches_the_official_rules(self):
        parsed = parse_log_pytest(PYTEST_LOG)
        assert parsed["tests/test_alpha.py::test_issue_1"] == "FAILED"
        assert parsed["tests/test_alpha.py::test_skipped"] == "SKIPPED"
        assert parsed["tests/test_alpha.py::test_xfail"] == "XFAIL"
        assert parsed["tests/test_alpha.py::test_error"] == "ERROR"
        assert "PASSED" not in parsed  # a bare status line is skipped

    def test_a_failed_line_with_a_dash_in_the_id_keeps_the_id(self):
        parsed = parse_log_pytest("FAILED t.py::test[a - b] - boom")
        assert parsed == {"t.py::test[a": "FAILED"}  # official behaviour, kept as is

    def test_grade_follows_pass_and_fail(self):
        parsed = {"f1": "PASSED", "f2": "XFAIL", "p1": "PASSED", "s": "SKIPPED"}
        report = grade(parsed, ["f1", "f2", "s"], ["p1"])
        assert report.resolved
        assert report.f2p_success == ("f1", "f2") and report.f2p_failure == ()

    @pytest.mark.parametrize("status", ["FAILED", "ERROR", None])
    def test_a_failed_errored_or_missing_test_is_a_failure(self, status):
        parsed = {"p1": "PASSED"} | ({"f1": status} if status else {})
        report = grade(parsed, ["f1"], ["p1"])
        assert not report.resolved and report.f2p_failure == ("f1",)

    def test_a_broken_pass_to_pass_test_is_not_resolved(self):
        report = grade({"f1": "PASSED", "p1": "FAILED"}, ["f1"], ["p1"])
        assert not report.resolved and report.p2p_failure == ("p1",)

    def test_all_skipped_counts_as_resolved_like_the_official_harness(self):
        assert grade({"f1": "SKIPPED"}, ["f1"], []).resolved

    def test_the_report_describes_itself(self):
        d = grade({"f1": "PASSED"}, ["f1"], ["p1"]).describe()
        assert d == {
            "resolved": False,
            "FAIL_TO_PASS": {"success": ["f1"], "failure": []},
            "PASS_TO_PASS": {"success": [], "failure": ["p1"]},
        }


class TestDiffs:
    DIFF = (
        "diff --git a/tests/test_a.py b/tests/test_a.py\n--- a/tests/test_a.py\n"
        "+++ b/tests/test_a.py\n@@\n"
        "diff --git a/tests/new_test.py b/tests/new_test.py\nnew file mode 100644\n"
        "--- /dev/null\n+++ b/tests/new_test.py\n@@\n"
        "diff --git a/tests/data.json b/tests/data.json\n--- a/tests/data.json\n"
        "+++ b/tests/data.json\n@@\n"
        "diff --git a/tests/gone.py b/tests/gone.py\ndeleted file mode 100644\n"
        "--- a/tests/gone.py\n+++ /dev/null\n@@\n"
    )

    def test_changed_files(self):
        assert changed_files(self.DIFF) == [
            "tests/test_a.py",
            "tests/new_test.py",
            "tests/data.json",
            "tests/gone.py",
        ]

    def test_modified_files_skip_new_files(self):
        assert modified_files(self.DIFF) == ["tests/test_a.py", "tests/data.json", "tests/gone.py"]

    def test_directives_drop_data_files(self):
        assert directives_for(self.DIFF) == [
            "tests/test_a.py",
            "tests/new_test.py",
            "tests/gone.py",
        ]


# --- images and cleanup ------------------------------------------------------------------

INSPECT = json.dumps(
    [{"Id": "sha256:abc", "RepoDigests": [f"{IMAGE.split(':')[0]}@sha256:def"], "Size": 123456}]
)


class TestImages:
    def test_a_present_image_is_not_pulled(self):
        runner = FakeRunner(("image inspect", ok(INSPECT)))
        info = pull_image(IMAGE, runner=runner)
        assert info.already_present and info.size_bytes == 123456
        assert info.digest.endswith("@sha256:def") and info.image_id == "sha256:abc"
        assert not runner.argvs("docker pull")

    def test_a_missing_image_is_pulled_and_timed(self):
        state = {"pulled": False}

        def inspect(argv):
            return ok(INSPECT) if state["pulled"] else ok(stderr="No such image", code=1)

        def pull(argv):
            state["pulled"] = True
            return ok("done", seconds=12.5)

        runner = FakeRunner(("image inspect", inspect), ("docker pull", pull))
        info = pull_image(IMAGE, runner=runner)
        assert not info.already_present and info.pull_seconds == 12.5
        assert runner.argvs("docker pull")[0] == ["docker", "pull", "--quiet", IMAGE]

    def test_a_failed_pull_raises_with_dockers_message(self):
        runner = FakeRunner(
            ("image inspect", ok(code=1)),
            ("docker pull", ok(stderr="toomanyrequests: rate limit", code=1)),
        )
        with pytest.raises(SandboxError, match="toomanyrequests"):
            pull_image(IMAGE, runner=runner)

    def test_an_image_missing_after_pull_raises(self):
        runner = FakeRunner(("image inspect", ok(code=1)), ("docker pull", ok()))
        with pytest.raises(SandboxError, match="not present after"):
            pull_image(IMAGE, runner=runner)

    def test_the_sandbox_pulls_its_own_image(self):
        runner = FakeRunner(("image inspect", ok(INSPECT)))
        assert DockerSandbox(IMAGE, runner=runner).pull().image == IMAGE

    def test_an_inspect_object_without_a_list_is_read(self):
        one = json.dumps({"Id": "i", "RepoDigests": [], "Size": 5})
        info = pull_image(IMAGE, runner=FakeRunner(("image inspect", ok(one))))
        assert info.digest == "" and info.size_bytes == 5


class TestCleanup:
    def test_cleanup_removes_only_labelled_containers(self):
        runner = FakeRunner(("docker ps", ok("a1\nb2\n")))
        assert cleanup_containers(runner=runner) == ["a1", "b2"]
        assert runner.argvs("docker ps")[0] == [
            "docker",
            "ps",
            "-aq",
            "--filter",
            "label=devagent=1",
        ]
        assert runner.argvs("docker rm")[0] == ["docker", "rm", "--force", "a1", "b2"]

    def test_nothing_to_clean_removes_nothing(self):
        runner = FakeRunner(("docker ps", ok("")))
        assert cleanup_containers(runner=runner) == []
        assert not runner.argvs("docker rm")

    def test_a_docker_error_raises(self):
        with pytest.raises(SandboxError, match="daemon down"):
            cleanup_containers(runner=FakeRunner(("docker ps", ok(stderr="daemon down", code=1))))

    def test_a_container_carries_its_campaigns_name(self):
        argv = DockerSandbox(IMAGE, campaign="w4-eval").start_argv()
        assert argv[argv.index("devagent=1") + 2] == "devagent.campaign=w4-eval"
        assert "devagent.campaign" not in " ".join(DockerSandbox(IMAGE).start_argv())

    def test_only_the_campaigns_own_leftovers_are_removed(self):
        rows = [
            ("a1", "devagent-swe-1", "w4-eval"),
            ("a2", "sweb.eval.org__repo-1.w4-eval-Org__repo-1__B1__1-abc", ""),
            ("a3", "sweb.eval.org__repo-1.w4-eval-Org__repo-1__P__2__pre-abc", ""),
            # Not this campaign's:
            ("b1", "devagent-swe-2", ""),
            ("b2", "devagent-swe-3", "w4-eval-2"),
            ("b3", "sweb.eval.org__repo-1.w4-eval-2-Org__repo-1__B1__1-abc", ""),
            ("b4", "sweb.eval.org__repo-1.w4-evalOrg__repo-1__B1__1-abc", ""),
            ("b5", "sweb.eval.org__repo-12.w4-eval-Org__repo-12__B1__1-abc", ""),
            ("b6", "sweb.eval.org__repo-1.w3-validate-gold", ""),
            ("b7", "postgres", ""),
        ]
        listing = "".join("\t".join(r) + "\n" for r in rows)
        runner = FakeRunner(("docker ps", ok(listing)))
        removed = cleanup_campaign("w4-eval", ["Org__repo-1"], runner=runner)
        assert removed == [r[1] for r in rows[:3]]
        assert runner.argvs("docker rm") == [["docker", "rm", "--force", "a1", "a2", "a3"]]

    def test_a_campaign_without_leftovers_removes_nothing(self):
        runner = FakeRunner(("docker ps", ok("")))
        assert cleanup_campaign("c", ["t"], runner=runner) == [] and not runner.argvs("docker rm")

    def test_a_failed_listing_or_removal_raises(self):
        down = ok(stderr="daemon down", code=1)
        with pytest.raises(SandboxError, match="daemon down"):
            cleanup_campaign("c", [], runner=FakeRunner(("docker ps", down)))
        runner = FakeRunner(("docker ps", ok("a1\tx\tc\n")), ("docker rm", down))
        with pytest.raises(SandboxError, match="daemon down"):
            cleanup_campaign("c", [], runner=runner)

    def test_the_cleanup_command(self, capsys):
        runner = FakeRunner(("docker ps", ok("a1\n")))
        assert script.main(["cleanup"], runner=runner) == 0
        assert "removed 1 container(s): a1" in capsys.readouterr().out

    def test_the_cleanup_command_reports_errors(self, capsys):
        runner = FakeRunner(("docker ps", ok(stderr="daemon down", code=1)))
        assert script.main(["cleanup"], runner=runner) == 1
        assert "daemon down" in capsys.readouterr().err


class TestRunProcess:
    def test_runs_without_a_shell(self, monkeypatch):
        seen = {}

        def fake_run(argv, **kw):
            seen.update(kw, argv=argv)
            return subprocess.CompletedProcess(argv, 0, b"out", b"")

        monkeypatch.setattr(sb.subprocess, "run", fake_run)
        result = run_process(["docker", "ps"], timeout=5, input=b"x")
        assert result.stdout == b"out" and seen["argv"] == ["docker", "ps"]
        assert "shell" not in seen and seen["input"] == b"x" and seen["timeout"] == 5

    def test_a_timeout_is_reported_not_raised(self, monkeypatch):
        def fake_run(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1, output=b"partial")

        monkeypatch.setattr(sb.subprocess, "run", fake_run)
        result = run_process(["sleep", "9"], timeout=1)
        assert result.timed_out and result.stdout == b"partial" and result.returncode == -1

    def test_a_missing_executable_raises_a_sandbox_error(self, monkeypatch):
        def fake_run(argv, **kw):
            raise FileNotFoundError(argv[0])

        monkeypatch.setattr(sb.subprocess, "run", fake_run)
        with pytest.raises(SandboxError, match="not found: docker"):
            run_process(["docker"])
