"""Tests for the Milestone 4 data contracts.

Two properties matter here and are asserted repeatedly: an artifact's hash
always describes its bytes, and a file name that could escape a workspace is
rejected at construction rather than at write time.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from devagent.schemas import (
    AgentRole,
    ExecutionFailureKind,
    ExecutionKind,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    GeneratedArtifact,
    LLMResponse,
    ResourceLimits,
    SandboxInfo,
    TestArtifact,
    TestCaseResult,
    TestRunResult,
    TestSpecification,
    TestStatus,
    TestVisibility,
)
from devagent.utils.hashing import combined_hash, content_hash, short_hash

SOURCE = "def add(a, b):\n    return a + b\n"


def make_artifact(**overrides) -> GeneratedArtifact:
    fields = {
        "artifact_id": "art-1",
        "task_id": "task-1",
        "run_id": "run_20260907T120000000000Z_a1b2c3d4",
        "role": AgentRole.CODE_GENERATOR,
        "filename": "solution.py",
        "source": SOURCE,
    }
    fields.update(overrides)
    return GeneratedArtifact(**fields)


def make_test(**overrides) -> TestArtifact:
    fields = {
        "test_id": "test-1",
        "task_id": "task-1",
        "filename": "test_solution.py",
        "source": "def test_add():\n    assert True\n",
        "visibility": TestVisibility.PUBLIC,
    }
    fields.update(overrides)
    return TestArtifact(**fields)


class TestHashing:
    def test_content_hash_names_its_algorithm(self):
        assert content_hash("x").startswith("sha256:")

    def test_content_hash_is_stable_across_calls(self):
        assert content_hash(SOURCE) == content_hash(SOURCE)

    def test_whitespace_is_significant(self):
        assert content_hash("a = 1\n") != content_hash("a = 1")

    def test_combined_hash_is_length_prefixed(self):
        # Without length prefixing these two would collide.
        assert combined_hash(["ab", "c"]) != combined_hash(["a", "bc"])

    def test_short_hash_drops_the_algorithm_prefix(self):
        assert short_hash(content_hash("x"), 8) == content_hash("x").split(":")[1][:8]


class TestGeneratedArtifact:
    def test_source_hash_is_derived(self):
        assert make_artifact().source_hash == content_hash(SOURCE)

    def test_a_supplied_hash_cannot_disagree_with_the_source(self):
        artifact = make_artifact(source_hash="sha256:deadbeef")

        assert artifact.source_hash == content_hash(SOURCE)

    def test_different_sources_hash_differently(self):
        other = make_artifact(source=SOURCE.replace("+", "-"))

        assert other.source_hash != make_artifact().source_hash

    def test_round_trip_is_lossless(self):
        original = make_artifact()

        assert GeneratedArtifact.model_validate_json(original.model_dump_json()) == original

    def test_source_is_not_whitespace_stripped(self):
        artifact = make_artifact(source="\n  x = 1\n\n")

        assert artifact.source == "\n  x = 1\n\n"

    @pytest.mark.parametrize(
        "name", ["/etc/passwd", "../escape.py", "a/../../b.py", "~/x.py", ""]
    )
    def test_unsafe_filenames_are_rejected(self, name):
        with pytest.raises(ValidationError):
            make_artifact(filename=name)

    def test_nested_relative_names_are_allowed(self):
        assert make_artifact(filename="pkg/solution.py").filename == "pkg/solution.py"


class TestTestArtifact:
    def test_visibility_is_required(self):
        with pytest.raises(ValidationError):
            TestArtifact(test_id="t", source="x", filename="test_x.py")

    def test_hash_is_derived(self):
        test = make_test()

        assert test.test_hash == content_hash(test.source)

    def test_hidden_flag_follows_visibility(self):
        assert make_test(visibility=TestVisibility.HIDDEN).is_hidden is True
        assert make_test().is_hidden is False


class TestTestSpecification:
    def test_hash_covers_names_and_bodies(self):
        one = TestSpecification(spec_id="s", tests=[make_test()])
        renamed = TestSpecification(
            spec_id="s", tests=[make_test(filename="test_other.py")]
        )

        assert one.test_hash != renamed.test_hash

    def test_hash_is_stable(self):
        first = TestSpecification(spec_id="s", tests=[make_test()])
        second = TestSpecification(spec_id="s", tests=[make_test()])

        assert first.test_hash == second.test_hash

    def test_duplicate_file_names_are_rejected(self):
        with pytest.raises(ValidationError, match="unique"):
            TestSpecification(
                spec_id="s",
                tests=[make_test(test_id="a"), make_test(test_id="b")],
            )

    def test_support_file_colliding_with_a_test_is_rejected(self):
        with pytest.raises(ValidationError, match="collide"):
            TestSpecification(
                spec_id="s",
                tests=[make_test()],
                support_files={"test_solution.py": "x = 1"},
            )

    def test_hidden_membership_is_reported(self):
        spec = TestSpecification(
            spec_id="s", tests=[make_test(visibility=TestVisibility.HIDDEN)]
        )

        assert spec.contains_hidden_tests is True

    def test_round_trip_is_lossless(self):
        spec = TestSpecification(spec_id="s", task_id="task-1", tests=[make_test()])

        assert TestSpecification.model_validate_json(spec.model_dump_json()) == spec


class TestExecutionRequest:
    def _request(self, **overrides) -> ExecutionRequest:
        fields = {
            "request_id": "req-1",
            "kind": ExecutionKind.SCRIPT,
            "files": {"main.py": "print(1)"},
            "entrypoint": "main.py",
        }
        fields.update(overrides)
        return ExecutionRequest(**fields)

    def test_minimal_script_request(self):
        assert self._request().entrypoint == "main.py"

    def test_script_requires_an_entrypoint(self):
        with pytest.raises(ValidationError, match="entrypoint"):
            self._request(entrypoint=None)

    def test_entrypoint_must_be_one_of_the_files(self):
        with pytest.raises(ValidationError, match="not among"):
            self._request(entrypoint="other.py", files={"main.py": "print(1)"})

    def test_test_suite_requires_a_test_path(self):
        with pytest.raises(ValidationError, match="test path"):
            ExecutionRequest(
                request_id="r", kind=ExecutionKind.TEST_SUITE, files={"t.py": ""}
            )

    @pytest.mark.parametrize("name", ["../x.py", "/tmp/x.py", "a/../../x.py"])
    def test_escaping_file_names_are_rejected(self, name):
        with pytest.raises(ValidationError):
            self._request(files={name: "print(1)"}, entrypoint="main.py")

    @pytest.mark.parametrize("field", ["test_paths", "collect_files"])
    def test_escaping_paths_are_rejected_in_every_list(self, field):
        with pytest.raises(ValidationError):
            ExecutionRequest(
                request_id="r",
                kind=ExecutionKind.TEST_SUITE,
                files={"test_x.py": ""},
                **{field: ["../outside"]},
            )

    def test_limits_default_to_none_so_the_sandbox_decides(self):
        assert self._request().limits is None

    def test_script_args_stay_a_list(self):
        request = self._request(script_args=["; rm -rf /", "&& echo hi"])

        assert request.script_args == ["; rm -rf /", "&& echo hi"]


class TestExecutionResult:
    def test_success_mirrors_status(self):
        ok = ExecutionResult(execution_id="e", status=ExecutionStatus.SUCCESS)
        bad = ExecutionResult(execution_id="e", status=ExecutionStatus.FAILURE)

        assert (ok.success, ok.succeeded) == (True, True)
        assert (bad.success, bad.succeeded) == (False, False)

    def test_a_success_flag_cannot_contradict_the_status(self):
        result = ExecutionResult(
            execution_id="e", status=ExecutionStatus.FAILURE, success=True
        )

        assert result.success is False

    def test_defaults_are_a_clean_slate(self):
        result = ExecutionResult(execution_id="e", status=ExecutionStatus.SUCCESS)

        assert result.failure_kind is ExecutionFailureKind.NONE
        assert result.timed_out is False
        assert result.stdout_truncated is False
        assert result.collected_files == {}

    def test_output_is_not_whitespace_stripped(self):
        result = ExecutionResult(
            execution_id="e", status=ExecutionStatus.SUCCESS, stdout="  hi\n"
        )

        assert result.stdout == "  hi\n"

    def test_round_trip_with_sandbox_metadata(self):
        result = ExecutionResult(
            execution_id="e",
            status=ExecutionStatus.TIMEOUT,
            timed_out=True,
            failure_kind=ExecutionFailureKind.TIMEOUT,
            limits=ResourceLimits(),
            sandbox=SandboxInfo(
                backend="local_subprocess",
                isolation_level="process",
                does_not_isolate=["the filesystem"],
            ),
        )

        assert ExecutionResult.model_validate_json(result.model_dump_json()) == result

    def test_is_not_an_llm_response(self):
        """The two are separate contracts; neither accepts the other's fields."""
        assert not issubclass(ExecutionResult, LLMResponse)
        assert "usage" not in ExecutionResult.model_fields
        assert "exit_code" not in LLMResponse.model_fields


