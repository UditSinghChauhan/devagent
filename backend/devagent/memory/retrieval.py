"""One retrieval implementation, four eligibility scopes.

This module is where the experimental design is enforced rather than merely
described. There is a single :class:`MemoryRetriever`; the scope changes which
episodes are *eligible*, and touches nothing else:

===================  ==========================================================
Fixed for all scopes  embedding model, query construction, ``k``, similarity
                      metric, threshold, ordering, abstention rule, context
                      formatting
Varies                the metadata filter on ``role``
===================  ==========================================================

There is no reranking, no LLM-based relevance rewriting, no adaptive ``k`` and
no adaptive threshold -- each of those would make "scope" a bundle of changes
rather than one, and the secondary research question (which source roles help
which target tasks) would have nothing clean to attribute an effect to.

The filter is applied twice: once as a store-side ``where`` clause, and once as
an assertion over what came back. The second is not redundant. It is the check
that the manipulated variable actually held, and it raises rather than warns.
"""

from __future__ import annotations

import time
from typing import Any, Optional, Sequence

from devagent.logging_setup import StructuredLogger, get_logger
from devagent.memory.embeddings import Embedder
from devagent.memory.errors import ScopeViolationError, StoreError
from devagent.memory.store import EpisodeStore, StoreHit
from devagent.schemas import (
    AgentRole,
    EpisodeSplit,
    MemoryConfig,
    RetrievalMatch,
    RetrievalResult,
    RetrievalScope,
    TaskType,
)

__all__ = [
    "eligible_roles",
    "scope_filter",
    "build_query",
    "MemoryRetriever",
]


def eligible_roles(scope: RetrievalScope, role: AgentRole) -> tuple[AgentRole, ...]:
    """Which roles' episodes ``scope`` admits for a request from ``role``.

    This function is the whole of the manipulated variable. It is deliberately
    total and side-effect free, so a test can enumerate it exhaustively.
    """
    if scope is RetrievalScope.NONE:
        return ()
    if scope is RetrievalScope.OWN_ROLE:
        return (role,)
    if scope is RetrievalScope.ALL_ROLES:
        return tuple(AgentRole)
    if scope is RetrievalScope.OTHER_ROLES:
        return tuple(member for member in AgentRole if member is not role)
    raise ValueError(f"unhandled retrieval scope: {scope!r}")


