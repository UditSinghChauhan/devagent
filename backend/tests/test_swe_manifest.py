"""Seeded pools, the draft manifest, stats and the swe_tasks script, offline."""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from devagent.experiment.errors import ManifestError
from devagent.swe.manifest import (
    DEV_MIN,
    EVAL_SIZE,
    build_pools,
    draw_order,
    pools_from_manifest,
    rehearsal_manifest,
    validated_manifest,
)
from devagent.swe.stats import compute_stats, patch_files
from devagent.swe.tasks import normalise_row, parse_cutoff, read_rows_jsonl, tasks_from_splits

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"
CUTOFF = parse_cutoff("2026-03", source="https://example.test/model-card")

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "swe_tasks.py"
_spec = importlib.util.spec_from_file_location("devagent_swe_tasks_script", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_swe_tasks_script"] = script
_spec.loader.exec_module(script)


@pytest.fixture
def template():
    return copy.deepcopy(read_rows_jsonl(FIXTURE)["2026_02"][0])


def make_tasks(template, n, *, start=datetime(2026, 4, 2, tzinfo=timezone.utc), prefix="t"):
    tasks = []
    for i in range(n):
        row = copy.deepcopy(template)
        row["instance_id"] = f"{prefix}__repo-{i}"
        row["created_at"] = (start + timedelta(hours=i)).isoformat()
        tasks.append(normalise_row(row, split="2026_04"))
    return tasks


# --- pools -------------------------------------------------------------------


class TestPools:
    def test_enough_tasks_give_both_pools(self, template):
        pools = build_pools(make_tasks(template, 70), CUTOFF, seed=0)
        assert len(pools.evaluation) == EVAL_SIZE == 50
        assert len(pools.batch("A")) == 30 and len(pools.batch("B")) == 20
        assert len(pools.development) == 20 >= DEV_MIN
        assert pools.shortfall == 0
        assert pools.status == "draft"

    def test_batch_a_is_the_first_thirty(self, template):
        pools = build_pools(make_tasks(template, 65), CUTOFF, seed=0)
        assert [e.position for e in pools.batch("A")] == list(range(1, 31))
        assert [e.position for e in pools.batch("B")] == list(range(31, 51))

    def test_the_pools_are_disjoint_and_cover_every_eligible_task(self, template):
        tasks = make_tasks(template, 80)
        pools = build_pools(tasks, CUTOFF, seed=0)
        ev = {e.instance_id for e in pools.evaluation}
        dev = {e.instance_id for e in pools.development}
        assert not ev & dev
        assert ev | dev == {t.instance_id for t in tasks}

    def test_ineligible_tasks_are_never_drawn(self, template):
        old = make_tasks(template, 10, start=datetime(2026, 3, 1, tzinfo=timezone.utc), prefix="o")
        pools = build_pools(make_tasks(template, 65) + old, CUTOFF, seed=0)
        drawn = {e.instance_id for e in pools.evaluation + pools.development}
        assert not drawn & {t.instance_id for t in old}
        assert pools.eligible_count == 65

    def test_too_few_tasks_are_refused(self, template):
        with pytest.raises(ManifestError, match="64 eligible after cutoff 2026-03, 65 required"):
            build_pools(make_tasks(template, 64), CUTOFF, seed=0)

    def test_a_shortfall_draft_fills_the_evaluation_list_first(self, template):
        pools = build_pools(make_tasks(template, 64), CUTOFF, seed=0, allow_shortfall=True)
        assert pools.shortfall == 1
        assert len(pools.evaluation) == 50 and len(pools.development) == 14
        assert pools.describe()["shortfall"] == 1

    def test_a_tiny_shortfall_draft_leaves_batches_short(self, template):
        pools = build_pools(make_tasks(template, 35), CUTOFF, seed=0, allow_shortfall=True)
        assert len(pools.batch("A")) == 30 and len(pools.batch("B")) == 5
        assert pools.development == ()

    def test_the_draw_is_deterministic_and_input_order_free(self, template):
        tasks = make_tasks(template, 70)
        a = build_pools(tasks, CUTOFF, seed=0)
        b = build_pools(list(reversed(tasks)), CUTOFF, seed=0)
        assert a.describe() == b.describe()
        assert a.manifest_hash == b.manifest_hash

    def test_the_seed_changes_the_draw(self, template):
        tasks = make_tasks(template, 70)
        a = build_pools(tasks, CUTOFF, seed=0)
        b = build_pools(tasks, CUTOFF, seed=1)
        assert [e.instance_id for e in a.evaluation] != [e.instance_id for e in b.evaluation]
        assert a.manifest_hash != b.manifest_hash

    def test_adding_tasks_never_reorders_the_ones_already_drawn(self):
        ids = [f"t-{i}" for i in range(40)]
        before = draw_order(ids, 0)
        after = draw_order(ids + [f"new-{i}" for i in range(20)], 0)
        assert [i for i in after if i in set(ids)] == before

    def test_the_hash_tracks_task_content(self, template):
        tasks = make_tasks(template, 65)
        base = build_pools(tasks, CUTOFF, seed=0).manifest_hash
        changed = tasks[0].evaluation.model_copy(update={"patch": tasks[0].evaluation.patch + "x"})
        tasks[0] = type(tasks[0])(public=tasks[0].public, evaluation=changed, split="2026_04")
        assert build_pools(tasks, CUTOFF, seed=0).manifest_hash != base

    def test_the_hash_ignores_status(self, template):
        pools = build_pools(make_tasks(template, 65), CUTOFF, seed=0)
        frozen = type(pools)(**{**pools.__dict__, "status": "frozen"})
        assert frozen.manifest_hash == pools.manifest_hash

    def test_the_hash_uses_the_repo_convention(self, template):
        assert build_pools(make_tasks(template, 65), CUTOFF, seed=0).manifest_hash.startswith(
            "sha256:"
        )

    def test_duplicate_ids_are_refused(self, template):
        tasks = make_tasks(template, 65)
        with pytest.raises(ManifestError, match="duplicate"):
            build_pools(tasks + tasks[:1], CUTOFF, seed=0)

    @pytest.mark.parametrize("revision", ["main", "", "34d5a58"])
    def test_a_pool_on_an_unpinned_dataset_revision_is_refused(self, template, revision):
        with pytest.raises(ManifestError, match="not pinned"):
            build_pools(make_tasks(template, 65), CUTOFF, seed=0, revision=revision)

    def test_the_manifest_records_the_pinned_revision(self, template):
        from devagent.swe.tasks import DATASET_REVISION

        assert build_pools(make_tasks(template, 65), CUTOFF, seed=0).describe()["revision"] == (
            DATASET_REVISION
        )

    def test_the_manifest_describes_itself(self, template):
        d = build_pools(make_tasks(template, 66), CUTOFF, seed=0).describe()
        assert d["status"] == "draft"
        assert d["cutoff"]["source"] == "https://example.test/model-card"
        assert d["counts"] == {"evaluation": 50, "batch_A": 30, "batch_B": 20, "development": 16}
        assert d["evaluation"][0]["batch"] == "A" and d["evaluation"][-1]["batch"] == "B"
        assert all(e["batch"] is None for e in d["development"])

    def test_the_manifest_carries_no_evaluation_material(self, template):
        tasks = make_tasks(template, 65)
        text = json.dumps(build_pools(tasks, CUTOFF, seed=0).describe())
        for secret in (tasks[0].evaluation.patch, tasks[0].evaluation.test_cmd, "test_issue_1"):
            assert secret not in text


# --- stats -------------------------------------------------------------------


class TestStats:
    @pytest.fixture
    def stats(self):
        split_rows = read_rows_jsonl(FIXTURE)
        return compute_stats(
            split_rows,
            tasks_from_splits(split_rows),
            CUTOFF,
            dataset="d",
            revision="r",
            alternative_cutoffs=("2026-02", "2026-04"),
        )

    def test_counts(self, stats):
        assert stats["tasks"] == 6
        assert stats["by_split"]["test"] == {"rows": 6, "eligible": 4}
        assert stats["by_split"]["2026_03"] == {"rows": 4, "eligible": 3}
        assert stats["by_split"]["2026_02"] == {"rows": 1, "eligible": 0}
        assert stats["by_month"]["2026-04"] == {"tasks": 3, "eligible": 3}
        assert stats["by_repo"]["alpha/alpha"] == {"tasks": 2, "eligible": 1}

    def test_eligibility(self, stats):
        e = stats["eligible"]
        assert e["count"] == 4 and e["required"] == 65
        assert e["meets_requirement"] is False and e["shortfall"] == 61
        # beta (23:30 on 31 Mar) and gamma (00:00 on 1 Apr) sit on the boundary.
        assert e["within_14h_of_boundary"] == 2
        assert "beta__beta-2" not in e["instance_ids"]

    def test_other_cutoffs_are_reported_not_applied(self, stats):
        assert stats["eligible_under_other_cutoffs"]["2026-02"]["eligible"] == 5
        assert stats["eligible_under_other_cutoffs"]["2026-04"]["eligible"] == 1
        assert stats["eligible"]["count"] == 4

    def test_images(self, stats):
        assert stats["images"]["unique"] == 6
        assert stats["images"]["registries"] == {"swerebench": 6}
        assert stats["images"]["tags"] == {"latest": 6}
        assert len(stats["images"]["eligible"]) == 4

    def test_the_audit_finds_the_test_command_and_proves_the_fix(self, stats):
        audit = stats["install_config_audit"]
        assert audit["rows"] == 6
        assert audit["keys_naming_test_patch_files"] == {"old_test_cmd": 1, "test_cmd": 6}
        assert audit["keys_naming_fail_to_pass_ids"] == {"old_test_cmd": 1}
        assert audit["public_install_config_still_naming_tests"] == 0

    def test_tasks_with_an_interface_spec_are_counted(self, stats):
        assert stats["eligible"]["with_interface_spec"] == 1
        assert stats["eligible"]["with_interface_spec_ids"] == ["alpha__alpha-5"]

    def _audit_with_degenerate_id(self):
        split_rows = read_rows_jsonl(FIXTURE)
        for rows in split_rows.values():
            for row in rows:
                if row["instance_id"] == "alpha__alpha-1":
                    row["FAIL_TO_PASS"] = ["[", *row["FAIL_TO_PASS"]]
        stats = compute_stats(
            split_rows, tasks_from_splits(split_rows), CUTOFF, dataset="d", revision="r"
        )
        return stats["install_config_audit"]

    def test_a_degenerate_test_id_is_not_reported_as_a_leak(self):
        audit = self._audit_with_degenerate_id()
        assert audit["public_install_config_still_naming_tests"] == 0
        assert audit["keys_naming_fail_to_pass_ids"] == {"old_test_cmd": 1}

    def test_without_the_length_guard_the_degenerate_id_misfires(self, monkeypatch):
        import devagent.swe.stats as stats_module

        monkeypatch.setattr(stats_module, "MIN_NEEDLE_LENGTH", 1)
        assert self._audit_with_degenerate_id()["public_install_config_still_naming_tests"] == 1

    def test_patch_files_reads_both_sides(self):
        diff = "diff --git a/old.py b/new.py\n--- a/old.py\n+++ b/new.py\n"
        assert patch_files(diff) == {"old.py", "new.py"}
        assert patch_files("") == set()


# --- the script ----------------------------------------------------------------


class TestScript:
    def test_stats_writes_the_file(self, tmp_path, capsys):
        out = tmp_path / "stats.json"
        code = script.main(
            ["stats", "--cutoff", "2026-03", "--rows-jsonl", str(FIXTURE), "--out", str(out)]
        )
        assert code == 0
        data = json.loads(out.read_text())
        assert data["eligible"]["count"] == 4 and "generated_at" in data
        assert "2026-03" in data["eligible_under_other_cutoffs"]
        assert "SHORTFALL: 61" in capsys.readouterr().out

    def test_pools_refuses_a_shortfall(self, tmp_path, capsys):
        out = tmp_path / "pools.json"
        argv = ["pools", "--cutoff", "2026-03", "--seed", "0", "--rows-jsonl", str(FIXTURE)]
        assert script.main(argv + ["--out", str(out)]) == 2
        assert "too few eligible tasks" in capsys.readouterr().err
        assert not out.exists()

    def test_pools_writes_a_draft_when_allowed(self, tmp_path, capsys):
        out = tmp_path / "pools.json"
        argv = ["pools", "--cutoff", "2026-03", "--seed", "0", "--rows-jsonl", str(FIXTURE)]
        assert script.main(argv + ["--allow-shortfall", "--out", str(out)]) == 0
        data = json.loads(out.read_text())
        assert data["status"] == "draft" and data["counts"]["evaluation"] == 4
        assert "SHORTFALL" in capsys.readouterr().out

    def test_a_bad_cutoff_exits_cleanly(self, capsys):
        assert script.main(["stats", "--cutoff", "soon", "--rows-jsonl", str(FIXTURE)]) == 2
        assert "YYYY-MM" in capsys.readouterr().err


# --- the batches after validation -------------------------------------------


def _validated(template, *, invalid=(), missing=(), n=70):
    tasks = {t.instance_id: t for t in make_tasks(template, n)}
    draft = json.loads(json.dumps(build_pools(list(tasks.values()), CUTOFF, seed=0).describe()))
    order = [e["instance_id"] for e in draft["evaluation"]]
    report = {
        "dataset": {"revision": draft["revision"]},
        "pools": {
            "evaluation": {
                "order": order,
                "tasks": [
                    {"instance_id": i, "status": "invalid" if k in invalid else "valid"}
                    for k, i in enumerate(order, 1)
                    if k not in missing
                ],
            }
        },
    }
    return draft, report, tasks


def test_batch_a_is_the_first_thirty_valid_candidates_in_draw_order(template):
    draft, report, tasks = _validated(template, invalid=(2, 23, 28, 32))

    manifest = validated_manifest(draft, report, tasks, status="frozen")

    positions = {
        label: [e["position"] for e in manifest["evaluation"] if e["batch"] == label]
        for label in ("A", "B", None)
    }
    # 30 valid ones, with 2, 23, 28 and 32 skipped, reach position 34.
    assert positions["A"] == [k for k in range(1, 35) if k not in (2, 23, 28, 32)]
    assert len(positions["A"]) == 30
    assert positions["B"] == list(range(35, 51)) and positions[None] == [2, 23, 28, 32]
    assert manifest["counts"]["batch_A"] == 30 and manifest["counts"]["batch_B"] == 16
    assert manifest["validation"]["invalid_positions"] == [2, 23, 28, 32]
    assert manifest["validation"]["draft_manifest_hash"] == draft["manifest_hash"]
    assert manifest["manifest_hash"] != draft["manifest_hash"]
    assert pools_from_manifest(manifest, tasks).manifest_hash == manifest["manifest_hash"]


def test_eval_mode_selects_exactly_that_batch_a_and_never_an_invalid_candidate(template):
    from devagent.swe.campaign import ModeError, eval_task_ids

    draft, report, tasks = _validated(template, invalid=(1, 40))
    manifest = validated_manifest(draft, report, tasks, status="frozen")
    order = report["pools"]["evaluation"]["order"]
    clean = {"commit": "abc", "dirty": False}

    assert eval_task_ids(manifest, tasks, clean, batch="A") == order[1:31]
    every = eval_task_ids(manifest, tasks, clean)
    assert len(every) == 48 and not {order[0], order[39]} & set(every)

    manifest["evaluation"][0]["batch"] = "A"  # an edited batch breaks the hash
    with pytest.raises(ModeError, match="hash does not match"):
        eval_task_ids(manifest, tasks, clean, batch="A")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (dict(missing=(50,)), r"positions \[50\]"),
        (dict(invalid=range(1, 22)), "29, 30 needed"),
    ],
)
def test_the_batches_wait_for_every_candidate_and_need_thirty_valid(template, change, message):
    with pytest.raises(ManifestError, match=message):
        validated_manifest(*_validated(template, **change))


