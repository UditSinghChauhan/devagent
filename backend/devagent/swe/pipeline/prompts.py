"""P's role prompts: B1's prompt, one workflow step per role.

Rule (W3 brief, T5): role prompts contain no task instruction beyond B1's
workflow guidance. So every tool-using role's prompt is B1's task prompt
(:data:`~devagent.swe.prompting.SWE_TASK_V2`) with these changes only:

- the Overview names the role's step of B1's own "Recommended Workflow";
- B1's "Submission" section is replaced by the role's handoff mechanics
  (which tool ends the step, and what the harness does with it); the Code
  Generator and Debugger keep B1's submission rules verbatim;
- the harness appends the typed handoffs it received (code spans, the
  reproduction test, the gate's result) after ``</instructions>``.

Everything else -- the PR description block, Important Boundaries, the
Recommended Workflow list, Tool Call Rules and Environment Details -- is
sliced verbatim from B1's prompt at import, so a change there changes every
role's fingerprint. The system prompt is B1's.

**p-v1** role prompts do not state the role's call budget (B1 is not told its
cap either). **p-v2** (owner, 18 Dec 2026; a P component, B1 unchanged) adds
one paragraph to each tool-using role's "Handing over" section: every turn
shows the calls left for the step, and at a third or fewer the tools narrow
(:data:`~devagent.swe.pipeline.roles.NARROWED_TOOLS`). The harness appends the
budget line after the handoffs and the calls left to each turn's last tool
result.

The Documentation Writer has no tools and does not touch the code: its prompt
asks for the summary text only, which is recorded and never graded. It is the
same in every version.

**p-v3** (plan revision 5, section 6) keeps p-v2's prompts, except that the Test
Generator is told which failures count and how to test a name that does not
exist yet, and adds the Test Reviewer. Its prompt has the PR description, its
one task and the test: it has no tools to read the repository with, so B1's
workflow does not apply to it.
"""

from __future__ import annotations

from dataclasses import dataclass

from devagent.agents.prompts import PromptTemplate
from devagent.swe.pipeline.state import P_GRAPH_VERSION
from devagent.swe.prompting import SWE_B1_SYSTEM_V2, SWE_TASK_V2
from devagent.swe.sandbox import WORKDIR
from devagent.swe.tasks import SweTaskPublic

__all__ = [
    "ROLE_PROMPTS",
    "ROLE_PROMPTS_BY_VERSION",
    "RolePrompt",
    "build_role_prompt",
    "role_prompt_fingerprints",
]

_B1 = SWE_TASK_V2.text


def _between(start: str, end: str) -> str:
    i = _B1.index(start)
    return _B1[i : _B1.index(end, i)]


#: Verbatim from B1's prompt.
_PR = _between("<pr_description>", "<instructions>")
_OVERVIEW = _between("You're a software engineer", "<IMPORTANT>This is an interactive")
_INTERACTIVE = _between("<IMPORTANT>This is an interactive", "For each response:")
_BODY = _between("For each response:", "## Submission")
_SUBMISSION_RULES = _between("<IMPORTANT>\nThe submission must", "If you cannot resolve")


def _role_text(step: str, handoff: str) -> str:
    return (
        _PR
        + "<instructions>\n# Task Instructions\n\n## Overview\n\n"
        + _OVERVIEW
        + "Several engineers work on this PR in turn; each does one step of the Recommended "
        "Workflow below and hands over to the next, who does not see the earlier "
        f"conversations. {step}\n"
        + _INTERACTIVE
        + _BODY
        + "## Handing over\n\n"
        + handoff
        + "</instructions>\n"
    )


EXPLAINER_V1 = PromptTemplate(
    prompt_id="swe_p.explainer",
    version="v1",
    description="P's Code Explainer: B1's prompt, workflow step 1 (W3 T5).",
    text=_role_text(
        "Your step is step 1: analyze the codebase by finding and reading relevant files. "
        "Do not modify any files.",
        "When you have found the code that has to change, call `handoff` with the code spans "
        "(one `path:start-end` per line, paths relative to {workdir}) and a short summary of "
        "what has to change and why. The harness passes the spans' current code and your "
        "summary to the next engineer.\n\n"
        "`localise` ranks the repository's functions and classes against the PR description "
        "and shows the best matches with their code.\n",
    ),
)

