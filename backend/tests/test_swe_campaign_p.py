"""P in the campaign runner: records, P-pre grading, replay, kill and resume (offline)."""

from __future__ import annotations

import shutil
import sys
from functools import partial

import pytest
from swe_local import make_repo
from test_swe_campaign import (  # noqa: F401 - fixtures
    Killed,
    Offline,
    SuspendingClock,
    World,
    base_task,
    respond,
)

from devagent.schemas import LLMRequest, LLMResponse
from devagent.swe.campaign import ExecLog, normalise, replay_record
from devagent.swe.pipeline import P_BUDGETS, run_p
from devagent.swe.tasks import SweTask

PYTEST = f"{sys.executable} -m pytest"
P_FILES = {
    "conftest.py": "",
    "pkg/__init__.py": "",
    "pkg/mod.py": "def f():\n    return 1\n",
    "tests/test_mod.py": "from pkg.mod import f\n\n\ndef test_callable():\n    assert callable(f)\n",
}
REPRO = "from pkg.mod import f\n\n\ndef test_two():\n    assert f() == 2\n"
P_STEPS = [
    [("localise", {})],
    [("handoff", {"spans": "pkg/mod.py:1-2", "summary": "f must return 2"})],
    [("create", {"path": "tests/test_repro.py", "content": REPRO})],
    [("handoff", {"path": "tests/test_repro.py"})],
    [("edit", {"path": "pkg/mod.py", "old": "return 1", "new": "return 2"})],
    [("done", {})],
    [],  # the Documentation Writer: text only
]


class PModel:
    name = "gemini"

    def __init__(self, steps):
        self.steps = list(steps)
        self.requests: list[LLMRequest] = []

    def capabilities(self, model_name):
        from devagent.llm import ProviderCapabilities

        return ProviderCapabilities()

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return respond(request, step)


@pytest.fixture
def pworld(tmp_path, make_settings, base_task):  # noqa: F811
    world = World(tmp_path, make_settings, base_task)
    shutil.rmtree(world.template)
    commit = make_repo(world.template, P_FILES)
    world.task = SweTask(
        base_task.public.model_copy(update={"base_commit": commit}),
        base_task.evaluation,
        base_task.split,
    )
    # p-v2 (:func:`v3_world` runs the current version).
    world.runners = {"P": partial(run_p, root=str(world.root), pytest=PYTEST, version="p-v2")}
    return world


def replay(world, original):
    entries = ExecLog(world.tmp / "work" / "exec" / f"{original['attempt_id']}.jsonl").entries()
    return replay_record(
        original, task=world.task, gateway=world.gateway(Offline()), exec_entries=entries,
        runners=world.runners,
    )  # fmt: skip


def test_a_p_attempt_is_recorded_graded_with_p_pre_and_replays(pworld):
    pworld.campaign(PModel(P_STEPS), conditions=["P"]).run()

    (record,) = pworld.records()
    assert record["condition"] == "P" and record["status"] == "submitted"
    assert record["usage"]["calls"] == 7 and record["tools_version"] == "v2"
    pipeline = record["pipeline"]
    assert pipeline["call_roles"] == [
        "explainer", "explainer", "testgen", "testgen", "codegen", "codegen", "docwriter",
    ]  # fmt: skip
    assert pipeline["role_usage"]["codegen"]["calls"] == 2
    assert pipeline["budgets"] == P_BUDGETS["p-v2"].model_dump(exclude={"test_review"})
    assert "test_review" not in pipeline
    assert record["prompts"]["task"]["graph_version"] == "p-v2"
    assert "explored" not in pipeline["spans"]  # the Explainer handed over
    assert pipeline["gate_runs"][0]["passed"] is True
    assert pipeline["pre_patch"]["info"]["declared"] is True
    assert record["grading"]["pre"] == {"same_as_final": True}
    assert [t["role"] for t in record["tool_calls"]][:2] == ["explainer", "explainer"]
    assert record["tool_calls"][4]["call_index"] == 4
    assert record["prompts"]["task"]["roles"]["codegen"]["fingerprint"]
    metrics = record["grading"]["harness_metrics"]
    assert metrics["calls"] == 7 and metrics["edit_calls"] == 2
    # LangGraph's SQLite checkpointer kept the attempt's steps.
    assert (pworld.tmp / "work" / "pipeline" / f"{record['attempt_id']}.sqlite").exists()
    assert normalise(replay(pworld, record)) == normalise(record)


