"""Tests for devagent.logging_setup -- covers acceptance criteria C and D."""

from __future__ import annotations

import io
import json
import logging

import pytest

from devagent.logging_setup import (
    RUN_LOG_FILENAME,
    configure_logging,
    current_run_id,
    get_logger,
    reset_logging,
)
from devagent.utils.ids import is_valid_run_id


@pytest.fixture
def stream() -> io.StringIO:
    return io.StringIO()


def records(stream: io.StringIO) -> list[dict]:
    """Parse the stream as JSON Lines; fails the test if any line is not JSON."""
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


class TestJsonOutput:
    def test_emits_valid_json(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        get_logger("devagent.test").info("run.started")

        assert len(records(stream)) == 1

    def test_record_contains_the_required_fields(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        get_logger("devagent.test").info("run.started")

        record = records(stream)[0]
        assert set(record) >= {"run_id", "timestamp", "module", "event"}

    def test_record_contains_run_id(self, stream):
        configure_logging(run_id="run_abc123", stream=stream, write_run_file=False)

        get_logger("devagent.test").info("run.started")

        assert records(stream)[0]["run_id"] == "run_abc123"

    def test_every_record_carries_the_run_id(self, stream):
        configure_logging(run_id="run_abc123", level="DEBUG", stream=stream, write_run_file=False)
        log = get_logger("devagent.test")

        log.debug("a")
        log.info("b")
        log.warning("c")
        log.error("d")

        emitted = records(stream)
        assert len(emitted) == 4
        assert {r["run_id"] for r in emitted} == {"run_abc123"}

    def test_timestamp_is_iso8601_utc(self, stream):
        from datetime import datetime, timezone

        configure_logging(run_id="run_test", stream=stream, write_run_file=False)
        get_logger("devagent.test").info("run.started")

        parsed = datetime.fromisoformat(records(stream)[0]["timestamp"])
        assert parsed.tzinfo is not None
        assert parsed.utcoffset() == timezone.utc.utcoffset(None)

    def test_module_field_names_the_emitting_logger(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        get_logger("devagent.agents.planner").info("plan.built")

        assert records(stream)[0]["module"] == "devagent.agents.planner"


class TestStructuredFields:
    def test_arbitrary_fields_are_merged_into_the_record(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        get_logger("devagent.test").info(
            "task.completed", task_id="t-42", attempts=3, passed=True, score=0.91
        )

        record = records(stream)[0]
        assert record["event"] == "task.completed"
        assert record["task_id"] == "t-42"
        assert record["attempts"] == 3
        assert record["passed"] is True
        assert record["score"] == pytest.approx(0.91)

    def test_nested_structures_survive(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        get_logger("devagent.test").info("retrieval.done", matches=[{"id": "e1", "score": 0.8}])

        assert records(stream)[0]["matches"] == [{"id": "e1", "score": 0.8}]

    def test_unserialisable_values_do_not_raise(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        get_logger("devagent.test").info("odd.value", thing=object())

        assert isinstance(records(stream)[0]["thing"], str)

    def test_exceptions_are_captured(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        try:
            raise ValueError("boom")
        except ValueError:
            get_logger("devagent.test").exception("task.failed")

        record = records(stream)[0]
        assert "ValueError: boom" in record["exception"]

    def test_stdlib_extra_still_works(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        logging.getLogger("devagent.legacy").info("plain message", extra={"custom": 1})

        record = records(stream)[0]
        assert record["custom"] == 1
        assert record["event"] == "plain message"


class TestRunLogFile:
    def test_writes_run_log_jsonl(self, tmp_path, stream):
        context = configure_logging(
            run_id="run_file", run_dir=tmp_path, stream=stream
        )

        get_logger("devagent.test").info("run.started", step=1)

        expected = tmp_path / "run_file" / RUN_LOG_FILENAME
        assert context.log_path == expected
        assert expected.exists()

        lines = expected.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        assert json.loads(lines[0])["run_id"] == "run_file"

    def test_file_and_stream_agree(self, tmp_path, stream):
        context = configure_logging(run_id="run_file", run_dir=tmp_path, stream=stream)

        get_logger("devagent.test").info("run.started")

        from_file = json.loads(context.log_path.read_text(encoding="utf-8").strip())
        assert from_file == records(stream)[0]

    def test_no_file_written_when_disabled(self, tmp_path, stream):
        context = configure_logging(
            run_id="run_file", run_dir=tmp_path, write_run_file=False, stream=stream
        )

        get_logger("devagent.test").info("run.started")

        assert context.log_path is None
        assert not (tmp_path / "run_file").exists()


class TestConfiguration:
    def test_generates_a_run_id_when_none_is_given(self, stream):
        context = configure_logging(stream=stream, write_run_file=False)

        assert is_valid_run_id(context.run_id)
        assert current_run_id() == context.run_id

    def test_level_filters_records(self, stream):
        configure_logging(run_id="run_test", level="WARNING", stream=stream, write_run_file=False)
        log = get_logger("devagent.test")

        log.info("ignored")
        log.warning("kept")

        assert [r["event"] for r in records(stream)] == ["kept"]

    def test_reconfiguring_does_not_duplicate_records(self, stream):
        configure_logging(run_id="run_one", stream=stream, write_run_file=False)
        configure_logging(run_id="run_two", stream=stream, write_run_file=False)

        get_logger("devagent.test").info("run.started")

        emitted = records(stream)
        assert len(emitted) == 1
        assert emitted[0]["run_id"] == "run_two"

    def test_reset_removes_handlers(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)
        reset_logging()

        get_logger("devagent.test").info("run.started")

        assert records(stream) == []
        assert current_run_id() is None

    def test_unknown_level_is_rejected(self, stream):
        with pytest.raises(ValueError, match="Unknown log level"):
            configure_logging(level="LOUD", stream=stream, write_run_file=False)

    def test_logger_names_are_reparented_under_devagent(self, stream):
        configure_logging(run_id="run_test", stream=stream, write_run_file=False)

        get_logger("memory.store").info("stored")

        assert records(stream)[0]["module"] == "devagent.memory.store"
