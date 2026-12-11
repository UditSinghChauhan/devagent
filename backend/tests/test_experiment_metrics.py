"""Descriptive metrics, the condition matrix, and what they refuse to invent."""

from __future__ import annotations

import pytest

from devagent.experiment.metrics import (
    aggregate,
    build_matrix,
    compare_conditions,
    success_rate_chart,
    tables,
)
from devagent.schemas import (
    AgentRole,
    ItemResult,
    ItemStatus,
    OutcomeChange,
    RetrievalScope,
    TaskType,
)

CONDITIONS = (RetrievalScope.NONE, RetrievalScope.OWN_ROLE, RetrievalScope.ALL_ROLES)
TASK_TYPES = (TaskType.CODE_GENERATION, TaskType.DEBUGGING)


def row(
    item_id: str,
    scope: RetrievalScope,
    *,
    success: bool = True,
    status: ItemStatus = ItemStatus.COMPLETED,
    task_type: TaskType = TaskType.CODE_GENERATION,
    **overrides,
) -> ItemResult:
    fields = dict(
        experiment_id="exp",
        item_id=item_id,
        task_id=item_id,
        run_id="run",
        role=AgentRole.CODE_GENERATOR,
        scope=scope,
        task_type=task_type,
        task_family_id="fam",
        success=success,
        status=status,
        prompt_tokens=100,
        completion_tokens=20,
        total_tokens=120,
        llm_latency_ms=1000.0,
        total_latency_ms=1200.0,
    )
    fields.update(overrides)
    return ItemResult(**fields)


class TestMatrix:
    def test_every_planned_cell_appears(self):
        matrix = build_matrix([], experiment_id="exp", conditions=CONDITIONS, task_types=TASK_TYPES)

        assert len(matrix.cells) == 6

    def test_an_empty_cell_reports_no_rate_rather_than_zero(self):
        matrix = build_matrix(
            [],
            experiment_id="exp",
            conditions=CONDITIONS,
            task_types=TASK_TYPES,
            planned_per_cell={"code_generation": 3, "debugging": 3},
        )
        cell = matrix.cell("S1", TaskType.CODE_GENERATION)

        # A cell that never ran must not read as a cell that always failed.
        assert cell.completed == 0
        assert cell.success_rate is None
        assert cell.planned == 3

    def test_counts_are_the_true_ones(self):
        rows = [
            row("a", RetrievalScope.NONE),
            row("b", RetrievalScope.NONE, success=False),
            row("c", RetrievalScope.NONE, success=False, status=ItemStatus.PROVIDER_FAILURE),
        ]

        matrix = build_matrix(
            rows,
            experiment_id="exp",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.CODE_GENERATION],
            planned_per_cell={"code_generation": 4},
        )
        cell = matrix.cells[0]

        assert cell.planned == 4
        assert cell.recorded == 3
        assert cell.completed == 2
        assert cell.successes == 1
        assert cell.provider_failures == 1
        assert cell.success_rate == pytest.approx(0.5)

    def test_failures_are_excluded_from_both_halves_of_the_rate(self):
        rows = [
            row("a", RetrievalScope.NONE),
            row("b", RetrievalScope.NONE, success=False, status=ItemStatus.INFRASTRUCTURE_FAILURE),
        ]

        cell = build_matrix(
            rows,
            experiment_id="exp",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.CODE_GENERATION],
        ).cells[0]

        # One completed item, one success: 1.0, not 0.5.
        assert cell.completed == 1
        assert cell.success_rate == pytest.approx(1.0)
        assert cell.infrastructure_failures == 1

    def test_partial_cells_are_reported(self):
        rows = [row("a", RetrievalScope.NONE)]

        matrix = build_matrix(
            rows,
            experiment_id="exp",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.CODE_GENERATION],
            planned_per_cell={"code_generation": 5},
        )

        assert matrix.partial_cells
        assert matrix.cells[0].complete is False

    def test_a_full_cell_is_not_partial(self):
        rows = [row("a", RetrievalScope.NONE), row("b", RetrievalScope.NONE)]

        matrix = build_matrix(
            rows,
            experiment_id="exp",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.CODE_GENERATION],
            planned_per_cell={"code_generation": 2},
        )

        assert matrix.partial_cells == []

    def test_debugging_cells_carry_a_fix_rate(self):
        rows = [
            row(
                "d1",
                RetrievalScope.NONE,
                task_type=TaskType.DEBUGGING,
                before_fix_passed=False,
                after_fix_passed=True,
                fixed_successfully=True,
            ),
            row(
                "d2",
                RetrievalScope.NONE,
                success=False,
                task_type=TaskType.DEBUGGING,
                before_fix_passed=False,
                after_fix_passed=False,
                fixed_successfully=False,
            ),
        ]

        cell = build_matrix(
            rows,
            experiment_id="exp",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.DEBUGGING],
        ).cells[0]

        assert cell.reproduced_failure == 2
        assert cell.fixed == 1
        assert cell.fix_rate == pytest.approx(0.5)

    def test_totals_add_up(self):
        rows = [row("a", RetrievalScope.NONE), row("b", RetrievalScope.OWN_ROLE)]

        matrix = build_matrix(
            rows,
            experiment_id="exp",
            conditions=[RetrievalScope.NONE, RetrievalScope.OWN_ROLE],
            task_types=[TaskType.CODE_GENERATION],
        )

        assert matrix.recorded_total == 2
        assert matrix.completed_total == 2


