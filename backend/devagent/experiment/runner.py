"""Executing the pilot: one item, one condition, one row.

The runner is deliberately dull. It walks a fixed item order, and for each item
and each condition it does the same four things: build the memory context
outside the agent, build the request through the leakage choke point, call the
model once, and score the answer in the sandbox. Nothing about the procedure
depends on the condition -- only what the retriever was allowed to see does.

Three rules it exists to keep:

* **Never invent a row.** A provider failure and an infrastructure failure are
  recorded as themselves, with ``success`` false and a status that excludes
  them from success rates. Nothing is retried into a different condition,
  substituted with another model, or quietly dropped.
* **Never write to the frozen store.** Evaluation episodes are constructed
  only if a caller asks for them; the runner itself never indexes anything.
* **Never let the answer key near the prompt.** Requests are built by
  :func:`devagent.evaluation.leakage.build_agent_request` (through the memory
  pipeline), and scoring happens in the harness, which is the only component
  that touches hidden tests.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from devagent.agents.base import BaseAgent
from devagent.evaluation.harness import EvaluationHarness
from devagent.experiment.manifest import PilotItem, PilotManifest
from devagent.llm.errors import LLMError
from devagent.logging_setup import StructuredLogger, get_logger
from devagent.memory.pipeline import MemoryContextBundle, MemoryPipeline
from devagent.schemas import (
    AgentResponse,
    AgentRole,
    DebuggingEvaluation,
    ExecutionFailureKind,
    GeneratedArtifact,
    GenerationEvaluation,
    ItemResult,
    ItemStatus,
    MemoryConfig,
    RetrievalScope,
    TaskType,
    TestRunResult,
)
from devagent.utils.hashing import content_hash

__all__ = [
    "ExperimentRunner",
    "RunOutcome",
    "infrastructure_failed",
    "INFRASTRUCTURE_FAILURE_KINDS",
]

#: Failure kinds that are the *harness's* problem rather than the answer's.
#: Everything else -- a module that will not import, a syntax error, a hang, a
#: run that exhausts its memory -- is caused by the candidate, and is therefore
#: a task failure rather than an excuse to drop the item from the denominator.
#: Getting this boundary wrong in the lenient direction inflates every success
#: rate in the results, so the lenient set is kept as small as it can be.
INFRASTRUCTURE_FAILURE_KINDS = frozenset(
    {
        ExecutionFailureKind.INTERPRETER_MISSING,
        ExecutionFailureKind.SANDBOX_ERROR,
        ExecutionFailureKind.NO_TESTS_COLLECTED,
    }
)


def infrastructure_failed(run: Optional[TestRunResult]) -> bool:
    """True when the platform, not the candidate, is why there is no score."""
    if run is None:
        return False
    return run.execution.failure_kind in INFRASTRUCTURE_FAILURE_KINDS


#: Instruction added for a repair, so the debugger returns a whole module
#: rather than a diff. Identical under every condition.
REPAIR_INSTRUCTION = (
    "Return the complete corrected module, not a patch or an explanation."
)


@dataclass
class RunOutcome:
    """What one campaign produced. Rows are also on disk by the time it exists."""

    results: list[ItemResult] = field(default_factory=list)
    started_at: float = 0.0
    finished_at: float = 0.0

    @property
    def duration_s(self) -> float:
        return max(0.0, self.finished_at - self.started_at)

    @property
    def completed(self) -> int:
        return sum(1 for row in self.results if row.status is ItemStatus.COMPLETED)


class ExperimentRunner:
    """Runs pilot items under a set of conditions and records each one.

    Args:
        agents: Role to agent. Constructed by the caller so the runner cannot
            silently build one against a different model.
        harness: Scoring. Owns the sandbox.
        pipeline: Memory retrieval, built outside the agents.
        memory_config: The resolved configuration; conditions are applied as
            per-call scope overrides against this one config, which is what
            keeps everything but eligibility fixed.
        sink: Called with each row as it completes -- the JSONL writer.
    """

    def __init__(
        self,
        *,
        agents: dict[AgentRole, BaseAgent],
        harness: EvaluationHarness,
        pipeline: Optional[MemoryPipeline],
        memory_config: MemoryConfig,
        experiment_id: str,
        run_id: str,
        sink: Optional[Callable[[ItemResult], None]] = None,
        evaluation_sink: Optional[Callable[..., None]] = None,
        pace_seconds: float = 0.0,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self.agents = dict(agents)
        self.harness = harness
        self.pipeline = pipeline
        self.memory_config = memory_config
        self.experiment_id = experiment_id
        self.run_id = run_id
        self.sink = sink
        # Warm-up episode construction needs the typed evaluation, not just the
        # recorded row. Handed out here rather than returned, so the normal
        # path stays "one item, one row".
        self.evaluation_sink = evaluation_sink
        # Minimum spacing between items, to stay inside a provider's request
        # rate limit. It waits *between* items rather than inside one, so no
        # measured latency includes it, and it changes neither the order items
        # run in nor what any of them sees.
        self.pace_seconds = max(0.0, pace_seconds)
        # What each item actually retrieved, per condition. Scope contrast is
        # measured from these recorded ids: two conditions with different names
        # that returned the same episodes did not contrast, whatever the
        # configuration says they were meant to do.
        self._retrieved: dict[tuple[str, RetrievalScope], list[str]] = {}
        self.log = logger or get_logger("devagent.experiment.runner")

    # ---- campaign --------------------------------------------------------
    def run(
        self,
        manifest: PilotManifest,
        conditions: Sequence[RetrievalScope],
        *,
        task_types: Sequence[TaskType] = (),
    ) -> RunOutcome:
        """Run every item under every condition, in one fixed order.

        Conditions are the outer loop and items the inner one, so a run that is
        interrupted leaves whole conditions complete rather than every cell
        half-filled.
        """
        selected = [
            item
            for item in manifest.items
            if not task_types or item.task_type in task_types
        ]
        outcome = RunOutcome(started_at=time.time())
        first = True
        for scope in conditions:
            for index, item in enumerate(selected):
                if self.pace_seconds and not first:
                    time.sleep(self.pace_seconds)
                first = False
                result = self.run_item(item, scope, item_index=index)
                outcome.results.append(result)
                if self.sink is not None:
                    self.sink(result)
        outcome.finished_at = time.time()
        self.log.info(
            "experiment.campaign.finished",
            experiment_id=self.experiment_id,
            run_id=self.run_id,
            conditions=[scope.label for scope in conditions],
            planned=len(selected) * len(conditions),
            recorded=len(outcome.results),
            completed=outcome.completed,
            duration_s=round(outcome.duration_s, 2),
        )
        return outcome

    # ---- one item --------------------------------------------------------
    def run_item(
        self, item: PilotItem, scope: RetrievalScope, *, item_index: int = 0
    ) -> ItemResult:
        """Run one item under one condition and return its row.

        Never raises for a failed item: a failure is a row with a status.
        """
        started = time.perf_counter()
        base = dict(
            experiment_id=self.experiment_id,
            item_id=item.item_id,
            task_id=item.task.task_id,
            run_id=self.run_id,
            role=item.role,
            scope=scope,
            task_type=item.task_type,
            task_family_id=item.family,
            memory_config=self.memory_config.for_scope(scope),
            item_index=item_index,
            mutation_id=item.mutation_id,
        )

        try:
            request, bundle = self._build_request(item, scope)
        except Exception as exc:  # retrieval or leakage refused
            return self._failure_row(
                base, ItemStatus.INFRASTRUCTURE_FAILURE, exc, started
            )

        agent = self.agents.get(item.role)
        if agent is None:
            return self._failure_row(
                base,
                ItemStatus.INFRASTRUCTURE_FAILURE,
                RuntimeError(f"no agent registered for role {item.role.value}"),
                started,
                bundle=bundle,
            )

        try:
            response = agent.run(request)
        except LLMError as exc:
            return self._failure_row(
                base, ItemStatus.PROVIDER_FAILURE, exc, started, bundle=bundle
            )
        except Exception as exc:  # pragma: no cover - defensive
            return self._failure_row(
                base, ItemStatus.INFRASTRUCTURE_FAILURE, exc, started, bundle=bundle
            )

        try:
            row = self._score(item, scope, base, response, bundle, started)
        except Exception as exc:
            return self._failure_row(
                base,
                ItemStatus.INFRASTRUCTURE_FAILURE,
                exc,
                started,
                bundle=bundle,
                response=response,
            )

        self.log.info(
            "experiment.item.finished",
            experiment_id=self.experiment_id,
            item_id=item.item_id,
            condition=scope.label,
            task_type=item.task_type.value,
            status=row.status.value,
            success=row.success,
            retrieved=row.retrieved_count,
            cached=row.cached,
            total_latency_ms=round(row.total_latency_ms or 0.0, 1),
        )
        return row

    # ---- internals -------------------------------------------------------
    def _build_request(self, item: PilotItem, scope: RetrievalScope):
        """Retrieve (outside the agent) and build the prompt-facing request."""
        instruction = REPAIR_INSTRUCTION if item.task_type is TaskType.DEBUGGING else ""
        if self.pipeline is None:
            if scope.retrieves:
                raise RuntimeError(
                    f"condition {scope.label} needs a memory pipeline, and none was given"
                )
            from devagent.evaluation.leakage import build_agent_request

            request = build_agent_request(
                item.task,
                role=item.role,
                run_id=self.run_id,
                instruction=instruction,
                source_code=item.buggy_source,
                failing_test=item.failing_test,
                failure_output=item.failure_output,
            )
            return request, None

        return self.pipeline.build_request(
            item.task,
            role=item.role,
            run_id=self.run_id,
            scope=scope,
            instruction=instruction,
            source_code=item.buggy_source,
            failing_test=item.failing_test,
            failure_output=item.failure_output,
        )

    def _score(
        self,
        item: PilotItem,
        scope: RetrievalScope,
        base: dict,
        response: AgentResponse,
        bundle: Optional[MemoryContextBundle],
        started: float,
    ) -> ItemResult:
        """Execute and score the answer. An unusable answer is a failed item."""
        if not response.code:
            # The model answered, but nothing runnable came back. That is a
            # task failure, not an infrastructure one: the item completed.
            return self._row(
                base,
                status=ItemStatus.COMPLETED,
                success=False,
                response=response,
                bundle=bundle,
                started=started,
                error_type="no_code_extracted",
                error_message=response.error or "the response contained no code block",
            )

        artifact = GeneratedArtifact(
            artifact_id=f"{item.item_id}-{scope.label}-{content_hash(response.code)[7:19]}",
            task_id=item.task.task_id,
            role=item.role,
            filename=item.task.public.entrypoint_filename,
            source=response.code,
        )

        if item.task_type is TaskType.CODE_GENERATION:
            evaluation = self.harness.evaluate_generation(
                item.task, artifact, run_id=self.run_id, role=item.role
            )
            row = self._generation_row(
                base, evaluation, response, bundle, started, artifact
            )
            self._publish(item, response, evaluation, row, artifact)
            return row

        buggy = GeneratedArtifact(
            artifact_id=f"{item.item_id}-buggy",
            task_id=item.task.task_id,
            role=item.role,
            filename=item.task.public.entrypoint_filename,
            source=item.buggy_source or "",
            mutation_id=item.mutation_id,
        )
        evaluation = self.harness.evaluate_debugging(
            item.task, buggy, artifact, run_id=self.run_id, role=item.role
        )
        row = self._debugging_row(base, evaluation, response, bundle, started, artifact)
        self._publish(item, response, evaluation, row, artifact)
        return row

    def _publish(self, item, response, evaluation, row, artifact) -> None:
        """Hand the typed evaluation to a listener, if one asked for it."""
        if self.evaluation_sink is not None:
            self.evaluation_sink(item, response, evaluation, row, artifact)

    def _generation_row(
        self,
        base: dict,
        evaluation: GenerationEvaluation,
        response: AgentResponse,
        bundle: Optional[MemoryContextBundle],
        started: float,
        artifact: GeneratedArtifact,
    ) -> ItemResult:
        infrastructure = infrastructure_failed(evaluation.test_run)
        return self._row(
            base,
            status=(
                ItemStatus.INFRASTRUCTURE_FAILURE
                if infrastructure
                else ItemStatus.COMPLETED
            ),
            success=evaluation.task_success and not infrastructure,
            response=response,
            bundle=bundle,
            started=started,
            test_status=evaluation.test_status,
            test_passed=evaluation.test_passed,
            test_failed=evaluation.test_failed,
            test_errors=evaluation.test_errors,
            test_collected=evaluation.test_collected,
            execution_latency_ms=evaluation.duration_ms,
            artifact_hash=artifact.source_hash,
            error_type=(
                evaluation.failure_kind.value
                if evaluation.failure_kind is not ExecutionFailureKind.NONE
                else None
            ),
            error_message=(
                "the sandbox could not evaluate this candidate" if infrastructure else None
            ),
        )

    def _debugging_row(
        self,
        base: dict,
        evaluation: DebuggingEvaluation,
        response: AgentResponse,
        bundle: Optional[MemoryContextBundle],
        started: float,
        artifact: GeneratedArtifact,
    ) -> ItemResult:
        # A repair is scored on the *after* run; a broken repair that will not
        # import is a failed repair, not a broken harness.
        infrastructure = infrastructure_failed(evaluation.after_run) or infrastructure_failed(
            evaluation.before_run
        )
        return self._row(
            base,
            status=(
                ItemStatus.INFRASTRUCTURE_FAILURE
                if infrastructure
                else ItemStatus.COMPLETED
            ),
            success=evaluation.fixed_successfully and not infrastructure,
            response=response,
            bundle=bundle,
            started=started,
            test_status=evaluation.test_status,
            test_passed=evaluation.test_passed,
            test_failed=evaluation.test_failed,
            test_collected=evaluation.test_passed + evaluation.test_failed,
            execution_latency_ms=evaluation.duration_ms,
            artifact_hash=artifact.source_hash,
            before_fix_passed=evaluation.before_fix_passed,
            after_fix_passed=evaluation.after_fix_passed,
            fixed_successfully=evaluation.fixed_successfully,
            error_type=(
                evaluation.failure_kind.value
                if evaluation.failure_kind is not ExecutionFailureKind.NONE
                else None
            ),
            error_message=(
                "the sandbox could not evaluate this repair" if infrastructure else None
            ),
        )

    def _row(
        self,
        base: dict,
        *,
        status: ItemStatus,
        success: bool,
        started: float,
        response: Optional[AgentResponse] = None,
        bundle: Optional[MemoryContextBundle] = None,
        **fields,
    ) -> ItemResult:
        """Assemble one row from the parts that produced it."""
        retrieval = bundle.retrieval if bundle is not None else None
        scores = retrieval.scores if retrieval else []
        episode_ids = [match.episode_id for match in retrieval.matches] if retrieval else []
        contrast, contrast_against = self._contrast(
            base["item_id"], base["scope"], episode_ids, retrieval is not None
        )
        total_tokens = None
        if response is not None and response.prompt_tokens is not None:
            total_tokens = (response.prompt_tokens or 0) + (
                response.completion_tokens or 0
            )
        return ItemResult(
            **base,
            status=status,
            success=success,
            retrieval=retrieval,
            provider=getattr(response, "provider", None),
            model_name=getattr(response, "model_name", None),
            model_snapshot=getattr(response, "model_snapshot", None),
            prompt_id=getattr(response, "prompt_id", None),
            prompt_version=getattr(response, "prompt_version", None),
            prompt_fingerprint=getattr(response, "prompt_fingerprint", None),
            attempts=getattr(response, "attempts", None),
            cached=bool(getattr(response, "cached", False)),
            used_fallback=bool(getattr(response, "used_fallback", False)),
            prompt_tokens=getattr(response, "prompt_tokens", None),
            completion_tokens=getattr(response, "completion_tokens", None),
            total_tokens=total_tokens,
            cost_usd=getattr(response, "cost_usd", None),
            llm_latency_ms=getattr(response, "latency_ms", None),
            latency_ms=getattr(response, "latency_ms", None),
            code_lines=len((getattr(response, "code", None) or "").splitlines()),
            retrieved_count=retrieval.returned_count if retrieval else 0,
            candidate_count=retrieval.candidate_count if retrieval else 0,
            abstained=retrieval.abstained if retrieval else None,
            top_similarity=retrieval.top_score if retrieval else None,
            mean_similarity=(sum(scores) / len(scores)) if scores else None,
            family_match_count=retrieval.family_match_count if retrieval else 0,
            role_composition=retrieval.role_composition if retrieval else {},
            retrieval_latency_ms=retrieval.latency_ms if retrieval else None,
            injected_entries=bundle.injected if bundle is not None else 0,
            retrieved_episode_ids=episode_ids,
            scope_contrast=contrast,
            scope_contrast_against=contrast_against,
            embedding_model=retrieval.embedding_model if retrieval else None,
            store_version=retrieval.store_version if retrieval else None,
            # Two names for the sandbox's time: `duration_ms` is the field the
            # outcome record has always used, `execution_latency_ms` is what
            # the cost table reads. Both are set, from one measurement.
            duration_ms=fields.get("execution_latency_ms"),
            execution_latency_ms=fields.pop("execution_latency_ms", None),
            total_latency_ms=(time.perf_counter() - started) * 1000.0,
            **{k: v for k, v in fields.items()},
        )

    def _contrast(
        self,
        item_id: str,
        scope: RetrievalScope,
        episode_ids: Sequence[str],
        retrieved: bool,
    ) -> tuple[Optional[bool], Optional[RetrievalScope]]:
        """Compare this retrieval against the item's first memory condition.

        Returns ``(None, None)`` under S0 and for the first memory condition,
        where there is nothing yet to contrast with. Ranking counts: the same
        episodes in a different order is a different context block, so the
        comparison is over the ordered list.
        """
        if not scope.retrieves or not retrieved:
            return None, None
        earlier = [
            (other_scope, ids)
            for (other_item, other_scope), ids in self._retrieved.items()
            if other_item == item_id and other_scope is not scope
        ]
        self._retrieved[(item_id, scope)] = list(episode_ids)
        if not earlier:
            return None, None
        reference_scope, reference_ids = earlier[0]
        return list(episode_ids) != list(reference_ids), reference_scope

    def _failure_row(
        self,
        base: dict,
        status: ItemStatus,
        error: BaseException,
        started: float,
        *,
        bundle: Optional[MemoryContextBundle] = None,
        response: Optional[AgentResponse] = None,
    ) -> ItemResult:
        """Record a failure as itself. Never as a zero-scoring success."""
        self.log.warning(
            "experiment.item.failed",
            experiment_id=self.experiment_id,
            item_id=base["item_id"],
            condition=base["scope"].label,
            status=status.value,
            error_type=type(error).__name__,
        )
        return self._row(
            base,
            status=status,
            success=False,
            started=started,
            response=response,
            bundle=bundle,
            error_type=type(error).__name__,
            error_message=str(error)[:500],
        )
