"""Identifier helpers.

Run identifiers are the primary correlation key across the platform: they name
the on-disk run directory (``runs/<run_id>/``), they are stamped onto every
structured log record, and later milestones will use them to group episodes.

They are therefore required to be:

* unique          -- collisions would silently merge two unrelated runs
* sortable        -- lexicographic order must equal chronological order
* filesystem-safe -- usable verbatim as a directory name on Linux/macOS/Windows
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

__all__ = ["RUN_ID_PATTERN", "new_run_id", "is_valid_run_id"]

#: ``<prefix>_<UTC timestamp>_<random suffix>``, where the timestamp is
#: ``YYYYMMDD`` + ``T`` + ``HHMMSS`` + 6 microsecond digits + ``Z``.
#: Example: ``run_20260907T090217123456Z_a1b2c3d4``.
RUN_ID_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9]*_\d{8}T\d{12}Z_[0-9a-f]{8}$")

_SUFFIX_HEX_DIGITS = 8


def new_run_id(*, prefix: str = "run", now: datetime | None = None) -> str:
    """Return a fresh, sortable, filesystem-safe run identifier.

    The timestamp component gives chronological ordering; the random suffix
    guarantees uniqueness even when two runs start inside the same
    microsecond (or when the system clock is adjusted backwards).

    Args:
        prefix: Leading label for the identifier.
        now: UTC instant to encode. Defaults to the current time. A naive
            datetime is interpreted as UTC.
    """
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    stamp = moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    suffix = uuid.uuid4().hex[:_SUFFIX_HEX_DIGITS]
    return f"{prefix}_{stamp}Z_{suffix}"


def is_valid_run_id(value: str) -> bool:
    """Return True if ``value`` matches the canonical run-id format."""
    return bool(RUN_ID_PATTERN.match(value))
