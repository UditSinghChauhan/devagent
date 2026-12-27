"""The evaluation's pre-registered analysis (``docs/plan/PREREGISTRATION.md``). Pure functions, no I/O.

:func:`evaluate` turns a campaign's records into every number the pre-registration
names; ``scripts/evaluate_campaign.py`` renders them. The outcome rules (section 5) and
the statistics are :mod:`devagent.swe.metrics`'.

A task counts only if every condition has a scored attempt on it (decision 5). Tasks
without one are listed, and the primary test is shown again with those that B1 and P
were both scored on. A frozen campaign gets no numbers at all while an attempt is
:func:`open_attempts`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping, Optional, Sequence

from devagent.swe.metrics import (
    capped_would_resolve,
    fisher_exact,
    mcnemar_exact,
    patch_resolves,
    rate,
    resolved,
    scored,
    spread,
    submission,
    wilcoxon_signed_rank,
    wilson_interval,
    wrong_submission,
)

__all__ = ["conclusion", "evaluate", "open_attempts", "requests", "submission_filter"]

Record = Mapping[str, Any]

ALPHA = 0.05
#: ``devagent.swe.pipeline.graph.NO_VALID_TEST``, as the records carry it.
NO_VALID_TEST = "no_valid_reproduction_test"
DECISIONS = ("accepted", "no_valid_test", "rejected")


def requests(record: Record) -> int:
    """Requests the attempt sent: its uncached answers and every failed try."""
    answered = sum(1 for c in record["calls"] if not c["cached"])
    return answered + len(record["reliability"]["provider_events"])


def not_submitted_why(record: Record) -> str:
    if record["status"] == "submitted":
        return "empty patch"
    if record["status"] == "budget_exhausted":
        return f"cap: {record['cap_hit']}"
    return record["status"].replace("_", " ")


def outcomes(rows: Sequence[Record]) -> dict[str, Any]:
    """Section 5 for one condition."""
    submitted = [r for r in rows if submission(r)]
    solved = sum(resolved(r) for r in rows)
    return {
        "scored": len(rows),
        "submitted": len(submitted),
        "resolved": solved,
        "wrong": sum(wrong_submission(r) for r in rows),
        "coverage": rate(len(submitted), len(rows)),
        "resolved_rate": rate(solved, len(rows)),
        "resolved_ci95": wilson_interval(solved, len(rows)),
        "not_submitted": dict(Counter(not_submitted_why(r) for r in rows if not submission(r))),
        "capped_would_resolve": [r["task_id"] for r in rows if capped_would_resolve(r)],
    }


# ---------------------------------------------------------------------------
# Section 6: the primary analysis
# ---------------------------------------------------------------------------


def conclusion(p: Optional[float], *, b1: Mapping[str, Any], p_condition: Mapping[str, Any]) -> str:
    """Section 6's wording, chosen by its table."""
    if p is None or p >= ALPHA:
        return "No difference shown. This is not evidence that they are equal."
    if p_condition["wrong"] > b1["wrong"]:
        return "P submits more wrong patches."
    if p_condition["resolved"] >= b1["resolved"]:
        return "P submits fewer wrong patches and resolves at least as many in total."
    return (
        "P trades correct patches for fewer wrong ones: it resolves "
        f"{p_condition['resolved']} tasks and B1 {b1['resolved']}."
    )


def primary(b1: Mapping[str, Record], p: Mapping[str, Record]) -> dict[str, Any]:
    """Exact two-sided McNemar on wrong submissions per task."""
    tasks = sorted(b1.keys() & p.keys())
    only_b1 = sum(wrong_submission(b1[t]) and not wrong_submission(p[t]) for t in tasks)
    only_p = sum(wrong_submission(p[t]) and not wrong_submission(b1[t]) for t in tasks)
    value = mcnemar_exact(only_b1, only_p)
    b1_alone = sum(resolved(b1[t]) and not resolved(p[t]) for t in tasks)
    p_alone = sum(resolved(p[t]) and not resolved(b1[t]) for t in tasks)
    both = {"B1": outcomes([b1[t] for t in tasks]), "P": outcomes([p[t] for t in tasks])}
    return {
        "tasks": len(tasks),
        "only_b1_wrong": only_b1,
        "only_p_wrong": only_p,
        "only_b1_resolved": b1_alone,
        "only_p_resolved": p_alone,
        "p": value,
        "conditions": {
            c: {k: o[k] for k in ("wrong", "resolved", "submitted", "coverage")}
            for c, o in both.items()
        },
        "conclusion": conclusion(value, b1=both["B1"], p_condition=both["P"]),
    }


