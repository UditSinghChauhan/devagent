"""The runner: one item, one condition, one row -- and never an invented one."""

from __future__ import annotations

import pytest

from devagent.evaluation.harness import EvaluationHarness
from devagent.experiment.runner import (
    INFRASTRUCTURE_FAILURE_KINDS,
    ExperimentRunner,
    infrastructure_failed,
)
from devagent.llm.errors import ProviderError
from devagent.llm.gateway import LLMGateway
from devagent.memory.pipeline import MemoryPipeline
from devagent.memory.retrieval import MemoryRetriever
from devagent.schemas import (
    AgentRole,
    ExecutionFailureKind,
    ItemStatus,
    RetrievalScope,
    TaskType,
)

from fakes import FakeProvider

CONDITIONS = (RetrievalScope.NONE, RetrievalScope.OWN_ROLE, RetrievalScope.ALL_ROLES)

GOOD = (
    "```python\n"
    "def sum_above(values, threshold):\n"
    "    return sum(value for value in values if value > threshold)\n"
    "```"
)
WRONG = (
    "```python\n"
    "def sum_above(values, threshold):\n"
    "    return sum(value for value in values if value >= threshold)\n"
    "```"
)
UNPARSEABLE = "I would suggest iterating over the list and summing the items."


def runner_with(
    provider, make_settings, memory_config, pipeline=None, retries=2, **kwargs
):
    from devagent.agents.registry import build_agent

    gateway = LLMGateway(
        make_settings(DEVAGENT_CACHE_ENABLED="false", DEVAGENT_MAX_RETRIES=retries),
        primary=provider,
        fallback=None,
    )
    agents = {
        role: build_agent(role, gateway)
        for role in (AgentRole.CODE_GENERATOR, AgentRole.DEBUGGER)
    }
    return ExperimentRunner(
        agents=agents,
        harness=EvaluationHarness(),
        pipeline=pipeline,
        memory_config=memory_config,
        experiment_id="exp-test",
        run_id="run-test",
        **kwargs,
    )


@pytest.fixture
def code_item(tiny_manifest):
    return tiny_manifest.of_type(TaskType.CODE_GENERATION)[0]


@pytest.fixture
def debug_item(tiny_manifest):
    return tiny_manifest.of_type(TaskType.DEBUGGING)[0]


class TestOneRowPerAttempt:
    def test_a_correct_answer_is_recorded_as_a_success(
        self, code_item, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD), make_settings, pilot_memory_config
        )

        row = runner.run_item(code_item, RetrievalScope.NONE)

        assert row.status is ItemStatus.COMPLETED
        assert row.success is True
        assert row.test_passed > 0
        assert row.condition == "S0"

    def test_a_wrong_answer_is_recorded_as_a_failure(
        self, code_item, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=WRONG), make_settings, pilot_memory_config
        )

        row = runner.run_item(code_item, RetrievalScope.NONE)

        # It passes the visible example and fails the hidden boundary case.
        assert row.status is ItemStatus.COMPLETED
        assert row.success is False
        assert row.test_failed > 0

    def test_an_unusable_answer_completes_as_a_failure(
        self, code_item, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=UNPARSEABLE),
            make_settings,
            pilot_memory_config,
        )

        row = runner.run_item(code_item, RetrievalScope.NONE)

        # The model answered; nothing runnable came back. That is a task
        # failure, not a broken harness.
        assert row.status is ItemStatus.COMPLETED
        assert row.success is False
        assert row.error_type == "no_code_extracted"

    def test_a_provider_failure_is_recorded_as_itself(
        self, code_item, make_settings, pilot_memory_config
    ):
        provider = FakeProvider("fake", script=[ProviderError("upstream is down")])
        runner = runner_with(provider, make_settings, pilot_memory_config, retries=0)

        row = runner.run_item(code_item, RetrievalScope.NONE)

        assert row.status is ItemStatus.PROVIDER_FAILURE
        assert row.success is False
        assert row.error_message

    def test_a_failed_item_never_claims_success(
        self, code_item, make_settings, pilot_memory_config
    ):
        provider = FakeProvider("fake", script=[ProviderError("down")])
        runner = runner_with(provider, make_settings, pilot_memory_config, retries=0)

        row = runner.run_item(code_item, RetrievalScope.NONE)

        assert row.success is False
        assert row.status.scored is False

    def test_the_row_carries_the_model_attribution(
        self, code_item, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD), make_settings, pilot_memory_config
        )

        row = runner.run_item(code_item, RetrievalScope.NONE)

        assert row.provider == "fake"
        assert row.model_snapshot
        assert row.prompt_fingerprint
        assert row.prompt_id

    def test_the_row_carries_token_and_latency_facts(
        self, code_item, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD), make_settings, pilot_memory_config
        )

        row = runner.run_item(code_item, RetrievalScope.NONE)

        assert row.prompt_tokens is not None
        assert row.total_tokens == row.prompt_tokens + row.completion_tokens
        assert row.total_latency_ms > 0
        assert row.execution_latency_ms is not None

    def test_cache_state_is_recorded(
        self, code_item, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD), make_settings, pilot_memory_config
        )

        row = runner.run_item(code_item, RetrievalScope.NONE)

        assert row.cached is False