def test_a_p_v1_record_replays_as_p_v1_under_a_p_v2_default(pworld):
    v1 = partial(
        run_p, root=str(pworld.root), pytest=PYTEST, version="p-v1", budgets=P_BUDGETS["p-v1"]
    )
    pworld.runners = {"P": v1}
    pworld.campaign(PModel(P_STEPS), conditions=["P"]).run()
    (record,) = pworld.records()
    assert record["prompts"]["task"]["graph_version"] == "p-v1"
    assert record["pipeline"]["budgets"]["codegen"] == 18

    # The replay takes the version and budgets from the record, not the runner's defaults.
    pworld.runners = {"P": partial(run_p, root=str(pworld.root), pytest=PYTEST)}
    assert normalise(replay(pworld, record)) == normalise(record)


def test_p_pre_is_graded_separately_when_the_debugger_changed_the_patch(pworld):
    steps = list(P_STEPS)
    steps[4] = [("edit", {"path": "pkg/mod.py", "old": "return 1", "new": "return 3"})]
    steps[6:6] = [
        [("edit", {"path": "pkg/mod.py", "old": "return 3", "new": "return 2"})],
        [("done", {})],
    ]
    pworld.campaign(PModel(steps), conditions=["P"]).run()

    (record,) = pworld.records()
    assert record["status"] == "submitted"
    assert record["grading"]["pre"]["same_as_final"] is False
    assert "official" in record["grading"]["pre"]
    assert any(label.endswith("__pre") for label in pworld.official.calls)
    assert normalise(replay(pworld, record)) == normalise(record)


def test_debugger_rounds_with_identical_input_are_fresh_samples_not_cache_replays(pworld):
    # The 2026-12-18 probe's failure mode: no source edit, so every Debugger
    # round saw the same request. Under campaign-scoped keys each round is
    # sampled again (DECISIONS, 2026-12-18, "Cache keying").
    model = PModel(P_STEPS[:4] + [[("done", {})]] + [[("done", {})]] * 3)
    pworld.campaign(model, conditions=["P"]).run()

    (record,) = pworld.records()
    roles = record["pipeline"]["call_roles"]
    assert record["status"] == "abstained" and roles.count("debugger") == 3
    debugger = [c for role, c in zip(roles, record["calls"]) if role == "debugger"]
    assert [c["cached"] for c in debugger] == [False, False, False]
    assert len(model.requests) == 8
    first, second, third = (r for r, role in zip(model.requests, roles) if role == "debugger")
    # Identical requests: under request-hash keys rounds 2 and 3 were cache hits.
    assert first.prompt == second.prompt == third.prompt
    assert first.history == second.history == third.history
    assert record["cache_keying"] == "campaign-occurrence-v1"
    assert normalise(replay(pworld, record)) == normalise(record)


def test_a_host_suspend_ends_a_p_attempt_as_infrastructure_and_it_is_rerun(pworld):
    clock = SuspendingClock(at=3)  # between the first and second checkpoints
    pworld.campaign(PModel(P_STEPS), conditions=["P"], suspend_watch=clock.watch).run()

    suspended, rerun = pworld.records()
    assert suspended["status"] == "infrastructure"
    assert suspended["infrastructure_reason"] == "host_suspend"
    assert suspended["superseded"] is True and suspended["grading"] is None
    assert suspended["usage"]["calls"] == 2
    assert rerun["status"] == "submitted" and rerun["supersedes"] == suspended["attempt_id"]
    assert [c["cached"] for c in rerun["calls"][:3]] == [True, True, False]
    assert normalise(replay(pworld, rerun)) == normalise(rerun)


