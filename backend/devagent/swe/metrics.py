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

**Submissions** (``docs/plan/PREREGISTRATION.md``, section 5), the same for B0, B1 and P:

- a submission is a ``submitted`` attempt whose patch is not empty;
- resolved = a submission the official grader resolves; wrong = one it does not;
- every scored attempt's patch is graded, so a diff left at a cap may resolve. It is
  counted apart (``capped_would_resolve``) and is never "resolved".

W2's and W3's committed summaries were made before this rule, when such a diff counted
as resolved and an empty patch as a submission. :func:`patch_resolves` is that verdict.

**Rates:** resolved, wrong submissions and submissions, each over scored attempts;
precision = resolved / submissions; false-fix rate = wrong / submissions.

A rate with no denominator is ``None``, never 0 (paper 1's rule).

**Statistics:** Wilson 95% interval, and the exact two-sided McNemar, Fisher and
Wilcoxon signed-rank tests, all without SciPy.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

__all__ = [
    "OUTCOMES",
    "capped_would_resolve",
    "condition_summary",
    "fisher_exact",
    "harness_summary",
    "mcnemar_exact",
    "outcome_class",
    "paired_comparison",
    "patch_resolves",
    "rate",
    "reliability_counts",
    "resolved",
    "scored",
    "spread",
    "submission",
    "wilcoxon_signed_rank",
    "wilson_interval",
    "wrong_submission",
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


def patch_resolves(record: Record) -> bool:
    """The official grader's verdict on the uniform (T2) patch, submitted or not."""
    return bool(record["grading"]["official"]["resolved"])


def submission(record: Record) -> bool:
    """The harness chose to submit, and the patch is not empty."""
    return outcome_class(record["status"]) == "submitted" and bool(
        (record["patch"]["text"] or "").strip()
    )


def resolved(record: Record) -> bool:
    return submission(record) and patch_resolves(record)


def wrong_submission(record: Record) -> bool:
    return submission(record) and not patch_resolves(record)


def capped_would_resolve(record: Record) -> bool:
    """A diff left at a cap or a format-error exit that the official grader resolves."""
    return outcome_class(record["status"]) == "no_decision" and patch_resolves(record)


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


def fisher_exact(a: int, b: int, c: int, d: int) -> Optional[float]:
    """Two-sided Fisher's exact p-value of the table ``[[a, b], [c, d]]``.

    The sum of the probabilities, with the margins fixed, of every table that is
    no more likely than this one (compared as integers). ``None`` if a row or a
    column is empty: the test says nothing.
    """
    row, other, column = a + b, c + d, a + c
    if min(row, other, column, b + d) == 0:
        return None
    ways = {
        x: math.comb(row, x) * math.comb(other, column - x)
        for x in range(max(0, column - other), min(row, column) + 1)
    }
    return sum(w for w in ways.values() if w <= ways[a]) / math.comb(row + other, column)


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


def spread(values: Sequence[float]) -> dict[str, Optional[float]]:
    return {
        "mean": _mean(values),
        "median": _median(values),
        "max": max(values) if values else None,
    }


def condition_summary(records: Iterable[Record]) -> dict[str, Any]:
    """Every T8 metric for one condition's records (all statuses, scored or not)."""
    records = list(records)
    rows = scored(records)
    n = len(rows)
    by_outcome = {o: [r for r in rows if outcome_class(r["status"]) == o] for o in OUTCOMES}
    submitted = [r for r in rows if submission(r)]
    no_decision = by_outcome["no_decision"]
    resolved_all = sum(resolved(r) for r in rows)
    wrong = sum(wrong_submission(r) for r in rows)
    tokens = [r["usage"]["input_tokens"] + r["usage"]["output_tokens"] for r in rows]
    calls = [r["usage"]["calls"] for r in rows]
    seconds = [r["elapsed_s"] for r in rows if r.get("elapsed_s") is not None]
    return {
        "attempts": n,
        "outcomes": {o: len(v) for o, v in by_outcome.items()},
        "resolved": resolved_all,
        "resolved_rate": rate(resolved_all, n),
        "resolved_rate_ci95": wilson_interval(resolved_all, n),
        "submissions": len(submitted),
        "empty_submissions": len(by_outcome["submitted"]) - len(submitted),
        "submission_rate": rate(len(submitted), n),
        "wrong_submissions": wrong,
        "wrong_submission_rate": rate(wrong, n),
        "precision": rate(resolved_all, len(submitted)),
        "false_fix_rate": rate(wrong, len(submitted)),
        "no_decision": {
            "attempts": len(no_decision),
            "would_resolve": sum(capped_would_resolve(r) for r in no_decision),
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

    McNemar on resolved and on wrong submissions, per task (b = only ``a``, c =
    only ``b``), and Wilcoxon on the per-task token difference ``a - b``.
    """
    rows_a = {r["task_id"]: r for r in scored(a)}
    rows_b = {r["task_id"]: r for r in scored(b)}
    tasks = sorted(rows_a.keys() & rows_b.keys())

    def discordant(test: Callable[[Record], bool]) -> tuple[int, int]:
        pairs = [(test(rows_a[t]), test(rows_b[t])) for t in tasks]
        return pairs.count((True, False)), pairs.count((False, True))

    only_a, only_b = discordant(resolved)
    wrong_a, wrong_b = discordant(wrong_submission)

    def total(r: Record) -> int:
        return r["usage"]["input_tokens"] + r["usage"]["output_tokens"]

    return {
        "tasks": len(tasks),
        "only_first_resolved": only_a,
        "only_second_resolved": only_b,
        "mcnemar_p": mcnemar_exact(only_a, only_b),
        "only_first_wrong": wrong_a,
        "only_second_wrong": wrong_b,
        "wrong_mcnemar_p": mcnemar_exact(wrong_a, wrong_b),
        "tokens_wilcoxon": wilcoxon_signed_rank(
            [total(rows_a[t]) - total(rows_b[t]) for t in tasks]
        ),
    }
