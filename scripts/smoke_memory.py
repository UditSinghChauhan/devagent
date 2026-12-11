#!/usr/bin/env python3
"""Manual demonstration of episodic memory and retrieval scope. Offline.

Builds a tiny episode corpus spanning all three roles, freezes it, then runs
the same query under S0, S1, S2 and S3 and prints what each scope was eligible
to see. No API key, no network, no Gemini call: the embedder is the
deterministic local one, and the store is in-memory unless ``--chroma`` is
given.

    python scripts/smoke_memory.py
    python scripts/smoke_memory.py --chroma           # persist to a temp dir
    python scripts/smoke_memory.py --minilm           # use all-MiniLM-L6-v2
    python scripts/smoke_memory.py --json

This is a demonstration, not a test. It is deliberately *not* collected by
pytest -- the filename does not match ``test_*`` and everything runs under a
``__main__`` guard.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from devagent.evaluation.leakage import build_episode  # noqa: E402
from devagent.memory import (  # noqa: E402
    ChromaEpisodeStore,
    HashingEmbedder,
    InMemoryEpisodeStore,
    MemoryCorpus,
    MemoryPipeline,
    MemoryRetriever,
    MiniLMEmbedder,
)
from devagent.schemas import (  # noqa: E402
    AgentRole,
    EpisodeSplit,
    EvaluationOnlyMaterial,
    EvaluationTask,
    MemoryConfig,
    PublicTaskMaterial,
    RetrievalScope,
    TaskType,
    TestArtifact,
    TestVisibility,
)

#: (role, task id, family, what the episode is about, did it succeed)
WARMUP = (
    (
        "code_generator",
        "warm-sum-1",
        "fam-threshold",
        "sum the values above a threshold with a loop and an accumulator",
        True,
    ),
    (
        "code_generator",
        "warm-sum-2",
        "fam-threshold",
        "add up the numbers greater than a given limit",
        True,
    ),
    (
        "debugger",
        "warm-sum-3",
        "fam-threshold",
        "fix an off-by-one in a boundary comparison while summing values above a threshold",
        True,
    ),
    (
        "test_generator",
        "warm-sum-4",
        "fam-threshold",
        "write boundary tests for summing values above a threshold",
        False,
    ),
    (
        "code_generator",
        "warm-cfg-1",
        "fam-config",
        "parse a configuration file into a dictionary",
        True,
    ),
    (
        "debugger",
        "warm-cfg-2",
        "fam-config",
        "repair a crash when a configuration key is missing",
        False,
    ),
    (
        "test_generator",
        "warm-cfg-3",
        "fam-config",
        "write tests for configuration parsing defaults",
        True,
    ),
)


def make_task(task_id: str, title: str, statement: str, family: str) -> EvaluationTask:
    """A task with a public half and an evaluator-only half kept apart."""
    public = PublicTaskMaterial(
        task_id=task_id,
        title=title,
        problem_statement=statement,
        task_family_id=family,
        visible_tests=[
            TestArtifact(
                test_id=f"{task_id}-visible",
                task_id=task_id,
                filename="test_visible.py",
                visibility=TestVisibility.PUBLIC,
                source="def test_smoke():\n    assert True\n",
            )
        ],
    )
    evaluation = EvaluationOnlyMaterial(
        task_id=task_id,
        reference_solution="def answer():\n    return 'evaluator only'\n",
        hidden_tests=[
            TestArtifact(
                test_id=f"{task_id}-hidden",
                task_id=task_id,
                filename="test_hidden.py",
                visibility=TestVisibility.HIDDEN,
                source="def test_hidden_case():\n    assert answer() is not None\n",
            )
        ],
    )
    return EvaluationTask(
        task_id=task_id,
        public=public,
        evaluation=evaluation,
        task_type=TaskType.CODE_GENERATION,
    )


def build_warmup_episodes() -> list:
    """Deterministic episodes, built through the leakage-checking constructor."""
    episodes = []
    for index, (role, task_id, family, summary, success) in enumerate(WARMUP):
        task = make_task(task_id, summary, summary, family)
        episodes.append(
            build_episode(
                task,
                role=AgentRole(role),
                run_id="warmup",
                prompt="",
                response="",
                episode_id=f"ep-{index:02d}",
                success=success,
                task_type=TaskType.CODE_GENERATION,
                task_family_id=family,
                split=EpisodeSplit.WARMUP,
                input_summary=summary,
                action_summary=f"{role} produced solution.py (14 lines)",
                outcome_summary=(
                    "tests passed: 3 passed, 0 failed, 0 errors of 3 collected"
                    if success
                    else "tests failed: 2 passed, 1 failed, 0 errors of 3 collected"
                ),
                error_class="none" if success else "assertion_error",
            )
        )
    return episodes


def run(args: argparse.Namespace) -> int:
    workdir = None
    if args.chroma:
        workdir = tempfile.mkdtemp(prefix="devagent-memory-smoke-")
        store = ChromaEpisodeStore(
            persist_directory=workdir, collection="smoke_episodes", store_version="smoke-v1"
        )
    else:
        store = InMemoryEpisodeStore(collection="smoke_episodes", store_version="smoke-v1")

    embedder = MiniLMEmbedder() if args.minilm else HashingEmbedder()
    config = MemoryConfig(
        scope=RetrievalScope.NONE,
        embedding_model=embedder.info.model,
        embedding_backend=embedder.info.backend,
        store_backend=store.backend_name,
        collection=store.collection,
        store_version=store.store_version,
        persist_directory=workdir,
        top_k=args.top_k,
        similarity_threshold=args.threshold,
        max_context_entries=args.top_k,
    )

    held_out = make_task(
        "eval-sum",
        "Sum the values above a limit",
        "Add up the values in a list that are strictly greater than a threshold.",
        "fam-threshold",
    )

    # --- the frozen-store protocol: build, index, freeze -------------------
    corpus = MemoryCorpus(store=store, embedder=embedder, held_out_task_ids={held_out.task_id})
    corpus.add(build_warmup_episodes())
    corpus.assert_holdout_clean()
    snapshot = corpus.freeze()

    pipeline = MemoryPipeline(MemoryRetriever(store, embedder, config), config)

    report: dict = {
        "embedding_model": embedder.info.model,
        "embedding_backend": embedder.info.backend,
        "embedding_dim": embedder.info.dimension,
        "store_backend": store.backend_name,
        "store_identity": snapshot.identity,
        "episodes_indexed": snapshot.episode_count,
        "frozen": snapshot.frozen,
        "held_out_task": held_out.task_id,
        "top_k": config.top_k,
        "similarity_threshold": config.similarity_threshold,
        "conditions": [],
    }

    for scope in RetrievalScope:
        bundle = pipeline.context_for(held_out, role=AgentRole.CODE_GENERATOR, scope=scope)
        result = bundle.retrieval
        report["conditions"].append(
            {
                "condition": scope.label,
                "scope": scope.value,
                "memory_context": None if bundle.context is None else len(bundle.context),
                "candidates": result.candidate_count,
                "returned": result.returned_count,
                "abstained": result.abstained,
                "role_composition": result.role_composition,
                "family_matches": result.family_match_count,
                "latency_ms": round(result.latency_ms, 3),
                "matches": [
                    {
                        "rank": match.rank,
                        "episode_id": match.episode_id,
                        "role": match.role.value if match.role else None,
                        "score": round(match.score, 4),
                        "task_id": match.task_id,
                    }
                    for match in result.matches
                ],
            }
        )

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        render(report, pipeline, held_out)

    if workdir and not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
    elif workdir:
        print(f"\nChroma store kept at {workdir}")

    # The demonstration is only meaningful if the scopes actually differ.
    own = next(c for c in report["conditions"] if c["condition"] == "S1")
    other = next(c for c in report["conditions"] if c["condition"] == "S3")
    baseline = next(c for c in report["conditions"] if c["condition"] == "S0")
    ok = (
        baseline["memory_context"] is None
        and set(own["role_composition"]) == {"code_generator"}
        and "code_generator" not in other["role_composition"]
    )
    print(f"\nScopes behaved as specified: {ok}")
    return 0 if ok else 1


def render(report: dict, pipeline: MemoryPipeline, task: EvaluationTask) -> None:
    print("=" * 78)
    print("DevAgent -- episodic memory and retrieval scope (offline demonstration)")
    print("=" * 78)
    print(
        f"embedding : {report['embedding_model']} "
        f"({report['embedding_backend']}, {report['embedding_dim']}d)"
    )
    print(f"store     : {report['store_backend']} {report['store_identity']}")
    print(
        f"corpus    : {report['episodes_indexed']} warm-up episodes, "
        f"frozen={report['frozen']}, held out: {report['held_out_task']}"
    )
    print(
        f"policy    : k={report['top_k']}, "
        f"threshold={report['similarity_threshold']}, metric=cosine (fixed for every scope)"
    )
    print(f"\nquery task: {task.public.title}")

    for condition in report["conditions"]:
        print("\n" + "-" * 78)
        injected = condition["memory_context"]
        print(
            f"{condition['condition']}  {condition['scope']:12s} "
            f"memory_context={'None' if injected is None else f'{injected} entries'}"
        )
        print(
            f"    candidates={condition['candidates']}  returned={condition['returned']}  "
            f"abstained={condition['abstained']}  family_matches={condition['family_matches']}  "
            f"latency={condition['latency_ms']} ms"
        )
        print(f"    roles={condition['role_composition'] or '{}'}")
        for match in condition["matches"]:
            print(
                f"      #{match['rank']}  {match['episode_id']:8s} "
                f"{match['role']:15s} score={match['score']:.4f}  ({match['task_id']})"
            )
        if not condition["matches"]:
            print("      (nothing retrieved)")

    print("\n" + "-" * 78)
    print("Example of what an agent would receive under S2:")
    bundle = pipeline.context_for(
        task, role=AgentRole.CODE_GENERATOR, scope=RetrievalScope.ALL_ROLES
    )
    for entry in bundle.context or []:
        print("    " + entry.replace("\n", "\n    "))
        print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="Print the raw record.")
    parser.add_argument("--chroma", action="store_true", help="Use a persistent ChromaDB store.")
    parser.add_argument(
        "--minilm",
        action="store_true",
        help="Use all-MiniLM-L6-v2 (downloads the weights once, then local).",
    )
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=0.1)
    parser.add_argument("--keep", action="store_true", help="Keep the Chroma directory afterwards.")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
