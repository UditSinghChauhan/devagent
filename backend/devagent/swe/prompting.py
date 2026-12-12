"""The task input every DevAgent condition receives (T3).

The input is built from :class:`~devagent.swe.tasks.SweTaskPublic` only: the
issue text, the repository name, and fixed instructions. The builder refuses
any other type at runtime, so evaluation material (gold patch, test patch,
test ids, test command) cannot be passed in, even by a caller that ignores
the annotations.

**Interface rule.** SWE-rebench's leaderboard shows the agent the issue only,
and neither its grader nor mini-swe-agent reads the dataset's ``interface``
column (``docs/DECISIONS.md``, 2026-12-12, "Interface rule"). So no condition
is shown ``interface`` separately: an agent sees the spec only where
``problem_statement`` already contains it. :data:`INTERFACE_SHOWN` records the
rule on every attempt, identically for every condition.

**B1's prompts** are versioned :class:`~devagent.agents.prompts.PromptTemplate`
objects, so each carries a SHA-256 fingerprint of its text. They are kept
short and neutral. Their instructions are a subset of mini-swe-agent's
SWE-bench prompt (B0), plus what our tool set needs: how to finish
(``submit`` / ``abstain``) and which files the harness leaves out of the
patch.
"""

from __future__ import annotations

from dataclasses import dataclass

from devagent.agents.prompts import PromptTemplate
from devagent.swe.patch import PATCH_RULE_VERSION
from devagent.swe.sandbox import WORKDIR
from devagent.swe.tasks import SweTaskPublic

__all__ = [
    "INTERFACE_RULE",
    "INTERFACE_SHOWN",
    "SWE_B1_SYSTEM_V1",
    "SWE_TASK_V1",
    "TaskPrompt",
    "build_task_prompt",
]

#: Whether ``interface`` is shown to agents, and why. Identical for every condition.
INTERFACE_SHOWN = False
INTERFACE_RULE = "issue-only: the official SWE-rebench protocol shows the agent problem_statement"

SWE_B1_SYSTEM_V1 = PromptTemplate(
    prompt_id="swe_b1.system",
    version="v1",
    description="B1 single-agent system prompt (W2).",
    text="""\
You are a software engineer working in a code repository. Use the tools to \
read and search the code, edit and create files, and run commands.
""",
)

SWE_TASK_V1 = PromptTemplate(
    prompt_id="swe.task",
    version="v1",
    description="The task input for DevAgent conditions (W2). Placeholders: {repo}, {issue}.",
    text="""\
<issue>
{issue}
</issue>

The repository {repo} is checked out at {workdir}, and commands run there with the \
project's environment activated.

Make changes to non-test files in {workdir} to resolve the issue, in a way that is \
general and consistent with the codebase. Do not modify tests or configuration \
files (pyproject.toml, setup.cfg, etc.).

When you are done, call `submit`. Your changes are collected from the repository \
automatically; files under a `tests` directory and files named test_*.py, \
*_test.py or conftest.py are left out. If you cannot resolve the issue, call \
`abstain` and give the reason.
""",
)


@dataclass(frozen=True)
class TaskPrompt:
    """The rendered input and everything a run record needs to attribute it."""

    system: str
    user: str
    system_key: str
    system_fingerprint: str
    task_key: str
    task_fingerprint: str
    interface_shown: bool
    interface_rule: str
    patch_rule_version: str

    def describe(self) -> dict[str, object]:
        return {
            "system": {"key": self.system_key, "fingerprint": self.system_fingerprint},
            "task": {"key": self.task_key, "fingerprint": self.task_fingerprint},
            "interface_shown": self.interface_shown,
            "interface_rule": self.interface_rule,
            "patch_rule_version": self.patch_rule_version,
        }


def build_task_prompt(
    task: SweTaskPublic,
    *,
    system: PromptTemplate = SWE_B1_SYSTEM_V1,
    template: PromptTemplate = SWE_TASK_V1,
) -> TaskPrompt:
    """Render the task input for ``task``.

    Raises:
        TypeError: ``task`` is not a :class:`SweTaskPublic`. A
            :class:`~devagent.swe.tasks.SweTask` (which carries both halves)
            and a :class:`~devagent.swe.tasks.SweTaskEval` are both refused.
    """
    if type(task) is not SweTaskPublic:
        raise TypeError(
            f"build_task_prompt takes SweTaskPublic only, not {type(task).__name__}; "
            "evaluation material must never reach a prompt"
        )
    user = template.text.format(issue=task.problem_statement, repo=task.repo, workdir=WORKDIR)
    return TaskPrompt(
        system=system.render(),
        user=user,
        system_key=system.key,
        system_fingerprint=system.fingerprint,
        task_key=template.key,
        task_fingerprint=template.fingerprint,
        interface_shown=INTERFACE_SHOWN,
        interface_rule=INTERFACE_RULE,
        patch_rule_version=PATCH_RULE_VERSION,
    )
