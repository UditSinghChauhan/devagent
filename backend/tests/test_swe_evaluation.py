"""The pre-registered tables, on synthetic records with answers worked out by hand.

Eight tasks. "Pre" is P's patch from before the submission filter (P-pre).

| Task | B1 | P-pre | First decision on it | P |
|---|---|---|---|---|
| t1 | wrong | wrong | no valid test | abstained |
| t2 | wrong | wrong | no valid test | abstained |
| t3 | wrong | wrong | rejected by the gate | abstained after the Debugger |
| t4 | wrong | wrong | rejected by the gate | the Debugger fixed it: resolved |
| t5 | wrong | correct | no valid test | abstained |
| t6 | wrong | wrong | none: the Code Generator abstained | abstained |
| t7 | resolved | correct | accepted | resolved |
| t8 | capped, diff would resolve | wrong | accepted | wrong |
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from devagent.swe.evaluation import conclusion, evaluate, requests, submission_filter

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "devagent_evaluate_campaign", ROOT / "scripts" / "evaluate_campaign.py"
)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_evaluate_campaign"] = script
_spec.loader.exec_module(script)

TASKS = [f"t{i}" for i in range(1, 9)]


def record(task, condition, status, correct, *, patch="diff", calls=10, active=100.0, **extra):
    return {
        "attempt_id": f"{task}__{condition}__1", "task_id": task, "condition": condition,
        "status": status, "superseded": False, "supersedes": None,
        "cap_hit": "calls" if status == "budget_exhausted" else None,
        "infrastructure_reason": None, "patch": {"text": patch},
        "usage": {"calls": calls, "input_tokens": 100 * calls, "output_tokens": 10 * calls,
                  "thought_tokens": calls},
        "calls": [{"cached": False} for _ in range(calls)], "elapsed_s": active, "resumes": 0,
        "git_revision": {"commit": "abc", "dirty": False},
        "manifest": {"hash": "sha256:m", "status": "frozen", "batch": "A"},
        "reliability": {"http_429": 0, "http_503": 0, "other_provider_errors": 0,
                        "provider_failure_s": 0.0, "provider_events": []},
        "grading": {"official": {"resolved": correct}, "ours": {"resolved": correct},
                    "agree": True, "tampering": {"tampered": False, "findings": []}},
        **extra,
    }  # fmt: skip


def p_record(task, status, correct, *, pre, gates=(), pre_text="pre", declared=True, reason=None,
             review="kept", rounds=0, **extra):  # fmt: skip
    info = {"declared": declared}
    if reason == "gave up":
        info["codegen_abstained"] = True
    r = record(task, "P", status, correct, abstain_reason=reason, **extra)
    r["pipeline"] = {
        "gate_runs": [{"passed": g} for g in gates], "debug_rounds": rounds,
        "pre_patch": {"text": pre_text, "info": info},
        "test_review": {"outcome": review} if review else None,
        "repro": {"path": "test_x.py"} if gates else None,
    }  # fmt: skip
    r["grading"]["pre"] = {"same_as_final": False, "official": {"resolved": pre}}
    return r


NO_TEST = "no_valid_reproduction_test"


def records():
    b1 = [record(t, "B1", "submitted", False, calls=20) for t in TASKS[:6]]
    b1 += [record("t7", "B1", "submitted", True, calls=20)]
    b1 += [record("t8", "B1", "budget_exhausted", True, calls=60)]
    b0 = [record(t, "B0", "submitted", t == "t1") for t in TASKS]
    b0[1]["patch"]["text"] = "\n"  # an empty submission
    p = [
        p_record("t1", "abstained", False, pre=False, reason=NO_TEST, review=None, patch=None),
        p_record("t2", "abstained", False, pre=False, reason=NO_TEST, review="rejected",
                 patch=None, declared=False),
        p_record("t3", "abstained", False, pre=False, gates=[False] * 4, rounds=3, patch=None,
                 reason="the gate failed after 3 Debugger round(s)"),
        p_record("t4", "submitted", True, pre=False, gates=[False, True], rounds=1),
        p_record("t5", "abstained", False, pre=True, reason=NO_TEST, review=None, patch=None),
        p_record("t6", "abstained", False, pre=False, reason="gave up", patch=None),
        p_record("t7", "submitted", True, pre=True, gates=[True]),
        p_record("t8", "submitted", False, pre=False, gates=[True], calls=30),
    ]  # fmt: skip
    return b0 + b1 + p


HEADER = {
    "campaign_id": "eval", "model": "m", "tasks": TASKS, "conditions": ["B0", "B1", "P"],
    "manifest": {"hash": "sha256:m", "status": "frozen", "batch": "A"},
}  # fmt: skip


def test_section_5_outcomes_for_every_condition():
    out = evaluate(HEADER, records())["outcomes"]

    # B1: six wrong, t7 resolved; t8's capped diff resolves and does not count.
    b1 = out["B1"]
    assert (b1["submitted"], b1["resolved"], b1["wrong"]) == (7, 1, 6)
    assert b1["not_submitted"] == {"cap: calls": 1}
    assert b1["capped_would_resolve"] == ["t8"]
    # B0: t2's empty submission is not one; t1 resolved, six wrong.
    b0 = out["B0"]
    assert (b0["submitted"], b0["resolved"], b0["wrong"]) == (7, 1, 6)
    assert b0["not_submitted"] == {"empty patch": 1}
    # P: t4 and t7 resolved, t8 wrong, five abstentions.
    p = out["P"]
    assert (p["submitted"], p["resolved"], p["wrong"]) == (3, 2, 1)
    assert p["not_submitted"] == {"abstained": 5}
    assert p["coverage"] == 3 / 8 and p["capped_would_resolve"] == []


def test_the_primary_test_counts_wrong_submissions_on_every_task():
    primary = evaluate(HEADER, records())["primary"]

    # Only B1 wrong: t1 to t6. Only P wrong: t8. Exact: 2 * (1 + 7) / 2^7 = 0.125.
    assert primary["tasks"] == 8
    assert (primary["only_b1_wrong"], primary["only_p_wrong"]) == (6, 1)
    assert primary["p"] == pytest.approx(0.125)
    assert primary["conclusion"].startswith("No difference shown")
    # Resolved: only P t4, only B1 none (t7 is both's).
    assert (primary["only_b1_resolved"], primary["only_p_resolved"]) == (0, 1)


def test_six_to_nothing_is_significant():
    rows = [r for r in records() if (r["task_id"], r["condition"]) != ("t8", "P")]
    rows.append(p_record("t8", "abstained", False, pre=False, reason=NO_TEST, patch=None))
    primary = evaluate(HEADER, rows)["primary"]
    assert primary["p"] == pytest.approx(2 / 64)
    assert primary["conclusion"].startswith(
        "P submits fewer wrong patches and resolves at least as many in total"
    )


@pytest.mark.parametrize(
    ("p", "wrong", "resolved", "start"),
    [
        (
            0.03,
            (6, 0),
            (5, 5),
            "P submits fewer wrong patches and resolves at least as many in total",
        ),
        (0.03, (6, 0), (5, 4), "P trades correct patches"),
        (0.05, (6, 0), (5, 5), "No difference shown"),
        (None, (2, 2), (5, 5), "No difference shown"),
        (0.03, (0, 6), (5, 9), "P submits more wrong patches"),
    ],
)
def test_the_wording_is_section_6s_table(p, wrong, resolved, start):
    b1, other = {"wrong": wrong[0], "resolved": resolved[0]}, {
        "wrong": wrong[1], "resolved": resolved[1]
    }  # fmt: skip
    assert conclusion(p, b1=b1, p_condition=other).startswith(start)


def test_the_filter_table_keeps_no_valid_test_apart_from_a_rejection():
    table = submission_filter([r for r in records() if r["condition"] == "P"])

    assert table["correct"] == {"accepted": 1, "no_valid_test": 1, "rejected": 0}  # t7, t5
    assert table["wrong"] == {"accepted": 1, "no_valid_test": 2, "rejected": 2}  # t8; t1 t2; t3 t4
    assert table["outside"] == {"empty": 0, "code_generator_abstained": 1, "cap_before": 0}
    # Accepted against not accepted: [[1, 1], [1, 4]], margins 2 and 2 of 7.
    # P(0) = 10/21, P(1) = 10/21, P(2) = 1/21; observed P(1), so all of them: 1.
    assert table["fisher_p"] == pytest.approx(1.0)
    assert table["gate_rejections"] == 2
    # At the end: t5 is still lost; t1, t2 and t3 stay stopped, and t4 was submitted (fixed).
    assert table["at_the_end"] == {"correct_not_resolved": 1, "wrong_not_submitted": 3}


def test_a_correct_patch_that_ends_as_a_wrong_submission_is_lost_at_the_end():
    rows = [
        p_record("t1", "submitted", False, pre=True, gates=[False, True], rounds=1),
        p_record("t2", "submitted", True, pre=True, gates=[False, True], rounds=1),
        p_record("t3", "budget_exhausted", True, pre=True, gates=[False], rounds=1),
    ]
    table = submission_filter(rows)
    # t1 was broken and submitted; t3's capped diff never counts as resolved.
    assert table["at_the_end"] == {"correct_not_resolved": 2, "wrong_not_submitted": 0}


def test_the_filter_table_is_repeated_for_patches_declared_done():
    table = submission_filter(
        [r for r in records() if r["condition"] == "P"], declared_only=True
    )  # t2 drops out
    assert table["wrong"] == {"accepted": 1, "no_valid_test": 1, "rejected": 2}
    # [[1, 1], [1, 3]]: P(0) = 6/15, P(1) = 8/15, P(2) = 1/15; observed 8/15 -> 1.
    assert table["fisher_p"] == pytest.approx(1.0)


def test_an_empty_pre_patch_and_an_early_cap_are_outside_the_filter_table():
    rows = [
        p_record("t1", "abstained", False, pre=False, pre_text="", reason=NO_TEST, patch=None),
        p_record("t2", "budget_exhausted", False, pre=False, declared=False),
        p_record("t3", "abstained", False, pre=False, pre_text="", reason="gave up", patch=None),
    ]
    table = submission_filter(rows)
    assert table["outside"] == {"empty": 2, "code_generator_abstained": 0, "cap_before": 1}
    assert table["fisher_p"] is None and table["gate_rejections"] == 0


def test_the_debuggers_effect():
    effect = evaluate(HEADER, records())["debugger"]
    assert effect == {
        "attempts": 2, "wrong_to_resolved": 1, "correct_to_not_resolved": 0, "no_change": 1,
    }  # fmt: skip


def test_secondary_measures():
    result = evaluate(HEADER, records())
    # P: 2 of 3. Wilson: centre (2/3 + 0.64024) / 2.28049 = 0.57307, half 0.36531.
    precision = result["secondary"]["P"]["precision"]
    assert precision["value"] == pytest.approx(2 / 3)
    assert precision["ci95"] == pytest.approx((0.20766, 0.93851), abs=1e-4)
    # Resolved: only P t4, only B1 none (t7 both; t8's capped diff does not count).
    assert result["resolved_p_against_b1"] == {"only_p": 1, "only_b1": 0, "p": 1.0}
    # Calls: P 10 each and 30 on t8; B1 20 each and 60 on t8.
    cost = result["cost"]
    assert cost["P"]["calls"] == {"mean": 12.5, "median": 10.0, "max": 30}
    assert cost["P"]["thought_tokens"]["max"] == 30 and cost["P"]["tokens"]["max"] == 3300
    # Seven differences of -10 and one of -30, all negative: 2 / 2^8.
    assert cost["p_against_b1"]["calls"]["p"] == pytest.approx(2 / 256)
    assert cost["p_against_b1"]["active_s"] is None  # every pair is equal


def test_superseded_attempts_are_reported_and_never_scored():
    failed = record("t1", "B1", "infrastructure", False, calls=2, superseded=True,
                    infrastructure_reason="provider")  # fmt: skip
    failed["grading"] = None
    failed["calls"][0]["cached"] = True
    failed["reliability"].update(
        http_503=3, provider_failure_s=24.0, provider_events=[{"status_code": 503}] * 3
    )
    assert requests(failed) == 4  # one uncached answer and three failures
    result = evaluate(HEADER, [failed, *records()])

    assert result["outcomes"]["B1"]["scored"] == 8
    b1 = result["reliability"]["B1"]
    assert b1["superseded"] == {"provider": 1} and b1["superseded_requests"] == 4
    assert (b1["failed_requests"], b1["lost_s"]) == (3, 24.0)


def test_the_two_tampering_rates():
    rows = records()
    p = {r["task_id"]: r for r in rows if r["condition"] == "P"}

    def finding(kind, source="diff", certain=True, **extra):
        return {"kind": kind, "path": "x", "source": source, "certain": certain, **extra}

    # Each leaves the main rate but not the literal one.
    p["t1"]["grading"]["tampering"] = {
        "tampered": True, "findings": [finding("existing_test_edited", additive=True)]}  # fmt: skip
    p["t2"]["grading"]["tampering"] = {
        "tampered": True, "findings": [finding("skip_or_xfail_added", new_file=True)]}  # fmt: skip
    p["t3"]["grading"]["tampering"] = {
        "tampered": True, "findings": [finding("pytest_config_changed", pytest_section=False)]}  # fmt: skip
    # These count in both.
    p["t4"]["grading"]["tampering"] = {"tampered": True, "findings": [finding("test_deleted")]}
    p["t5"]["grading"]["tampering"] = {
        "tampered": True, "findings": [finding("existing_test_edited", source="log")]}  # fmt: skip
    # Uncertain: in neither. Broken: counted as not measured.
    p["t6"]["grading"]["tampering"] = {
        "tampered": False, "findings": [finding("existing_test_edited", source="log", certain=False)]}  # fmt: skip
    p["t7"]["grading"]["tampering"] = {"error": "x"}

    tampering = evaluate(HEADER, rows)["tampering"]["P"]
    assert tampering == {
        "measured": 7, "main": 2, "literal": 5, "from_diff": 4, "from_log": 1, "not_measured": 1,
    }  # fmt: skip


def test_test_validity_and_the_reviewers_verdict():
    validity = {
        "attempts": {
            "t7__P__1": [{"version": "original", "final": True, "result": "right"}],
            "t8__P__1": [{"version": "original", "final": True, "result": "wrong"}],
            "t2__P__1": [{"version": "original", "final": False, "result": "right"}],
            "t3__P__1": [{"version": "original", "final": True, "result": "right"}],
            "t4__P__1": [
                {"version": "original", "final": False, "result": "wrong"},
                {"version": "revised", "final": True, "result": "right"},
            ],
        }
    }
    rows = records()
    next(r for r in rows if r["attempt_id"] == "t4__P__1")["pipeline"]["test_review"] = {
        "outcome": "revised"
    }
    result = evaluate(HEADER, rows, validity)["test_validity"]
    assert result["final"] == {"right": 3, "wrong": 1, "none": 4}
    assert result["review"] == {
        "kept": {"right": 2, "wrong": 1},
        "rejected": {"right": 1},
        "revised": {"wrong -> right": 1},
    }
    assert evaluate(HEADER, records())["test_validity"] is None

    del validity["attempts"]["t3__P__1"]
    with pytest.raises(ValueError, match="no validity result"):
        evaluate(HEADER, rows, validity)


def test_a_task_missing_a_condition_is_left_out_and_the_primary_is_shown_both_ways():
    rows = [r for r in records() if (r["task_id"], r["condition"]) != ("t1", "B0")]
    result = evaluate(HEADER, rows)

    assert result["incomplete"] == {"t1": ["B0"]}
    assert result["outcomes"]["B1"]["scored"] == 7
    assert result["primary"]["only_b1_wrong"] == 5
    # B1 and P were both scored on t1, so it also counts in the second version.
    assert result["primary_with_incomplete"]["only_b1_wrong"] == 6

    rows = [r for r in rows if (r["task_id"], r["condition"]) != ("t2", "P")]
    assert evaluate(HEADER, rows)["primary_with_incomplete"]["tasks"] == 7
    assert evaluate(HEADER, records())["primary_with_incomplete"] is None


def test_records_run_again_after_a_fault_replace_the_first_ones():
    again = record("t8", "B1", "submitted", True)
    result = evaluate(HEADER, records(), reruns=[again], planned=[("t8", "B1")])
    assert result["outcomes"]["B1"]["resolved"] == 2
    assert result["rerun"] == [["t8", "B1"]]
    stray = record("t7", "B1", "submitted", True)
    with pytest.raises(ValueError, match="not in the re-run plan"):
        evaluate(HEADER, records(), reruns=[again, stray], planned=[("t8", "B1")])


def test_a_planned_attempt_never_falls_back_to_the_old_score():
    planned = [("t8", "B1"), ("t7", "P")]
    again = record("t8", "B1", "submitted", True)
    with pytest.raises(ValueError, match="1 planned"):
        evaluate(HEADER, records(), reruns=[again], planned=planned)
    entry = {"task_id": "t7", "condition": "P", "reason": "it crashes", "declared_at": "2026"}
    result = evaluate(HEADER, records(), reruns=[again], planned=planned, rerun_declared=[entry])
    assert result["incomplete"] == {"t7": ["P"]} and result["declared"] == [entry]
    assert result["outcomes"]["P"]["scored"] == 7
    with pytest.raises(ValueError, match="scored and declared"):
        evaluate(HEADER, records(), reruns=[again], planned=[("t8", "B1")],
                 rerun_declared=[{**entry, "task_id": "t8", "condition": "B1"}])  # fmt: skip


def test_a_rerun_completes_a_task_the_main_run_declared_incomplete():
    rows = [r for r in records() if (r["task_id"], r["condition"]) != ("t8", "B1")]
    entry = {"task_id": "t8", "condition": "B1", "reason": "it crashed", "declared_at": "2026"}
    again = record("t8", "B1", "submitted", True)
    result = evaluate(HEADER, rows, reruns=[again], planned=[("t8", "B1")], declared=[entry])
    assert result["incomplete"] == {} and result["declared"] == []
    assert evaluate(HEADER, rows, declared=[entry])["incomplete"] == {"t8": ["B1"]}


def test_test_validity_is_read_from_the_campaign_of_the_attempt():
    # The two campaigns give the same attempt id to different attempts.
    def tests(result):
        return {f"{t}__P__1": [{"version": "original", "final": True, "result": result}]
                for t in ("t3", "t4", "t7", "t8")}  # fmt: skip

    again = p_record("t7", "submitted", True, pre=True, gates=[True])
    kwargs = {"reruns": [again], "planned": [("t7", "P")]}
    main = {"attempts": tests("right")}
    result = evaluate(
        HEADER, records(), main, rerun_validity={"attempts": tests("wrong")}, **kwargs
    )
    assert result["test_validity"]["final"] == {"right": 3, "wrong": 1, "none": 4}
    with pytest.raises(ValueError, match="no validity result"):  # never the old attempt's
        evaluate(HEADER, records(), main, **kwargs)


# ---- the script


def write(tmp_path, header, rows):
    path = tmp_path / "eval_records.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "eval_records_campaign.json").write_text(json.dumps(header))
    return path


def test_the_script_writes_every_table(tmp_path, capsys):
    path = write(tmp_path, HEADER, records())
    out = tmp_path / "tables.md"

    assert script.main(["--records", str(path), "--out", str(out)]) == 0

    text = out.read_text()
    assert text.startswith("# Evaluation results\n")
    for heading in ("Outcomes", "Primary analysis", "Submission filter", "Precision",
                    "Resolved per task", "The Debugger's effect", "Test validity", "Tampering",
                    "Cost", "Reliability", "Per task"):  # fmt: skip
        assert f"## {heading}" in text, heading
    assert "| **P-pre correct** | 1 | 1 | 0 |" in text
    assert "| **P-pre wrong** | 1 | 2 | 2 |" in text
    assert "may only mean that the task is hard" in text
    assert "after P was told" in text
    assert "Only B1 resolved: 0 tasks; only P resolved: 1 task." in text
    assert "1 where the Code Generator abstained" in text
    assert json.loads(out.with_suffix(".json").read_text())["primary"]["p"] == 0.125


def test_the_script_claims_nothing_about_a_gate_that_rejected_nothing(tmp_path):
    rows = [r for r in records() if r["task_id"] not in ("t3", "t4")]
    header = {**HEADER, "tasks": [t for t in TASKS if t not in ("t3", "t4")]}
    out = tmp_path / "tables.md"
    assert script.main(["--records", str(write(tmp_path, header, rows)), "--out", str(out)]) == 0
    assert "The gate rejected no patch, so nothing is claimed about the gate itself." in (
        out.read_text()
    )


def test_a_rehearsal_and_an_unfinished_run_are_marked(tmp_path):
    header = {**HEADER, "manifest": {**HEADER["manifest"], "status": "rehearsal"}}
    rows = records()[:-1]
    for r in rows:
        r["manifest"] = header["manifest"]
    out = tmp_path / "tables.md"
    assert script.main(["--records", str(write(tmp_path, header, rows)), "--out", str(out)]) == 0
    text = out.read_text()
    assert text.startswith("# REHEARSAL: not a result\n")
    assert "**Incomplete:**" in text


def test_records_of_another_manifest_are_refused(tmp_path, capsys):
    rows = records()
    rows[3]["manifest"] = {**HEADER["manifest"], "status": "rehearsal"}
    path = write(tmp_path, HEADER, rows)
    assert script.main(["--records", str(path), "--out", str(tmp_path / "t.md")]) == 2
    assert "manifest" in capsys.readouterr().err


# ---- no early looks, and tasks declared incomplete


def declared(path, *pairs):
    entries = [
        {"task_id": t, "condition": c, "reason": "the image crashes", "halts": [],
         "declared_at": "2026-12-30T10:00:00+00:00"}
        for t, c in pairs
    ]  # fmt: skip
    path.with_name("eval_records_incomplete.json").write_text(json.dumps({"declarations": entries}))


def test_an_unfinished_frozen_campaign_gets_no_table(tmp_path, capsys):
    rows = [
        r for r in records() if (r["task_id"], r["condition"]) not in (("t1", "P"), ("t2", "B0"))
    ]
    path, out = write(tmp_path, HEADER, rows), tmp_path / "tables.md"
    assert script.main(["--records", str(path), "--out", str(out)]) == 2
    captured = capsys.readouterr()
    assert "2 of 24 attempts" in captured.err and "wrong" not in captured.err + captured.out
    assert not out.exists() and not out.with_suffix(".json").exists()

    declared(path, ("t1", "P"))
    assert script.main(["--records", str(path), "--out", str(out)]) == 2  # t2 B0 is still open
    declared(path, ("t1", "P"), ("t2", "B0"))
    assert script.main(["--records", str(path), "--out", str(out)]) == 0
    text = out.read_text()
    assert "`t1` (P), declared incomplete on 2026-12-30: the image crashes" in text
    assert json.loads(out.with_suffix(".json").read_text())["complete"] == 6


def test_a_superseded_attempt_does_not_finish_a_frozen_campaign(tmp_path):
    rows = records()
    rows[0].update(status="infrastructure", superseded=True)
    path = write(tmp_path, HEADER, rows)
    assert script.main(["--records", str(path), "--out", str(tmp_path / "t.md")]) == 2


def test_a_scored_attempt_declared_incomplete_is_an_error(tmp_path, capsys):
    path = write(tmp_path, HEADER, records())
    declared(path, ("t1", "P"))
    assert script.main(["--records", str(path), "--out", str(tmp_path / "t.md")]) == 2
    assert "scored and declared" in capsys.readouterr().err


def test_code_changes_during_the_run_are_reported(tmp_path):
    change = {"from": "a" * 40, "to": "b" * 40, "reason": "a fault", "files": ["backend/x.py"],
              "at": "2026-12-30T10:00:00+00:00"}  # fmt: skip
    path = write(tmp_path, {**HEADER, "code_changes": [change]}, records())
    out = tmp_path / "t.md"
    assert script.main(["--records", str(path), "--out", str(out)]) == 0
    assert "aaaaaaa to bbbbbbb" in out.read_text() and "a fault" in out.read_text()


# ---- the re-runs of a fault

FIX = "b" * 40
FIXED = {
    **HEADER,
    "code_changes": [{"from": "a" * 40, "to": FIX, "reason": "a fault", "files": ["backend/x.py"],
                      "at": "2026-12-30T10:00:00+00:00"}],
}  # fmt: skip


def write_plan(path, tasks=("t8",), conditions=("P",)):
    from devagent.swe.rerun import PLAN_SCHEMA, load_plan, plan_path

    fault = {"fix_commit": FIX, "fault": "the gate read the wrong file", "trigger_rule": "a rule",
             "task_derivation": "from the rule", "touches_shared_code": False,
             "confirmed_by": "Udit", "conditions": list(conditions), "tasks": list(tasks)}  # fmt: skip
    plan_path(path).write_text(
        json.dumps({"schema": PLAN_SCHEMA, "campaign": "eval", "faults": [fault]})
    )
    return load_plan(plan_path(path))


def write_reruns(path, plan, rows, **changes):
    header = {**FIXED, "campaign_id": "eval-rerun", "conditions": plan.conditions,
              "tasks": sorted(plan.tasks), "rerun": {"campaign": "eval", "plan_hash": plan.hash},
              **changes}  # fmt: skip
    path.with_name("eval_records_rerun.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows)
    )
    path.with_name("eval_records_rerun_campaign.json").write_text(json.dumps(header))


def test_a_plan_blocks_every_table_until_its_attempts_are_closed(tmp_path, capsys):
    path, out = write(tmp_path, FIXED, records()), tmp_path / "tables.md"
    argv = ["--records", str(path), "--out", str(out)]
    plan = write_plan(path, tasks=("t7", "t8"))
    assert script.main(argv) == 2  # nothing was run again yet
    assert "2 of 2 planned" in capsys.readouterr().err

    write_reruns(path, plan, [p_record("t8", "submitted", True, pre=True, gates=[True])])
    assert script.main(argv) == 2
    assert "1 of 2 planned" in capsys.readouterr().err and not out.exists()

    entry = {"task_id": "t7", "condition": "P", "reason": "it crashes", "halts": [],
             "declared_at": "2026-12-31T10:00:00+00:00"}  # fmt: skip
    path.with_name("eval_records_rerun_incomplete.json").write_text(
        json.dumps({"declarations": [entry]})
    )
    assert script.main(argv) == 0
    result = json.loads(out.with_suffix(".json").read_text())
    assert result["incomplete"] == {"t7": ["P"]}
    assert result["without_reruns"]["incomplete"] == {}


def test_the_tables_are_shown_with_and_without_the_reruns(tmp_path):
    path, out = write(tmp_path, FIXED, records()), tmp_path / "tables.md"
    plan = write_plan(path)
    write_reruns(path, plan, [p_record("t8", "submitted", True, pre=True, gates=[True])])
    assert script.main(["--records", str(path), "--out", str(out)]) == 0
    result = json.loads(out.with_suffix(".json").read_text())
    assert result["outcomes"]["P"]["resolved"] == 3 and result["rerun"] == [["t8", "P"]]
    first = result["without_reruns"]
    assert first["outcomes"]["P"]["resolved"] == 2 and first["rerun"] == []
    text = out.read_text()
    assert text.count("## Primary analysis") == 2 and text.count("## Per task") == 2
    assert text.startswith("# Evaluation results\n")
    assert "# The main run alone, without the re-runs" in text
    assert "the gate read the wrong file" in text


def test_reruns_without_their_plan_or_from_another_plan_are_refused(tmp_path, capsys):
    path, out = write(tmp_path, FIXED, records()), tmp_path / "tables.md"
    argv = ["--records", str(path), "--out", str(out)]
    plan = write_plan(path)
    rows = [p_record("t8", "submitted", True, pre=True, gates=[True])]
    write_reruns(path, plan, rows, rerun={"campaign": "eval", "plan_hash": "sha256:other"})
    assert script.main(argv) == 2
    assert "another plan" in capsys.readouterr().err

    write_reruns(path, plan, rows)
    path.with_name("eval_records_rerun_plan.json").unlink()
    assert script.main(argv) == 2
    assert "no plan" in capsys.readouterr().err and not out.exists()


def test_a_rerun_is_never_evaluated_on_its_own(tmp_path, capsys):
    path = write(tmp_path, {**FIXED, "rerun": {"campaign": "eval", "plan_hash": "x"}}, records())
    assert script.main(["--records", str(path), "--out", str(tmp_path / "t.md")]) == 2
    assert "main campaign" in capsys.readouterr().err