def test_a_killed_p_attempt_resumes_from_its_checkpoint_and_replays(pworld):
    pworld.kill_on = "return 2"  # dies right after the Code Generator's edit ran
    with pytest.raises(Killed):
        pworld.campaign(PModel(P_STEPS), conditions=["P"]).run()
    assert pworld.records() == []

    # The lost turn's call comes from the cache; the rest is new.
    pworld.campaign(PModel(P_STEPS[5:]), conditions=["P"]).run()

    (record,) = pworld.records()
    assert record["status"] == "submitted" and record["resumes"] == 1
    assert record["calls"][4]["cached"] is True
    assert "+    return 2" in record["patch"]["text"]
    assert normalise(replay(pworld, record)) == normalise(record)


KEEP = [("review", {"verdict": "keep", "reason": "it checks the issue"})]
REJECT = [("review", {"verdict": "reject", "reason": "it checks something else"})]


@pytest.fixture
def v3_world(pworld):
    pworld.runners = {"P": partial(run_p, root=str(pworld.root), pytest=PYTEST)}
    return pworld


def test_a_p_v3_attempt_records_its_review_and_replays(v3_world):
    v3_world.campaign(PModel([*P_STEPS[:4], KEEP, *P_STEPS[4:]]), conditions=["P"]).run()

    (record,) = v3_world.records()
    pipeline = record["pipeline"]
    assert record["status"] == "submitted"
    assert record["prompts"]["task"]["graph_version"] == "p-v3"
    assert pipeline["budgets"] == P_BUDGETS["p-v3"].model_dump()
    review = pipeline["test_review"]
    assert (review["verdict"], review["outcome"], review["calls"]) == ("keep", "kept", 1)
    assert review["original"]["content"] == REPRO and review["original"]["base_output"]
    assert pipeline["role_usage"]["test_review"]["calls"] == 1
    assert normalise(replay(v3_world, record)) == normalise(record)


def test_a_p_v3_attempt_without_a_valid_test_abstains_with_p_pre_graded_and_replays(v3_world):
    v3_world.campaign(PModel([*P_STEPS[:4], REJECT, *P_STEPS[4:6]]), conditions=["P"]).run()

    (record,) = v3_world.records()
    assert record["outcome"] == "abstained"
    assert record["abstain_reason"] == "no_valid_reproduction_test"
    assert record["patch"]["text"] is None and record["pipeline"]["gate_runs"] == []
    assert "+    return 2" in record["pipeline"]["pre_patch"]["text"]
    assert record["grading"]["pre"]["same_as_final"] is False
    assert "official" in record["grading"]["pre"]
    assert record["pipeline"]["test_review"]["outcome"] == "rejected"
    assert normalise(replay(v3_world, record)) == normalise(record)


ABSTAIN = [("abstain", {"reason": "cannot tell"})]


def test_a_p_v3_code_generator_that_abstains_has_its_edits_graded_as_p_pre(v3_world):
    steps = [*P_STEPS[:4], KEEP, P_STEPS[4], ABSTAIN]
    v3_world.campaign(PModel(steps), conditions=["P"]).run()

    (record,) = v3_world.records()
    assert record["outcome"] == "abstained" and record["patch"]["text"] is None
    pre = record["pipeline"]["pre_patch"]
    assert "+    return 2" in pre["text"] and pre["info"]["codegen_abstained"] is True
    assert record["grading"]["pre"]["same_as_final"] is False
    assert "official" in record["grading"]["pre"]
    assert normalise(replay(v3_world, record)) == normalise(record)


def test_an_abstaining_p_v2_record_has_no_p_pre_and_replays_under_the_p_v3_default(pworld):
    pworld.campaign(PModel([*P_STEPS[:5], ABSTAIN]), conditions=["P"]).run()
    (record,) = pworld.records()
    assert record["pipeline"]["pre_patch"] == {"text": None, "sha256": None, "info": None}
    assert "pre" not in record["grading"]

    pworld.runners = {"P": partial(run_p, root=str(pworld.root), pytest=PYTEST)}
    assert normalise(replay(pworld, record)) == normalise(record)


def test_a_p_v2_record_replays_under_the_p_v3_default(pworld):
    pworld.campaign(PModel(P_STEPS), conditions=["P"]).run()
    (record,) = pworld.records()
    assert record["prompts"]["task"]["graph_version"] == "p-v2"

    pworld.runners = {"P": partial(run_p, root=str(pworld.root), pytest=PYTEST)}
    assert normalise(replay(pworld, record)) == normalise(record)
