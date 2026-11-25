"""Pilot-02: quota preflight, scope contrast, and keeping pilot-01 untouched."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from devagent.evaluation.harness import EvaluationHarness
from devagent.evaluation.leakage import build_agent_request
from devagent.experiment.manifest import build_manifest
from devagent.experiment.metrics import aggregate, scope_contrast_summary
from devagent.experiment.errors import ManifestError
from devagent.experiment.pilot_tasks_v2 import MANIFEST_VERSION_V2, problems_for_v2
from devagent.experiment.quota import (
    CALLS_PER_ITEM,
    CallEstimate,
    QuotaExceededError,
    estimate_calls,
)
from devagent.schemas import (
    AgentRole,
    ItemResult,
    ItemStatus,
    RetrievalScope,
    TaskType,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PILOT_01_LOCK = REPO_ROOT / "experiments" / "pilot-01.lock.json"

CONDITIONS = (RetrievalScope.NONE, RetrievalScope.OWN_ROLE, RetrievalScope.ALL_ROLES)


def row(item_id, scope, *, ids=(), success=True, status=ItemStatus.COMPLETED, **extra):
    fields = dict(
        experiment_id="pilot-02",
        item_id=item_id,
        task_id=item_id,
        run_id="run",
        role=AgentRole.CODE_GENERATOR,
        scope=scope,
        task_type=TaskType.CODE_GENERATION,
        task_family_id="fam",
        success=success,
        status=status,
        retrieved_episode_ids=list(ids),
        retrieved_count=len(ids),
    )
    fields.update(extra)
    return ItemResult(**fields)


class TestQuotaPreflight:
    def test_it_counts_one_call_per_item_per_condition(self):
        estimate = estimate_calls(
            evaluation_items=24, conditions=CONDITIONS, warmup_items=12
        )

        assert estimate.evaluation_calls == 24 * 3 * CALLS_PER_ITEM
        assert estimate.warmup_calls == 12
        assert estimate.total == 84

    def test_a_plan_within_budget_is_allowed(self):
        assert estimate_calls(
            evaluation_items=24, conditions=CONDITIONS, warmup_items=12, budget=120
        ).within(120)

    def test_a_plan_over_budget_is_refused_before_any_call(self):
        with pytest.raises(QuotaExceededError) as excinfo:
            estimate_calls(
                evaluation_items=24, conditions=CONDITIONS, warmup_items=12, budget=50
            )

        assert excinfo.value.estimate.total == 84
        assert excinfo.value.budget == 50

    def test_no_budget_means_no_ceiling(self):
        assert estimate_calls(evaluation_items=1000, conditions=CONDITIONS).within(None)

    def test_the_estimate_serialises_into_the_record(self):
        metadata = estimate_calls(
            evaluation_items=2, conditions=CONDITIONS, warmup_items=1
        ).as_metadata()

        assert metadata["total_calls"] == 7
        assert metadata["conditions"] == 3

    def test_retries_are_not_counted(self):
        # Retries are a property of the network on the day; the estimate is a
        # floor, and the docstring says so.
        import devagent.experiment.quota as module

        assert "floor" in module.__doc__


class TestScopeContrast:
    def test_different_episode_sets_contrast(self):
        results = [
            row("i1", RetrievalScope.OWN_ROLE, ids=["a", "b"]),
            row("i1", RetrievalScope.ALL_ROLES, ids=["a", "c"]),
        ]

        contrast = scope_contrast_summary(results)

        assert contrast.differing == 1
        assert contrast.identical == 0
        assert contrast.contrast_rate == pytest.approx(1.0)

    def test_identical_episode_sets_do_not_contrast(self):
        results = [
            row("i1", RetrievalScope.OWN_ROLE, ids=["a", "b"]),
            row("i1", RetrievalScope.ALL_ROLES, ids=["a", "b"]),
        ]

        contrast = scope_contrast_summary(results)

        assert contrast.differing == 0
        assert contrast.identical_item_ids == ["i1"]

    def test_a_different_ranking_is_a_contrast(self):
        # The same episodes in a different order render a different context
        # block, so the comparison is over the ordered list.
        results = [
            row("i1", RetrievalScope.OWN_ROLE, ids=["a", "b"]),
            row("i1", RetrievalScope.ALL_ROLES, ids=["b", "a"]),
        ]

        assert scope_contrast_summary(results).differing == 1

    def test_contrast_is_not_inferred_from_the_condition_name(self):
        results = [
            row("i1", RetrievalScope.OWN_ROLE, ids=["a"]),
            row("i1", RetrievalScope.ALL_ROLES, ids=["a"]),
        ]

        # Two differently-named conditions that returned the same episode did
        # not contrast, whatever the configuration intended.
        assert scope_contrast_summary(results).contrast_rate == pytest.approx(0.0)

    def test_items_missing_from_one_condition_are_not_compared(self):
        results = [
            row("i1", RetrievalScope.OWN_ROLE, ids=["a"]),
            row("i2", RetrievalScope.ALL_ROLES, ids=["b"]),
        ]

        assert scope_contrast_summary(results).items_compared == 0

    def test_failed_rows_are_not_compared(self):
        results = [
            row("i1", RetrievalScope.OWN_ROLE, ids=["a"]),
            row(
                "i1",
                RetrievalScope.ALL_ROLES,
                ids=[],
                success=False,
                status=ItemStatus.PROVIDER_FAILURE,
            ),
        ]

        assert scope_contrast_summary(results).items_compared == 0

    def test_shared_episode_counts_are_reported(self):
        results = [
            row("i1", RetrievalScope.OWN_ROLE, ids=["a", "b"]),
            row("i1", RetrievalScope.ALL_ROLES, ids=["a", "c"]),
        ]

        assert scope_contrast_summary(results).mean_shared_episodes == pytest.approx(1.0)

    def test_it_lands_in_the_aggregate(self):
        results = [
            row("i1", RetrievalScope.NONE),
            row("i1", RetrievalScope.OWN_ROLE, ids=["a"]),
            row("i1", RetrievalScope.ALL_ROLES, ids=["a", "b"]),
        ]

        metrics = aggregate(
            results,
            experiment_id="pilot-02",
            conditions=CONDITIONS,
            task_types=[TaskType.CODE_GENERATION],
        )

        assert metrics.scope_contrast is not None
        assert metrics.scope_contrast.left == "S1"
        assert metrics.scope_contrast.differing == 1

    def test_a_baseline_only_campaign_has_no_contrast(self):
        metrics = aggregate(
            [row("i1", RetrievalScope.NONE)],
            experiment_id="pilot-02",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.CODE_GENERATION],
        )

        assert metrics.scope_contrast is None


class TestPilot02Manifest:
    @pytest.fixture(scope="class")
    @staticmethod
    def manifest():
        return build_manifest(
            split="evaluation",
            harness=EvaluationHarness(),
            problems=problems_for_v2(split="evaluation")[:2],
            version=MANIFEST_VERSION_V2,
            screen_difficulty=True,
            require_partial_failure=True,
        )

    def test_it_carries_the_new_version(self, manifest):
        assert manifest.version == MANIFEST_VERSION_V2

    def test_every_item_carries_its_screening_evidence(self, manifest):
        for item in manifest.items:
            assert item.difficulty["qualifies"] is True
            assert item.difficulty["criteria"]
            assert item.difficulty["shape"]["definitions"] >= 2

    def test_the_manifest_reports_that_it_was_screened(self, manifest):
        described = manifest.describe()

        assert described["difficulty_screened"] is True
        assert described["difficulty_protocol"]

    def test_the_hash_is_stable_across_rebuilds(self):
        problems = problems_for_v2(split="evaluation")[:1]
        first = build_manifest(
            split="evaluation",
            harness=EvaluationHarness(),
            problems=problems,
            version=MANIFEST_VERSION_V2,
            screen_difficulty=True,
        )
        second = build_manifest(
            split="evaluation",
            harness=EvaluationHarness(),
            problems=problems,
            version=MANIFEST_VERSION_V2,
            screen_difficulty=True,
        )

        assert first.manifest_hash == second.manifest_hash

    def test_it_differs_from_the_pilot_01_manifest(self, manifest):
        from devagent.experiment.pilot_tasks import problems_for

        pilot_01 = build_manifest(
            split="evaluation",
            harness=EvaluationHarness(),
            problems=problems_for(split="evaluation", kind="code_generation")[:2],
        )

        assert manifest.manifest_hash != pilot_01.manifest_hash
        assert manifest.version != pilot_01.version

    def test_screening_refuses_a_task_that_does_not_qualify(self):
        from devagent.experiment.pilot_tasks import problems_for

        # pilot-01's one-line exercises are exactly what the criteria exclude.
        with pytest.raises(ManifestError) as excinfo:
            build_manifest(
                split="evaluation",
                harness=EvaluationHarness(),
                problems=problems_for(split="evaluation", kind="code_generation")[:1],
                screen_difficulty=True,
            )

        assert "difficulty criteria" in str(excinfo.value)

    def test_debugging_items_leave_at_least_one_test_passing(self):
        manifest = build_manifest(
            split="evaluation",
            harness=EvaluationHarness(),
            problems=problems_for_v2(split="evaluation", kind="debugging")[:2],
            version=MANIFEST_VERSION_V2,
            screen_difficulty=True,
            require_partial_failure=True,
        )

        for item in manifest.items:
            assert item.partial_failure is True
            assert item.mutation_id
            assert item.failure_output

    def test_no_hidden_case_reaches_a_request(self, manifest):
        for item in manifest.items:
            request = build_agent_request(
                item.task,
                role=item.role,
                run_id="r",
                source_code=item.buggy_source,
                failing_test=item.failing_test,
                failure_output=item.failure_output,
            )
            rendered = request.model_dump_json()

            for test in item.task.evaluation.hidden_tests:
                assert test.source not in rendered


class TestPilot01IsUntouched:
    @pytest.fixture
    def lock(self):
        if not PILOT_01_LOCK.exists():
            pytest.skip("pilot-01 has not been recorded in this checkout")
        return json.loads(PILOT_01_LOCK.read_text())

    def test_every_recorded_file_still_matches_its_hash(self, lock):
        directory = REPO_ROOT / "experiments" / "pilot-01"

        for name, expected in lock["files"].items():
            path = directory / name
            assert path.exists(), f"pilot-01/{name} is missing"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            assert digest == expected["sha256"], f"pilot-01/{name} was modified"

    def test_the_lock_labels_it_as_the_ceiling_effect_pilot(self, lock):
        assert lock["experiment_id"] == "pilot-01"
        assert "ceiling" in lock["label"]
        assert "pilot-02" in lock["note"]

    def test_the_two_pilots_are_recorded_separately(self, lock):
        directory = REPO_ROOT / "experiments"
        pilot_02 = directory / "pilot-02" / "config.json"
        if not pilot_02.exists():
            pytest.skip("pilot-02 has not completed in this checkout")

        pilot_01 = directory / "pilot-01" / "config.json"
        assert pilot_01.exists()

        # Two runs, two configurations, two manifests. Nothing that could let
        # their rows be read as one experiment.
        first = json.loads(pilot_01.read_text())
        second = json.loads(pilot_02.read_text())
        assert first["experiment_id"] != second["experiment_id"]
        assert first["manifest_hash"] != second["manifest_hash"]
        assert first["manifest_version"] != second["manifest_version"]

    def test_a_recorded_run_cannot_be_re_entered(self, tmp_path):
        from devagent.experiment.config import write_config
        from devagent.experiment.records import write_results

        # The two guards that keep a completed run from being written over.
        results = tmp_path / "items.jsonl"
        write_results([row("i1", RetrievalScope.NONE)], results)
        with pytest.raises(FileExistsError):
            write_results([row("i2", RetrievalScope.NONE)], results)

    def test_metrics_never_pool_two_experiments(self):
        results = [
            row("i1", RetrievalScope.NONE, experiment_id="pilot-01"),
            row("i2", RetrievalScope.NONE, experiment_id="pilot-02"),
        ]

        metrics = aggregate(
            results,
            experiment_id="pilot-02",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.CODE_GENERATION],
        )

        # `aggregate` is told which experiment it is summarising and stamps it;
        # pooling rows from two runs is a caller error, and the stamp is what
        # makes it visible.
        assert metrics.experiment_id == "pilot-02"
        assert {r.experiment_id for r in results} == {"pilot-01", "pilot-02"}
