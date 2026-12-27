"""P v3 (plan revision 5, section 6): valid tests only, one blind review, no test no submission.

As :mod:`test_swe_pipeline`: the tools, git and pytest run for real in a local
repository; the model is a scripted fake.
"""

# ruff: noqa: F811 - pytest fixtures imported from test_swe_pipeline

from __future__ import annotations

import inspect
import shutil

import pytest
from test_swe_pipeline import (  # noqa: F401 - fixtures
    CREATE_REPRO,
    DOC,
    DONE,
    FIX,
    HANDOFF_SPANS,
    HANDOFF_TEST,
    HAPPY,
    LOCALISE,
    REPRO,
    WRONG,
    Killed,
    _final_view,
    attempt,
    public_task,
    repo,
    step,
)

from devagent.swe.pipeline import P_BUDGETS, P_GRAPH_VERSION, PState, RoleBudgets, run_p

V3 = "p-v3"
NO_TEST = "no_valid_reproduction_test"
UP_TO_TEST = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO, HANDOFF_TEST]
REVISED = "from pkg import mod\n\n\ndef test_f_revised():\n    assert mod.f() == 2\n"
PASSES_ON_BASE = "from pkg.mod import f\n\n\ndef test_f_is_one():\n    assert f() == 1\n"


def review(verdict: str, revised: str = "", reason: str = "it checks the issue"):
    arguments = {"verdict": verdict, "reason": reason}
    if revised:
        arguments["revised_test"] = revised
    return step(("review", arguments))


KEEP = review("keep")


def write_test(content: str):
    return step(("create", {"path": "tests/test_repro.py", "content": content}))


def run_v3(task, repository, script, make_settings, **kwargs):
    return attempt(task, repository, script, make_settings, version=V3, **kwargs)


# ---- the version


def test_p_v3_is_the_default_and_its_budgets_are_the_approved_ones():
    assert P_GRAPH_VERSION == V3
    assert inspect.signature(run_p).parameters["version"].default == V3
    budgets = P_BUDGETS[V3]
    assert budgets.model_dump() == {
        "explainer": 10, "testgen": 14, "test_review": 3, "codegen": 20,
        "debugger_rounds": 3, "debugger": 4, "docwriter": 1,
    }  # fmt: skip
    assert budgets.total == 60
    # The earlier versions have no review.
    assert P_BUDGETS["p-v2"].test_review == P_BUDGETS["p-v1"].test_review == 0


# ---- the review


def test_a_kept_test_is_reviewed_once_before_any_patch_and_the_attempt_submits(
    make_settings, public_task, repo
):
    script = [*UP_TO_TEST, KEEP, FIX, DONE, DOC]
    state, _, _ = run_v3(public_task, repo, script, make_settings)

    assert state.status == "submitted", state.error
    assert state.call_roles == [
        "explainer", "explainer", "testgen", "testgen", "test_review", "codegen", "codegen",
        "docwriter",
    ]  # fmt: skip
    seen = state.test_review
    assert (seen.verdict, seen.outcome, seen.calls) == ("keep", "kept", 1)
    assert seen.reason == "it checks the issue"
    assert seen.original.content == REPRO and seen.original.base_exit_code == 1
    assert "assert 1 == 2" in seen.original.base_output
    assert seen.original.sha256.startswith("sha256:") and seen.revised is None
    assert state.repro.content == REPRO and state.gate_runs[0].passed


def test_the_reviewer_sees_the_issue_and_the_test_and_nothing_else(
    make_settings, public_task, repo
):
    script = [*UP_TO_TEST, KEEP, FIX, DONE, DOC]
    state, _, provider = run_v3(public_task, repo, script, make_settings)

    request = provider.requests[4]
    assert request.history == [] and [t.name for t in request.tools] == ["review"]
    assert public_task.problem_statement in request.prompt
    assert REPRO in request.prompt and "tests/test_repro.py" in request.prompt
    assert "Code Explainer" not in request.prompt
    assert "f returns 1, not 2" not in request.prompt  # the Explainer's summary
    assert "assert 1 == 2" not in request.prompt  # the base run's output
    assert "Model calls left for your step: 3 of 3." in request.prompt
    # The later roles see the test, not the review.
    assert "it checks the issue" not in provider.requests[5].prompt
    assert state.prompt["roles"]["test_review"]["key"] == "swe_p.test_review@v3"