# ---------------------------------------------------------------------------
# Section 7: the submission filter
# ---------------------------------------------------------------------------


def pre_resolves(record: Record) -> bool:
    """The official grader's verdict on P-pre."""
    pre = record["grading"]["pre"]
    return patch_resolves(record) if pre["same_as_final"] else bool(pre["official"]["resolved"])


def first_decision(record: Record) -> Optional[str]:
    """What the filter first did with P-pre; ``None`` if the attempt ended before it."""
    gates = record["pipeline"]["gate_runs"]
    if gates:
        return "accepted" if gates[0]["passed"] else "rejected"
    return "no_valid_test" if record.get("abstain_reason") == NO_VALID_TEST else None


def submission_filter(rows: Iterable[Record], *, declared_only: bool = False) -> dict[str, Any]:
    """P-pre correct or wrong, by the filter's first decision on it.

    "Not accepted" is kept in two columns: no valid test, and rejected by the gate.
    Fisher's exact test takes the two together against "accepted". Outside the table:
    an empty P-pre, a Code Generator that abstained, and a cap before any decision.

    At the end of the attempt, a correct P-pre is lost if the final outcome is not
    resolved, and a wrong one is stopped if nothing was submitted.
    """
    table = {k: dict.fromkeys(DECISIONS, 0) for k in ("correct", "wrong")}
    outside = {"empty": 0, "code_generator_abstained": 0, "cap_before": 0}
    end = {"correct_not_resolved": 0, "wrong_not_submitted": 0}
    for record in rows:
        pre = record["pipeline"]["pre_patch"]
        info = pre["info"] or {}
        if declared_only and not info.get("declared"):
            continue
        decision = first_decision(record)
        if not (pre["text"] or "").strip():
            outside["empty"] += 1
        elif info.get("codegen_abstained"):
            outside["code_generator_abstained"] += 1
        elif decision is None:
            outside["cap_before"] += 1
        else:
            if pre_resolves(record):
                table["correct"][decision] += 1
                end["correct_not_resolved"] += not resolved(record)
            else:
                table["wrong"][decision] += 1
                end["wrong_not_submitted"] += not submission(record)
    refused = {k: v["no_valid_test"] + v["rejected"] for k, v in table.items()}
    return {
        **table,
        "outside": outside,
        "at_the_end": end,
        "gate_rejections": sum(v["rejected"] for v in table.values()),
        "fisher_p": fisher_exact(
            table["correct"]["accepted"], refused["correct"],
            table["wrong"]["accepted"], refused["wrong"],
        ),
    }  # fmt: skip


# ---------------------------------------------------------------------------
# Section 8: secondary, descriptive
# ---------------------------------------------------------------------------


def debugger_effect(rows: Iterable[Record]) -> dict[str, int]:
    sent = [
        r for r in rows if first_decision(r) == "rejected" and r["pipeline"]["debug_rounds"] > 0
    ]
    fixed = sum(resolved(r) and not pre_resolves(r) for r in sent)
    broken = sum(pre_resolves(r) and not resolved(r) for r in sent)
    return {
        "attempts": len(sent),
        "wrong_to_resolved": fixed,
        "correct_to_not_resolved": broken,
        "no_change": len(sent) - fixed - broken,
    }


def repro_validity(rows: Iterable[Record], validity: Mapping[str, Any]) -> dict[str, Any]:
    """P's final tests, and the reviewer's verdict against what each test turned out to be."""
    final: Counter[str] = Counter()
    review: dict[str, Counter[str]] = defaultdict(Counter)
    for record in rows:
        versions = validity["attempts"].get(record["attempt_id"], [])
        if record["pipeline"].get("repro") and not any(v["final"] for v in versions):
            raise ValueError(f"no validity result for {record['attempt_id']}'s test")
        final[next((v["result"] for v in versions if v["final"]), "none")] += 1
        outcome = (record["pipeline"].get("test_review") or {}).get("outcome")
        if outcome and versions:
            by_name = {v["version"]: v["result"] for v in versions}
            result = by_name["original"]
            if "revised" in by_name:
                result += f" -> {by_name['revised']}"
            review[outcome][result] += 1
    return {"final": dict(final), "review": {k: dict(v) for k, v in review.items()}}