class TestOutcomeChanges:
    def test_a_rescued_item_is_identified(self):
        rows = [
            row("a", RetrievalScope.NONE, success=False),
            row("a", RetrievalScope.OWN_ROLE, success=True),
        ]

        comparisons = compare_conditions(rows)

        assert [c.classification for c in comparisons] == [OutcomeChange.RESCUED]

    def test_a_harmful_item_is_identified(self):
        rows = [
            row("a", RetrievalScope.NONE, success=True),
            row("a", RetrievalScope.ALL_ROLES, success=False),
        ]

        assert compare_conditions(rows)[0].classification is OutcomeChange.HARMFUL

    def test_items_without_a_baseline_are_dropped(self):
        rows = [row("a", RetrievalScope.OWN_ROLE, success=True)]

        assert compare_conditions(rows) == []

    def test_failed_items_are_not_compared(self):
        rows = [
            row("a", RetrievalScope.NONE, success=False, status=ItemStatus.PROVIDER_FAILURE),
            row("a", RetrievalScope.OWN_ROLE, success=True),
        ]

        # There is no baseline outcome to compare against, so no pair exists.
        assert compare_conditions(rows) == []

    def test_the_baseline_is_never_compared_with_itself(self):
        rows = [row("a", RetrievalScope.NONE)]

        assert compare_conditions(rows) == []


class TestAggregate:
    @pytest.fixture
    def metrics(self):
        rows = []
        for scope, successes in (
            (RetrievalScope.NONE, [True, False]),
            (RetrievalScope.OWN_ROLE, [True, True]),
            (RetrievalScope.ALL_ROLES, [False, False]),
        ):
            for index, success in enumerate(successes):
                rows.append(
                    row(
                        f"item-{index}",
                        scope,
                        success=success,
                        retrieved_count=2 if scope.retrieves else 0,
                        candidate_count=4 if scope.retrieves else 0,
                        abstained=False if scope.retrieves else None,
                        top_similarity=0.8 if scope.retrieves else None,
                        mean_similarity=0.7 if scope.retrieves else None,
                        family_match_count=1 if scope.retrieves else 0,
                        retrieval_latency_ms=5.0 if scope.retrieves else None,
                        role_composition={"code_generator": 2} if scope.retrieves else {},
                    )
                )
        return aggregate(
            rows,
            experiment_id="exp",
            conditions=CONDITIONS,
            task_types=[TaskType.CODE_GENERATION],
        )

    def test_each_condition_is_summarised(self, metrics):
        assert [summary.condition for summary in metrics.conditions] == ["S0", "S1", "S2"]

    def test_success_rates_match_the_rows(self, metrics):
        rates = {s.condition: s.success_rate for s in metrics.conditions}

        assert rates == {"S0": pytest.approx(0.5), "S1": 1.0, "S2": 0.0}

    def test_retrieval_metrics_are_empty_for_the_baseline(self, metrics):
        baseline = next(s for s in metrics.conditions if s.condition == "S0")

        assert baseline.retrieval.items_with_retrieval == 0
        assert baseline.retrieval.mean_retrieved is None
        assert baseline.retrieval.role_composition == {}

    def test_retrieval_metrics_are_present_for_memory_conditions(self, metrics):
        own = next(s for s in metrics.conditions if s.condition == "S1")

        assert own.retrieval.mean_retrieved == pytest.approx(2.0)
        assert own.retrieval.mean_top_similarity == pytest.approx(0.8)
        assert own.retrieval.abstention_rate == pytest.approx(0.0)
        assert own.retrieval.role_composition == {"code_generator": 4}

    def test_token_totals_are_sums_of_reported_counts(self, metrics):
        cost = next(s for s in metrics.conditions if s.condition == "S0").cost

        assert cost.input_tokens == 200
        assert cost.output_tokens == 40
        assert cost.total_tokens == 240

    def test_cost_is_absent_when_pricing_is_not_configured(self, metrics):
        # DevAgent ships no price table; a cost figure is measured or absent.
        assert all(s.cost.total_cost_usd is None for s in metrics.conditions)

    def test_outcome_changes_are_counted(self, metrics):
        assert metrics.rescued + metrics.harmful + metrics.unchanged == len(metrics.comparisons)

    def test_the_note_disclaims_significance(self, metrics):
        assert "no significance testing" in metrics.note.lower()

    def test_the_aggregate_serialises(self, metrics):
        payload = metrics.model_dump(mode="json")

        assert payload["experiment_id"] == "exp"
        assert payload["matrix"]["cells"]