def test_a_valid_revision_replaces_the_test_everywhere(make_settings, public_task, repo):
    script = [*UP_TO_TEST, review("revise", REVISED), FIX, DONE, DOC]
    state, _, provider = run_v3(public_task, repo, script, make_settings)

    seen = state.test_review
    assert (seen.verdict, seen.outcome) == ("revise", "revised")
    assert seen.original.content == REPRO and seen.revised.content == REVISED
    assert seen.revised.base_exit_code == 1 and "test_f_revised" in seen.revised.base_output
    assert seen.original.sha256 != seen.revised.sha256
    assert state.repro.content == REVISED and state.repro.path == "tests/test_repro.py"
    codegen = provider.requests[5].prompt
    assert "test_f_revised" in codegen and "test_f_is_two" not in codegen
    assert state.status == "submitted" and state.gate_runs[0].passed
    assert (repo[0] / "tests/test_repro.py").read_text() == REVISED


@pytest.mark.parametrize(
    ("verdict", "outcome"),
    [
        (review("revise", PASSES_ON_BASE), "revision_invalid"),
        (review("revise", "from pkg.mod import missing\n"), "revision_invalid"),
        (review("reject", reason="it tests something else"), "rejected"),
    ],
)
def test_without_a_valid_test_p_abstains_but_p_pre_is_recorded(
    make_settings, public_task, repo, verdict, outcome
):
    script = [*UP_TO_TEST, verdict, FIX, DONE]
    state, _, provider = run_v3(public_task, repo, script, make_settings)

    assert state.status == "abstained" and state.abstain_reason == NO_TEST
    assert state.test_review.outcome == outcome
    assert (state.test_review.revised is not None) == (outcome == "revision_invalid")
    assert state.repro is None and state.patch is None
    assert "+    return 2" in state.pre_patch and state.pre_patch_info["declared"] is True
    # No gate, no Debugger, no Documentation Writer: nothing could be submitted.
    assert state.gate_runs == [] and state.debug_rounds == 0
    assert state.call_roles[-3:] == ["test_review", "codegen", "codegen"]
    # The invalid test is not left for the Code Generator to follow.
    assert not (repo[0] / "tests/test_repro.py").exists()
    prompt = provider.requests[5].prompt
    assert "No valid reproduction test was handed over" in prompt
    assert "test_f_is_two" not in prompt


def test_an_existing_test_file_is_restored_when_its_test_is_rejected(
    make_settings, public_task, repo
):
    before = (repo[0] / "tests/test_mod.py").read_text()
    extend = step(
        ("run", {"command": "printf '\\n\\ndef test_new():\\n    assert g() == 1\\n' >> "
                            "tests/test_mod.py"})
    )  # fmt: skip
    script = [
        LOCALISE, HANDOFF_SPANS, extend, step(("handoff", {"path": "tests/test_mod.py"})),
        review("reject"), FIX, DONE,
    ]  # fmt: skip
    state, _, _ = run_v3(public_task, repo, script, make_settings)

    assert state.abstain_reason == NO_TEST
    assert (repo[0] / "tests/test_mod.py").read_text() == before


def test_a_reviewer_out_of_calls_keeps_the_original_test(make_settings, public_task, repo):
    chat = step(text="Let me think.")
    script = [*UP_TO_TEST, chat, chat, chat, FIX, DONE, DOC]
    state, _, _ = run_v3(public_task, repo, script, make_settings)

    seen = state.test_review
    assert (seen.verdict, seen.outcome, seen.calls) == (None, "out_of_calls", 3)
    assert state.repro.content == REPRO and state.status == "submitted"


