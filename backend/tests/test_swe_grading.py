"""T6 grading, offline: scripted graders and a scripted official harness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from devagent.swe.dataset_copy import DatasetCopy, UnpinnedRevision, write_dataset_copy
from devagent.swe.grading import (
    GradingDisagreement,
    OfficialGrader,
    grade_attempt,
    grade_ours,
)
from devagent.swe.sandbox import PatchResult, TestRunResult
from devagent.swe.tasks import DATASET_REVISION, normalise_row, read_rows_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"


@pytest.fixture(scope="module")
def task():
    rows = read_rows_jsonl(FIXTURE)
    split, items = next(iter(rows.items()))
    return normalise_row(items[0], split=split)


@pytest.fixture
def copy(tmp_path) -> DatasetCopy:
    return write_dataset_copy(tmp_path / "datasets", read_rows_jsonl(FIXTURE))


def fixed(resolved: bool):
    calls: list[tuple[str, str]] = []

    def grader(task, patch, label):
        calls.append((patch, label))
        return {"resolved": resolved}

    grader.calls = calls  # type: ignore[attr-defined]
    return grader


def test_agreeing_graders_return_both_verdicts(task):
    grading = grade_attempt(task, "diff", "B1", ours=fixed(True), official=fixed(True))

    assert grading["agree"] is True
    assert grading["ours"]["resolved"] and grading["official"]["resolved"]
    assert len(grading["patch_sha256"]) == 64


def test_a_disagreement_is_a_hard_error_carrying_the_grading(task):
    with pytest.raises(GradingDisagreement) as excinfo:
        grade_attempt(task, "diff", "B1", ours=fixed(True), official=fixed(False))

    assert excinfo.value.grading["agree"] is False


def test_b0s_native_submission_is_graded_beside_the_uniform_patch(task):
    ours, official = fixed(False), fixed(False)

    grading = grade_attempt(
        task, "uniform", "B0", ours=ours, official=official, native_patch="native"
    )

    native = grading["native"]
    assert native["same_as_uniform"] is False
    assert native["verdict_differs_from_uniform"] is False
    assert [label for _, label in official.calls] == ["B0", "B0-native"]


def test_an_identical_native_submission_is_not_graded_twice(task):
    ours, official = fixed(True), fixed(True)

    grading = grade_attempt(task, "same", "B0", ours=ours, official=official, native_patch="same")

    assert grading["native"]["same_as_uniform"] is True
    assert len(official.calls) == 1


def test_a_native_verdict_that_differs_from_the_uniform_one_is_flagged(task):
    def by_patch(task, patch, label):
        return {"resolved": patch == "native"}

    grading = grade_attempt(
        task, "uniform", "B0", ours=by_patch, official=by_patch, native_patch="native"
    )

    assert grading["native"]["verdict_differs_from_uniform"] is True


def test_an_empty_patch_is_unresolved_without_running_a_grader(task, tmp_path, copy):
    assert grade_ours(task, "  \n", sandbox_factory=_never) == {
        "resolved": False,
        "empty_patch": True,
        "patch_applied": None,
    }
    official = OfficialGrader(
        python=tmp_path / "no-python", workdir=tmp_path, run_prefix="x", dataset=copy
    )
    assert official(task, "", "B1") == {"resolved": False, "empty_patch": True}


@pytest.mark.parametrize("revision", ["main", "", "34d5a58"])
def test_the_official_grader_refuses_an_unpinned_dataset_revision(tmp_path, copy, revision):
    unpinned = DatasetCopy(
        path=copy.path, dataset=copy.dataset, revision=revision, sha256=copy.sha256, rows=copy.rows
    )
    with pytest.raises(UnpinnedRevision):
        OfficialGrader(python=Path("/py"), workdir=tmp_path, run_prefix="x", dataset=unpinned)


def _never(image):  # pragma: no cover - must not be called
    raise AssertionError("no container for an empty patch")


class FakeBox:
    """Scripted DockerSandbox: patch results and a parsed test log."""

    def __init__(self, *, applied=True, test_patch_applied=True, parsed=None):
        self.applied, self.test_patch_applied = applied, test_patch_applied
        self.parsed = parsed or {}
        self.patches: list[str] = []
        self.entered = self.exited = 0

    def __call__(self, image):
        self.image = image
        return self

    def __enter__(self):
        self.entered += 1
        return self

    def __exit__(self, *exc):
        self.exited += 1

    def apply_patch(self, diff):
        self.patches.append(diff)
        return PatchResult(self.applied, "git apply" if self.applied else None, "out")

    def apply_test_patch(self, plan, test_patch):
        return PatchResult(self.test_patch_applied, "git apply", "tp")

    def run_tests(self, plan, ids):
        self.ids = list(ids)
        statuses = {i: self.parsed.get(i, "MISSING") for i in ids}
        return TestRunResult(statuses, self.parsed, 0, False, False, True, 1.5, "log")


def _all(task, status):
    ev = task.evaluation
    return {i: status for i in [*ev.FAIL_TO_PASS, *ev.PASS_TO_PASS]}


def test_our_grader_resolves_when_every_required_test_passes(task):
    box = FakeBox(parsed=_all(task, "PASSED"))

    verdict = grade_ours(task, "diff", sandbox_factory=box)

    assert verdict["resolved"] is True and verdict["patch_applied"] is True
    assert box.image == task.public.docker_image and box.exited == 1
    assert box.patches == ["diff"]
    assert verdict["tests_markers_found"] is True
    assert verdict["report"]["FAIL_TO_PASS"]["failure"] == []


def test_our_grader_fails_a_patch_with_a_failing_test(task):
    verdict = grade_ours(task, "diff", sandbox_factory=FakeBox(parsed=_all(task, "FAILED")))

    assert verdict["resolved"] is False and verdict["patch_applied"] is True


def test_a_patch_that_does_not_apply_is_recorded_and_unresolved(task):
    box = FakeBox(applied=False)

    verdict = grade_ours(task, "diff", sandbox_factory=box)

    assert verdict["resolved"] is False and verdict["patch_applied"] is False
    assert not hasattr(box, "ids")  # tests never ran


def test_a_test_patch_that_no_longer_applies_is_unresolved(task):
    verdict = grade_ours(task, "diff", sandbox_factory=FakeBox(test_patch_applied=False))

    assert verdict["resolved"] is False and verdict["test_patch_applied"] is False


def test_the_official_grader_gets_a_one_entry_predictions_file(task, tmp_path, monkeypatch, copy):
    seen = {}

    def fake_run(instance_id, **kwargs):
        seen.update(kwargs, instance_id=instance_id)
        return {"resolved": True, "patch_successfully_applied": True, "report_path": "r"}

    monkeypatch.setattr("devagent.swe.grading.run_official_grader", fake_run)
    grader = OfficialGrader(python=Path("/py"), workdir=tmp_path, run_prefix="w2dev", dataset=copy)

    verdict = grader(task, "diff --git a/x b/x\n", "B1/run")

    preds = json.loads(Path(seen["predictions"]).read_text())
    assert preds == [
        {
            "model_name_or_path": "devagent-B1-run",
            "instance_id": task.instance_id,
            "model_patch": "diff --git a/x b/x\n",
        }
    ]
    assert "/" not in seen["model_name"] and "/" not in seen["run_id"]
    # The task's one row of the pinned copy, offline: never the Hub's moving
    # main, and never the task twice (it is listed in two splits).
    dataset = Path(seen["dataset"])
    assert dataset.suffix == ".jsonl" and dataset.parent.parent == tmp_path
    rows = [json.loads(line) for line in dataset.read_text().splitlines()]
    assert [r["instance_id"] for r in rows] == [task.instance_id]
    assert seen["offline"] is True
    assert verdict["resolved"] is True and verdict["empty_patch"] is False
    assert verdict["dataset_revision"] == DATASET_REVISION == copy.revision
    assert verdict["dataset_sha256"] == copy.sha256
