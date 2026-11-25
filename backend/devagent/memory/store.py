"""Episode stores: an in-memory one and a ChromaDB one, behind one protocol.

Agent code never appears in this module's call graph in the other direction
either: nothing here imports an agent, and nothing in :mod:`devagent.agents`
imports this. Retrieval is orchestrated outside both.

Two implementations share one metadata schema, so a corpus built against either
answers the same eligibility filters:

* :class:`InMemoryEpisodeStore` -- exact, dependency-free, deterministic.
  Used by the test suite and by anything that wants a corpus that vanishes.
* :class:`ChromaEpisodeStore` -- the persistent store, local files only, with
  telemetry off. Chroma is asked for vectors and metadata filtering and nothing
  else; it never embeds anything itself, because the embedding model is a
  controlled variable that lives in :mod:`devagent.memory.embeddings`.

**The freeze.** A store is built, indexed, then frozen. After the freeze a
write raises :class:`~devagent.memory.errors.FrozenStoreError` unless writes
were explicitly allowed. Every retrieval records the store version and whether
the store was frozen, so contamination is visible in the data rather than
inferred from a protocol everybody believes was followed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Protocol, Sequence, runtime_checkable

from devagent.memory.errors import FrozenStoreError, StoreError
from devagent.memory.snapshot import StoreSnapshot, snapshot_of
from devagent.schemas import Episode

__all__ = [
    "STORE_SCHEMA_VERSION",
    "METADATA_FIELDS",
    "StoredEpisode",
    "StoreHit",
    "EpisodeStore",
    "InMemoryEpisodeStore",
    "ChromaEpisodeStore",
    "episode_metadata",
    "cosine_similarity",
]

#: Bumped when the stored metadata layout changes. Recorded in every snapshot:
#: vectors written under one layout are not comparable with another.
STORE_SCHEMA_VERSION = "episodes-v1"

#: Metadata written for every episode. These are the only fields eligibility
#: filters may reference -- keeping the list explicit is what makes a scope
#: filter reviewable.
METADATA_FIELDS = (
    "episode_id",
    "run_id",
    "role",
    "task_id",
    "task_type",
    "task_family_id",
    "language",
    "split",
    "success",
    "error_class",
    "episode_hash",
    "embedding_model",
    "embedding_dim",
    "schema_version",
)


def _scalar(value: Any) -> Any:
    """Chroma metadata accepts str/int/float/bool only; ``None`` becomes ''."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, str)):
        return value
    return getattr(value, "value", str(value))


