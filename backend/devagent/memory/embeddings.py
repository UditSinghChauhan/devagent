"""Embedding models, behind one abstraction.

The study fixes the embedding model across every retrieval condition, so this
module's job is less "compute vectors" than "make the model an auditable,
recorded fact". Every embedder reports an :class:`EmbeddingInfo`, that info is
written onto every retrieval record, and a pinned backend that is unavailable
raises instead of silently substituting another.

Two implementations:

* :class:`MiniLMEmbedder` -- the planned model, ``all-MiniLM-L6-v2`` (384
  dimensions), computed **locally**. No embedding API is called. It uses
  sentence-transformers when installed and otherwise ChromaDB's bundled ONNX
  build of the same model, which is the lighter dependency.
* :class:`HashingEmbedder` -- a deterministic, dependency-free feature-hashing
  embedder. It is what the offline test suite uses, because the MiniLM weights
  have to be fetched once before they are on disk and no test may require the
  network. It is *not* a semantic model, and an experiment that reports results
  computed with it is reporting lexical overlap; the resolved model name is
  recorded on every retrieval record precisely so that cannot pass unnoticed.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Optional, Protocol, Sequence, runtime_checkable

from devagent.memory.errors import EmbeddingBackendUnavailableError, EmbeddingError

__all__ = [
    "EmbeddingInfo",
    "Embedder",
    "MiniLMEmbedder",
    "HashingEmbedder",
    "resolve_embedder",
    "MINILM_MODEL_NAME",
    "MINILM_DIMENSION",
    "HASHING_MODEL_NAME",
    "BACKENDS",
]

#: The planned model. Fixed for the whole study.
MINILM_MODEL_NAME = "all-MiniLM-L6-v2"
MINILM_DIMENSION = 384

#: The offline stand-in. Named, not disguised.
HASHING_MODEL_NAME = "devagent-hashing-v1"

#: Accepted values for ``MemoryConfig.embedding_backend``.
BACKENDS = ("auto", "minilm", "hashing")

_TOKEN_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")


@dataclass(frozen=True)
class EmbeddingInfo:
    """Identity of the model that produced a vector.

    Recorded on episodes and on retrieval records. ``version`` captures what
    the model name does not: which implementation computed it.
    """

    model: str
    dimension: int
    backend: str
    version: str
    normalized: bool = True

    def as_metadata(self) -> dict[str, object]:
        return {
            "embedding_model": self.model,
            "embedding_dim": self.dimension,
            "embedding_backend": self.backend,
            "embedding_version": self.version,
        }


@runtime_checkable
class Embedder(Protocol):
    """What retrieval needs from an embedding model, and nothing more."""

    @property
    def info(self) -> EmbeddingInfo:
        """Identity of the model, for the record."""

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Vectors for stored episodes."""

    def embed_query(self, text: str) -> list[float]:
        """Vector for a query.

        Kept separate from :meth:`embed_documents` because some models use
        different prefixes for the two; for the models here it is the same
        computation, and the separation is contract, not behaviour.
        """


def _normalise(vector: list[float]) -> list[float]:
    """Scale to unit length, so a dot product is a cosine similarity."""
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        return vector
    return [value / norm for value in vector]


