"""P v3's development check: its selection, allowance, test-validity script and summary, offline."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from devagent.swe.sandbox import ExecResult
from devagent.utils.hashing import content_hash

ROOT = Path(__file__).resolve().parents[2]


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f"devagent_{name}_check", ROOT / "scripts" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


runner = _load("run_campaign")
validity = _load("check_repro_tests")
summary = _load("summarise_p_v3_check")

CHECK = "w3-p-v3-check"
TEST = "def test_x():\n    assert f() == 1\n"


# --- the selection and the allowance ---------------------------------------------


def test_the_check_selection_is_the_first_five_valid_tasks_the_control_did_not_use():
    args = runner.argparse.Namespace(select=CHECK, tasks=None, seed=0, pools_file=str(runner.POOLS))

    tasks, held = runner.select(args)

    pool = json.loads(runner.R5_DEVELOPMENT.read_text())
    record = json.loads(runner.P_V3_CHECK_VALIDATION.read_text())
    control = json.loads(runner.CONTROL_VALIDATION.read_text())["control_set"]
    valid = {t["instance_id"] for t in record["tasks"] if t["status"] == "valid"}
    drawn = [e["instance_id"] for e in pool["development"] if e["instance_id"] in valid]
    assert tasks == drawn and len(tasks) == 5 and held == []
    assert not set(tasks) & set(control)
    assert record["manifest_hash"] == pool["manifest_hash"]
    assert CHECK in runner.CLEAN_TREE_SELECTIONS


@pytest.mark.parametrize(
    "extra",
    [
        ["--model", "gemini-3.1-flash-lite"],  # B0 and B1 by default
        ["--model", "gemini-3.1-flash-lite", "--conditions", "P"],
        ["--model", "gemini-3.5-flash-lite", "--conditions", "B1", "P"],
        ["--model", "gemini-3.1-flash-lite", "--conditions", "B1", "P", "--mode", "eval",
         "--manifest", "m.json"],
    ],
)  # fmt: skip
def test_the_check_runs_only_b1_and_p_on_3_1_in_dev_mode(tmp_path, capsys, monkeypatch, extra):
    monkeypatch.setattr(runner, "open_dataset_copy", None)
    monkeypatch.setattr(runner, "GeminiProvider", None)
    records = tmp_path / "r.jsonl"

    code = runner.main(["--name", "t", "--records", str(records), "--select", CHECK, *extra])

    assert code == 2 and f"{CHECK} runs only B1 P" in capsys.readouterr().err
    assert not records.exists()


def test_the_allowance_is_480_on_24_december_only():
    config = json.loads((ROOT / "config" / "rate_limits.json").read_text())
    model = config["models"]["gemini-3.1-flash-lite"]
    later = {o["date"]: o for o in model["daily_overrides"] if o["date"] >= "2026-12-24"}

    assert list(later) == ["2026-12-24"]
    assert later["2026-12-24"]["requests_per_day"] == 480
    assert later["2026-12-24"]["name"] == "w3-p-v3-check-3.1-2026-12-24"
    assert model["requests_per_day"] == 450


# --- the reproduction tests on base and with the gold patch ------------------------


def report(kind):
    body = {
        "fails": '<failure message="AssertionError: assert 0 == 1">x</failure>',
        "import": '<failure message="ImportError: no f">x</failure>',
        "passes": "",
    }[kind]
    return (
        f'<testsuites><testsuite><testcase name="test_x">{body}</testcase></testsuite></testsuites>'
    )


class FakeBox:
    """A container whose pytest outcome depends on whether the gold patch is applied."""

    def __init__(self, base, gold, log):
        self.base, self.gold, self.log = base, gold, log
        self.patched = False

    def __enter__(self):
        self.log.append("start")
        return self

    def __exit__(self, *exc):
        self.log.append("stop")

    def apply_patch(self, diff):
        assert diff == "GOLD"
        self.patched = True
        return SimpleNamespace(applied=True, output="")

    def exec(self, command, **kwargs):
        if kwargs.get("stdin") is not None:
            self.log.append(("write", kwargs["stdin"].decode(), self.patched))
            return ExecResult(0, "", "", False, False, 0.0)
        kind = self.gold if self.patched else self.base
        text = f"out\n\n{validity.REPORT_MARK}\n{report(kind)}\n"
        return ExecResult(0 if kind == "passes" else 1, text, "", False, False, 0.1)


@pytest.mark.parametrize(
    ("base", "gold", "expected"),
    [
        ("fails", "passes", "right"),
        ("fails", "fails", "wrong"),
        ("passes", "passes", "not_valid_on_base"),
        ("import", "passes", "not_valid_on_base"),
    ],
)
def test_a_test_is_right_only_if_it_fails_on_base_and_passes_with_the_gold_patch(
    base, gold, expected
):
    log = []
    task = SimpleNamespace(
        public=SimpleNamespace(docker_image="img"), evaluation=SimpleNamespace(patch="GOLD")
    )

    result = validity.check_version(
        task, "tests/test_x.py", TEST, sandbox_factory=lambda image: FakeBox(base, gold, log)
    )

    assert result["result"] == expected
    # Each run has its own container, and the gold patch goes in before the test.
    assert log == ["start", ("write", TEST, False), "stop", "start", ("write", TEST, True), "stop"]


def test_both_versions_of_a_revised_test_are_checked_and_the_final_one_is_marked():
    revised = TEST + "\n# better\n"
    record = p_record("t0", outcome="revised", revised=revised)

    versions = validity.versions_of(record)

    assert [(v["version"], v["content"], v["final"]) for v in versions] == [
        ("original", TEST, False), ("revised", revised, True),
    ]  # fmt: skip


def test_a_rejected_test_is_checked_but_is_not_final_and_no_test_gives_no_versions():
    rejected = p_record("t0", status="abstained", outcome="rejected", repro=None)
    assert [v["final"] for v in validity.versions_of(rejected)] == [False]
    assert validity.versions_of(p_record("t0", outcome=None, repro=None)) == []


def test_a_record_from_before_the_review_uses_its_one_test():
    record = p_record("t0")
    del record["pipeline"]["test_review"]
    assert [v["version"] for v in validity.versions_of(record)] == ["original"]


# --- the summary and the owner's rule ---------------------------------------------


def base_record(task, condition, status, resolved, cap=None):
    return {
        "attempt_id": f"{task}__{condition}__1", "task_id": task, "condition": condition,
        "status": status, "cap_hit": cap, "superseded": False, "elapsed_s": 120.0,
        "abstain_reason": "why" if status == "abstained" else None,
        "reliability": {"limiter_wait_s": 1.0},
        "usage": {"calls": 40, "input_tokens": 1000, "output_tokens": 50, "thought_tokens": 700},
        "calls": [{"attempts": 41, "stop_reason": "stop"}],
        "grading": {"official": {"resolved": resolved}},
    }  # fmt: skip


def p_record(task, *, status="submitted", resolved=False, pre=False, outcome="kept",
             repro=TEST, revised=None, gate_passed=True, pre_text="diff", codegen_abstained=False,
             cap=None, roles=("testgen", "codegen")):  # fmt: skip
    r = base_record(task, "P", status, resolved, cap)
    final = revised if outcome == "revised" else repro
    r["grading"]["pre"] = {"same_as_final": False, "official": {"resolved": pre}}

    def version(text):
        return {"content": text, "sha256": content_hash(text), "base_exit_code": 1}

    r["pipeline"] = {
        "test_review": None if outcome is None else {
            "outcome": outcome, "verdict": "keep", "path": "tests/test_x.py",
            "original": version(TEST), "revised": version(revised) if revised else None,
        },
        "repro": None if final is None else {"path": "tests/test_x.py", "content": final},
        "gate_runs": [{"passed": gate_passed, "repro_exit_code": 0 if gate_passed else 1}],
        "role_usage": {role: {"calls": 20} for role in roles},
        "roles": [{"role": role} for role in roles],
        "pre_patch": {
            "text": pre_text,
            "info": {"declared": not codegen_abstained and cap is None,
                     **({"codegen_abstained": True} if codegen_abstained else {})},
        },
    }  # fmt: skip
    return r


def checked(records, result="right"):
    return {
        "attempts": {
            r["attempt_id"]: [
                {**{k: v[k] for k in ("version", "final", "sha256")}, "result": result}
                for v in validity.versions_of(r)
            ]
            for r in records if r["condition"] == "P"
        }
    }  # fmt: skip


HEADER = {"campaign_id": CHECK, "model": "m", "tasks": [f"t{i}" for i in range(5)],
          "conditions": ["B1", "P"]}  # fmt: skip


def full(p_records):
    return [*[base_record(f"t{i}", "B1", "submitted", i == 0) for i in range(5)], *p_records]


def abstained(task, **kw):
    return p_record(task, status="abstained", outcome="rejected", repro=None, **kw)


def test_it_goes_on_to_the_freeze_whatever_the_resolved_count():
    records = full([p_record("t0"), *[abstained(f"t{i}") for i in range(1, 5)]])
    s = summary.summarise(HEADER, records, checked(records), b0_requests=[28])
    assert s["conditions"]["P"]["resolved"] == 0
    assert s["decision"].startswith("go on to the freeze steps")


def test_no_submission_from_p_stops():
    records = full([abstained(f"t{i}") for i in range(5)])
    s = summary.summarise(HEADER, records, checked(records), b0_requests=[28])
    assert s["decision"].startswith("stop and report: P submitted on 0 of 5")


@pytest.mark.parametrize(
    ("bad", "result"),
    [
        (p_record("t1", outcome=None, repro=None), "right"),  # no test at all
        (p_record("t1", outcome="rejected"), "right"),  # the reviewer rejected it
        (p_record("t1", gate_passed=False), "right"),  # the test did not pass at the gate
        (p_record("t1"), "not_valid_on_base"),  # the re-run on base contradicts it
    ],
)
def test_a_submission_without_a_valid_test_stops_even_with_attempts_missing(bad, result):
    records = [p_record("t0"), bad]
    found = checked(records)
    for row in found["attempts"][bad["attempt_id"]]:
        row["result"] = result
    s = summary.summarise(HEADER, records, found, b0_requests=[28])
    assert s["decision"].startswith("stop and report: submitted without a valid test: t1")


def test_a_valid_test_that_fails_with_the_gold_patch_is_reported_and_does_not_stop():
    records = full([p_record(f"t{i}") for i in range(5)])
    s = summary.summarise(HEADER, records, checked(records, "wrong"), b0_requests=[28])
    assert s["conditions"]["P"]["submitted_with_a_wrong_test"] == 5
    assert s["decision"].startswith("go on")


def test_unscored_attempts_leave_the_rule_undecided():
    records = full([p_record("t0")])
    s = summary.summarise(HEADER, records, checked(records), b0_requests=[28])
    assert s["decision"].startswith("undecided: 4 attempt(s) not scored")


def test_a_p_test_that_was_never_checked_is_an_error():
    records = full([p_record(f"t{i}") for i in range(5)])
    with pytest.raises(ValueError, match="no validity result"):
        summary.summarise(HEADER, records, {"attempts": {}}, b0_requests=[28])


def test_only_a_real_patch_the_code_generator_stood_by_counts_as_wrong_and_held_back():
    records = full([
        abstained("t0"),  # a wrong patch, held back: the only one that counts
        abstained("t1", pre_text=""),
        abstained("t2", codegen_abstained=True),
        abstained("t3", pre_text="", codegen_abstained=True),
        # A cap before the Code Generator: the diff is the Test Generator's.
        p_record("t4", status="budget_exhausted", cap="wall_time", outcome=None, repro=None,
                 roles=("testgen",)),
    ])  # fmt: skip
    s = summary.summarise(HEADER, records, checked(records), b0_requests=[28])

    p = s["conditions"]["P"]
    assert p["pre_wrong_held_back"] == 1
    assert (p["pre_empty"], p["codegen_abstained"]) == (2, 2)
    assert s["decision"].startswith("stop and report: P submitted on 0 of 5")  # unchanged
    text = summary.render(s)
    assert "wrong and held back: 1" in text
    assert "P-pre empty: 2" in text and "Code Generator abstained: 2" in text


def test_p_attempts_that_ended_on_a_cap_are_listed_apart():
    capped = p_record("t1", status="budget_exhausted", cap="wall_time", pre=True, resolved=True)
    records = full([p_record("t0"), capped, *[abstained(f"t{i}") for i in range(2, 5)]])
    text = summary.render(summary.summarise(HEADER, records, checked(records), b0_requests=[28]))

    section = text.split("## P attempts that ended on a cap")[1].split("##")[0]
    assert "`t1`: wall_time, in codegen" in section and "`t0`" not in section

    records = full([p_record(f"t{i}") for i in range(5)])
    text = summary.render(summary.summarise(HEADER, records, checked(records), b0_requests=[28]))
    assert "None." in text.split("## P attempts that ended on a cap")[1].split("##")[0]


def test_the_table_and_projection():
    p = [p_record("t0", resolved=True, pre=True), abstained("t1", pre=True),
         *[abstained(f"t{i}") for i in range(2, 5)]]  # fmt: skip
    records = full(p)
    records[1] = base_record("t1", "B1", "budget_exhausted", True, cap="calls")
    s = summary.summarise(HEADER, records, checked(records), b0_requests=[26, 30])

    b1, pc = s["conditions"]["B1"], s["conditions"]["P"]
    assert (b1["resolved"], b1["submitted"], b1["wrong_submissions"]) == (2, 4, 3)
    assert (b1["cap_hits"]["calls"], b1["abstained"]) == (1, 0)
    assert (pc["resolved"], pc["wrong_submissions"], pc["abstained"]) == (1, 0, 4)
    assert (pc["pre_resolved"], pc["pre_correct_not_submitted"]) == (2, 1)
    assert pc["pre_wrong_held_back"] == 3
    # B0 28 + B1 41 + P 41 requests per task, on 30 tasks at 450 a day.
    assert s["projection"]["requests_per_task"] == 110
    assert (s["projection"]["requests"], s["projection"]["days"]) == (3300, 8)
    text = summary.render(s)
    assert (
        "| `t1` | B1 | budget_exhausted | yes | – | – | – | 40 | 41 | 2.0 | 700 | calls |" in text
    )
    assert (
        "| `t0` | P | submitted | yes | yes | right | kept | 40 | 41 | 2.0 | 700 | none |" in text
    )
