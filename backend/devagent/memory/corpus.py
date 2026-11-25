"""Building the retrieval corpus, and keeping evaluation items out of it.

The contamination this guards against is easy to create by accident: run the
whole task set, record every attempt as an episode, then evaluate on the same
set. Retrieval then returns the item's own recorded attempt, and the measured
effect of "memory" is the effect of having already been given the answer.

So the corpus is built in two explicit halves. Warm-up episodes are indexed;
evaluation items are held out and may contribute nothing until after they have
been evaluated. :class:`MemoryCorpus` refuses to index an episode whose task is
in the held-out set -- :class:`~devagent.memory.errors.HoldoutViolationError`,
not a warning -- and the freeze happens before the first evaluation query.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from devagent.logging_setup import StructuredLogger, get_logger
from devagent.memory.embeddings import Embedder
from devagent.memory.episodes import episode_document
from devagent.memory.errors import HoldoutViolationError
from devagent.memory.snapshot import StoreSnapshot
from devagent.memory.store import EpisodeStore, StoredEpisode
from devagent.schemas import Episode, EpisodeSplit

__all__ = ["MemoryCorpus", "index_episodes"]


def index_episodes(
    store: EpisodeStore, embedder: Embedder, episodes: Sequence[Episode]
) -> list[StoredEpisode]:
    """Embed and write ``episodes``, stamping each with the model that did it.

    The embedding identity is written onto the episode itself as well as into
    the store metadata, so an episode that leaves the store still says which
    model's vector space it belonged to.
    """
    if not episodes:
        return []
    documents = [episode_document(episode) for episode in episodes]
    vectors = embedder.embed_documents(documents)
    info = embedder.info
    entries = [
        StoredEpisode(
            episode=episode.model_copy(
                update={
                    "embedding_model": info.model,
                    "embedding_dim": info.dimension,
                    "embedding_version": info.version,
                }
            ),
            document=document,
            vector=vector,
        )
        for episode, document, vector in zip(episodes, documents, vectors)
    ]
    store.add(entries)
    return entries


@dataclass
class MemoryCorpus:
    """The warm-up corpus for one experiment, and the protocol around it.

    Args:
        store: The store to fill. Frozen by :meth:`freeze`, not by anything
            else.
        embedder: The one embedding model for the whole experiment.
        held_out_task_ids: Tasks that will be evaluated. No episode about any
            of them may be indexed.
    """

    store: EpisodeStore
    embedder: Embedder
    held_out_task_ids: set[str] = field(default_factory=set)
    logger: Optional[StructuredLogger] = None
    _indexed: list[str] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        self.held_out_task_ids = set(self.held_out_task_ids)
        self.log = self.logger or get_logger("devagent.memory.corpus")

    # ---- protocol steps --------------------------------------------------
    def hold_out(self, task_ids: Iterable[str]) -> None:
        """Declare tasks as evaluation items before any indexing happens."""
        self.held_out_task_ids.update(task_ids)

    def add(self, episodes: Sequence[Episode]) -> list[StoredEpisode]:
        """Index warm-up episodes.

        Raises:
            HoldoutViolationError: An episode belongs to a held-out task, or is
                marked as an evaluation-time episode. Both would contaminate
                every later retrieval.
        """
        offenders = {
            episode.task_id
            for episode in episodes
            if episode.task_id in self.held_out_task_ids
        }
        if offenders:
            raise HoldoutViolationError(sorted(offenders))
        evaluation_split = [
            episode.episode_id
            for episode in episodes
            if episode.split is not EpisodeSplit.WARMUP
        ]
        if evaluation_split:
            raise HoldoutViolationError(evaluation_split)

        entries = index_episodes(self.store, self.embedder, episodes)
        self._indexed.extend(entry.episode.episode_id for entry in entries)
        self.log.info(
            "memory.corpus.indexed",
            added=len(entries),
            total=len(self._indexed),
            held_out=len(self.held_out_task_ids),
            embedding_model=self.embedder.info.model,
        )
        return entries

    def freeze(self) -> StoreSnapshot:
        """Close the corpus. Everything evaluated afterwards sees this corpus."""
        snapshot = self.store.freeze()
        self.log.info(
            "memory.corpus.frozen",
            collection=snapshot.collection,
            store_version=snapshot.store_version,
            episodes=snapshot.episode_count,
            identity=snapshot.identity,
        )
        return snapshot

    # ---- introspection ---------------------------------------------------
    @property
    def indexed_episode_ids(self) -> list[str]:
        return list(self._indexed)

    @property
    def is_frozen(self) -> bool:
        return self.store.is_frozen

    def assert_holdout_clean(self) -> None:
        """Verify no held-out task has an episode in the store.

        Cheap enough to call before every experiment, and it checks the store
        itself rather than this object's bookkeeping -- a store handed in
        already populated is exactly the case worth catching.
        """
        offenders = [
            task_id
            for task_id in sorted(self.held_out_task_ids)
            if self.store.count({"task_id": task_id}) > 0
        ]
        if offenders:
            raise HoldoutViolationError(offenders)