class TestDebuggingItems:
    def test_a_repair_records_before_and_after(
        self, debug_item, make_settings, pilot_memory_config
    ):
        from devagent.experiment.pilot_tasks import PROBLEMS

        problem = next(
            p for p in PROBLEMS if p.problem_id == debug_item.problem_id
        )
        fixed = f"```python\n{problem.reference}```"
        runner = runner_with(
            FakeProvider("fake", default_text=fixed), make_settings, pilot_memory_config
        )

        row = runner.run_item(debug_item, RetrievalScope.NONE)

        assert row.before_fix_passed is False
        assert row.after_fix_passed is True
        assert row.fixed_successfully is True
        assert row.success is True

    def test_an_unrepaired_defect_is_a_failure(
        self, debug_item, make_settings, pilot_memory_config
    ):
        unchanged = f"```python\n{debug_item.buggy_source}```"
        runner = runner_with(
            FakeProvider("fake", default_text=unchanged),
            make_settings,
            pilot_memory_config,
        )

        row = runner.run_item(debug_item, RetrievalScope.NONE)

        assert row.before_fix_passed is False
        assert row.after_fix_passed is False
        assert row.success is False

    def test_the_mutation_id_is_recorded(
        self, debug_item, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD), make_settings, pilot_memory_config
        )

        row = runner.run_item(debug_item, RetrievalScope.NONE)

        assert row.mutation_id == debug_item.mutation_id


class TestFailureClassification:
    def test_only_platform_failures_count_as_infrastructure(self):
        assert INFRASTRUCTURE_FAILURE_KINDS == frozenset(
            {
                ExecutionFailureKind.INTERPRETER_MISSING,
                ExecutionFailureKind.SANDBOX_ERROR,
                ExecutionFailureKind.NO_TESTS_COLLECTED,
            }
        )

    def test_a_module_that_will_not_import_is_the_answer_s_fault(
        self, code_item, make_settings, pilot_memory_config
    ):
        # Wrong function name: the suite cannot import it. Excluding this from
        # the denominator would inflate every success rate in the results.
        wrong_name = "```python\ndef totally_different(a, b):\n    return 0\n```"
        runner = runner_with(
            FakeProvider("fake", default_text=wrong_name),
            make_settings,
            pilot_memory_config,
        )

        row = runner.run_item(code_item, RetrievalScope.NONE)

        assert row.status is ItemStatus.COMPLETED
        assert row.success is False
        assert row.error_type == "collection_error"

    def test_no_run_is_not_an_infrastructure_failure(self):
        assert infrastructure_failed(None) is False


