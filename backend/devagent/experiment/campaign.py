"""The pilot campaign: warm up, freeze, evaluate, write.

The five phases exist in this order for one reason: every held-out item must
face the *same* corpus, and no item may face a record of its own answer.

    A. run the warm-up items (no memory) and record episodes from what happened
    B. index those episodes
    C. freeze the store and take its snapshot
    D. check the hard preconditions, then evaluate every held-out item under
       every condition against that snapshot
    E. write the results -- and never write an evaluation episode back

Phase E is an absence, so it is worth stating what enforces it: nothing in this
module indexes anything after :meth:`freeze`, and the store itself raises if
something tries.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

from devagent.agents.registry import build_agent
from devagent.evaluation.harness import EvaluationHarness
from devagent.experiment.config import build_experiment_config, write_config
from devagent.experiment.difficulty import describe_criteria
from devagent.experiment.manifest import PilotManifest, build_manifest
from devagent.experiment.metrics import aggregate, success_rate_chart, tables
from devagent.experiment.preconditions import assert_ready
from devagent.experiment.quota import estimate_calls
from devagent.experiment.records import RESULTS_FILENAME, ResultWriter
from devagent.experiment.runner import ExperimentRunner
from devagent.llm.gateway import LLMGateway
from devagent.logging_setup import StructuredLogger, get_logger
from devagent.memory.corpus import MemoryCorpus
from devagent.memory.embeddings import resolve_embedder
from devagent.memory.episodes import episode_from_debugging, episode_from_generation
from devagent.memory.pipeline import MemoryPipeline
from devagent.memory.retrieval import MemoryRetriever
from devagent.memory.store import ChromaEpisodeStore, InMemoryEpisodeStore
from devagent.schemas import (
    AgentRole,
    Episode,
    EpisodeSplit,
    ExperimentConfig,
    ItemResult,
    MemoryConfig,
    RetrievalScope,
    TaskType,
)

__all__ = [
    "CampaignPaths",
    "CampaignResult",
    "PilotCampaign",
    "DEFAULT_CONDITIONS",
    "DEFAULT_TASK_TYPES",
]

#: The Review-2 pilot: no memory, own-role, all-roles.
DEFAULT_CONDITIONS = (
    RetrievalScope.NONE,
    RetrievalScope.OWN_ROLE,
    RetrievalScope.ALL_ROLES,
)
DEFAULT_TASK_TYPES = (TaskType.CODE_GENERATION, TaskType.DEBUGGING)


@dataclass(frozen=True)
class CampaignPaths:
    """Where a campaign's outputs live. One directory per experiment id."""

    directory: Path

    @property
    def config(self) -> Path:
        return self.directory / "config.json"

    @property
    def results(self) -> Path:
        return self.directory / RESULTS_FILENAME

    @property
    def aggregate(self) -> Path:
        return self.directory / "aggregate.json"

    @property
    def matrix(self) -> Path:
        return self.directory / "matrix.json"

    @property
    def summary(self) -> Path:
        return self.directory / "summary.json"

    @property
    def paper_tables(self) -> Path:
        return self.directory / "tables.json"

    @property
    def chart(self) -> Path:
        return self.directory / "chart_success_rate.json"

    @property
    def warmup(self) -> Path:
        return self.directory / "warmup.jsonl"

    def as_dict(self) -> dict[str, str]:
        return {
            "directory": str(self.directory),
            "config": str(self.config),
            "results": str(self.results),
            "aggregate": str(self.aggregate),
            "matrix": str(self.matrix),
            "summary": str(self.summary),
            "tables": str(self.paper_tables),
            "chart": str(self.chart),
            "warmup": str(self.warmup),
        }


@dataclass
class CampaignResult:
    """Everything one campaign produced."""

    config: ExperimentConfig
    paths: CampaignPaths
    results: list[ItemResult] = field(default_factory=list)
    warmup_results: list[ItemResult] = field(default_factory=list)
    episodes: list[Episode] = field(default_factory=list)
    metrics: Any = None
    started_at: float = 0.0
    finished_at: float = 0.0

    @property
    def duration_s(self) -> float:
        return max(0.0, self.finished_at - self.started_at)