class HashingEmbedder:
    """Deterministic feature-hashing embedder. Offline, no model download.

    Words and character 4-grams are hashed with BLAKE2b into a fixed-width
    vector; the hash is cryptographic rather than Python's ``hash``, whose seed
    varies per process and would make vectors irreproducible across runs.

    Similarity is lexical overlap. That is enough to exercise ranking,
    thresholds, abstention and scope filtering deterministically, which is what
    the test suite needs from it.
    """

    def __init__(self, dimension: int = MINILM_DIMENSION) -> None:
        if dimension <= 0:
            raise EmbeddingError("embedding dimension must be positive")
        self._dimension = dimension
        self._info = EmbeddingInfo(
            model=HASHING_MODEL_NAME,
            dimension=dimension,
            backend="hashing",
            version="blake2b-word+char4",
            normalized=True,
        )

    @property
    def info(self) -> EmbeddingInfo:
        return self._info

    def _features(self, text: str) -> list[str]:
        lowered = text.lower()
        tokens = _TOKEN_PATTERN.findall(lowered)
        features = list(tokens)
        # Character n-grams give partial credit for shared identifiers, so two
        # episodes about `total_above` are closer than two unrelated ones.
        collapsed = " ".join(tokens)
        features.extend(collapsed[i : i + 4] for i in range(max(0, len(collapsed) - 3)))
        return features

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self._dimension
        for feature in self._features(text):
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            value = int.from_bytes(digest, "big")
            index = value % self._dimension
            sign = 1.0 if (value >> 63) & 1 else -1.0
            vector[index] += sign
        return _normalise(vector)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class MiniLMEmbedder:
    """``all-MiniLM-L6-v2``, computed locally.

    Resolution order, decided once at construction and then fixed:

    1. ``sentence_transformers`` if installed;
    2. ChromaDB's bundled ONNX build of the same model.

    Both produce 384-dimensional vectors from the same weights. Neither calls
    an embedding service. The weights are fetched once, on first use, and
    cached on disk -- so the *first* construction on a clean machine needs
    network access even though inference never does. That is why the test
    suite uses :class:`HashingEmbedder` instead.
    """

    def __init__(self, *, prefer: str = "auto") -> None:
        self._backend, self._encode, version = self._resolve(prefer)
        self._info = EmbeddingInfo(
            model=MINILM_MODEL_NAME,
            dimension=MINILM_DIMENSION,
            backend=self._backend,
            version=version,
            normalized=True,
        )

    @staticmethod
    def _resolve(prefer: str):
        errors: list[str] = []
        if prefer in ("auto", "sentence-transformers"):
            try:
                from sentence_transformers import SentenceTransformer  # type: ignore

                model = SentenceTransformer(MINILM_MODEL_NAME)

                def encode(texts: Sequence[str]) -> list[list[float]]:
                    return [
                        [float(value) for value in row]
                        for row in model.encode(list(texts), normalize_embeddings=True)
                    ]

                import sentence_transformers  # type: ignore

                return (
                    "sentence-transformers",
                    encode,
                    f"sentence-transformers-{sentence_transformers.__version__}",
                )
            except Exception as exc:  # pragma: no cover - depends on installation
                errors.append(f"sentence-transformers: {exc}")

        if prefer in ("auto", "chroma-onnx"):
            try:
                from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

                function = ONNXMiniLM_L6_V2()

                def encode(texts: Sequence[str]) -> list[list[float]]:
                    return [
                        _normalise([float(value) for value in row])
                        for row in function(list(texts))
                    ]

                import onnxruntime  # type: ignore

                return "chroma-onnx", encode, f"onnxruntime-{onnxruntime.__version__}"
            except Exception as exc:  # pragma: no cover - depends on installation
                errors.append(f"chroma-onnx: {exc}")

        raise EmbeddingBackendUnavailableError("minilm", detail="; ".join(errors))

    @property
    def info(self) -> EmbeddingInfo:
        return self._info

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._encode(list(texts))
        for vector in vectors:
            if len(vector) != MINILM_DIMENSION:
                raise EmbeddingError(
                    "unexpected embedding dimension",
                    detail=f"got {len(vector)}, expected {MINILM_DIMENSION}",
                )
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def resolve_embedder(backend: str, *, dimension: Optional[int] = None) -> Embedder:
    """Build the embedder named by ``backend``.

    ``minilm`` and ``hashing`` are pins: an unavailable pinned backend raises.
    ``auto`` prefers MiniLM and falls back to hashing, which is a convenience
    for local exploration -- the resolved model lands on every retrieval record,
    so a fallback is visible in the data rather than assumed away.
    """
    if backend not in BACKENDS:
        raise EmbeddingError(
            "unknown embedding backend", detail=f"{backend!r} not in {BACKENDS}"
        )
    if backend == "hashing":
        return HashingEmbedder(dimension or MINILM_DIMENSION)
    if backend == "minilm":
        return MiniLMEmbedder()
    try:
        return MiniLMEmbedder()
    except EmbeddingBackendUnavailableError:
        return HashingEmbedder(dimension or MINILM_DIMENSION)