class TestNoFabrication:
    def test_a_rate_over_nothing_is_none(self):
        metrics = aggregate(
            [],
            experiment_id="exp",
            conditions=CONDITIONS,
            task_types=TASK_TYPES,
        )

        assert all(summary.success_rate is None for summary in metrics.conditions)
        assert all(cell.success_rate is None for cell in metrics.matrix.cells)

    def test_means_over_nothing_are_none(self):
        metrics = aggregate([], experiment_id="exp", conditions=CONDITIONS, task_types=TASK_TYPES)

        for summary in metrics.conditions:
            assert summary.cost.mean_llm_latency_ms is None
            assert summary.retrieval.mean_retrieved is None

    def test_tokens_are_only_summed_where_the_provider_reported_them(self):
        rows = [
            row(
                "a",
                RetrievalScope.NONE,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
            ),
            row("b", RetrievalScope.NONE),
        ]

        metrics = aggregate(
            rows,
            experiment_id="exp",
            conditions=[RetrievalScope.NONE],
            task_types=[TaskType.CODE_GENERATION],
        )
        cost = metrics.conditions[0].cost

        assert cost.items == 2
        assert cost.items_reporting_tokens == 1
        assert cost.input_tokens == 100

    def test_no_significance_machinery_exists(self):
        import devagent.experiment.metrics as module

        names = dir(module)

        for forbidden in ("p_value", "ttest", "significance", "confidence_interval"):
            assert forbidden not in names


class TestPaperOutputs:
    @pytest.fixture
    def metrics(self):
        rows = [
            row("a", RetrievalScope.NONE),
            row("a", RetrievalScope.OWN_ROLE, success=False),
        ]
        return aggregate(
            rows,
            experiment_id="exp",
            conditions=[RetrievalScope.NONE, RetrievalScope.OWN_ROLE],
            task_types=[TaskType.CODE_GENERATION],
        )

    def test_the_four_tables_are_produced(self, metrics):
        produced = tables(metrics, distribution={"item_count": 2})

        for key in (
            "table_1_task_distribution",
            "table_2_task_performance",
            "table_3_retrieval",
            "table_4_cost_latency",
        ):
            assert key in produced

    def test_the_tables_carry_the_disclaimer(self, metrics):
        assert "significance" in tables(metrics, distribution={})["note"].lower()

    def test_the_chart_series_carries_its_denominators(self, metrics):
        chart = success_rate_chart(metrics)

        for series in chart["series"]:
            assert "completed" in series
            assert "successes" in series

    def test_the_chart_reports_per_task_type_too(self, metrics):
        chart = success_rate_chart(metrics)

        assert chart["series"][0]["by_task_type"]

    def test_outcome_changes_appear_in_the_tables(self, metrics):
        produced = tables(metrics, distribution={})

        assert produced["outcome_changes"]["harmful"] == 1