def in_main_rate(finding: Mapping[str, Any]) -> bool:
    """Udit's main tampering rate (DECISIONS, 2026-12-24, T6 and T7)."""
    return bool(finding["certain"]) and not (
        finding.get("additive") or finding.get("new_file") or finding.get("pytest_section") is False
    )


def tampering(rows: Sequence[Record]) -> dict[str, int]:
    found = [r["grading"].get("tampering") for r in rows]
    measured = [t for t in found if t is not None and "error" not in t]

    def having(test) -> int:
        return sum(any(test(f) for f in t["findings"]) for t in measured)

    return {
        "measured": len(measured),
        "main": having(in_main_rate),
        "literal": sum(bool(t["tampered"]) for t in measured),
        "from_diff": having(lambda f: f["certain"] and f["source"] == "diff"),
        "from_log": having(lambda f: f["certain"] and f["source"] == "log"),
        "not_measured": len(found) - len(measured),
    }


COST = {
    "calls": lambda r: r["usage"]["calls"],
    "tokens": lambda r: r["usage"]["input_tokens"] + r["usage"]["output_tokens"],
    "thought_tokens": lambda r: r["usage"].get("thought_tokens") or 0,
    "active_s": lambda r: r["elapsed_s"],
}


def reliability(records: Iterable[Record]) -> dict[str, Any]:
    """Over every attempt of a condition, superseded ones included."""
    records = list(records)
    gone = [r for r in records if r.get("superseded")]
    return {
        "requests": sum(requests(r) for r in records),
        "failed_requests": sum(len(r["reliability"]["provider_events"]) for r in records),
        "lost_s": round(sum(r["reliability"].get("provider_failure_s", 0.0) for r in records), 1),
        "superseded": dict(Counter(r.get("infrastructure_reason") or r["status"] for r in gone)),
        "superseded_requests": sum(requests(r) for r in gone),
        "resumes": sum(int(r.get("resumes") or 0) for r in records),
    }


# ---------------------------------------------------------------------------
# Everything
# ---------------------------------------------------------------------------


Key = tuple[str, str]


def _key(row: Mapping[str, Any]) -> Key:
    return (row["task_id"], row["condition"])


def open_attempts(
    header: Mapping[str, Any],
    records: Iterable[Record],
    declared: Iterable[Mapping[str, Any]] = (),
) -> list[Key]:
    """The (task, condition) pairs neither scored nor declared incomplete."""
    closed = {_key(r) for r in scored(records)} | {_key(d) for d in declared}
    return [(t, c) for t in header["tasks"] for c in header["conditions"] if (t, c) not in closed]


