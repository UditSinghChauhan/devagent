"""The frozen-store protocol.

The corpus every evaluated item retrieves from must be the *same* corpus, or
the items are not comparable with each other and the conditions are not
comparable at all. The protocol is five steps:

1. build warm-up episodes;
2. index them;
3. **freeze** the store and take a :class:`StoreSnapshot`;
4. evaluate held-out items against the frozen store;
5. record the snapshot's version on every retrieval.

Step 5 is what makes the rest checkable after the fact. A snapshot fingerprints
the episode ids it contains, so two runs claiming the same store version can be
shown to have used the same corpus rather than merely asserted to.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Optional

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from devagent.utils.hashing import combined_hash

if TYPE_CHECKING:  # pragma: no cover - typing only
    from devagent.memory.store import EpisodeStore

__all__ = ["StoreSnapshot", "snapshot_of"]


class StoreSnapshot(BaseModel):
    """An identity for a corpus at a moment: what it holds, and under what rules."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    collection: str
    store_backend: str
    store_version: str
    schema_version: str
    episode_count: NonNegativeInt
    episode_ids_hash: str = Field(
        description=(
            "Fingerprint over the sorted episode ids. Two stores with the same "
            "version and a different fingerprint are not the same corpus."
        )
    )
    frozen: bool = False
    frozen_at: Optional[datetime] = None
    persist_directory: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def identity(self) -> str:
        """Short label for logs: version plus fingerprint."""
        return f"{self.store_version}@{self.episode_ids_hash[7:19]}"

    def describes_same_corpus(self, other: "StoreSnapshot") -> bool:
        return (
            self.collection == other.collection
            and self.store_version == other.store_version
            and self.schema_version == other.schema_version
            and self.episode_ids_hash == other.episode_ids_hash
        )


def snapshot_of(store: "EpisodeStore") -> StoreSnapshot:
    """Fingerprint ``store`` as it stands now."""
    from devagent.memory.store import STORE_SCHEMA_VERSION

    ids = list(store.episode_ids())  # type: ignore[attr-defined]
    return StoreSnapshot(
        collection=store.collection,
        store_backend=store.backend_name,
        store_version=store.store_version,
        schema_version=STORE_SCHEMA_VERSION,
        episode_count=len(ids),
        episode_ids_hash=combined_hash(sorted(ids)),
        frozen=store.is_frozen,
        frozen_at=datetime.now(timezone.utc) if store.is_frozen else None,
        persist_directory=getattr(store, "persist_directory", None),
    )