class TestConditions:
    @pytest.fixture
    def pipeline(self, frozen_store, memory_embedder, pilot_memory_config):
        return MemoryPipeline(
            MemoryRetriever(frozen_store, memory_embedder, pilot_memory_config),
            pilot_memory_config,
        )

    def test_s0_retrieves_nothing(
        self, code_item, make_settings, pilot_memory_config, pipeline
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD),
            make_settings,
            pilot_memory_config,
            pipeline=pipeline,
        )

        row = runner.run_item(code_item, RetrievalScope.NONE)

        assert row.retrieved_count == 0
        assert row.injected_entries == 0

    def test_memory_conditions_retrieve(
        self, code_item, make_settings, pilot_memory_config, pipeline
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD),
            make_settings,
            pilot_memory_config,
            pipeline=pipeline,
        )

        row = runner.run_item(code_item, RetrievalScope.ALL_ROLES)

        assert row.retrieved_count > 0
        assert row.embedding_model
        assert row.store_version

    def test_own_role_returns_only_own_role_episodes(
        self, code_item, make_settings, pilot_memory_config, pipeline
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD),
            make_settings,
            pilot_memory_config,
            pipeline=pipeline,
        )

        row = runner.run_item(code_item, RetrievalScope.OWN_ROLE)

        assert set(row.role_composition) <= {"code_generator"}

    def test_the_resolved_condition_config_is_recorded(
        self, code_item, make_settings, pilot_memory_config, pipeline
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD),
            make_settings,
            pilot_memory_config,
            pipeline=pipeline,
        )

        row = runner.run_item(code_item, RetrievalScope.OWN_ROLE)

        assert row.memory_config is not None
        assert row.memory_config.scope is RetrievalScope.OWN_ROLE
        assert row.memory_config.differs_only_by_scope(pilot_memory_config)

    def test_a_memory_condition_without_a_pipeline_is_an_infrastructure_failure(
        self, code_item, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD), make_settings, pilot_memory_config
        )

        row = runner.run_item(code_item, RetrievalScope.OWN_ROLE)

        # Silently running it as S0 would put a mislabelled row in the results.
        assert row.status is ItemStatus.INFRASTRUCTURE_FAILURE


class TestCampaignLoop:
    def test_every_item_runs_under_every_condition(
        self, tiny_manifest, make_settings, pilot_memory_config, frozen_store, memory_embedder
    ):
        pipeline = MemoryPipeline(
            MemoryRetriever(frozen_store, memory_embedder, pilot_memory_config),
            pilot_memory_config,
        )
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD),
            make_settings,
            pilot_memory_config,
            pipeline=pipeline,
        )

        outcome = runner.run(tiny_manifest, CONDITIONS)

        assert len(outcome.results) == len(tiny_manifest.items) * len(CONDITIONS)

    def test_rows_reach_the_sink_as_they_complete(
        self, tiny_manifest, make_settings, pilot_memory_config
    ):
        collected = []
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD),
            make_settings,
            pilot_memory_config,
            sink=collected.append,
        )

        runner.run(tiny_manifest, (RetrievalScope.NONE,))

        assert len(collected) == len(tiny_manifest.items)

    def test_item_order_is_the_manifest_order(
        self, tiny_manifest, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD), make_settings, pilot_memory_config
        )

        outcome = runner.run(tiny_manifest, (RetrievalScope.NONE,))

        assert [row.item_id for row in outcome.results] == [
            item.item_id for item in tiny_manifest.items
        ]

    def test_task_types_can_be_restricted(
        self, tiny_manifest, make_settings, pilot_memory_config
    ):
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD), make_settings, pilot_memory_config
        )

        outcome = runner.run(
            tiny_manifest, (RetrievalScope.NONE,), task_types=(TaskType.CODE_GENERATION,)
        )

        assert {row.task_type for row in outcome.results} == {TaskType.CODE_GENERATION}

    def test_a_failure_does_not_stop_the_campaign(
        self, tiny_manifest, make_settings, pilot_memory_config
    ):
        provider = FakeProvider(
            "fake", script=[ProviderError("down")], default_text=GOOD
        )
        runner = runner_with(provider, make_settings, pilot_memory_config, retries=0)

        outcome = runner.run(tiny_manifest, (RetrievalScope.NONE,))

        assert len(outcome.results) == len(tiny_manifest.items)
        assert outcome.completed < len(outcome.results)

    def test_nothing_is_written_back_to_the_store(
        self, tiny_manifest, make_settings, pilot_memory_config, frozen_store, memory_embedder
    ):
        before = frozen_store.count()
        pipeline = MemoryPipeline(
            MemoryRetriever(frozen_store, memory_embedder, pilot_memory_config),
            pilot_memory_config,
        )
        runner = runner_with(
            FakeProvider("fake", default_text=GOOD),
            make_settings,
            pilot_memory_config,
            pipeline=pipeline,
        )

        runner.run(tiny_manifest, CONDITIONS)

        # Phase E is an absence; this is what checks it.
        assert frozen_store.count() == before
        assert frozen_store.is_frozen