def test_a_malformed_review_is_an_error_the_reviewer_can_correct(make_settings, public_task, repo):
    script = [*UP_TO_TEST, review("maybe"), review("revise"), KEEP, FIX, DONE, DOC]
    state, _, _ = run_v3(public_task, repo, script, make_settings)

    first, second = (t for t in state.tools if t.tool == "review" and not t.ok)
    assert "verdict" in first.error and "revised_test" in second.error
    assert (state.test_review.outcome, state.test_review.calls) == ("kept", 3)


def test_a_test_generator_out_of_calls_means_no_review_and_no_submission(
    make_settings, public_task, repo
):
    budgets = P_BUDGETS[V3].model_copy(update={"testgen": 1})
    script = [LOCALISE, HANDOFF_SPANS, CREATE_REPRO, FIX, DONE]
    state, _, _ = run_v3(public_task, repo, script, make_settings, budgets=budgets)

    assert state.status == "abstained" and state.abstain_reason == NO_TEST
    assert state.test_review is None and "test_review" not in state.call_roles
    assert "+    return 2" in state.pre_patch and state.gate_runs == []


def test_a_code_generator_out_of_calls_without_a_test_still_records_p_pre(
    make_settings, public_task, repo
):
    budgets = P_BUDGETS[V3].model_copy(update={"codegen": 1})
    script = [*UP_TO_TEST, review("reject"), FIX]
    state, _, _ = run_v3(public_task, repo, script, make_settings, budgets=budgets)

    assert state.abstain_reason == NO_TEST and state.pre_patch_info["declared"] is False
    assert "+    return 2" in state.pre_patch


def test_the_review_happens_once_even_when_the_debugger_runs(make_settings, public_task, repo):
    fix_three = step(("edit", {"path": "pkg/mod.py", "old": "return 3", "new": "return 2"}))
    script = [*UP_TO_TEST, KEEP, WRONG, DONE, fix_three, DONE, DOC]
    state, _, _ = run_v3(public_task, repo, script, make_settings)

    assert [g.passed for g in state.gate_runs] == [False, True]
    assert state.call_roles.count("test_review") == 1 and state.status == "submitted"


# ---- P-pre on every scored ending

GIVE_UP = step(("abstain", {"reason": "cannot tell what is wanted"}))


