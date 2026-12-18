"""Metrics over campaign run records (W2 T8). Pure functions, no I/O.

**Outcome classes** (``docs/DECISIONS.md``, "Outcome classes"), one per scored
attempt:

- ``submitted``: B1 called ``submit``, or B0's agent printed mini-swe-agent's
  completion signal;
- ``abstained``: B1 called ``abstain`` (B0 has no way to abstain);
- ``no_decision``: the attempt ended at a cap (calls, tokens, active time) or at
  B0's ``format_error_exit``.

``infrastructure``, ``error`` and ``quota_paused`` attempts are not scored:
infrastructure endings are re-run, and a record a later attempt replaces is
marked ``superseded``.

**Rates.** Every scored attempt's patch is graded, ``no_decision`` included:

- resolved rate = resolved / scored attempts (``no_decision`` counts);
- submission rate = submitted / scored attempts;
- precision = resolved submissions / submissions;
- false-fix rate = unresolved submissions / submissions;
- ``no_decision`` attempts are left out of precision and false-fix
  denominators and reported in their own column.

A rate with no denominator is ``None``, never 0 (paper 1's rule).

**Statistics:** Wilson 95% interval, exact two-sided McNemar test, and the
exact two-sided Wilcoxon signed-rank test, all without SciPy.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import Any, Iterable, Mapping, Optional, Sequence

__all__ = [
    "OUTCOMES",
    "condition_summary",
    "harness_summary",
    "mcnemar_exact",
    "outcome_class",
    "paired_comparison",
    "rate",
    "reliability_counts",
    "scored",
    "wilcoxon_signed_rank",
    "wilson_interval",
]

OUTCOMES = ("submitted", "abstained", "no_decision")

_OUTCOME_OF_STATUS = {
    "submitted": "submitted",
    "abstained": "abstained",
    "budget_exhausted": "no_decision",
    "format_error_exit": "no_decision",
}

Z_95 = 1.959963984540054
SLOW_TURN_MS = 60_000.0

Record = Mapping[str, Any]


def outcome_class(status: str) -> Optional[str]:
    """The outcome class of an attempt status; ``None`` if it is not scored."""
    return _OUTCOME_OF_STATUS.get(status)


def scored(records: Iterable[Record]) -> list[Record]:
    """Attempts that count: a final outcome, not superseded by a re-run."""
    return [r for r in records if not r.get("superseded") and outcome_class(r["status"])]


def rate(numerator: int, denominator: int) -> Optional[float]:
    return None if denominator == 0 else numerator / denominator


def resolved(record: Record) -> bool:
    """The official grader's verdict on the uniform (T2) patch."""
    return bool(record["grading"]["official"]["resolved"])


def wilson_interval(successes: int, n: int, z: float = Z_95) -> Optional[tuple[float, float]]:
    """Wilson score interval for a binomial proportion; ``None`` when ``n == 0``."""
    if n == 0:
        return None
    if not 0 <= successes <= n:
        raise ValueError("successes must be between 0 and n")
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def mcnemar_exact(b: int, c: int) -> Optional[float]:
    """Exact two-sided McNemar p-value from the discordant counts ``b`` and ``c``.

    ``min(1, 2 * P(X <= min(b, c)))`` with ``X ~ Binomial(b + c, 1/2)``;
    ``None`` with no discordant pairs (the test says nothing).
    """
    n = b + c
    if n == 0:
        return None
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def wilcoxon_signed_rank(differences: Sequence[float]) -> Optional[dict[str, float]]:
    """Exact two-sided Wilcoxon signed-rank test.

    Zero differences are dropped (Wilcoxon's method); tied absolute values get
    average ranks, and the null distribution of W+ is enumerated exactly over
    those ranks. Returns ``{"n", "w_plus", "w_minus", "p"}``, or ``None`` when
    no non-zero difference remains.
    """
    nonzero = [d for d in differences if d != 0]
    n = len(nonzero)
    if n == 0:
        return None
    ordered = sorted(range(n), key=lambda i: abs(nonzero[i]))
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(nonzero[ordered[j + 1]]) == abs(nonzero[ordered[i]]):
            j += 1
        for k in range(i, j + 1):
            ranks[ordered[k]] = (i + j) / 2 + 1
        i = j + 1
    w_plus = sum(r for r, d in zip(ranks, nonzero) if d > 0)
    w_minus = sum(r for r, d in zip(ranks, nonzero) if d < 0)
    # Doubled ranks are integers even with ties; count sign assignments per sum.
    doubled = [round(2 * r) for r in ranks]
    counts = {0: 1}
    for r in doubled:
        nxt: dict[int, int] = dict(counts)
        for total, ways in counts.items():
            nxt[total + r] = nxt.get(total + r, 0) + ways
        counts = nxt
    total_ways = 2**n
    observed = round(2 * min(w_plus, w_minus))
    lower = sum(ways for total, ways in counts.items() if total <= observed) / total_ways
    return {"n": n, "w_plus": w_plus, "w_minus": w_minus, "p": min(1.0, 2 * lower)}