class TestTestRunResult:
    def _run(self, **overrides) -> TestRunResult:
        execution = ExecutionResult(
            execution_id="e", status=ExecutionStatus.SUCCESS, exit_code=0, duration_ms=12.0
        )
        fields = {"execution": execution, "test_status": TestStatus.PASSED, "passed": 2}
        fields.update(overrides)
        return TestRunResult(**fields)

    def test_all_passed_only_for_the_passed_status(self):
        assert self._run().all_passed is True
        assert self._run(test_status=TestStatus.FAILED).all_passed is False

    def test_convenience_properties_read_the_execution(self):
        run = self._run()

        assert (run.exit_code, run.duration_ms, run.timed_out) == (0, 12.0, False)

    def test_round_trip_is_lossless(self):
        run = self._run(test_cases=[TestCaseResult(name="test_x", outcome="passed")])

        assert TestRunResult.model_validate_json(run.model_dump_json()) == run


class TestResourceLimits:
    def test_optional_os_limits_default_to_unclaimed(self):
        limits = ResourceLimits()

        assert limits.cpu_seconds is None
        assert limits.max_memory_bytes is None

    @pytest.mark.parametrize(
        "field,value",
        [("timeout_seconds", 0), ("max_stdout_bytes", 0), ("cpu_seconds", -1)],
    )
    def test_non_positive_limits_are_rejected(self, field, value):
        with pytest.raises(ValidationError):
            ResourceLimits(**{field: value})
