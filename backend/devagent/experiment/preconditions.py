"""Hard preconditions. The experiment refuses to start unless they all hold.

Every check here guards something that, if wrong, still produces a complete
results file. That is why they raise instead of warning, and why none of them
has a "continue anyway" flag:

* **The embedding model must be the pinned MiniLM.** A hashing fallback scores
  lexical overlap; results computed with it are not results about semantic
  retrieval, and nothing in a numbers table would say so.
* **The store must be frozen.** An unfrozen store means each item may see a
  different corpus.
* **Held-out items must be absent from the corpus.** Otherwise an item can
  retrieve a record of its own answer.
* **Model, snapshot and prompt fingerprints must be present.** A result that
  cannot say which model and which prompt produced it cannot be published.

Every failing check is reported, not just the first: a misconfigured
environment should be fixable in one pass.
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from devagent.experiment.errors import PreconditionError
from devagent.memory.embeddings import MINILM_DIMENSION, MINILM_MODEL_NAME
from devagent.schemas import ExperimentConfig

__all__ = [
    "REQUIRED_EMBEDDING_BACKEND",
    "REQUIRED_EMBEDDING_MODEL",
    "check_preconditions",
    "assert_ready",
]

#: The pilot may only run on the pinned local model. Not "preferably".
REQUIRED_EMBEDDING_BACKEND = "minilm"
REQUIRED_EMBEDDING_MODEL = MINILM_MODEL_NAME


def check_preconditions(
    config: ExperimentConfig,
    *,
    embedder: Any = None,
    store: Any = None,
    held_out_task_ids: Sequence[str] = (),
    require_memory: Optional[bool] = None,
) -> list[str]:
    """Every precondition that fails, as readable sentences. Empty means ready.

    Args:
        require_memory: Whether memory-dependent checks apply. Defaults to
            "any configured condition retrieves" -- an S0-only campaign needs
            no store, and demanding one would be a check that teaches nobody
            anything.
    """
    failures: list[str] = []
    memory_needed = (
        require_memory
        if require_memory is not None
        else any(scope.retrieves for scope in config.conditions)
    )

    # ---- model and prompt identity ---------------------------------------
    for field in ("provider", "model_name", "model_snapshot"):
        if not getattr(config, field, ""):
            failures.append(f"configuration is missing {field}")
    if not config.prompts:
        failures.append("no prompt identities were resolved")
    for prompt in config.prompts:
        if not prompt.fingerprint:
            failures.append(f"prompt {prompt.prompt_id!r} has no fingerprint")

    # ---- task material ---------------------------------------------------
    if not config.manifest_hash:
        failures.append("the task manifest has no content hash")
    if config.manifest_item_count == 0:
        failures.append("the task manifest is empty")
    if not config.conditions:
        failures.append("no conditions were configured")
    if not config.task_types:
        failures.append("no task types were configured")
    if len(config.item_order) != config.manifest_item_count:
        failures.append(
            "the recorded item order does not cover the manifest "
            f"({len(config.item_order)} of {config.manifest_item_count} items)"
        )

    if not memory_needed:
        return failures

    # ---- embedding model --------------------------------------------------
    if config.embedding_backend != REQUIRED_EMBEDDING_BACKEND:
        failures.append(
            f"embedding_backend is {config.embedding_backend!r}, and a published "
            f"pilot may only run on {REQUIRED_EMBEDDING_BACKEND!r}"
        )
    if config.embedding_model != REQUIRED_EMBEDDING_MODEL:
        failures.append(
            f"embedding_model is {config.embedding_model!r}, expected "
            f"{REQUIRED_EMBEDDING_MODEL!r}"
        )
    if config.embedding_dim != MINILM_DIMENSION:
        failures.append(
            f"embedding_dim is {config.embedding_dim}, expected {MINILM_DIMENSION}"
        )
    if config.memory.embedding_backend != REQUIRED_EMBEDDING_BACKEND:
        failures.append(
            "the memory configuration does not pin the MiniLM backend "
            f"(found {config.memory.embedding_backend!r})"
        )
    if config.embedding_implementation not in ("sentence-transformers", "chroma-onnx"):
        failures.append(
            "the recorded embedding implementation is "
            f"{config.embedding_implementation!r}, not a local MiniLM build"
        )

    if embedder is not None:
        info = embedder.info
        if info.backend not in ("sentence-transformers", "chroma-onnx"):
            failures.append(
                f"the live embedder is {info.backend!r}, not a local MiniLM build"
            )
        if info.model != REQUIRED_EMBEDDING_MODEL:
            failures.append(
                f"the live embedder reports model {info.model!r}, expected "
                f"{REQUIRED_EMBEDDING_MODEL!r}"
            )
        if info.dimension != MINILM_DIMENSION:
            failures.append(
                f"the live embedder produces {info.dimension} dimensions, expected "
                f"{MINILM_DIMENSION}"
            )

    # ---- the frozen corpus ------------------------------------------------
    if not config.store_frozen:
        failures.append("the configuration does not record a frozen store")
    if not config.store_version:
        failures.append("the store has no version")
    if config.store_episode_count == 0:
        failures.append("the frozen store holds no episodes")
    if store is not None:
        if not store.is_frozen:
            failures.append(
                f"the live store {store.collection!r} is not frozen; freeze it before "
                "evaluating"
            )
        contaminating = [
            task_id for task_id in held_out_task_ids if store.count({"task_id": task_id})
        ]
        if contaminating:
            failures.append(
                "held-out items have episodes in the retrieval corpus: "
                + ", ".join(sorted(contaminating)[:5])
            )
    elif held_out_task_ids:
        failures.append(
            "held-out separation could not be verified: no store was supplied"
        )

    return failures


def assert_ready(
    config: ExperimentConfig,
    *,
    embedder: Any = None,
    store: Any = None,
    held_out_task_ids: Sequence[str] = (),
    require_memory: Optional[bool] = None,
) -> None:
    """Raise :class:`PreconditionError` unless every precondition holds."""
    failures = check_preconditions(
        config,
        embedder=embedder,
        store=store,
        held_out_task_ids=held_out_task_ids,
        require_memory=require_memory,
    )
    if failures:
        raise PreconditionError(failures)
