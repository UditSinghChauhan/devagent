#!/usr/bin/env python3
"""Run the Milestone 6 pilot experiment. **This makes real Gemini API calls.**

Unlike the other smoke scripts, this one is the experiment: it uses the
configured provider and the credential from ``.env``, and every number it
produces comes from a call that actually happened. The key is read by the
gateway, never printed and never written into any output file.

    python scripts/run_pilot.py --experiment-id pilot-01
    python scripts/run_pilot.py --dry-run          # 2 items, offline-ish rehearsal
    python scripts/run_pilot.py --conditions S0 S1 S2 --task-types code_generation

Phases, in order: warm up (no memory) -> index -> freeze -> evaluate every
held-out item under every condition -> write config, JSONL rows, matrix,
aggregates, tables and chart data.

The run refuses to start unless the pinned MiniLM embedding backend is
available, the store is frozen, held-out items are absent from the corpus, and
the model, snapshot and prompt fingerprints are all resolved. Those refusals
are the point: a pilot that quietly fell back to a different embedding model
would still produce a complete results directory.

Never collected by pytest: the filename does not match ``test_*`` and
everything runs under a ``__main__`` guard.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.config import get_settings  # noqa: E402
from devagent.experiment.campaign import (  # noqa: E402
    DEFAULT_CONDITIONS,
    DEFAULT_TASK_TYPES,
    PilotCampaign,
)
from devagent.experiment.errors import PreconditionError  # noqa: E402
from devagent.experiment.quota import QuotaExceededError  # noqa: E402
from devagent.experiment.pilot_tasks import problems_for  # noqa: E402
from devagent.experiment.pilot_tasks_v2 import (  # noqa: E402
    MANIFEST_VERSION_V2,
    problems_for_v2,
)
from devagent.logging_setup import configure_logging  # noqa: E402
from devagent.schemas import RetrievalScope, TaskType  # noqa: E402
from devagent.utils.ids import new_run_id  # noqa: E402

SCOPES = {
    "S0": RetrievalScope.NONE,
    "S1": RetrievalScope.OWN_ROLE,
    "S2": RetrievalScope.ALL_ROLES,
    "S3": RetrievalScope.OTHER_ROLES,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--experiment-id",
        default=f"pilot-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}",
        help="Names the output directory under experiments/.",
    )
    parser.add_argument("--conditions", nargs="+", default=["S0", "S1", "S2"])
    parser.add_argument(
        "--task-types", nargs="+", default=["code_generation", "debugging"]
    )
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=0.3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--pace-seconds",
        type=float,
        default=6.0,
        help=(
            "Minimum gap between items, to stay inside the provider's request "
            "rate limit. Waits between items, so no measured latency includes it."
        ),
    )
    parser.add_argument(
        "--output-dir", default=str(ROOT / "experiments"), help="Where results go."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Two held-out items and two warm-up items, to rehearse the wiring.",
    )
    parser.add_argument(
        "--description", default="Review-2 preliminary retrieval-scope pilot."
    )
    parser.add_argument(
        "--task-set",
        choices=["v1", "v2"],
        default="v2",
        help=(
            "v1 is pilot-01's set, retained for reproducibility. v2 is the "
            "difficulty-controlled set, screened against pre-specified criteria."
        ),
    )
    parser.add_argument(
        "--call-budget",
        type=int,
        default=120,
        help="Refuse to start if the plan needs more model calls than this.",
    )
    args = parser.parse_args(argv)

    conditions = [SCOPES[name.upper()] for name in args.conditions]
    task_types = [TaskType(name) for name in args.task_types]

    settings = get_settings()
    run_id = new_run_id(prefix="pilot")
    configure_logging(
        run_id=run_id, level=settings.log_level, run_dir=settings.run_dir
    )

    directory = Path(args.output_dir) / args.experiment_id
    v2 = args.task_set == "v2"
    select = problems_for_v2 if v2 else problems_for
    evaluation_problems = warmup_problems = None
    if v2:
        evaluation_problems = select(split="evaluation")
        warmup_problems = select(split="warmup")
    if args.dry_run:
        evaluation_problems = (
            select(split="evaluation", kind="code_generation")[:1]
            + select(split="evaluation", kind="debugging")[:1]
        )
        warmup_problems = (
            select(split="warmup", kind="code_generation")[:1]
            + select(split="warmup", kind="debugging")[:1]
        )

    print("=" * 78)
    print(f"DevAgent pilot: {args.experiment_id}")
    print("=" * 78)
    print(f"provider   : {settings.provider} / {settings.model_snapshot}")
    print(f"conditions : {', '.join(args.conditions)}")
    print(f"task types : {', '.join(args.task_types)}")
    print(f"task set   : {args.task_set}")
    print(f"output     : {directory}")
    print("This calls the real provider. Warm-up and evaluation both cost tokens.\n")

    campaign = PilotCampaign(
        settings=settings,
        experiment_id=args.experiment_id,
        run_id=run_id,
        directory=directory,
        conditions=conditions,
        task_types=task_types,
        embedding_backend="minilm",
        store_backend="chroma",
        persist_directory=str(directory / "store"),
        top_k=args.top_k,
        similarity_threshold=args.threshold,
        seed=args.seed,
        description=args.description,
        pace_seconds=args.pace_seconds,
        evaluation_problems=evaluation_problems,
        warmup_problems=warmup_problems,
        manifest_version=MANIFEST_VERSION_V2 if v2 else None,
        screen_difficulty=v2,
        require_partial_failure=v2,
        call_budget=args.call_budget,
    )

    try:
        outcome = campaign.run()
    except PreconditionError as error:
        print("The pilot refused to start:")
        for failure in error.failures:
            print(f"  - {failure}")
        return 2
    except QuotaExceededError as error:
        print(f"The pilot refused to start: {error}")
        return 3

    report(outcome)
    return 0


def report(outcome) -> None:
    metrics = outcome.metrics
    print("\n" + "=" * 78)
    print("RESULTS (descriptive; no significance testing was performed)")
    print("=" * 78)
    print(
        f"store    : {outcome.config.store_identity}  "
        f"({outcome.config.store_episode_count} warm-up episodes, "
        f"frozen={outcome.config.store_frozen})"
    )
    print(
        f"embedding: {outcome.config.embedding_model} via "
        f"{outcome.config.embedding_implementation} "
        f"({outcome.config.embedding_dim}d, pinned {outcome.config.embedding_backend})"
    )
    print(f"model    : {outcome.config.provider} / {outcome.config.model_snapshot}")
    print(f"duration : {outcome.duration_s:.0f}s\n")

    header = f"{'cell':<26}{'planned':>8}{'done':>6}{'ok':>5}{'rate':>8}{'prov':>6}{'infra':>7}"
    print(header)
    print("-" * len(header))
    for cell in metrics.matrix.cells:
        rate = "n/a" if cell.success_rate is None else f"{cell.success_rate:.2f}"
        print(
            f"{cell.condition + ' x ' + cell.task_type.value:<26}"
            f"{cell.planned:>8}{cell.completed:>6}{cell.successes:>5}{rate:>8}"
            f"{cell.provider_failures:>6}{cell.infrastructure_failures:>7}"
        )

    print("\nretrieval")
    for summary in metrics.conditions:
        retrieval = summary.retrieval
        print(
            f"  {summary.condition}: mean retrieved="
            f"{_fmt(retrieval.mean_retrieved)}  candidates={_fmt(retrieval.mean_candidates)}  "
            f"top sim={_fmt(retrieval.mean_top_similarity)}  "
            f"abstention={_fmt(retrieval.abstention_rate)}  "
            f"roles={retrieval.role_composition or '{}'}"
        )

    print("\ncost")
    for summary in metrics.conditions:
        cost = summary.cost
        print(
            f"  {summary.condition}: in={cost.input_tokens} out={cost.output_tokens} "
            f"total={cost.total_tokens}  mean LLM latency={_fmt(cost.mean_llm_latency_ms)} ms  "
            f"cached={cost.cached_items}  cost="
            f"{'not configured' if cost.total_cost_usd is None else cost.total_cost_usd}"
        )

    print(
        f"\noutcome changes vs S0: rescued={metrics.rescued} harmful={metrics.harmful} "
        f"unchanged={metrics.unchanged} over {len(metrics.comparisons)} pairs"
    )
    contrast = metrics.scope_contrast
    if contrast is not None:
        print(
            f"scope contrast {contrast.left} vs {contrast.right}: "
            f"{contrast.differing} of {contrast.items_compared} items retrieved a "
            f"different episode set (rate={_fmt(contrast.contrast_rate)}, "
            f"mean shared episodes={_fmt(contrast.mean_shared_episodes)})"
        )
    partial = metrics.matrix.partial_cells
    if partial:
        print("\nincomplete cells (reported, not back-filled):")
        for cell in partial:
            print(
                f"  {cell.condition} x {cell.task_type.value}: "
                f"{cell.completed}/{cell.planned} completed"
            )
    print("\noutputs:")
    for name, path in outcome.paths.as_dict().items():
        print(f"  {name:<10} {path}")


def _fmt(value) -> str:
    return "n/a" if value is None else f"{value:.3f}"


if __name__ == "__main__":
    raise SystemExit(main())
