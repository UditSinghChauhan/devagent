"""SWE-rebench rows -> public and evaluation halves, offline, from a fixture."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from devagent.swe.tasks import (
    EVAL_ONLY_INSTALL_KEYS,
    SweTask,
    SweTaskError,
    SweTaskEval,
    SweTaskPublic,
    normalise_row,
    parse_created_at,
    parse_cutoff,
    read_rows_jsonl,
    tasks_from_splits,
)

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"


@pytest.fixture
def split_rows():
    return read_rows_jsonl(FIXTURE)


@pytest.fixture
def row(split_rows):
    return copy.deepcopy(split_rows["2026_02"][0])


@pytest.fixture
def tasks(split_rows):
    return tasks_from_splits(split_rows)


# --- the two halves are different types ------------------------------------


class TestSeparation:
    def test_the_halves_are_unrelated_types(self):
        assert not issubclass(SweTaskPublic, SweTaskEval)
        assert not issubclass(SweTaskEval, SweTaskPublic)

    def test_the_public_type_has_the_briefs_fields(self):
        assert set(SweTaskPublic.model_fields) == {
            "instance_id",
            "repo",
            "base_commit",
            "problem_statement",
            "created_at",
            "docker_image",
            "install_config",
        }

    def test_only_the_join_key_is_shared(self):
        assert set(SweTaskPublic.model_fields) & set(SweTaskEval.model_fields) == {"instance_id"}

    @pytest.mark.parametrize("field", sorted(set(SweTaskEval.model_fields) - {"instance_id"}))
    def test_no_evaluation_field_can_be_serialised_into_a_public_task(self, row, field):
        task = normalise_row(row)
        data = json.loads(task.public.model_dump_json())
        data[field] = getattr(task.evaluation, field)
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            SweTaskPublic.model_validate(data)
        with pytest.raises(ValidationError):
            SweTaskPublic.model_validate_json(json.dumps(data))

    def test_a_whole_evaluation_dump_is_refused_by_the_public_type(self, row):
        task = normalise_row(row)
        data = {
            **json.loads(task.public.model_dump_json()),
            **json.loads(task.evaluation.model_dump_json()),
        }
        with pytest.raises(ValidationError):
            SweTaskPublic.model_validate(data)

    def test_no_evaluation_content_appears_in_the_public_json(self, split_rows, tasks):
        for task in tasks:
            public = task.public.model_dump_json()
            ev = task.evaluation
            for secret in (ev.patch, ev.test_patch, ev.test_cmd, *ev.FAIL_TO_PASS):
                assert secret not in public
            assert "test_issue_" not in public  # every F2P id in the fixture

    def test_the_test_command_moves_to_the_evaluation_half(self, row):
        task = normalise_row(row)
        assert "tests/test_alpha.py" in task.evaluation.test_cmd
        assert not set(task.public.install_config) & set(EVAL_ONLY_INSTALL_KEYS)
        assert task.public.install_config["log_parser"] == "parse_log_pytest"

    def test_old_test_cmd_is_dropped_from_the_public_half(self, split_rows):
        delta = next(r for r in split_rows["2026_03"] if r["instance_id"] == "delta__delta-4")
        task = normalise_row(delta)
        assert "old_test_cmd" not in task.public.install_config
        assert "test_issue_4" not in task.public.model_dump_json()

    @pytest.mark.parametrize("key", EVAL_ONLY_INSTALL_KEYS)
    def test_the_public_type_refuses_a_test_command(self, row, key):
        task = normalise_row(row)
        data = json.loads(task.public.model_dump_json())
        data["install_config"][key] = "pytest tests/test_alpha.py"
        with pytest.raises(ValidationError, match="evaluation-only"):
            SweTaskPublic.model_validate(data)

    def test_evaluation_repr_is_redacted(self, row):
        ev = normalise_row(row).evaluation
        for text in (repr(ev), str(ev)):
            assert ev.patch not in text and "test_issue_1" not in text
            assert "redacted" in text

    def test_the_halves_must_describe_the_same_task(self, split_rows):
        a = normalise_row(split_rows["2026_02"][0])
        b = normalise_row(split_rows["2026_03"][0])
        with pytest.raises(SweTaskError, match="different tasks"):
            SweTask(public=a.public, evaluation=b.evaluation, split="x")

    def test_both_halves_are_frozen(self, row):
        task = normalise_row(row)
        with pytest.raises(ValidationError):
            task.public.repo = "other/repo"
        with pytest.raises(ValidationError):
            task.evaluation.patch = ""

    def test_whitespace_is_kept_verbatim(self, row):
        row["patch"] = "  " + row["patch"]
        assert normalise_row(row).evaluation.patch.startswith("  diff")


# --- normalisation -----------------------------------------------------------


class TestNormalise:
    def test_a_row_becomes_both_halves(self, row):
        task = normalise_row(row, split="2026_02")
        assert task.instance_id == "alpha__alpha-1"
        assert task.split == "2026_02"
        assert task.public.repo == "alpha/alpha"
        assert task.public.docker_image.startswith("swerebench/")
        assert task.evaluation.FAIL_TO_PASS == ("tests/test_alpha.py::test_issue_1",)
        assert task.evaluation.PASS_TO_PASS == ("tests/test_alpha.py::test_basic",)

    def test_json_text_fields_are_decoded(self, split_rows):
        delta = next(r for r in split_rows["2026_03"] if r["instance_id"] == "delta__delta-4")
        assert isinstance(delta["FAIL_TO_PASS"], str)
        task = normalise_row(delta)
        assert task.evaluation.FAIL_TO_PASS == ("tests/test_delta.py::test_issue_4",)
        assert task.public.install_config["python"] == "3.12"

    def test_image_name_is_used_when_docker_image_is_missing(self, row):
        row["docker_image"] = None
        assert normalise_row(row).public.docker_image == row["image_name"]

    def test_missing_optional_lists_become_empty(self, row):
        row["PASS_TO_PASS"] = None
        row["install_config"] = None
        task = normalise_row(row)
        assert task.evaluation.PASS_TO_PASS == ()
        assert task.public.install_config == {}
        assert task.evaluation.test_cmd == ""

    def test_empty_json_text_is_empty(self, row):
        row["PASS_TO_PASS"] = ""
        row["install_config"] = "  "
        task = normalise_row(row)
        assert task.evaluation.PASS_TO_PASS == ()
        assert task.public.install_config == {}

    @pytest.mark.parametrize(
        "field, value, message",
        [
            ("FAIL_TO_PASS", [], "no FAIL_TO_PASS"),
            ("FAIL_TO_PASS", "not json", "neither a list nor JSON"),
            ("FAIL_TO_PASS", [1, 2], "list of strings"),
            ("FAIL_TO_PASS", {"a": 1}, "list of strings"),
            ("install_config", "{broken", "neither a mapping nor JSON"),
            ("install_config", ["x"], "must be a mapping"),
            ("patch", "", "must not be empty"),
            ("test_patch", "   ", "must not be empty"),
            ("problem_statement", "", "must not be empty"),
            ("base_commit", None, "must not be empty"),
            ("created_at", None, "missing created_at"),
            ("created_at", "yesterday", "unparseable"),
        ],
    )
    def test_bad_rows_are_refused_with_the_instance_id(self, row, field, value, message):
        row[field] = value
        with pytest.raises(SweTaskError, match=message) as info:
            normalise_row(row)
        assert "alpha__alpha-1" in str(info.value)

    def test_a_row_with_no_id_is_named_as_such(self, row):
        row["instance_id"] = None
        with pytest.raises(SweTaskError, match="<no instance_id>"):
            normalise_row(row)


class TestCreatedAt:
    def test_naive_timestamps_are_utc(self):
        assert parse_created_at("2026-03-22 09:18:02") == datetime(
            2026, 3, 22, 9, 18, 2, tzinfo=timezone.utc
        )

    def test_offsets_are_converted_to_utc(self):
        parsed = parse_created_at("2026-04-01 02:00:00+05:30")
        assert parsed == datetime(2026, 3, 31, 20, 30, tzinfo=timezone.utc)
        assert parsed.utcoffset() == timedelta(0)

    def test_a_z_suffix_is_accepted(self):
        assert parse_created_at("2026-04-15T08:00:00Z").hour == 8

    def test_datetimes_pass_through(self):
        naive = datetime(2026, 4, 1)
        assert parse_created_at(naive).tzinfo is timezone.utc

    def test_the_public_type_requires_an_aware_timestamp(self, row):
        data = json.loads(normalise_row(row).public.model_dump_json())
        data["created_at"] = "2026-02-10T12:00:00"
        with pytest.raises(ValidationError, match="timezone-aware"):
            SweTaskPublic.model_validate(data)


class TestCutoff:
    def test_a_month_cutoff_counts_the_whole_month_as_known(self):
        cutoff = parse_cutoff("2026-03", source="https://example.test/card")
        assert cutoff.eligible_from == datetime(2026, 4, 1, tzinfo=timezone.utc)
        assert cutoff.describe()["source"] == "https://example.test/card"

    def test_a_december_cutoff_rolls_into_january(self):
        assert parse_cutoff("2025-12").eligible_from == datetime(2026, 1, 1, tzinfo=timezone.utc)

    def test_a_day_cutoff_counts_that_day_as_known(self):
        assert parse_cutoff("2026-07-21").eligible_from == datetime(
            2026, 7, 22, tzinfo=timezone.utc
        )

    @pytest.mark.parametrize("value", ["March 2026", "2026-13", "2026/03", ""])
    def test_bad_cutoffs_are_refused(self, value):
        with pytest.raises(SweTaskError, match="YYYY-MM"):
            parse_cutoff(value)

    def test_the_boundary_is_inclusive_of_the_first_instant(self):
        cutoff = parse_cutoff("2026-03")
        assert cutoff.admits(parse_created_at("2026-04-01 00:00:00+00:00"))
        assert not cutoff.admits(parse_created_at("2026-03-31 23:59:59"))


# --- loading -----------------------------------------------------------------


class TestLoading:
    def test_the_union_split_is_deduplicated(self, split_rows, tasks):
        assert len(split_rows["test"]) == 6
        assert [t.instance_id for t in tasks] == sorted(
            [
                "alpha__alpha-1",
                "beta__beta-2",
                "gamma__gamma-3",
                "delta__delta-4",
                "alpha__alpha-5",
                "epsilon__epsilon-6",
            ]
        )

    def test_a_task_keeps_its_monthly_split(self, tasks):
        by_id = {t.instance_id: t.split for t in tasks}
        assert by_id["alpha__alpha-1"] == "2026_02"
        assert by_id["delta__delta-4"] == "2026_03"
        assert by_id["epsilon__epsilon-6"] == "test"

    def test_a_task_that_differs_between_splits_is_an_error(self, split_rows):
        split_rows["test"][0]["problem_statement"] = "changed"
        with pytest.raises(SweTaskError, match="differs between splits"):
            tasks_from_splits(split_rows)

    def test_a_dataset_without_a_union_split_loads(self, split_rows):
        del split_rows["test"]
        assert len(tasks_from_splits(split_rows)) == 5

    def test_a_row_without_a_split_is_refused(self, tmp_path):
        path = tmp_path / "rows.jsonl"
        path.write_text('{"instance_id": "x"}\n', encoding="utf-8")
        with pytest.raises(SweTaskError, match="no _split"):
            read_rows_jsonl(path)

    def test_blank_lines_are_skipped(self, tmp_path):
        path = tmp_path / "rows.jsonl"
        path.write_text(FIXTURE.read_text(encoding="utf-8") + "\n\n", encoding="utf-8")
        assert sum(len(v) for v in read_rows_jsonl(path).values()) == 11