TESTGEN_V1 = PromptTemplate(
    prompt_id="swe_p.testgen",
    version="v1",
    description="P's Test Generator: B1's prompt, workflow step 2 (W3 T5).",
    text=_role_text(
        "Your step is step 2: create a script to reproduce the issue. Write it as a pytest "
        "test in a new test file (under a `tests` directory, or named test_*.py), so that it "
        "is not part of the submitted changes. Do not modify non-test files.",
        "When your test fails on the current code because of the issue, call `handoff` with "
        "the test file's path. The harness runs it with `python -m pytest` from {workdir}: "
        "it must fail now, and it is used to check the fix later, so it should pass once the "
        "issue is fixed. If it passes now, the handoff is refused and you can continue.\n",
    ),
)

CODEGEN_V1 = PromptTemplate(
    prompt_id="swe_p.codegen",
    version="v1",
    description="P's Code Generator: B1's prompt, workflow steps 3-5 (W3 T5).",
    text=_role_text(
        "Your steps are 3 to 5: edit the source code to resolve the issue, verify your fix "
        "works by running the reproduction test again, and test edge cases.",
        "When you've completed your work, call `done`. Your changes are collected from the "
        "repository automatically, and the harness checks them: the reproduction test must "
        "pass and related existing tests must not break.\n\n"
        "Do NOT commit your changes.\n\n" + _SUBMISSION_RULES + "If you cannot resolve the "
        "issue, call `abstain` and give the reason.\n",
    ),
)

DEBUGGER_V1 = PromptTemplate(
    prompt_id="swe_p.debugger",
    version="v1",
    description="P's Debugger: B1's prompt, workflow steps 3-5 after a failed check (W3 T5).",
    text=_role_text(
        "Your steps are 3 to 5 again: an earlier engineer edited the source code, and the "
        "harness's check of the change failed (see the result below the instructions). Fix "
        "the source code so the check passes, verify by running the reproduction test, and "
        "test edge cases.",
        "When you've completed your work, call `done`; the harness checks the change again. "
        "Your changes are collected from the repository automatically.\n\n"
        "Do NOT commit your changes.\n\n" + _SUBMISSION_RULES,
    ),
)

DOCWRITER_V1 = PromptTemplate(
    prompt_id="swe_p.docwriter",
    version="v1",
    description="P's Documentation Writer: a summary of the checked change (W3 T5).",
    text=(
        _PR + "<instructions>\nThe change below resolves the PR description and passed its checks. "
        "Write a short summary of it for the pull request: what was wrong, what changed, and "
        "how it was verified. Reply with the summary text only.\n</instructions>\n"
    ),
)


def _calls_rule(narrowed: str) -> str:
    return (
        "\nEach turn shows how many model calls you have left for your step. When a third "
        f"of them or fewer are left, your tools are narrowed to {narrowed}.\n"
    )


def _v2(template: PromptTemplate, step: str, narrowed: str) -> PromptTemplate:
    marker = "</instructions>\n"
    assert template.text.endswith(marker)
    return PromptTemplate(
        prompt_id=template.prompt_id,
        version="v2",
        description=template.description.replace("(W3 T5)", f"(W3 T5; p-v2, {step})"),
        text=template.text[: -len(marker)] + _calls_rule(narrowed) + marker,
    )


_DISPLAY = "calls left and narrowing"
EXPLAINER_V2 = _v2(EXPLAINER_V1, _DISPLAY, "`view_symbol` and `handoff`")
TESTGEN_V2 = _v2(
    TESTGEN_V1, _DISPLAY, "`view_symbol`, `edit` and `create` (test files only) and `handoff`"
)
CODEGEN_V2 = _v2(CODEGEN_V1, _DISPLAY, "`view_symbol`, `edit`, `create` and `done`")
DEBUGGER_V2 = _v2(DEBUGGER_V1, _DISPLAY, "`view_symbol`, `edit`, `create` and `done`")

