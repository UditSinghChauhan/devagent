"""Episodic memory and controlled retrieval scope (Milestone 5).

The subsystem the retrieval-scope ablation runs on. Its parts, in the order
they are used:

* :mod:`~devagent.memory.episodes` -- deterministic episodes built from
  structured results, through the Milestone 4 leakage choke point.
* :mod:`~devagent.memory.embeddings` -- one local embedding model, recorded on
  every record it touches.
* :mod:`~devagent.memory.store` -- an in-memory store and a ChromaDB store
  behind one protocol, sharing one metadata schema.
* :mod:`~devagent.memory.corpus` / :mod:`~devagent.memory.snapshot` -- build,
  index, freeze; evaluation items held out of the corpus.
* :mod:`~devagent.memory.retrieval` -- one retrieval policy; scope changes
  eligibility and nothing else.
* :mod:`~devagent.memory.context` / :mod:`~devagent.memory.pipeline` -- the
  rendered ``memory_context``, built outside the agent that receives it.
* :mod:`~devagent.memory.records` -- per-item outcome rows, and the pairing
  that identifies harmful and rescued items later.

The memory mechanism here is ordinary and not claimed as novel; what the
milestone builds is the apparatus for measuring **experimental retrieval
scope** under otherwise identical conditions.
"""

from __future__ import annotations

from devagent.memory.context import MEMORY_CONTEXT_VERSION, build_memory_context, format_match
from devagent.memory.corpus import MemoryCorpus, index_episodes
from devagent.memory.embeddings import (
    BACKENDS,
    HASHING_MODEL_NAME,
    MINILM_DIMENSION,
    MINILM_MODEL_NAME,
    Embedder,
    EmbeddingInfo,
    HashingEmbedder,
    MiniLMEmbedder,
    resolve_embedder,
)
from devagent.memory.episodes import (
    classify_error,
    episode_document,
    episode_from_debugging,
    episode_from_generation,
    summarise_action,
    summarise_input,
    summarise_outcome,
)
from devagent.memory.errors import (
    ConfigurationMismatchError,
    EmbeddingBackendUnavailableError,
    EmbeddingError,
    EpisodicMemoryError,
    FrozenStoreError,
    HoldoutViolationError,
    ScopeViolationError,
    StoreError,
)
from devagent.memory.pipeline import MemoryContextBundle, MemoryPipeline
from devagent.memory.records import compare_outcomes, pair_outcomes, record_outcome
from devagent.memory.retrieval import (
    MemoryRetriever,
    build_query,
    eligible_roles,
    scope_filter,
)
from devagent.memory.snapshot import StoreSnapshot, snapshot_of
from devagent.memory.store import (
    STORE_SCHEMA_VERSION,
    ChromaEpisodeStore,
    EpisodeStore,
    InMemoryEpisodeStore,
    StoredEpisode,
    StoreHit,
    cosine_similarity,
    episode_metadata,
)

__all__ = [
    # episodes
    "episode_from_generation",
    "episode_from_debugging",
    "episode_document",
    "classify_error",
    "summarise_input",
    "summarise_action",
    "summarise_outcome",
    # embeddings
    "Embedder",
    "EmbeddingInfo",
    "MiniLMEmbedder",
    "HashingEmbedder",
    "resolve_embedder",
    "MINILM_MODEL_NAME",
    "MINILM_DIMENSION",
    "HASHING_MODEL_NAME",
    "BACKENDS",
    # store
    "EpisodeStore",
    "InMemoryEpisodeStore",
    "ChromaEpisodeStore",
    "StoredEpisode",
    "StoreHit",
    "episode_metadata",
    "cosine_similarity",
    "STORE_SCHEMA_VERSION",
    # corpus + freeze
    "MemoryCorpus",
    "index_episodes",
    "StoreSnapshot",
    "snapshot_of",
    # retrieval
    "MemoryRetriever",
    "build_query",
    "eligible_roles",
    "scope_filter",
    # context + integration
    "build_memory_context",
    "format_match",
    "MEMORY_CONTEXT_VERSION",
    "MemoryPipeline",
    "MemoryContextBundle",
    # records
    "record_outcome",
    "compare_outcomes",
    "pair_outcomes",
    # errors
    "EpisodicMemoryError",
    "EmbeddingError",
    "EmbeddingBackendUnavailableError",
    "StoreError",
    "FrozenStoreError",
    "ScopeViolationError",
    "HoldoutViolationError",
    "ConfigurationMismatchError",
]