def episode_metadata(episode: Episode) -> dict[str, Any]:
    """Flat, filterable metadata for one episode.

    The full episode is stored alongside as JSON so a hit can be hydrated back
    into a typed object; the flat fields exist for filtering.
    """
    return {
        "episode_id": _scalar(episode.episode_id),
        "run_id": _scalar(episode.run_id),
        "role": _scalar(episode.role),
        "task_id": _scalar(episode.task_id),
        "task_type": _scalar(episode.task_type),
        "task_family_id": _scalar(episode.family),
        "language": _scalar(episode.language),
        "split": _scalar(episode.split),
        "success": bool(episode.success),
        "error_class": _scalar(episode.error_class),
        "episode_hash": _scalar(episode.episode_hash),
        "embedding_model": _scalar(episode.embedding_model),
        "embedding_dim": int(episode.embedding_dim or 0),
        "schema_version": STORE_SCHEMA_VERSION,
    }


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Cosine similarity, computed without assuming either side is normalised."""
    if len(left) != len(right):
        raise StoreError(
            "vector dimensions differ", detail=f"{len(left)} vs {len(right)}"
        )
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


@dataclass(frozen=True)
class StoredEpisode:
    """An episode with the vector and document text it was indexed under."""

    episode: Episode
    document: str
    vector: list[float]


@dataclass(frozen=True)
class StoreHit:
    """One raw hit, before the retrieval policy filters or ranks it."""

    episode: Episode
    score: float
    document: str
    distance: Optional[float] = None


@runtime_checkable
class EpisodeStore(Protocol):
    """What retrieval needs from a store.

    Note what is absent: no update, no delete, no "add if newer". A corpus for
    a controlled comparison is written once and then read.
    """

    backend_name: str
    collection: str
    store_version: str

    def add(self, entries: Sequence[StoredEpisode]) -> None: ...

    def query(
        self, vector: Sequence[float], *, k: int, where: Optional[Mapping[str, Any]] = None
    ) -> list[StoreHit]: ...

    def count(self, where: Optional[Mapping[str, Any]] = None) -> int: ...

    def get(self, episode_id: str) -> Optional[Episode]: ...

    def freeze(self) -> StoreSnapshot: ...

    @property
    def is_frozen(self) -> bool: ...

    def snapshot(self) -> StoreSnapshot: ...


def _matches(metadata: Mapping[str, Any], where: Optional[Mapping[str, Any]]) -> bool:
    """Evaluate the small filter dialect shared by both stores.

    Supports equality and ``{"$in": [...]}`` / ``{"$ne": ...}``, which is all
    the eligibility scopes need. A filter this simple can be read and checked
    by eye, which matters more here than expressiveness.
    """
    if not where:
        return True
    for key, condition in where.items():
        if key == "$and":
            if not all(_matches(metadata, clause) for clause in condition):
                return False
            continue
        value = metadata.get(key)
        if isinstance(condition, Mapping):
            if "$in" in condition and value not in condition["$in"]:
                return False
            if "$nin" in condition and value in condition["$nin"]:
                return False
            if "$ne" in condition and value == condition["$ne"]:
                return False
            if "$eq" in condition and value != condition["$eq"]:
                return False
        elif value != condition:
            return False
    return True


class _BaseStore:
    """Freeze bookkeeping shared by both backends."""

    backend_name = "base"

    def __init__(
        self,
        *,
        collection: str,
        store_version: str,
        allow_writes_when_frozen: bool = False,
    ) -> None:
        self.collection = collection
        self.store_version = store_version
        self.allow_writes_when_frozen = allow_writes_when_frozen
        self._frozen = False

    @property
    def is_frozen(self) -> bool:
        return self._frozen

    def _guard_write(self) -> None:
        if self._frozen and not self.allow_writes_when_frozen:
            raise FrozenStoreError(
                self.collection,
                detail=(
                    "the corpus is frozen for evaluation; set "
                    "allow_writes_when_frozen for a deliberately online experiment"
                ),
            )

    def freeze(self) -> StoreSnapshot:
        """Close the corpus for writing and return its snapshot."""
        self._frozen = True
        return self.snapshot()

    def snapshot(self) -> StoreSnapshot:
        return snapshot_of(self)  # type: ignore[arg-type]


class InMemoryEpisodeStore(_BaseStore):
    """An exact store held in a dict. Deterministic and offline.

    Similarity is computed directly rather than approximately, so a ranking
    assertion in a test is about the retrieval policy and not about an index's
    recall.
    """

    backend_name = "memory"

    def __init__(
        self,
        *,
        collection: str = "devagent_episodes",
        store_version: str = "v1",
        allow_writes_when_frozen: bool = False,
    ) -> None:
        super().__init__(
            collection=collection,
            store_version=store_version,
            allow_writes_when_frozen=allow_writes_when_frozen,
        )
        self._entries: dict[str, StoredEpisode] = {}
        self._metadata: dict[str, dict[str, Any]] = {}

    def add(self, entries: Sequence[StoredEpisode]) -> None:
        self._guard_write()
        for entry in entries:
            episode_id = entry.episode.episode_id
            self._entries[episode_id] = entry
            self._metadata[episode_id] = episode_metadata(entry.episode)

    def query(
        self, vector: Sequence[float], *, k: int, where: Optional[Mapping[str, Any]] = None
    ) -> list[StoreHit]:
        if k <= 0:
            return []
        hits = [
            StoreHit(
                episode=entry.episode,
                score=cosine_similarity(vector, entry.vector),
                document=entry.document,
                distance=1.0 - cosine_similarity(vector, entry.vector),
            )
            for episode_id, entry in self._entries.items()
            if _matches(self._metadata[episode_id], where)
        ]
        # Ties broken by id, so the ordering is total and reproducible.
        hits.sort(key=lambda hit: (-hit.score, hit.episode.episode_id))
        return hits[:k]

    def count(self, where: Optional[Mapping[str, Any]] = None) -> int:
        return sum(
            1 for metadata in self._metadata.values() if _matches(metadata, where)
        )

    def get(self, episode_id: str) -> Optional[Episode]:
        entry = self._entries.get(episode_id)
        return entry.episode if entry else None

    def episode_ids(self) -> list[str]:
        return sorted(self._entries)


class ChromaEpisodeStore(_BaseStore):
    """Persistent episode store backed by ChromaDB.

    Configured for local use only: a ``PersistentClient`` over a directory,
    anonymised telemetry off, no server, no network. Chroma is given vectors
    that :mod:`devagent.memory.embeddings` produced; its own embedding
    functions are never used, because the embedding model must be the same
    controlled object everywhere.

    Cosine distance is requested explicitly (``hnsw:space``), so the
    ``similarity = 1 - distance`` conversion below is exact rather than a guess
    about the default.
    """

    backend_name = "chroma"

    def __init__(
        self,
        *,
        persist_directory: Optional[str] = None,
        collection: str = "devagent_episodes",
        store_version: str = "v1",
        allow_writes_when_frozen: bool = False,
    ) -> None:
        super().__init__(
            collection=collection,
            store_version=store_version,
            allow_writes_when_frozen=allow_writes_when_frozen,
        )
        self.persist_directory = persist_directory
        self._client = self._build_client(persist_directory)
        self._collection = self._client.get_or_create_collection(
            name=collection,
            metadata={"hnsw:space": "cosine", "devagent_store_version": store_version},
        )

    @staticmethod
    def _build_client(persist_directory: Optional[str]):
        try:
            import chromadb
            from chromadb.config import Settings as ChromaSettings
        except Exception as exc:  # pragma: no cover - depends on installation
            raise StoreError("chromadb is not installed", detail=str(exc)) from exc

        settings = ChromaSettings(anonymized_telemetry=False, allow_reset=False)
        if persist_directory is None:
            return chromadb.EphemeralClient(settings=settings)
        return chromadb.PersistentClient(path=persist_directory, settings=settings)

    def add(self, entries: Sequence[StoredEpisode]) -> None:
        self._guard_write()
        if not entries:
            return
        self._collection.upsert(
            ids=[entry.episode.episode_id for entry in entries],
            embeddings=[list(entry.vector) for entry in entries],
            documents=[entry.document for entry in entries],
            metadatas=[
                {
                    **episode_metadata(entry.episode),
                    "episode_json": entry.episode.model_dump_json(),
                }
                for entry in entries
            ],
        )

    def query(
        self, vector: Sequence[float], *, k: int, where: Optional[Mapping[str, Any]] = None
    ) -> list[StoreHit]:
        if k <= 0:
            return []
        available = self.count(where)
        if available == 0:
            return []
        result = self._collection.query(
            query_embeddings=[list(vector)],
            n_results=min(k, available),
            where=dict(where) if where else None,
            include=["metadatas", "documents", "distances"],
        )
        hits: list[StoreHit] = []
        metadatas = (result.get("metadatas") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        for metadata, document, distance in zip(metadatas, documents, distances):
            episode = self._hydrate(metadata)
            hits.append(
                StoreHit(
                    episode=episode,
                    score=1.0 - float(distance),
                    document=document or "",
                    distance=float(distance),
                )
            )
        hits.sort(key=lambda hit: (-hit.score, hit.episode.episode_id))
        return hits

    def count(self, where: Optional[Mapping[str, Any]] = None) -> int:
        if not where:
            return int(self._collection.count())
        found = self._collection.get(where=dict(where), include=[])
        return len(found.get("ids") or [])

    def get(self, episode_id: str) -> Optional[Episode]:
        found = self._collection.get(ids=[episode_id], include=["metadatas"])
        metadatas = found.get("metadatas") or []
        if not metadatas:
            return None
        return self._hydrate(metadatas[0])

    def episode_ids(self) -> list[str]:
        return sorted(self._collection.get(include=[]).get("ids") or [])

    @staticmethod
    def _hydrate(metadata: Mapping[str, Any]) -> Episode:
        payload = metadata.get("episode_json")
        if not payload:
            raise StoreError(
                "stored episode is missing its payload",
                detail=str(metadata.get("episode_id")),
            )
        return Episode.model_validate_json(payload)
