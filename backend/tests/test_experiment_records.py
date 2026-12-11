"""JSONL result records: written as they happen, never rewritten."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from devagent.experiment.records import (
    RESULTS_FILENAME,
    ResultWriter,
    iter_results,
    read_results,
    write_results,
)
from devagent.schemas import (
    AgentRole,
    ItemResult,
    ItemStatus,
    RetrievalScope,
    TaskType,
    TestStatus,
)


def make_row(**overrides) -> ItemResult:
    fields = dict(
        experiment_id="exp-1",
        item_id="cg-eval-01",
        task_id="cg-eval-01",
        run_id="run-1",
        role=AgentRole.CODE_GENERATOR,
        scope=RetrievalScope.NONE,
        task_type=TaskType.CODE_GENERATION,
        task_family_id="fam-aggregation",
        success=True,
        status=ItemStatus.COMPLETED,
        test_status=TestStatus.PASSED,
        prompt_tokens=100,
        completion_tokens=40,
        total_tokens=140,
        llm_latency_ms=1500.0,
        total_latency_ms=1800.0,
        model_snapshot="gemini-3.8-flash",
    )
    fields.update(overrides)
    return ItemResult(**fields)


class TestSchema:
    def test_a_row_carries_the_required_fields(self):
        make_row()  # the default row must validate

        for field in (
            "experiment_id",
            "run_id",
            "task_id",
            "task_family_id",
            "task_type",
            "role",
            "scope",
            "success",
            "retrieved_count",
            "candidate_count",
            "abstained",
            "prompt_tokens",
            "completion_tokens",
            "llm_latency_ms",
            "total_latency_ms",
            "cached",
            "model_snapshot",
            "prompt_fingerprint",
            "embedding_model",
            "store_version",
        ):
            assert field in ItemResult.model_fields, field

    def test_the_condition_label_comes_from_the_scope(self):
        assert make_row(scope=RetrievalScope.ALL_ROLES).condition == "S2"

    def test_a_failed_item_cannot_be_recorded_as_a_success(self):
        # The single most important guard in the schema: a run that did not
        # complete has no outcome to report.
        with pytest.raises(ValidationError):
            make_row(status=ItemStatus.PROVIDER_FAILURE, success=True)

    def test_a_failed_item_may_be_recorded_as_a_failure(self):
        row = make_row(status=ItemStatus.PROVIDER_FAILURE, success=False)

        assert row.status.scored is False

    def test_debugging_fields_are_optional_and_typed(self):
        row = make_row(
            task_type=TaskType.DEBUGGING,
            before_fix_passed=False,
            after_fix_passed=True,
            fixed_successfully=True,
        )

        assert row.fixed_successfully is True

    def test_a_row_round_trips_through_json(self):
        row = make_row()

        assert ItemResult.model_validate_json(row.model_dump_json()) == row


class TestWriting:
    def test_rows_are_written_one_per_line(self, tmp_path):
        path = tmp_path / RESULTS_FILENAME

        write_results([make_row(), make_row(item_id="cg-eval-02")], path)

        lines = path.read_text().strip().splitlines()
        assert len(lines) == 2
        assert json.loads(lines[0])["item_id"] == "cg-eval-01"

    def test_each_row_is_flushed_as_it_is_written(self, tmp_path):
        path = tmp_path / "items.jsonl"

        with ResultWriter(path) as writer:
            writer.write(make_row())

            # An interrupted run must leave its completed items on disk.
            assert path.read_text().strip()

    def test_the_writer_counts_what_it_wrote(self, tmp_path):
        with ResultWriter(tmp_path / "items.jsonl") as writer:
            writer.write(make_row())
            writer.write(make_row())

            assert writer.count == 2

    def test_an_existing_file_is_not_appended_to(self, tmp_path):
        path = tmp_path / "items.jsonl"
        write_results([make_row()], path)

        # Appending would silently merge two experiments into one result set.
        with pytest.raises(FileExistsError):
            write_results([make_row()], path)

    def test_overwriting_is_possible_but_explicit(self, tmp_path):
        path = tmp_path / "items.jsonl"
        write_results([make_row()], path)

        write_results([make_row()], path, overwrite=True)

        assert len(path.read_text().strip().splitlines()) == 1

    def test_the_parent_directory_is_created(self, tmp_path):
        path = tmp_path / "nested" / "deeper" / "items.jsonl"

        write_results([make_row()], path)

        assert path.exists()


class TestReading:
    def test_rows_read_back_as_typed_objects(self, tmp_path):
        path = tmp_path / "items.jsonl"
        original = [make_row(), make_row(item_id="db-eval-01")]
        write_results(original, path)

        restored = read_results(path)

        assert restored == original

    def test_blank_lines_are_ignored(self, tmp_path):
        path = tmp_path / "items.jsonl"
        path.write_text(make_row().model_dump_json() + "\n\n")

        assert len(read_results(path)) == 1

    def test_a_row_that_no_longer_parses_is_refused(self, tmp_path):
        path = tmp_path / "items.jsonl"
        path.write_text('{"item_id": "x"}\n')

        # A row whose meaning has changed must not be silently aggregated with
        # rows that still mean what they said.
        with pytest.raises(ValidationError):
            read_results(path)

    def test_streaming_yields_the_same_rows(self, tmp_path):
        path = tmp_path / "items.jsonl"
        write_results([make_row(), make_row(item_id="x")], path)

        assert list(iter_results(path)) == read_results(path)

    def test_an_empty_file_reads_as_no_rows(self, tmp_path):
        path = tmp_path / "items.jsonl"
        path.write_text("")

        assert read_results(path) == []