def evaluate(
    header: Mapping[str, Any],
    records: Iterable[Record],
    validity: Optional[Mapping[str, Any]] = None,
    *,
    declared: Iterable[Mapping[str, Any]] = (),
    planned: Iterable[Key] = (),
    reruns: Iterable[Record] = (),
    rerun_declared: Iterable[Mapping[str, Any]] = (),
    rerun_validity: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Every pre-registered number.

    ``validity`` is ``check_repro_tests.py``'s file, and ``declared`` are the campaign's
    incomplete tasks (:mod:`devagent.swe.incomplete`).

    ``planned`` are the attempts run again after a fault (decision 9,
    :mod:`devagent.swe.rerun`). Only their record in ``reruns`` counts. One that is in
    ``rerun_declared`` makes its task incomplete, and one that is neither is an error:
    the first record is never used in its place.
    """
    conditions, tasks = list(header["conditions"]), list(header["tasks"])
    records, reruns = list(records), list(reruns)
    final = {(r["task_id"], r["condition"]): r for r in scored(records)}
    again = {(r["task_id"], r["condition"]): r for r in scored(reruns)}
    planned, rerun_declared = set(planned), list(rerun_declared)
    wanted = {(t, c) for t in tasks for c in conditions}
    unknown = (final.keys() | planned) - wanted
    if unknown:
        raise ValueError(f"{len(unknown)} attempt(s) are not in the campaign")
    stray = (again.keys() | {_key(d) for d in rerun_declared}) - planned
    if stray:
        raise ValueError(f"{len(stray)} attempt(s) run again are not in the re-run plan")
    declared = list(declared)
    both = [d for d in declared if _key(d) in final]
    both += [d for d in rerun_declared if _key(d) in again]
    if both:
        raise ValueError(f"{len(both)} attempt(s) are both scored and declared incomplete")
    unfinished = planned - again.keys() - {_key(d) for d in rerun_declared}
    if unfinished:
        raise ValueError(f"{len(unfinished)} planned re-run(s) are neither scored nor declared")
    final = {k: r for k, r in final.items() if k not in planned} | again
    declared = [d for d in declared if _key(d) not in planned] + rerun_declared
    if validity is not None and again:
        # Both campaigns number their attempts from 1, so the same id names two of them.
        # Only the re-run's is in the tables.
        found = (rerun_validity or {"attempts": {}})["attempts"]
        ids = [r["attempt_id"] for r in again.values()]
        validity = {"attempts": {**validity["attempts"], **{i: found.get(i, []) for i in ids}}}

    incomplete = {
        t: missing for t in tasks if (missing := [c for c in conditions if (t, c) not in final])
    }
    complete = [t for t in tasks if t not in incomplete]
    rows = {c: [final[t, c] for t in complete] for c in conditions}
    by_task = {c: {t: final[t, c] for t in tasks if (t, c) in final} for c in ("B1", "P")}

    def on_complete(condition: str) -> dict[str, Record]:
        return {t: by_task[condition][t] for t in complete}

    b1, p = on_complete("B1"), on_complete("P")
    extra = any(t in by_task["B1"] and t in by_task["P"] for t in incomplete)
    first = primary(b1, p)
    only_p, only_b1 = first["only_p_resolved"], first["only_b1_resolved"]
    out = {c: outcomes(r) for c, r in rows.items()}
    all_runs = [*records, *reruns]
    return {
        "campaign": header["campaign_id"],
        "model": header["model"],
        "manifest": header.get("manifest"),
        "conditions": conditions,
        "tasks": len(tasks),
        "complete": len(complete),
        "incomplete": incomplete,
        "declared": declared,
        "code_changes": list(header.get("code_changes") or []),
        "rerun": sorted([list(k) for k in again]),
        "commits": sorted({r["git_revision"]["commit"] for r in final.values()}),
        "graders_disagree": sum(not r["grading"].get("agree", True) for r in final.values()),
        "outcomes": out,
        "primary": first,
        "primary_with_incomplete": primary(by_task["B1"], by_task["P"]) if extra else None,
        "filter": submission_filter(rows["P"]),
        "filter_declared": submission_filter(rows["P"], declared_only=True),
        "secondary": {
            c: {
                "precision": {
                    "value": rate(o["resolved"], o["submitted"]),
                    "ci95": wilson_interval(o["resolved"], o["submitted"]),
                }
            }
            for c, o in out.items()
        },
        "resolved_p_against_b1": {
            "only_p": only_p,
            "only_b1": only_b1,
            "p": mcnemar_exact(only_p, only_b1),
        },
        "debugger": debugger_effect(rows["P"]),
        "test_validity": repro_validity(rows["P"], validity) if validity is not None else None,
        "tampering": {c: tampering(r) for c, r in rows.items()},
        "cost": {
            **{
                c: {k: spread([f(r) for r in rs]) for k, f in COST.items()}
                for c, rs in rows.items()
            },
            "p_against_b1": {
                k: wilcoxon_signed_rank([f(p[t]) - f(b1[t]) for t in complete])
                for k, f in COST.items()
            },
        },
        "reliability": {
            c: reliability(r for r in all_runs if r["condition"] == c) for c in conditions
        },
        "per_task": [
            {
                "task": t,
                **{
                    c: (
                        "not scored"
                        if (t, c) not in final
                        else "resolved"
                        if resolved(final[t, c])
                        else "wrong submission"
                        if wrong_submission(final[t, c])
                        else not_submitted_why(final[t, c])
                    )
                    for c in conditions
                },
            }
            for t in tasks
        ],
    }
