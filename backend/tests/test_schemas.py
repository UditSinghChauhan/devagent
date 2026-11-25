"""Tests for devagent.schemas -- covers acceptance criteria F and G.

Every shared contract must instantiate from representative data and survive a
JSON round trip unchanged, because run artifacts are persisted as JSON and
re-read by later milestones.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import BaseModel, ValidationError

from devagent.schemas import (
    AgentRequest,
    AgentResponse,
    AgentRole,
    Episode,
    ExecutionResult,
    ExecutionStatus,
    RetrievalMatch,
    RetrievalResult,
    RunConfig,
    TaskItem,
    TaskStatus,
)

FIXED_TIME = datetime(2026, 9, 7, 12, 0, 0, tzinfo=timezone.utc)
RUN_ID = "run_20260907T120000000000Z_a1b2c3d4"


def make_task() -> TaskItem:
    return TaskItem(
        task_id="task-001",
        title="Implement binary search",
        description="Write a function that returns the index of a target value.",
        language="python",
        status=TaskStatus.IN_PROGRESS,
        tags=["algorithms", "search"],
        created_at=FIXED_TIME,
        metadata={"source": "benchmark", "difficulty": 2},
    )


def make_execution() -> ExecutionResult:
    return ExecutionResult(
        execution_id="exec-001",
        status=ExecutionStatus.SUCCESS,
        command=["python", "-m", "pytest", "-q"],
        exit_code=0,
        stdout="3 passed",
        stderr="",
        duration_ms=812.5,
        timed_out=False,
        task_id="task-001",
        created_at=FIXED_TIME,
    )


def make_request() -> AgentRequest:
    return AgentRequest(
        request_id="req-001",
        run_id=RUN_ID,
        role=AgentRole.CODE_GENERATOR,
        task=make_task(),
        instruction="Return only the function body.",
        context=["Prior episode: off-by-one on the upper bound."],
        temperature=0.2,
        max_tokens=1024,
        created_at=FIXED_TIME,
    )


def make_response() -> AgentResponse:
    return AgentResponse(
        response_id="resp-001",
        request_id="req-001",
        run_id=RUN_ID,
        role=AgentRole.CODE_GENERATOR,
        content="def binary_search(items, target): ...",
        artifacts={"solution.py": "def binary_search(items, target): ..."},
        model_snapshot="claude-opus-5",
        prompt_tokens=420,
        completion_tokens=96,
        latency_ms=1503.25,
        created_at=FIXED_TIME,
    )


def make_episode() -> Episode:
    return Episode(
        episode_id="ep-001",
        run_id=RUN_ID,
        role=AgentRole.DEBUGGER,
        task_id="task-001",
        prompt="The test fails on an empty list.",
        response="Guard the empty-input case before the loop.",
        execution=make_execution(),
        success=True,
        score=0.93,
        tags=["fix", "edge-case"],
        created_at=FIXED_TIME,
    )


def make_retrieval() -> RetrievalResult:
    return RetrievalResult(
        query="binary search off-by-one",
        matches=[
            RetrievalMatch(
                episode_id="ep-001",
                score=0.91,
                episode=make_episode(),
                snippet="Guard the empty-input case before the loop.",
            ),
            RetrievalMatch(episode_id="ep-002", score=0.78, snippet="Upper bound is exclusive."),
        ],
        top_k=5,
        similarity_threshold=0.75,
        role=AgentRole.DEBUGGER,
        created_at=FIXED_TIME,
    )


def make_run_config() -> RunConfig:
    return RunConfig(
        run_id=RUN_ID,
        provider="anthropic",
        model_name="claude-opus-5",
        model_snapshot="claude-opus-5",
        temperature=0.2,
        top_k=5,
        similarity_threshold=0.75,
        max_episode_chars=8000,
        max_memory_tokens=4000,
        log_level="INFO",
        seed=1234,
        notes="Milestone 1 smoke run.",
        created_at=FIXED_TIME,
    )


BUILDERS = {
    "TaskItem": make_task,
    "AgentRequest": make_request,
    "AgentResponse": make_response,
    "ExecutionResult": make_execution,
    "Episode": make_episode,
    "RetrievalResult": make_retrieval,
    "RunConfig": make_run_config,
}

REQUIRED_SCHEMAS = (
    TaskItem,
    AgentRequest,
    AgentResponse,
    ExecutionResult,
    Episode,
    RetrievalResult,
    RunConfig,
)


class TestInstantiation:
    @pytest.mark.parametrize("name", sorted(BUILDERS))
    def test_every_schema_instantiates(self, name):
        instance = BUILDERS[name]()

        assert isinstance(instance, BaseModel)
        assert type(instance).__name__ == name

    def test_all_required_schemas_are_exported(self):
        import devagent.schemas as schemas

        for model in REQUIRED_SCHEMAS:
            assert model.__name__ in schemas.__all__

    def test_defaults_allow_minimal_construction(self):
        task = TaskItem(task_id="t", title="Minimal")

        assert task.status is TaskStatus.PENDING
        assert task.description == ""
        assert task.tags == []
        assert task.created_at.tzinfo is not None


class TestRoundTrip:
    @pytest.mark.parametrize("name", sorted(BUILDERS))
    def test_json_round_trip_is_lossless(self, name):
        original = BUILDERS[name]()

        restored = type(original).model_validate_json(original.model_dump_json())

        assert restored == original

    @pytest.mark.parametrize("name", sorted(BUILDERS))
    def test_dict_round_trip_is_lossless(self, name):
        original = BUILDERS[name]()

        restored = type(original).model_validate(original.model_dump())

        assert restored == original

    def test_nested_models_survive_the_round_trip(self):
        original = make_retrieval()

        restored = RetrievalResult.model_validate_json(original.model_dump_json())

        assert restored.matches[0].episode is not None
        assert restored.matches[0].episode.execution is not None
        assert restored.matches[0].episode.execution.exit_code == 0

    def test_timestamps_keep_their_timezone(self):
        restored = Episode.model_validate_json(make_episode().model_dump_json())

        assert restored.created_at == FIXED_TIME
        assert restored.created_at.tzinfo is not None

    def test_json_mode_dump_is_plain_json_types(self):
        import json

        dumped = make_episode().model_dump(mode="json")

        assert json.loads(json.dumps(dumped))["role"] == "debugger"


class TestAgentRoles:
    def test_all_three_roles_are_defined(self):
        assert {role.value for role in AgentRole} == {
            "code_generator",
            "debugger",
            "test_generator",
        }

    @pytest.mark.parametrize("role", list(AgentRole))
    def test_episode_accepts_every_role(self, role):
        episode = Episode(episode_id="ep", run_id=RUN_ID, role=role, task_id="t")

        assert episode.role is role
        assert Episode.model_validate_json(episode.model_dump_json()).role is role

    def test_episode_rejects_an_unknown_role(self):
        with pytest.raises(ValidationError):
            Episode(episode_id="ep", run_id=RUN_ID, role="architect", task_id="t")


class TestValidation:
    def test_unknown_fields_are_rejected(self):
        with pytest.raises(ValidationError):
            TaskItem(task_id="t", title="x", not_a_field=1)

    def test_out_of_range_similarity_threshold_is_rejected(self):
        with pytest.raises(ValidationError):
            RetrievalResult(query="q", similarity_threshold=1.4)

    def test_negative_duration_is_rejected(self):
        with pytest.raises(ValidationError):
            ExecutionResult(
                execution_id="e", status=ExecutionStatus.SUCCESS, duration_ms=-1.0
            )

    def test_empty_title_is_rejected(self):
        with pytest.raises(ValidationError):
            TaskItem(task_id="t", title="")


class TestConvenienceProperties:
    def test_execution_succeeded(self):
        assert make_execution().succeeded is True

    def test_execution_failure_is_not_success(self):
        failed = ExecutionResult(execution_id="e", status=ExecutionStatus.FAILURE)

        assert failed.succeeded is False

    def test_empty_retrieval_result(self):
        assert RetrievalResult(query="q").is_empty is True
        assert make_retrieval().is_empty is False
