"""Unit tests for scripts/audit_cache_origins.py's classification (no replay)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "audit_cache_origins.py"
spec = importlib.util.spec_from_file_location("audit_cache_origins", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def record(attempt, supersedes=None, campaign="c1"):
    return {
        "campaign_id": campaign,
        "attempt_id": attempt,
        "supersedes": supersedes,
        "started_at": "2026-12-18T10:00:00+00:00",
        "finished_at": "2026-12-18T10:30:00+00:00",
    }


def test_the_chain_follows_supersedes_within_the_campaign():
    a1, a2, a3 = record("t__B1__1"), record("t__B1__2", "t__B1__1"), record("t__B1__3", "t__B1__2")
    index = {(r["campaign_id"], r["attempt_id"]): r for r in (a1, a2, a3)}
    assert audit.chain_of(a3, index) == {"t__B1__1", "t__B1__2"}
    assert audit.chain_of(a1, index) == set()


def test_origins_are_classified_own_chain_or_outside():
    r = record("t__B1__2", "t__B1__1")
    chain = {"t__B1__1"}
    assert audit.classify(r, ("c1", "t__B1__2"), chain, None) == "own"
    assert audit.classify(r, ("c1", "t__B1__1"), chain, None) == "chain"
    # The same attempt ID in another campaign is outside, not the chain.
    assert audit.classify(r, ("c2", "t__B1__1"), chain, None) == "outside"
    assert audit.classify(r, ("c1", "u__B1__1"), chain, None) == "outside"


def test_an_unrecorded_origin_is_placed_by_the_entry_time():
    r = record("t__B1__1")
    inside = audit._iso("2026-12-18T10:10:00Z")
    before = audit._iso("2026-12-17T10:10:00Z")
    assert audit.classify(r, None, set(), inside) == "unrecorded_within_attempt"
    assert audit.classify(r, None, set(), before) == "unrecorded"
    assert audit.classify(r, None, set(), None) == "unrecorded"
