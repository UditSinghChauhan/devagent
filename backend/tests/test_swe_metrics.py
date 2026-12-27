"""T8 metrics, checked against values computed by hand (shown in each test)."""

from __future__ import annotations

import pytest

from devagent.swe.metrics import (
    condition_summary,
    fisher_exact,
    mcnemar_exact,
    outcome_class,
    paired_comparison,
    rate,
    scored,
    wilcoxon_signed_rank,
    wilson_interval,
)

# ---- outcome classes


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        ("submitted", "submitted"),
        ("abstained", "abstained"),
        ("budget_exhausted", "no_decision"),
        ("format_error_exit", "no_decision"),
        ("infrastructure", None),
        ("error", None),
        ("quota_paused", None),
        ("running", None),
    ],
)
def test_outcome_classes(status, outcome):
    assert outcome_class(status) == outcome


# ---- Wilson


def test_wilson_8_of_10():
    # p = 0.8, z^2/n = 0.38415; centre = (0.8 + 0.19207) / 1.38415 = 0.71674;
    # half = 1.95996 * sqrt(0.016 + 0.0096037) / 1.38415 = 0.22656.
    low, high = wilson_interval(8, 10)
    assert low == pytest.approx(0.4902, abs=1e-4)
    assert high == pytest.approx(0.9433, abs=1e-4)


def test_wilson_0_of_10_and_10_of_10():
    # p = 0: centre = half = 0.19207 / 1.38415 = 0.13877 -> (0, 0.27753).
    assert wilson_interval(0, 10) == (0.0, pytest.approx(0.27753, abs=1e-5))
    low, high = wilson_interval(10, 10)
    assert low == pytest.approx(0.72247, abs=1e-5) and high == pytest.approx(1.0)


def test_wilson_with_no_trials_is_none():
    assert wilson_interval(0, 0) is None


# ---- McNemar


@pytest.mark.parametrize(
    ("b", "c", "p"),
    [
        (1, 6, 0.125),  # n = 7: 2 * (C(7,0) + C(7,1)) / 128 = 2 * 8/128
        (0, 5, 0.0625),  # 2 * 1/32
        (3, 3, 1.0),  # 2 * 42/64 > 1, capped
        (2, 8, 0.109375),  # 2 * (1 + 10 + 45) / 1024
    ],
)
def test_mcnemar_exact(b, c, p):
    assert mcnemar_exact(b, c) == pytest.approx(p)
    assert mcnemar_exact(c, b) == pytest.approx(p)


def test_mcnemar_with_no_discordant_pairs_is_none():
    assert mcnemar_exact(0, 0) is None


# ---- Fisher


@pytest.mark.parametrize(
    ("table", "p"),
    [
        ((3, 0, 0, 3), 0.1),  # 2 of C(6,3) = 20
        # Margins 10, 12 and 9, 13: ways C(10,x) * C(12,9-x) of C(22,9) = 497,420.
        # x = 8: 45 * 12 = 540; no more likely: x = 9 (10) and x = 0 (220) -> 770.
        ((8, 2, 1, 11), 770 / 497420),
        ((1, 1, 1, 4), 1.0),  # 10, 10 and 1 of 21; the observed is one of the 10s
        ((2, 0, 0, 5), 1 / 21),
    ],
)
def test_fisher_exact(table, p):
    a, b, c, d = table
    assert fisher_exact(a, b, c, d) == pytest.approx(p)
    assert fisher_exact(c, d, a, b) == pytest.approx(p)  # rows swapped
    assert fisher_exact(a, c, b, d) == pytest.approx(p)  # transposed


@pytest.mark.parametrize("table", [(0, 0, 3, 4), (3, 4, 0, 0), (0, 3, 0, 4), (3, 0, 4, 0)])
def test_fisher_with_an_empty_row_or_column_is_none(table):
    assert fisher_exact(*table) is None


# ---- Wilcoxon


def test_wilcoxon_all_positive():
    # n = 5, W- = 0: only the empty subset sums to 0 -> 1/32, two-sided 0.0625.
    result = wilcoxon_signed_rank([1, 2, 3, 4, 5])
    assert result == {"n": 5, "w_plus": 15.0, "w_minus": 0.0, "p": pytest.approx(0.0625)}


def test_wilcoxon_one_small_negative():
    # Ranks 1..8, W- = 2: subsets summing to <= 2 are {}, {1}, {2} -> 3/256, p = 6/256.
    result = wilcoxon_signed_rank([1, -2, 3, 4, 5, 6, 7, 8])
    assert result["w_minus"] == 2.0 and result["w_plus"] == 34.0
    assert result["p"] == pytest.approx(6 / 256)


def test_wilcoxon_ties_get_average_ranks():
    # |d| = 1, 2, 2, 3 -> ranks 1, 2.5, 2.5, 4; W- = 1. Doubled ranks 2, 5, 5, 8:
    # sums <= 2 are {} and {2} -> 2/16, p = 0.25.
    result = wilcoxon_signed_rank([-1, 2, 2, 3])
    assert result["w_minus"] == 1.0 and result["w_plus"] == 9.0
    assert result["p"] == pytest.approx(0.25)


def test_wilcoxon_drops_zeros_and_is_none_without_differences():
    assert wilcoxon_signed_rank([0, 0, 1, 2, 3, 4, 5])["p"] == pytest.approx(0.0625)
    assert wilcoxon_signed_rank([0, 0]) is None
    assert wilcoxon_signed_rank([]) is None