class Clock:
    """A clock that only :meth:`then_jump` moves."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def then_jump(self, respond, seconds: float = 4_000):
        def slow(request):
            self.now += seconds
            return respond(request)

        return slow


def test_an_abstaining_code_generators_edits_are_kept_as_p_pre(make_settings, public_task, repo):
    state, _, _ = run_v3(public_task, repo, [*UP_TO_TEST, KEEP, FIX, GIVE_UP], make_settings)

    assert state.status == "abstained" and state.abstain_reason == "cannot tell what is wanted"
    assert "+    return 2" in state.pre_patch and "test_repro" not in state.pre_patch
    assert state.pre_patch_info["declared"] is False
    assert state.pre_patch_info["codegen_abstained"] is True
    assert state.patch is None and state.gate_runs == []


def test_an_abstaining_code_generator_without_edits_has_an_empty_p_pre(
    make_settings, public_task, repo
):
    state, _, _ = run_v3(public_task, repo, [*UP_TO_TEST, KEEP, GIVE_UP], make_settings)

    assert state.status == "abstained" and state.patch is None
    assert state.pre_patch == "" and state.pre_patch_info["files"] == []
    assert state.pre_patch_info["declared"] is False
    assert state.pre_patch_info["codegen_abstained"] is True


def test_a_time_cap_during_the_code_generator_keeps_its_diff_as_p_pre(
    make_settings, public_task, repo
):
    clock = Clock()
    script = [*UP_TO_TEST, KEEP, clock.then_jump(FIX)]
    state, _, _ = run_v3(public_task, repo, script, make_settings, clock=clock)

    assert (state.status, state.cap_hit) == ("budget_exhausted", "wall_time")
    assert state.finished_roles[-1].role == "codegen"
    assert "+    return 2" in state.pre_patch and state.pre_patch == state.patch
    assert state.pre_patch_info == {**state.patch_info, "declared": False}


def test_a_cap_before_the_code_generator_still_records_p_pre(make_settings, public_task, repo):
    clock = Clock()
    script = [LOCALISE, HANDOFF_SPANS, clock.then_jump(CREATE_REPRO)]
    state, _, _ = run_v3(public_task, repo, script, make_settings, clock=clock)

    assert state.cap_hit == "wall_time" and "codegen" not in state.call_roles
    assert state.pre_patch == state.patch == "" and state.pre_patch_info["declared"] is False


def test_a_cap_in_the_debugger_leaves_the_declared_p_pre_alone(make_settings, public_task, repo):
    clock = Clock()
    fix_three = step(("edit", {"path": "pkg/mod.py", "old": "return 3", "new": "return 2"}))
    script = [*UP_TO_TEST, KEEP, WRONG, DONE, clock.then_jump(fix_three)]
    state, _, _ = run_v3(public_task, repo, script, make_settings, clock=clock)

    assert state.cap_hit == "wall_time" and "+    return 2" in state.patch
    assert "+    return 3" in state.pre_patch and state.pre_patch_info["declared"] is True


@pytest.mark.parametrize("version", ["p-v1", "p-v2"])
@pytest.mark.parametrize("ending", ["abstain", "cap"])
def test_earlier_versions_still_record_no_p_pre_on_these_endings(
    make_settings, public_task, repo, version, ending
):
    clock = Clock()
    last = [FIX, GIVE_UP] if ending == "abstain" else [clock.then_jump(FIX)]
    state, _, _ = attempt(
        public_task, repo, [*UP_TO_TEST, *last], make_settings, version=version, clock=clock
    )

    assert state.status == ("abstained" if ending == "abstain" else "budget_exhausted")
    assert state.pre_patch is None and state.pre_patch_info is None


# ---- what makes a test valid

FIXTURE_ERROR = (
    "import pytest\nfrom pkg.mod import f\n\n\n@pytest.fixture\ndef broken():\n"
    "    raise RuntimeError('no')\n\n\ndef test_f(broken):\n    assert f() == 2\n"
)


@pytest.mark.parametrize(
    ("content", "why"),
    [
        ("from pkg.mod import h\n\n\ndef test_h():\n    assert h() == 2\n", "import"),
        ("def test_h():\n    from pkg.mod import h\n\n    assert h() == 2\n", "ImportError"),
        ("def test_h():\n    import pkg.nothing\n", "ModuleNotFoundError"),
        ("def test_h(:\n    pass\n", "SyntaxError"),
        ("def test_h():\n    compile('a b', 'x', 'exec')\n", "SyntaxError"),
        (FIXTURE_ERROR, "setup"),
        ("import pkg.mod\n\nassert pkg.mod.f() == 2\n", "collect"),
        # One good failure does not carry a broken test in the same file.
        (REPRO + "\n\ndef test_h():\n    import pkg.nothing\n", "ModuleNotFoundError"),
        ("X = 1\n", "no tests"),
        (PASSES_ON_BASE, "passes on the current code"),
    ],
)
def test_a_test_that_does_not_fail_for_the_right_reason_is_refused(
    make_settings, public_task, repo, content, why
):
    budgets = P_BUDGETS[V3].model_copy(update={"testgen": 2})
    script = [LOCALISE, HANDOFF_SPANS, write_test(content), HANDOFF_TEST, FIX, DONE]
    state, _, _ = run_v3(public_task, repo, script, make_settings, budgets=budgets)

    refused = next(t for t in state.tools if t.tool == "handoff" and t.arguments.get("path"))
    assert not refused.ok and "handoff refused" in refused.error
    assert why.lower() in refused.error.lower()
    assert state.repro is None and state.abstain_reason == NO_TEST


@pytest.mark.parametrize(
    "content",
    [
        REPRO,
        # A name the issue asks for: import the module, use the name inside the test.
        "from pkg import mod\n\n\ndef test_h():\n    assert mod.h() == 2\n",
        "from pkg import mod\n\n\ndef test_f():\n    assert mod.f(timeout=1) == 1\n",
        # An assertion about an ImportError is not an import error.
        "import pytest\n\n\ndef test_x():\n    with pytest.raises(ImportError):\n        pass\n",
        # A passing test beside the failing one is fine.
        REPRO + "\n\ndef test_ok():\n    assert True\n",
    ],
)
def test_a_failing_assertion_or_a_missing_name_is_accepted(
    make_settings, public_task, repo, content
):
    script = [LOCALISE, HANDOFF_SPANS, write_test(content), HANDOFF_TEST, KEEP, DONE]
    budgets = RoleBudgets(debugger_rounds=0, test_review=3)
    state, _, _ = run_v3(public_task, repo, script, make_settings, budgets=budgets)

    assert state.repro is not None and state.repro.content == content
    assert "<testsuite" not in state.repro.base_output  # the harness's report is not shown


def test_p_v2_still_accepts_what_it_accepted(make_settings, public_task, repo):
    broken = write_test("from pkg.mod import h\n\n\ndef test_h():\n    assert h() == 2\n")
    script = [LOCALISE, HANDOFF_SPANS, broken, HANDOFF_TEST, DONE]
    budgets = RoleBudgets(debugger_rounds=0)
    state, _, _ = attempt(public_task, repo, script, make_settings, version="p-v2", budgets=budgets)

    assert state.repro.base_exit_code == 2 and state.test_review is None


def test_the_test_generator_is_told_how_to_test_a_name_that_does_not_exist_yet(
    make_settings, public_task, repo
):
    script = [*UP_TO_TEST, KEEP, FIX, DONE, DOC]
    _, _, provider = run_v3(public_task, repo, script, make_settings)

    prompt = provider.requests[2].prompt
    assert "import the module and use the name inside the test" in prompt
    assert "Model calls left for your step: 14 of 14." in prompt


# ---- resume


def test_an_attempt_killed_after_the_review_resumes_without_a_second_one(
    make_settings, public_task, repo, tmp_path
):
    script = [*UP_TO_TEST, review("revise", REVISED), FIX, DONE, DOC]
    root, commit, pristine = repo
    clean = tmp_path / "clean"
    shutil.copytree(pristine, clean)
    whole, _, _ = run_v3(public_task, (clean, commit, pristine), script, make_settings, root=clean)
    saved: list[PState] = []

    def killing_checkpoint(state: PState) -> None:
        saved.append(state.model_copy(deep=True))
        if len(saved) == 5:  # right after the review
            raise Killed()

    with pytest.raises(Killed):
        run_v3(public_task, repo, script, make_settings, checkpoint=killing_checkpoint)
    fresh = tmp_path / "fresh"
    shutil.copytree(pristine, fresh)
    resumed, _, _ = attempt(
        public_task, (fresh, commit, pristine), script[5:], make_settings, root=fresh,
        state=PState.model_validate_json(saved[-1].model_dump_json()),
    )  # fmt: skip

    assert resumed.graph_version == V3 and resumed.call_roles.count("test_review") == 1
    assert _final_view(resumed) == _final_view(whole)
    assert (fresh / "tests/test_repro.py").read_text() == REVISED


def test_the_p_v2_happy_path_script_is_unchanged(make_settings, public_task, repo):
    state, _, _ = attempt(public_task, repo, HAPPY, make_settings, version="p-v2")
    assert state.status == "submitted" and state.budgets == P_BUDGETS["p-v2"]
