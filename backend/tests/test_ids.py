"""Tests for devagent.utils.ids -- covers acceptance criterion E."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from devagent.utils.ids import RUN_ID_PATTERN, is_valid_run_id, new_run_id


def test_two_calls_produce_different_ids():
    assert new_run_id() != new_run_id()


def test_many_calls_are_all_unique():
    ids = [new_run_id() for _ in range(1_000)]

    assert len(set(ids)) == len(ids)


def test_ids_are_unique_even_at_an_identical_instant():
    """The random suffix, not the clock, is what guarantees uniqueness."""
    frozen = datetime(2026, 9, 7, 12, 0, 0, tzinfo=timezone.utc)

    ids = {new_run_id(now=frozen) for _ in range(100)}

    assert len(ids) == 100


def test_ids_sort_chronologically():
    earlier = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    later = earlier + timedelta(seconds=1)

    assert new_run_id(now=earlier) < new_run_id(now=later)


def test_lexicographic_order_matches_generation_order():
    ids = [
        new_run_id(now=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=i))
        for i in range(50)
    ]

    assert ids == sorted(ids)


def test_format_matches_the_documented_pattern():
    run_id = new_run_id()

    assert RUN_ID_PATTERN.match(run_id)
    assert is_valid_run_id(run_id)


def test_id_is_safe_as_a_directory_name():
    run_id = new_run_id()

    assert re.fullmatch(r"[A-Za-z0-9_\-.]+", run_id)
    assert not run_id.startswith(".")
    assert "/" not in run_id and "\\" not in run_id and ":" not in run_id


def test_id_is_usable_as_a_real_directory(tmp_path):
    target = tmp_path / new_run_id()
    target.mkdir()

    assert target.is_dir()


def test_naive_datetime_is_treated_as_utc():
    naive = datetime(2026, 9, 7, 12, 0, 0)
    aware = naive.replace(tzinfo=timezone.utc)

    assert new_run_id(now=naive)[:20] == new_run_id(now=aware)[:20]


def test_custom_prefix_is_honoured():
    assert new_run_id(prefix="eval").startswith("eval_")


def test_is_valid_run_id_rejects_junk():
    assert not is_valid_run_id("not-a-run-id")
    assert not is_valid_run_id("run_2026_abc")
    assert not is_valid_run_id("")