class PilotCampaign:
    """Runs one pilot end to end.

    Args:
        settings: Resolved DevAgent settings. The provider credential is read
            by the gateway and never copied into any record here.
        directory: Output directory for this experiment id.
        embedding_backend: Pinned. ``minilm`` for a run whose numbers are meant
            to be reported; anything else fails the preconditions, which is the
            point.
    """

    def __init__(
        self,
        *,
        settings: Any,
        experiment_id: str,
        run_id: str,
        directory: Path,
        conditions: Sequence[RetrievalScope] = DEFAULT_CONDITIONS,
        task_types: Sequence[TaskType] = DEFAULT_TASK_TYPES,
        embedding_backend: str = "minilm",
        store_backend: str = "chroma",
        persist_directory: Optional[str] = None,
        top_k: int = 3,
        similarity_threshold: float = 0.3,
        seed: int = 0,
        description: str = "",
        pace_seconds: float = 0.0,
        manifest_version: Optional[str] = None,
        screen_difficulty: bool = False,
        require_partial_failure: bool = False,
        call_budget: Optional[int] = None,
        gateway: Optional[LLMGateway] = None,
        harness: Optional[EvaluationHarness] = None,
        evaluation_problems: Optional[Sequence[Any]] = None,
        warmup_problems: Optional[Sequence[Any]] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self.settings = settings
        self.experiment_id = experiment_id
        self.run_id = run_id
        self.paths = CampaignPaths(Path(directory))
        self.conditions = tuple(conditions)
        self.task_types = tuple(task_types)
        self.seed = seed
        self.description = description
        self.pace_seconds = pace_seconds
        self.manifest_version = manifest_version
        self.screen_difficulty = screen_difficulty
        self.require_partial_failure = require_partial_failure
        self.call_budget = call_budget
        self.estimate = None
        # Subsets exist for rehearsals and tests. A published run passes
        # neither, and takes the whole manifest.
        self.evaluation_problems = evaluation_problems
        self.warmup_problems = warmup_problems
        self.log = logger or get_logger("devagent.experiment.campaign")

        self.gateway = gateway or LLMGateway(settings)
        self.harness = harness or EvaluationHarness()
        self.agents = {
            role: build_agent(role, self.gateway)
            for role in (AgentRole.CODE_GENERATOR, AgentRole.DEBUGGER)
        }

        self.embedder = resolve_embedder(embedding_backend)
        self.store = (
            ChromaEpisodeStore(
                persist_directory=persist_directory,
                collection="pilot_episodes",
                store_version=f"{experiment_id}-v1",
            )
            if store_backend == "chroma"
            else InMemoryEpisodeStore(
                collection="pilot_episodes", store_version=f"{experiment_id}-v1"
            )
        )
        self.memory_config = MemoryConfig(
            scope=RetrievalScope.NONE,
            embedding_model=self.embedder.info.model,
            embedding_backend=embedding_backend,
            store_backend=self.store.backend_name,
            collection=self.store.collection,
            store_version=self.store.store_version,
            persist_directory=persist_directory,
            top_k=top_k,
            similarity_threshold=similarity_threshold,
            max_context_entries=top_k,
        )
        self.corpus = MemoryCorpus(store=self.store, embedder=self.embedder)
        self.episodes: list[Episode] = []

    # ---- phase A ---------------------------------------------------------
    def build_manifests(self) -> tuple[PilotManifest, PilotManifest]:
        """Resolve the held-out and warm-up task sets."""
        common = dict(
            harness=self.harness,
            version=self.manifest_version,
            screen_difficulty=self.screen_difficulty,
            require_partial_failure=self.require_partial_failure,
        )
        evaluation = build_manifest(
            split="evaluation", problems=self.evaluation_problems, **common
        )
        warmup = build_manifest(split="warmup", problems=self.warmup_problems, **common)
        self.corpus.hold_out(evaluation.task_ids)
        return evaluation, warmup

    def warm_up(self, warmup: PilotManifest) -> list[ItemResult]:
        """Run the warm-up items with no memory, recording an episode for each.

        Warm-up runs under S0 by definition: the corpus cannot condition its own
        construction.
        """
        collected: list[Episode] = []

        def collect(item, response, evaluation, row, artifact) -> None:
            builder = (
                episode_from_generation
                if item.task_type is TaskType.CODE_GENERATION
                else episode_from_debugging
            )
            collected.append(
                builder(
                    item.task,
                    evaluation,
                    role=item.role,
                    run_id=self.run_id,
                    artifact=artifact,
                    split=EpisodeSplit.WARMUP,
                    task_family_id=item.family,
                    # The summaries are what gets embedded; the raw prompt and
                    # completion are deliberately not stored, so memory carries
                    # a record of what happened rather than a worked solution.
                    prompt="",
                    response="",
                    provider=response.provider,
                    model_name=response.model_name,
                    model_snapshot=response.model_snapshot,
                    prompt_id=response.prompt_id,
                    prompt_version=response.prompt_version,
                    prompt_fingerprint=response.prompt_fingerprint,
                )
            )

        runner = ExperimentRunner(
            agents=self.agents,
            harness=self.harness,
            pipeline=None,
            memory_config=self.memory_config,
            experiment_id=f"{self.experiment_id}-warmup",
            run_id=self.run_id,
            evaluation_sink=collect,
            pace_seconds=self.pace_seconds,
            logger=self.log,
        )
        with ResultWriter(self.paths.warmup) as writer:
            runner.sink = writer.write
            outcome = runner.run(warmup, (RetrievalScope.NONE,))

        self.episodes = collected
        self.log.info(
            "experiment.warmup.finished",
            experiment_id=self.experiment_id,
            items=len(outcome.results),
            completed=outcome.completed,
            episodes=len(collected),
        )
        return outcome.results

    # ---- phases B and C --------------------------------------------------
    def index_and_freeze(self, episodes: Optional[Sequence[Episode]] = None):
        """Index the warm-up episodes, then close the corpus for writing."""
        self.corpus.add(list(episodes if episodes is not None else self.episodes))
        self.corpus.assert_holdout_clean()
        return self.corpus.freeze()

    # ---- phase D ---------------------------------------------------------
    def evaluate(
        self, manifest: PilotManifest, snapshot: Any, config: ExperimentConfig
    ) -> list[ItemResult]:
        """Run every held-out item under every condition against ``snapshot``."""
        assert_ready(
            config,
            embedder=self.embedder,
            store=self.store,
            held_out_task_ids=manifest.task_ids,
        )
        pipeline = MemoryPipeline(
            MemoryRetriever(self.store, self.embedder, self.memory_config),
            self.memory_config,
        )
        runner = ExperimentRunner(
            agents=self.agents,
            harness=self.harness,
            pipeline=pipeline,
            memory_config=self.memory_config,
            experiment_id=self.experiment_id,
            run_id=self.run_id,
            pace_seconds=self.pace_seconds,
            logger=self.log,
        )
        with ResultWriter(self.paths.results) as writer:
            runner.sink = writer.write
            outcome = runner.run(manifest, self.conditions, task_types=self.task_types)
        return outcome.results

    # ---- the whole thing -------------------------------------------------
    def run(self) -> CampaignResult:
        """Execute every phase in order and write every output."""
        started = time.time()
        # Refuse before spending anything. A directory that already holds a
        # resolved configuration is a completed run, and a second campaign
        # writing into it would either fail halfway or blur two experiments
        # together.
        if self.paths.config.exists():
            raise FileExistsError(
                f"{self.paths.config} already exists; a recorded run is never "
                "re-entered -- use a new experiment id"
            )
        self.paths.directory.mkdir(parents=True, exist_ok=True)

        evaluation_manifest, warmup_manifest = self.build_manifests()
        self.estimate = estimate_calls(
            evaluation_items=len(evaluation_manifest.items),
            conditions=self.conditions,
            warmup_items=len(warmup_manifest.items),
            budget=self.call_budget,
        )
        self.log.info(
            "experiment.quota.preflight",
            experiment_id=self.experiment_id,
            budget=self.call_budget,
            **self.estimate.as_metadata(),
        )
        warmup_results = self.warm_up(warmup_manifest)
        snapshot = self.index_and_freeze()

        config = build_experiment_config(
            experiment_id=self.experiment_id,
            run_id=self.run_id,
            settings=self.settings,
            memory=self.memory_config,
            manifest=evaluation_manifest,
            warmup_manifest=warmup_manifest,
            conditions=self.conditions,
            task_types=self.task_types,
            embedding_info=self.embedder.info,
            snapshot=snapshot,
            sandbox=self.harness.sandbox,
            seed=self.seed,
            description=self.description,
            difficulty_protocol=(
                evaluation_manifest.describe().get("difficulty_protocol")
            ),
            estimated_calls=self.estimate.total,
            call_budget=self.call_budget,
            metadata={
                "warmup_episodes": len(self.episodes),
                "call_estimate": self.estimate.as_metadata(),
                "manifest_screened": evaluation_manifest.screened,
            },
        )
        write_config(config, self.paths.directory)

        results = self.evaluate(evaluation_manifest, snapshot, config)

        planned = {
            task_type.value: len(evaluation_manifest.of_type(task_type))
            for task_type in self.task_types
        }
        metrics = aggregate(
            results,
            experiment_id=self.experiment_id,
            conditions=self.conditions,
            task_types=self.task_types,
            planned_per_cell=planned,
        )
        finished = time.time()

        self._write_outputs(
            config=config,
            metrics=metrics,
            evaluation_manifest=evaluation_manifest,
            warmup_manifest=warmup_manifest,
            snapshot=snapshot,
            warmup_results=warmup_results,
            started=started,
            finished=finished,
        )
        return CampaignResult(
            config=config,
            paths=self.paths,
            results=results,
            warmup_results=warmup_results,
            episodes=self.episodes,
            metrics=metrics,
            started_at=started,
            finished_at=finished,
        )

    # ---- outputs ---------------------------------------------------------
    def _write_outputs(
        self,
        *,
        config: ExperimentConfig,
        metrics: Any,
        evaluation_manifest: PilotManifest,
        warmup_manifest: PilotManifest,
        snapshot: Any,
        warmup_results: Sequence[ItemResult],
        started: float,
        finished: float,
    ) -> None:
        distribution = evaluation_manifest.describe()
        _write_json(self.paths.aggregate, metrics.model_dump(mode="json"))
        _write_json(self.paths.matrix, metrics.matrix.model_dump(mode="json"))
        _write_json(
            self.paths.paper_tables, tables(metrics, distribution=distribution)
        )
        _write_json(self.paths.chart, success_rate_chart(metrics))
        _write_json(
            self.paths.summary,
            {
                "experiment_id": self.experiment_id,
                "run_id": self.run_id,
                "description": self.description,
                "started_at": started,
                "finished_at": finished,
                "duration_s": round(finished - started, 2),
                "conditions": [scope.label for scope in self.conditions],
                "task_types": [task_type.value for task_type in self.task_types],
                "manifest": distribution,
                "difficulty_criteria": describe_criteria()
                if evaluation_manifest.screened
                else None,
                "call_estimate": self.estimate.as_metadata() if self.estimate else None,
                "warmup_manifest": warmup_manifest.describe(),
                "warmup_completed": sum(
                    1 for row in warmup_results if row.status.scored
                ),
                "warmup_episodes_indexed": len(self.episodes),
                "store_snapshot": snapshot.model_dump(mode="json"),
                "embedding": {
                    "backend": self.embedder.info.backend,
                    "model": self.embedder.info.model,
                    "dimension": self.embedder.info.dimension,
                    "version": self.embedder.info.version,
                },
                "model": {
                    "provider": config.provider,
                    "model_name": config.model_name,
                    "model_snapshot": config.model_snapshot,
                    "temperature": config.temperature,
                    "max_tokens": config.max_tokens,
                },
                "paths": self.paths.as_dict(),
                "note": metrics.note,
            },
        )


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
