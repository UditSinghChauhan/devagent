"""Secret scrubbing for anything that reaches a log or a stored record.

Provider error messages sometimes echo back request details, and a stack trace
may carry a header. Rather than trusting each call site to remember, every
string the gateway logs passes through :func:`redact` first.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

from devagent.config import REDACTED

__all__ = ["redact", "SecretRedactor"]

#: Credential shapes worth catching even when the value was never configured
#: locally -- e.g. a key echoed inside a provider's error body.
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)\b(?:bearer|x-api-key|authorization)\b\s*[:=]\s*\S+"),
)

#: Below this length a "secret" is too generic to blanket-replace without
#: mangling unrelated text.
_MIN_LITERAL_SECRET_LENGTH = 6


def redact(text: Optional[str], secrets: Iterable[str] = ()) -> Optional[str]:
    """Return ``text`` with known and well-known-shaped credentials masked.

    Args:
        text: The string to scrub. ``None`` passes through unchanged.
        secrets: Literal secret values (from configuration) to remove.
    """
    if not text:
        return text

    scrubbed = text
    for secret in secrets:
        if secret and len(secret) >= _MIN_LITERAL_SECRET_LENGTH:
            scrubbed = scrubbed.replace(secret, REDACTED)
    for pattern in _SECRET_PATTERNS:
        scrubbed = pattern.sub(REDACTED, scrubbed)
    return scrubbed


class SecretRedactor:
    """A :func:`redact` bound to one configuration's secrets."""

    __slots__ = ("_secrets",)

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._secrets = tuple(s for s in secrets if s)

    def __call__(self, text: Optional[str]) -> Optional[str]:
        return redact(text, self._secrets)

    @property
    def secrets(self) -> tuple[str, ...]:
        return self._secrets