def reliability_counts(records: Iterable[Record]) -> dict[str, int]:
    """429s, 503s, other provider failures, slow turns, server-quota stops, resumes."""
    counts: Counter[str] = Counter()
    for record in records:
        rel = record.get("reliability", {})
        for key in ("http_429", "http_503", "other_provider_errors", "slow_turns"):
            counts[key] += int(rel.get(key, 0))
        counts["resumes"] += int(record.get("resumes", 0))
        if record["status"] == "infrastructure":
            counts["infrastructure_endings"] += 1
            if record.get("infrastructure_reason") == "server_quota":
                counts["server_quota_endings"] += 1
    return dict(counts)


def _mean(values: Sequence[float]) -> Optional[float]:
    return statistics.fmean(values) if values else None


def _median(values: Sequence[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def condition_summary(records: Iterable[Record]) -> dict[str, Any]:
    """Every T8 metric for one condition's records (all statuses, scored or not)."""
    records = list(records)
    rows = scored(records)
    n = len(rows)
    by_outcome = {o: [r for r in rows if outcome_class(r["status"]) == o] for o in OUTCOMES}
    submitted = by_outcome["submitted"]
    no_decision = by_outcome["no_decision"]
    resolved_all = sum(resolved(r) for r in rows)
    resolved_submitted = sum(resolved(r) for r in submitted)
    tokens = [r["usage"]["input_tokens"] + r["usage"]["output_tokens"] for r in rows]
    calls = [r["usage"]["calls"] for r in rows]
    seconds = [r["elapsed_s"] for r in rows if r.get("elapsed_s") is not None]

    def spread(values: Sequence[float]) -> dict[str, Optional[float]]:
        return {
            "mean": _mean(values),
            "median": _median(values),
            "max": max(values) if values else None,
        }

    return {
        "attempts": n,
        "outcomes": {o: len(v) for o, v in by_outcome.items()},
        "resolved": resolved_all,
        "resolved_rate": rate(resolved_all, n),
        "resolved_rate_ci95": wilson_interval(resolved_all, n),
        "submission_rate": rate(len(submitted), n),
        "precision": rate(resolved_submitted, len(submitted)),
        "false_fix_rate": rate(len(submitted) - resolved_submitted, len(submitted)),
        "no_decision": {
            "attempts": len(no_decision),
            "resolved": sum(resolved(r) for r in no_decision),
            "caps": dict(Counter(r.get("cap_hit") or r["status"] for r in no_decision)),
        },
        "tokens_per_attempt": spread(tokens),
        "calls_per_attempt": spread(calls),
        "active_seconds_per_attempt": spread(seconds),
        "tokens_per_resolved": rate(sum(tokens), resolved_all),
        "calls_per_resolved": rate(sum(calls), resolved_all),
        "patch_apply_failures": sum(
            1 for r in rows if r["grading"]["ours"].get("patch_applied") is False
        ),
        "graders_agree": sum(1 for r in rows if r["grading"].get("agree", True)),
        "reliability": reliability_counts(records),
        "harness": harness_summary(rows),
    }


def harness_summary(rows: Sequence[Record]) -> dict[str, Any]:
    """The grading-time harness metrics (W3) over scored records that carry them.

    ``calls_before_first_gold_edit`` is summarised over the attempts that edited
    a gold file; the others are counted. Records graded before W3 carry no
    metrics and are left out (``records_with_metrics`` says how many count).
    """
    metrics = [r["grading"]["harness_metrics"] for r in rows if "harness_metrics" in r["grading"]]
    gold = [m["calls_before_first_gold_edit"] for m in metrics]
    reached = [g for g in gold if g is not None]
    shares = [m["edit_share"] for m in metrics if m["edit_share"] is not None]
    return {
        "records_with_metrics": len(metrics),
        "edited_a_gold_file": len(reached),
        "never_edited_a_gold_file": len(gold) - len(reached),
        "calls_before_first_gold_edit": {
            "mean": _mean(reached),
            "median": _median(reached),
            "max": max(reached) if reached else None,
        },
        "edit_share": {"mean": _mean(shares), "median": _median(shares)},
    }


def paired_comparison(a: Iterable[Record], b: Iterable[Record]) -> dict[str, Any]:
    """Condition ``a`` against ``b`` on the tasks both have a scored attempt for.

    McNemar on resolved (b = only ``a`` resolved, c = only ``b`` resolved) and
    Wilcoxon on the per-task token difference ``a - b``.
    """
    rows_a = {r["task_id"]: r for r in scored(a)}
    rows_b = {r["task_id"]: r for r in scored(b)}
    tasks = sorted(rows_a.keys() & rows_b.keys())
    only_a = sum(1 for t in tasks if resolved(rows_a[t]) and not resolved(rows_b[t]))
    only_b = sum(1 for t in tasks if resolved(rows_b[t]) and not resolved(rows_a[t]))

    def total(r: Record) -> int:
        return r["usage"]["input_tokens"] + r["usage"]["output_tokens"]

    return {
        "tasks": len(tasks),
        "only_first_resolved": only_a,
        "only_second_resolved": only_b,
        "mcnemar_p": mcnemar_exact(only_a, only_b),
        "tokens_wilcoxon": wilcoxon_signed_rank(
            [total(rows_a[t]) - total(rows_b[t]) for t in tasks]
        ),
    }