_TESTGEN_V3_RULE = (
    "\nThe test must fail on the current code for the right reason: a failed check, not an "
    "import, syntax, collection or fixture error, and not a timeout. The same goes for every "
    "test in the file. If the issue asks for a name that does not exist yet, import the module "
    "and use the name inside the test, so that the test fails with an AttributeError or a "
    "TypeError. Without a valid test, no fix can be submitted.\n"
)
_END = "</instructions>\n"
TESTGEN_V3 = PromptTemplate(
    prompt_id="swe_p.testgen",
    version="v3",
    description="P's Test Generator: p-v2's prompt and which failures count (p-v3).",
    text=TESTGEN_V2.text[: -len(_END)] + _TESTGEN_V3_RULE + _END,
)

TEST_REVIEW_V3 = PromptTemplate(
    prompt_id="swe_p.test_review",
    version="v3",
    description="P's Test Reviewer: the issue and the test, nothing else (p-v3).",
    text=(
        _PR + "<instructions>\n# Task Instructions\n\n"
        "Another engineer wrote the pytest test below to reproduce the issue in the PR "
        "description. It fails on the current code. It will be used to check a fix that has not "
        "been written yet: the fix is accepted only if this test passes.\n\n"
        "Decide whether a correct fix of the issue would make this test pass, and whether the "
        "test checks what the issue asks for. Look for expectations the issue does not state: "
        "exact messages, names, files or values, or a particular way to implement the fix.\n\n"
        "Call `review` once with your verdict:\n"
        "- `keep`: the test is right as it is.\n"
        "- `revise`: the test needs a change. Give the complete new content of the test file. It "
        "must still fail on the current code because of the issue, and not with an import, "
        "syntax, collection or fixture error.\n"
        "- `reject`: the test does not check the issue and you cannot correct it.\n\n"
        "You have no other tools: judge from the PR description and the test. Each turn shows "
        "how many model calls you have left for your step.\n" + _END
    ),
)

ROLE_PROMPTS_BY_VERSION: dict[str, dict[str, PromptTemplate]] = {
    "p-v1": {
        "explainer": EXPLAINER_V1,
        "testgen": TESTGEN_V1,
        "codegen": CODEGEN_V1,
        "debugger": DEBUGGER_V1,
        "docwriter": DOCWRITER_V1,
    },
    "p-v2": {
        "explainer": EXPLAINER_V2,
        "testgen": TESTGEN_V2,
        "codegen": CODEGEN_V2,
        "debugger": DEBUGGER_V2,
        "docwriter": DOCWRITER_V1,
    },
    "p-v3": {
        "explainer": EXPLAINER_V2,
        "testgen": TESTGEN_V3,
        "test_review": TEST_REVIEW_V3,
        "codegen": CODEGEN_V2,
        "debugger": DEBUGGER_V2,
        "docwriter": DOCWRITER_V1,
    },
}
#: The current version's role prompts.
ROLE_PROMPTS: dict[str, PromptTemplate] = ROLE_PROMPTS_BY_VERSION[P_GRAPH_VERSION]


@dataclass(frozen=True)
class RolePrompt:
    system: str
    user: str
    key: str
    fingerprint: str


def build_role_prompt(
    role: str, task: SweTaskPublic, handoffs: str = "", version: str = P_GRAPH_VERSION
) -> RolePrompt:
    """The role's prompt for ``task`` under P ``version``, with the harness's ``handoffs`` appended.

    Raises:
        TypeError: ``task`` is not a :class:`SweTaskPublic` (no evaluation material).
    """
    if type(task) is not SweTaskPublic:
        raise TypeError(f"role prompts take SweTaskPublic only, not {type(task).__name__}")
    template = ROLE_PROMPTS_BY_VERSION[version][role]
    user = template.text.format(issue=task.problem_statement, repo=task.repo, workdir=WORKDIR)
    if handoffs:
        user += "\n" + handoffs
    return RolePrompt(SWE_B1_SYSTEM_V2.render(), user, template.key, template.fingerprint)


def role_prompt_fingerprints(version: str = P_GRAPH_VERSION) -> dict[str, dict[str, str]]:
    prints = {
        r: {"key": t.key, "fingerprint": t.fingerprint}
        for r, t in ROLE_PROMPTS_BY_VERSION[version].items()
    }
    prints["system"] = {"key": SWE_B1_SYSTEM_V2.key, "fingerprint": SWE_B1_SYSTEM_V2.fingerprint}
    return prints
