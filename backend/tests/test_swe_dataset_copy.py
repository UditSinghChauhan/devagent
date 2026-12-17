"""The pinned, verified local dataset copy (W2 review), offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from devagent.swe.dataset_copy import (
    DatasetCopyError,
    UnpinnedRevision,
    open_dataset_copy,
    read_dataset_copy,
    require_pinned,
    write_dataset_copy,
    write_instance_dataset,
)
from devagent.swe.tasks import DATASET_REVISION, load_split_rows, read_rows_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"
SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def rows():
    return read_rows_jsonl(FIXTURE)


@pytest.mark.parametrize(
    "revision",
    ["main", "", None, "v1.0", SHA[:12], SHA.upper(), SHA + "0", "refs/heads/main"],
)
def test_only_a_full_commit_sha_is_pinned(revision):
    with pytest.raises(UnpinnedRevision):
        require_pinned(revision)


def test_the_project_revision_is_pinned():
    assert require_pinned(DATASET_REVISION) == DATASET_REVISION


def test_the_loader_refuses_an_unpinned_revision_before_any_download():
    # No network in the suite: this must fail on the revision, not on a socket.
    with pytest.raises(UnpinnedRevision):
        load_split_rows(revision="main")


def test_a_copy_round_trips_every_row(tmp_path, rows):
    written = write_dataset_copy(tmp_path, rows, revision=SHA)

    opened = open_dataset_copy(tmp_path, revision=SHA)

    assert opened == written
    assert opened.rows == sum(len(v) for v in rows.values())
    assert read_dataset_copy(opened) == rows
    assert opened.describe() == {
        "name": "nebius/SWE-rebench-leaderboard",
        "revision": SHA,
        "local_copy_sha256": written.sha256,
        "local_copy_rows": opened.rows,
    }


def test_the_same_rows_give_the_same_sha256_whatever_the_split_order(tmp_path, rows):
    a = write_dataset_copy(tmp_path / "a", rows, revision=SHA)
    splits_reordered = dict(reversed(list(rows.items())))
    b = write_dataset_copy(tmp_path / "b", splits_reordered, revision=SHA)
    assert a.sha256 == b.sha256

    edited = {split: [dict(r) for r in items] for split, items in rows.items()}
    next(iter(edited.values()))[0]["problem_statement"] += " "
    c = write_dataset_copy(tmp_path / "c", edited, revision=SHA)
    assert c.sha256 != a.sha256


def test_a_changed_copy_is_refused(tmp_path, rows):
    copy = write_dataset_copy(tmp_path, rows, revision=SHA)
    with open(copy.path, "a", encoding="utf-8") as handle:
        handle.write("{}\n")

    with pytest.raises(DatasetCopyError, match="changed since it was written"):
        open_dataset_copy(tmp_path, revision=SHA)


def test_a_copy_of_another_revision_is_refused(tmp_path, rows):
    write_dataset_copy(tmp_path, rows, revision=SHA)
    meta = tmp_path / f"{SHA}.json"
    data = json.loads(meta.read_text())
    meta.write_text(json.dumps({**data, "revision": "f" * 40}))

    with pytest.raises(DatasetCopyError, match="describes"):
        open_dataset_copy(tmp_path, revision=SHA)


def test_a_missing_copy_says_how_to_write_one(tmp_path):
    with pytest.raises(DatasetCopyError, match="snapshot_dataset.py"):
        open_dataset_copy(tmp_path, revision=SHA)


def test_the_grader_gets_one_row_for_a_task_the_dataset_lists_in_two_splits(tmp_path, rows):
    # SWE-rebench lists every task twice (its month and "test"). The fork
    # ignores the split for a local .jsonl, so the full copy would have it
    # evaluate the instance twice under one run ID.
    splits = [s for s, items in rows.items() for r in items if r["instance_id"] == "alpha__alpha-1"]
    assert len(splits) == 2
    copy = write_dataset_copy(tmp_path / "d", rows, revision=SHA)

    one = write_instance_dataset(copy, "alpha__alpha-1", tmp_path / "g" / "one.jsonl")

    lines = one.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row == next(r for r in rows[splits[0]] if r["instance_id"] == "alpha__alpha-1")
    assert "_split" not in row


def test_an_instance_not_in_the_copy_is_refused(tmp_path, rows):
    copy = write_dataset_copy(tmp_path, rows, revision=SHA)
    with pytest.raises(DatasetCopyError, match="not in"):
        write_instance_dataset(copy, "nope__nope-1", tmp_path / "one.jsonl")


def test_differing_rows_for_one_instance_are_refused(tmp_path, rows):
    split = next(
        s for s, items in rows.items() if any(r["instance_id"] == "alpha__alpha-1" for r in items)
    )
    rows[split] = [
        {**r, "problem_statement": "changed"} if r["instance_id"] == "alpha__alpha-1" else r
        for r in rows[split]
    ]
    copy = write_dataset_copy(tmp_path, rows, revision=SHA)
    with pytest.raises(DatasetCopyError, match="differ"):
        write_instance_dataset(copy, "alpha__alpha-1", tmp_path / "one.jsonl")


@pytest.mark.parametrize("call", ["write", "open"])
def test_an_unpinned_copy_is_refused(tmp_path, rows, call):
    with pytest.raises(UnpinnedRevision):
        if call == "write":
            write_dataset_copy(tmp_path, rows, revision="main")
        else:
            open_dataset_copy(tmp_path, revision="main")