def scope_filter(
    scope: RetrievalScope,
    role: AgentRole,
    *,
    split: Optional[EpisodeSplit] = EpisodeSplit.WARMUP,
    exclude_task_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """The store-side metadata filter for one scope.

    ``split`` and ``exclude_task_ids`` are *not* part of the manipulated
    variable: they are applied identically under every scope, and they exist to
    keep an item from retrieving an episode about itself.
    """
    clauses: list[dict[str, Any]] = [
        {"role": {"$in": [member.value for member in eligible_roles(scope, role)]}}
    ]
    if split is not None:
        clauses.append({"split": split.value})
    if exclude_task_ids:
        clauses.append({"task_id": {"$nin": list(exclude_task_ids)}})
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def build_query(
    *,
    role: AgentRole,
    task_type: Optional[TaskType],
    title: str,
    statement: str,
    language: str = "python",
    error_class: Optional[str] = None,
    max_chars: int = 1_000,
) -> str:
    """Compose the retrieval query. One layout, every scope, every role.

    The query mirrors the layout of a stored episode's document, because a
    query written in one vocabulary against documents written in another
    measures the mismatch rather than the memory.
    """
    lines = [
        f"role: {role.value}",
        f"task_type: {task_type.value if task_type else 'unknown'}",
        f"language: {language}",
        f"task: {title}. {' '.join(statement.split())}",
    ]
    if error_class:
        lines.append(f"error_class: {error_class}")
    text = "\n".join(lines)
    return text if len(text) <= max_chars else text[: max_chars - 1] + "…"


class MemoryRetriever:
    """Retrieves episodes under a fixed policy.

    Args:
        store: Where episodes live. Never queried by an agent.
        embedder: The embedding model, fixed for the whole experiment.
        config: The resolved :class:`~devagent.schemas.MemoryConfig`; its
            ``scope`` is the default, and a per-call ``scope`` override is
            permitted so one retriever can serve several conditions against the
            *same* store and embedder -- which is the point.
    """

    def __init__(
        self,
        store: EpisodeStore,
        embedder: Embedder,
        config: MemoryConfig,
        *,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.config = config
        self.log = logger or get_logger("devagent.memory.retrieval")

    def retrieve(
        self,
        query: str,
        *,
        role: AgentRole,
        scope: Optional[RetrievalScope] = None,
        task_id: Optional[str] = None,
        task_family_id: Optional[str] = None,
        split: Optional[EpisodeSplit] = EpisodeSplit.WARMUP,
        exclude_task_ids: Sequence[str] = (),
    ) -> RetrievalResult:
        """Run one retrieval and return the full record of it.

        Under :attr:`RetrievalScope.NONE` nothing is embedded and the store is
        not touched at all -- the baseline must not be a filtered query that
        happens to return nothing, or it would share the query's failure modes.

        Raises:
            ScopeViolationError: The store returned an episode the scope
                excludes. The manipulated variable did not hold, so the run
                stops.
        """
        active_scope = scope or self.config.scope
        started = time.perf_counter()
        if not active_scope.retrieves:
            return self._empty_result(query, active_scope, role, task_id, task_family_id, started)

        if self.config.require_frozen_store and not self.store.is_frozen:
            raise StoreError(
                "retrieval requires a frozen store",
                detail=(
                    f"{self.store.collection!r} is still open for writes; freeze it "
                    "before evaluating, or set require_frozen_store=False"
                ),
            )

        where = scope_filter(
            active_scope, role, split=split, exclude_task_ids=exclude_task_ids
        )
        candidate_count = self.store.count(where)
        vector = self.embedder.embed_query(query)
        hits = self.store.query(vector, k=self.config.top_k, where=where)
        self._assert_scope_held(hits, active_scope, role)
        matches = self._rank(hits)
        latency_ms = (time.perf_counter() - started) * 1000.0

        result = RetrievalResult(
            query=query,
            matches=matches,
            scope=active_scope,
            top_k=self.config.top_k,
            similarity_threshold=self.config.similarity_threshold,
            similarity_metric=self.config.similarity_metric,
            role=role,
            query_task_id=task_id,
            query_task_family_id=task_family_id,
            candidate_count=candidate_count,
            latency_ms=latency_ms,
            embedding_model=self.embedder.info.model,
            embedding_dim=self.embedder.info.dimension,
            store_backend=self.store.backend_name,
            store_version=self.store.store_version,
            collection=self.store.collection,
            store_frozen=self.store.is_frozen,
            metadata={
                "embedding_backend": self.embedder.info.backend,
                "embedding_version": self.embedder.info.version,
                "eligible_roles": [
                    member.value for member in eligible_roles(active_scope, role)
                ],
            },
        )
        self.log.info(
            "memory.retrieval",
            scope=active_scope.value,
            condition=active_scope.label,
            role=role.value,
            candidates=candidate_count,
            returned=result.returned_count,
            abstained=result.abstained,
            top_score=result.top_score,
            family_matches=result.family_match_count,
            latency_ms=round(latency_ms, 3),
            store_version=self.store.store_version,
        )
        return result

    # ---- internals -------------------------------------------------------
    def _rank(self, hits: Sequence[StoreHit]) -> list[RetrievalMatch]:
        """Threshold, then order, then cut to ``k``. In that order, always.

        Thresholding before ranking matters for the abstention rate: a policy
        that fills ``k`` slots regardless of similarity has no abstention, and
        abstention is one of the measured behaviours.
        """
        kept = [hit for hit in hits if hit.score >= self.config.similarity_threshold]
        kept = sorted(kept, key=lambda hit: (-hit.score, hit.episode.episode_id))
        return [
            RetrievalMatch(
                episode_id=hit.episode.episode_id,
                score=hit.score,
                rank=index,
                distance=hit.distance,
                role=hit.episode.role,
                task_id=hit.episode.task_id,
                task_type=hit.episode.task_type,
                task_family_id=hit.episode.family,
                split=hit.episode.split,
                success=hit.episode.success,
                episode=hit.episode,
                snippet=hit.document,
            )
            for index, hit in enumerate(kept[: self.config.top_k], start=1)
        ]

    def _assert_scope_held(
        self, hits: Sequence[StoreHit], scope: RetrievalScope, role: AgentRole
    ) -> None:
        allowed = set(eligible_roles(scope, role))
        offenders = [
            f"{hit.episode.episode_id}({hit.episode.role.value})"
            for hit in hits
            if hit.episode.role not in allowed
        ]
        if offenders:
            raise ScopeViolationError(scope.value, role.value, offenders)

    def _empty_result(
        self,
        query: str,
        scope: RetrievalScope,
        role: AgentRole,
        task_id: Optional[str],
        task_family_id: Optional[str],
        started: float,
    ) -> RetrievalResult:
        """The S0 record: retrieval did not happen, and says so."""
        return RetrievalResult(
            query=query,
            matches=[],
            scope=scope,
            top_k=self.config.top_k,
            similarity_threshold=self.config.similarity_threshold,
            similarity_metric=self.config.similarity_metric,
            role=role,
            query_task_id=task_id,
            query_task_family_id=task_family_id,
            candidate_count=0,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            embedding_model=None,
            embedding_dim=None,
            store_backend=self.store.backend_name,
            store_version=self.store.store_version,
            collection=self.store.collection,
            store_frozen=self.store.is_frozen,
            metadata={"retrieval_performed": False, "eligible_roles": []},
        )
