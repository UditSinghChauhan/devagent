#!/usr/bin/env python3
"""Audit where every cached response in the scored W2/W3 attempts came from.

    python scripts/audit_cache_origins.py

Before campaign-scoped cache keys (DECISIONS, 2026-12-18, "Cache keying") a
response was keyed by its request alone, so an attempt could in principle be
answered from another campaign's entry. For each scored attempt (final, not
superseded) this replays the attempt from the cache, takes the key of every
call the record marks ``cached``, reads the stored entry's original request
id, and finds the attempt whose uncached call produced it:

- ``own``: the same attempt (a repeated identical request);
- ``chain``: an attempt this one supersedes, directly or through others;
- ``outside``: any other attempt;
- ``unrecorded``: no record has that request id. Usually this is the lost
  turn of a resumed attempt, so it is checked against the attempt's own
  time window.

Writes ``experiments/w3/cache_origin_audit.{json,md}``. No model call (the
replay is answered from the cache, and any miss fails it); no container.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "backend")]

RECORD_FILES = [
    ("experiments/w2/dev_records.jsonl", "w2-dev"),
    ("experiments/w2/smoke_records.jsonl", "w2-smoke"),
    ("experiments/w3/probe_records.jsonl", "w3-probe"),
    ("experiments/w3/p_probe_records.jsonl", "w3-p-probe"),
    ("experiments/w3/p_smoke_records.jsonl", "w3-p-smoke"),
]
OUT = ROOT / "experiments" / "w3" / "cache_origin_audit"


def load(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()
    ]


def chain_of(record: dict[str, Any], by_attempt: dict[tuple[str, str], dict[str, Any]]) -> set[str]:
    """The attempts ``record`` supersedes, directly or through others (same campaign)."""
    chain, current = set(), record
    while current.get("supersedes"):
        key = (current["campaign_id"], current["supersedes"])
        chain.add(current["supersedes"])
        current = by_attempt.get(key, {})
    return chain


def classify(
    record: dict[str, Any],
    origin: Optional[tuple[str, str]],
    chain: set[str],
    created_at: Optional[str],
) -> str:
    if origin is None:
        if created_at and record["started_at"] <= created_at <= record["finished_at"]:
            return "unrecorded_within_attempt"
        return "unrecorded"
    campaign, attempt = origin
    if campaign == record["campaign_id"] and attempt == record["attempt_id"]:
        return "own"
    if campaign == record["campaign_id"] and attempt in chain:
        return "chain"
    return "outside"


def _iso(value: Any) -> Optional[str]:
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
    return None


def main(argv: Optional[Sequence[str]] = None) -> int:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    import run_campaign as rc

    from devagent.config import get_settings
    from devagent.llm.cache import compute_cache_key
    from devagent.llm.gateway import LLMGateway
    from devagent.swe.campaign import ExecLog, normalise, replay_record

    sets = [(ROOT / path, name, load(ROOT / path)) for path, name in RECORD_FILES]
    every = [r for _, _, records in sets for r in records]
    by_attempt = {(r["campaign_id"], r["attempt_id"]): r for r in every}
    origin_of: dict[str, tuple[str, str]] = {}
    for r in every:
        for call in r["calls"]:
            if not call["cached"]:
                origin_of.setdefault(call["request_id"], (r["campaign_id"], r["attempt_id"]))

    keys: list[str] = []
    original = LLMGateway.complete_request

    def spy(self, request, **kwargs):
        keys.append(compute_cache_key(request))
        return original(self, request, **kwargs)

    LLMGateway.complete_request = spy
    settings = get_settings()
    gateway, _, offline = rc.gateway(settings, replay=True)
    copy = rc.dataset_copy(argparse.Namespace(dataset_dir=None), settings)
    cache_dir = gateway.cache.directory

    attempts, findings = [], []
    for path, campaign_dir, records in sets:
        scored = [r for r in records if not r.get("superseded") and r.get("outcome")]
        tasks = rc.load_tasks(sorted({r["task_id"] for r in scored}), copy)
        work = Path(settings.cache_dir) / "campaigns" / campaign_dir
        for r in scored:
            chain = chain_of(r, by_attempt)
            if not any(call["cached"] for call in r["calls"]):
                # Nothing to trace, so no replay (some records, e.g. the W3 P smoke,
                # no longer replay after a later gate change; DECISIONS, smoke).
                attempts.append({
                    "records": str(path.relative_to(ROOT)), "attempt_id": r["attempt_id"],
                    "condition": r["condition"], "calls": len(r["calls"]), "cached": 0,
                    "resumes": r.get("resumes", 0), "supersedes_chain": sorted(chain),
                    "origins": {},
                })  # fmt: skip
                continue
            keys.clear()
            replayed = replay_record(
                r, task=tasks[r["task_id"]], gateway=gateway,
                exec_entries=ExecLog(work / "exec" / f"{r['attempt_id']}.jsonl").entries(),
            )  # fmt: skip
            if normalise(replayed) != normalise(r) or len(keys) != len(r["calls"]):
                raise SystemExit(f"{r['attempt_id']}: the replay differs; cannot align calls")
            classes: Counter = Counter()
            for call, key in zip(r["calls"], keys):
                if not call["cached"]:
                    continue
                entry = json.loads((cache_dir / f"{key}.json").read_text(encoding="utf-8"))
                origin = origin_of.get(entry["request_id"])
                label = classify(r, origin, chain, _iso(entry.get("created_at")))
                classes[label] += 1
                if label in ("outside", "unrecorded"):
                    findings.append({
                        "attempt_id": r["attempt_id"], "campaign_id": r["campaign_id"],
                        "call_index": call["index"], "class": label,
                        "origin": list(origin) if origin else None,
                        "entry_created_at": entry.get("created_at"),
                    })  # fmt: skip
            attempts.append({
                "records": str(path.relative_to(ROOT)), "attempt_id": r["attempt_id"],
                "condition": r["condition"], "calls": len(r["calls"]),
                "cached": sum(classes.values()), "resumes": r.get("resumes", 0),
                "supersedes_chain": sorted(chain), "origins": dict(classes),
            })  # fmt: skip
            print(r["attempt_id"], dict(classes), flush=True)

    report = {
        "scored_attempts": len(attempts),
        "cached_calls": sum(a["cached"] for a in attempts),
        "by_class": dict(sum((Counter(a["origins"]) for a in attempts), Counter())),
        "outside_or_unknown": findings,
        "provider_calls": offline.calls,
        "attempts": attempts,
    }
    OUT.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    OUT.with_suffix(".md").write_text(render(report), encoding="utf-8")
    print(f"{report['cached_calls']} cached calls: {report['by_class']}; "
          f"outside or unknown: {len(findings)}; provider calls: {offline.calls}")  # fmt: skip
    return 0 if not findings and offline.calls == 0 else 1


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Cache origins of the scored W2/W3 attempts",
        "",
        f"{report['scored_attempts']} scored attempts, {report['cached_calls']} calls answered "
        f"from the cache. By origin: {report['by_class'] or 'none'}. Provider calls during the "
        f"audit: {report['provider_calls']}.",
        "",
        "Origins: `own` the same attempt (a repeated identical request); `chain` an attempt "
        "it supersedes (an infrastructure re-run); `unrecorded_within_attempt` no record has "
        "the request id and the entry was written during this attempt (the lost turn of a "
        "resume); `outside` another attempt; `unrecorded` none of these.",
        "",
        "| Records | Attempt | Calls | Cached | Resumes | Origins |",
        "|---|---|---|---|---|---|",
    ]
    for a in report["attempts"]:
        if a["cached"]:
            origins = ", ".join(f"{k} {v}" for k, v in a["origins"].items())
            lines.append(
                f"| `{a['records']}` | `{a['attempt_id']}` | {a['calls']} | {a['cached']} | "
                f"{a['resumes']} | {origins} |"
            )
    lines += [
        "",
        f"Attempts with no cached call: {sum(1 for a in report['attempts'] if not a['cached'])}.",
        "",
        "**Cached responses from outside the attempt's own re-run chain: "
        f"{len(report['outside_or_unknown'])}.**",
        "",
    ]
    lines += [
        f"- `{f['attempt_id']}` call {f['call_index']}: {f['class']} (origin {f['origin']})"
        for f in report["outside_or_unknown"]
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