def test_the_batches_need_the_same_candidates_dataset_and_draft(template):
    draft, report, tasks = _validated(template)
    report["pools"]["evaluation"]["order"].reverse()
    with pytest.raises(ManifestError, match="different candidate list"):
        validated_manifest(draft, report, tasks)

    draft, report, tasks = _validated(template)
    report["dataset"]["revision"] = "f" * 40
    with pytest.raises(ManifestError, match="another dataset revision"):
        validated_manifest(draft, report, tasks)

    draft, report, tasks = _validated(template)
    draft["seed"] = 1
    with pytest.raises(ManifestError, match="draft manifest's hash"):
        validated_manifest(draft, report, tasks)


def test_the_manifest_script_names_no_task_and_stays_out_of_the_repository(
    template, tmp_path, monkeypatch, capsys
):
    path = Path(__file__).resolve().parents[2] / "scripts" / "build_eval_manifest.py"
    spec = importlib.util.spec_from_file_location("devagent_build_eval_manifest", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    draft, report, tasks = _validated(template, invalid=(3,))
    (tmp_path / "draft.json").write_text(json.dumps(draft))
    (tmp_path / "report.json").write_text(json.dumps(report))
    monkeypatch.setattr(build, "open_dataset_copy", lambda directory: None)
    monkeypatch.setattr(build, "read_dataset_copy", lambda copy: {})
    monkeypatch.setattr(build, "tasks_from_splits", lambda rows: list(tasks.values()))

    def run(out):
        return build.main(
            ["--pools-file", str(tmp_path / "draft.json"), "--out", str(out),
             "--validation", str(tmp_path / "report.json"), "--status", "frozen"]
        )  # fmt: skip

    assert run(tmp_path / "manifest.json") == 0
    out = capsys.readouterr().out
    assert "batch A: 30 tasks" in out and "positions [3]" in out
    assert not any(i in out for i in tasks)
    assert json.loads((tmp_path / "manifest.json").read_text())["status"] == "frozen"

    target = build.ROOT / "experiments" / "w3" / "never_written_manifest.json"
    assert run(target) == 2 and not target.exists()


def test_a_rehearsal_manifest_is_marked_and_takes_a_development_task_only(template):
    from devagent.swe.campaign import eval_task_ids

    draft, _, tasks = _validated(template)
    task = tasks[draft["development"][0]["instance_id"]]

    manifest = json.loads(json.dumps(rehearsal_manifest(draft, task)))

    assert manifest["status"] == "rehearsal" and manifest["_about"].startswith("REHEARSAL")
    clean = {"commit": "abc", "dirty": False}
    assert eval_task_ids(manifest, tasks, clean, batch="A") == [task.instance_id]
    with pytest.raises(ManifestError, match="development tasks only"):
        rehearsal_manifest(draft, tasks[draft["evaluation"][0]["instance_id"]])
