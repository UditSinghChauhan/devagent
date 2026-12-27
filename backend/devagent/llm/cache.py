"""Deterministic response cache for LLM calls.

Purpose is reproducibility as much as cost: re-running an experiment over an
unchanged configuration should not re-bill, and should return byte-identical
completions.

The cache key is a SHA-256 over a canonical JSON encoding of **every** request
field that can change the output. The rule this enforces is the one that makes
a cache safe to use in an experiment: a response generated under one model or
sampling configuration must never be served for another. Adding a new
output-affecting request field therefore means adding it to
:data:`CACHE_KEY_FIELDS` -- and bumping :data:`CACHE_SCHEMA_VERSION`, which is
folded into the key so old entries are ignored rather than mis-served.

Storage is a process-local dict plus optional JSON files under the configured
cache directory. No external service.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

from devagent.schemas import LLMRequest, LLMResponse

__all__ = [
    "CACHE_KEY_FIELDS",
    "CONVERSATION_KEY_FIELDS",
    "CACHE_SCHEMA_VERSION",
    "SCOPED_KEYING",
    "CacheScope",
    "cache_key_payload",
    "compute_cache_key",
    "scoped_cache_key",
    "ResponseCache",
    "NullCache",
]

#: The name of the campaign-scoped keying, recorded on every campaign record
#: that used it (DECISIONS, 2026-12-18, "Cache keying").
SCOPED_KEYING = "campaign-occurrence-v1"

#: Bump when the key derivation or the stored record shape changes, so that
#: entries written by an older version are never served to a newer one.
CACHE_SCHEMA_VERSION = 1

#: Request fields that can change the model output. Anything here is part of
#: the key; anything absent (request_id, run_id, timestamps) deliberately is
#: not, so that two runs of the same experiment share cache entries.
CACHE_KEY_FIELDS: tuple[str, ...] = (
    "provider",
    "model_name",
    "model_snapshot",
    "system",
    "prompt",
    "temperature",
    "max_tokens",
    "stop_sequences",
)

#: Output-affecting fields of a tool-using or multi-turn request. Added to the
#: key only when non-empty, so every key for a plain single-turn request is
#: byte-identical to the one an older version computed and the existing cache
#: stays valid. A prior model turn enters the key with its raw provider parts,
#: signatures included, so a conversation that diverged anywhere misses.
CONVERSATION_KEY_FIELDS: tuple[str, ...] = ("tools", "history")

#: Output-affecting settings added to the key only when set, for the same
#: reason: a request without one keeps the key it always had.
OPTIONAL_KEY_FIELDS: tuple[str, ...] = ("thinking_level",)


def cache_key_payload(request: LLMRequest) -> dict[str, Any]:
    """The exact dictionary the cache key is derived from.

    Exposed so tests (and a curious researcher) can see what is and is not
    considered output-affecting, instead of inferring it from a hash.

    The model identity (``provider``, ``model_name``, ``model_snapshot``) is
    always part of the key, so a result from one model can never be served for
    another -- in particular, never across the evaluation and development
    models.
    """
    payload: dict[str, Any] = {"_v": CACHE_SCHEMA_VERSION}
    for field in CACHE_KEY_FIELDS:
        value = getattr(request, field)
        payload[field] = list(value) if isinstance(value, (list, tuple)) else value
    for field in CONVERSATION_KEY_FIELDS:
        items = getattr(request, field)
        if items:
            payload[field] = [item.model_dump(mode="json") for item in items]
    for field in OPTIONAL_KEY_FIELDS:
        value = getattr(request, field)
        if value is not None:
            payload[field] = value
    return payload


def compute_cache_key(request: LLMRequest) -> str:
    """Return the deterministic cache key for ``request``.

    ``sort_keys`` and a fixed separator make the encoding stable across
    processes and Python versions, so a key computed today matches one computed
    by a rerun months later.
    """
    encoded = json.dumps(
        cache_key_payload(request),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def scoped_cache_key(scope: str, request_key: str, occurrence: int) -> str:
    """The key of the ``occurrence``-th answer (from 1) to ``request_key`` within ``scope``."""
    encoded = json.dumps(
        {"_keying": SCOPED_KEYING, "scope": scope, "request": request_key, "n": occurrence},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class CacheScope:
    """Campaign-scoped keying for one attempt (DECISIONS, 2026-12-18, "Cache keying").

    The key of a request is ``(campaign_id, request hash, occurrence)``, where
    the occurrence counts the earlier *answered* requests with the same hash
    in this attempt. So:

    - a repeated identical request within an attempt is a fresh sample;
    - a later attempt of the same campaign (an infrastructure re-run, a
      replay) starts counting again and is answered from the cache wherever
      it repeats an earlier attempt;
    - a new campaign never reads another campaign's entries.

    A request that fails (a quota pause, a provider error) is not counted, so
    retrying it later keeps its key. ``counts`` is saved with each checkpoint
    so a resumed attempt continues the numbering.
    """

    def __init__(self, campaign_id: str, counts: Optional[dict[str, int]] = None):
        if not campaign_id:
            raise ValueError("a cache scope needs a campaign id")
        self.campaign_id = campaign_id
        self.counts: dict[str, int] = dict(counts or {})

    def key_for(self, request_key: str) -> tuple[str, int]:
        """The key this request is looked up and stored under, and its occurrence."""
        occurrence = self.counts.get(request_key, 0) + 1
        return scoped_cache_key(self.campaign_id, request_key, occurrence), occurrence

    def answered(self, request_key: str, occurrence: int) -> None:
        self.counts[request_key] = max(self.counts.get(request_key, 0), occurrence)


class ResponseCache:
    """In-memory cache with optional JSON-file persistence.

    Args:
        directory: Where to persist entries. ``None`` keeps the cache in
            memory only (the default for tests).
        enabled: When False every operation is a no-op, which keeps call sites
            free of ``if cache_enabled`` branching.
    """

    def __init__(self, directory: Optional[Path] = None, *, enabled: bool = True) -> None:
        self.directory = Path(directory) if directory is not None else None
        self.enabled = enabled
        self._memory: dict[str, LLMResponse] = {}
        self.hits = 0
        self.misses = 0

    # ---- lookup ----------------------------------------------------------
    def get(self, key: str) -> Optional[LLMResponse]:
        """Return the cached response for ``key``, or None on a miss."""
        if not self.enabled:
            self.misses += 1
            return None

        cached = self._memory.get(key)
        if cached is None:
            cached = self._read_from_disk(key)
            if cached is not None:
                self._memory[key] = cached

        if cached is None:
            self.misses += 1
            return None

        self.hits += 1
        # `cached=True` marks the copy handed to the caller; the stored entry
        # keeps the original flag so a re-persist does not compound it.
        return cached.model_copy(update={"cached": True})

    def set(self, key: str, response: LLMResponse) -> None:
        """Store ``response`` under ``key``."""
        if not self.enabled:
            return
        entry = response.model_copy(update={"cached": False})
        self._memory[key] = entry
        self._write_to_disk(key, entry)

    def clear(self) -> None:
        """Drop every entry, in memory and on disk."""
        self._memory.clear()
        if self.directory is not None and self.directory.is_dir():
            for path in self.directory.glob("*.json"):
                path.unlink(missing_ok=True)

    def reset_stats(self) -> None:
        self.hits = 0
        self.misses = 0

    def __len__(self) -> int:
        return len(self._memory)

    # ---- persistence -----------------------------------------------------
    def _path_for(self, key: str) -> Optional[Path]:
        if self.directory is None:
            return None
        return self.directory / f"{key}.json"

    def _read_from_disk(self, key: str) -> Optional[LLMResponse]:
        path = self._path_for(key)
        if path is None or not path.is_file():
            return None
        try:
            return LLMResponse.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # A corrupt or stale-schema entry is a miss, never a crash: the
            # cache is an optimisation and must not be able to fail a run.
            return None

    def _write_to_disk(self, key: str, response: LLMResponse) -> None:
        path = self._path_for(key)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Write-then-rename so a crash mid-write cannot leave a torn file
            # that a later run would read back as a valid response.
            fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(response.model_dump_json())
                os.replace(tmp_name, path)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise
        except OSError:
            # An unwritable cache directory must not break the call.
            return


class NullCache(ResponseCache):
    """A cache that never stores anything. Used when caching is disabled."""

    def __init__(self) -> None:
        super().__init__(directory=None, enabled=False)
