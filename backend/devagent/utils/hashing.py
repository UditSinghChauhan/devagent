"""Content hashing for artifact identity.

Hashes exist so that a run artifact can be named, deduplicated and matched
back to the exact bytes that produced a result. They are **identity and
reproducibility** aids, not a security control: nothing in DevAgent trusts a
hash to prove that content was not tampered with.

The digest is SHA-256 over the UTF-8 encoding of the *verbatim* text. Nothing
is stripped, normalised or re-indented first -- two sources that differ only in
trailing whitespace are genuinely different programs to an interpreter, and
collapsing them would make an execution result unattributable.
"""

from __future__ import annotations

import hashlib
from typing import Iterable

__all__ = ["HASH_ALGORITHM", "HASH_PREFIX_LENGTH", "content_hash", "combined_hash", "short_hash"]

#: Named once so a stored hash can always be interpreted later.
HASH_ALGORITHM = "sha256"

#: Length of the truncated form used inside human-facing identifiers.
HASH_PREFIX_LENGTH = 12


def content_hash(text: str) -> str:
    """Return ``"sha256:<hex>"`` for ``text``.

    The algorithm is part of the value so that a persisted hash stays readable
    if the default ever changes.
    """
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"{HASH_ALGORITHM}:{digest}"


def combined_hash(parts: Iterable[str]) -> str:
    """Hash an ordered collection of strings.

    Each part is length-prefixed before being folded in, so ``["ab", "c"]`` and
    ``["a", "bc"]`` cannot collide -- which matters when the parts are file
    names and file bodies of a test suite.
    """
    hasher = hashlib.sha256()
    for part in parts:
        encoded = part.encode("utf-8")
        hasher.update(str(len(encoded)).encode("ascii"))
        hasher.update(b"\0")
        hasher.update(encoded)
        hasher.update(b"\0")
    return f"{HASH_ALGORITHM}:{hasher.hexdigest()}"


def short_hash(value: str, length: int = HASH_PREFIX_LENGTH) -> str:
    """The hex portion of ``value``, truncated -- for use inside readable ids."""
    hex_part = value.split(":", 1)[-1]
    return hex_part[:length]