# ---- rates over records


def record(task, status, resolved, *, tokens=(100, 10), calls=3, patch="diff", **extra):
    return {
        "patch": {"text": patch},
        "task_id": task,
        "status": status,
        "grading": {"official": {"resolved": resolved}, "ours": {"resolved": resolved}},
        "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1], "calls": calls},
        **extra,
    }


def test_only_a_submitted_patch_that_is_not_empty_can_resolve_or_be_wrong():
    rows = [
        record("a", "submitted", True),
        record("b", "submitted", False),
        record("c", "budget_exhausted", True, cap_hit="calls"),
        record("d", "abstained", False),
        record("e", "infrastructure", False, superseded=True),
        record("f", "infrastructure", False),
        record("g", "submitted", False, patch=" \n"),
        record("h", "submitted", False, patch=None),
    ]

    summary = condition_summary(rows)

    assert summary["attempts"] == 6
    assert summary["outcomes"] == {"submitted": 4, "abstained": 1, "no_decision": 1}
    assert (summary["submissions"], summary["empty_submissions"]) == (2, 2)
    assert summary["resolved"] == 1  # a; c's capped diff would resolve and is listed apart
    assert summary["resolved_rate"] == 1 / 6
    assert summary["submission_rate"] == 2 / 6
    assert summary["wrong_submissions"] == 1 and summary["wrong_submission_rate"] == 1 / 6
    assert summary["precision"] == 0.5
    assert summary["false_fix_rate"] == 0.5
    assert summary["no_decision"] == {"attempts": 1, "would_resolve": 1, "caps": {"calls": 1}}
    assert summary["reliability"]["infrastructure_endings"] == 2


def test_rates_without_a_denominator_are_none_not_zero():
    summary = condition_summary([record("a", "abstained", False)])

    assert summary["precision"] is None
    assert summary["false_fix_rate"] is None
    assert summary["tokens_per_resolved"] is None
    assert condition_summary([])["resolved_rate"] is None
    assert rate(0, 0) is None and rate(0, 3) == 0.0


def test_tokens_and_calls_per_attempt_and_per_resolved():
    rows = [
        record("a", "submitted", True, tokens=(100, 20), calls=4, elapsed_s=30.0),
        record("b", "submitted", False, tokens=(300, 60), calls=8, elapsed_s=90.0),
        record("c", "abstained", False, tokens=(10, 2), calls=1, elapsed_s=6.0),
    ]

    summary = condition_summary(rows)

    assert summary["tokens_per_attempt"] == {"mean": 164.0, "median": 120, "max": 360}
    assert summary["calls_per_attempt"] == {"mean": 13 / 3, "median": 4, "max": 8}
    assert summary["active_seconds_per_attempt"] == {"mean": 42.0, "median": 30.0, "max": 90.0}
    assert summary["tokens_per_resolved"] == 492.0  # all tokens spent / 1 resolved
    assert summary["calls_per_resolved"] == 13.0


def test_grader_agreement_is_counted():
    rows = [record("a", "submitted", True), record("b", "submitted", False)]
    rows[0]["grading"]["agree"] = True
    rows[1]["grading"]["agree"] = False

    assert condition_summary(rows)["graders_agree"] == 1


def test_reliability_counts_sum_over_records():
    rows = [
        record("a", "submitted", True, reliability={"http_429": 2, "http_503": 1, "slow_turns": 1}),
        record("b", "submitted", True, reliability={"http_429": 1}, resumes=1),
        record("c", "infrastructure", False, infrastructure_reason="server_quota"),
    ]

    counts = condition_summary(rows)["reliability"]

    assert counts["http_429"] == 3 and counts["http_503"] == 1 and counts["slow_turns"] == 1
    assert counts["resumes"] == 1 and counts["server_quota_endings"] == 1


def test_paired_comparison_uses_tasks_both_conditions_scored():
    first = [
        record("t1", "submitted", True, tokens=(100, 0)),
        record("t2", "submitted", True, tokens=(200, 0)),
        record("t3", "submitted", False, tokens=(300, 0)),
        record("t4", "infrastructure", True),
    ]
    second = [
        record("t1", "submitted", False, tokens=(50, 0)),
        record("t2", "submitted", True, tokens=(400, 0)),
        record("t3", "budget_exhausted", False, tokens=(100, 0)),
        record("t4", "submitted", True),
    ]

    result = paired_comparison(first, second)

    assert result["tasks"] == 3
    assert (result["only_first_resolved"], result["only_second_resolved"]) == (1, 0)
    assert result["mcnemar_p"] == pytest.approx(1.0)  # 2 * 1/2
    # Wrong submissions: t1 only in the second, t3 only in the first (the second ended
    # at a cap) -> 2 * 3/4, capped.
    assert (result["only_first_wrong"], result["only_second_wrong"]) == (1, 1)
    assert result["wrong_mcnemar_p"] == 1.0
    # differences 50, -200, 200 -> ranks 1, 2.5, 2.5; W- = 2.5.
    assert result["tokens_wilcoxon"]["w_minus"] == 2.5


def test_scored_drops_superseded_and_unscored():
    rows = [record("a", "submitted", True, superseded=True), record("b", "error", False)]
    assert scored(rows) == []
