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
objects, so each carries a SHA-256 fingerprint of its text. From v2 they are
mini-swe-agent's SWE-bench prompt (B0's) section by section, changed only where
B1's tools work differently from B0's single ``bash`` tool and ``patch.txt``
submission: B1 = B0's guidance + tool mechanics (``docs/DECISIONS.md``,
"B1's prompt v2"). v1 is kept so earlier records still name a defined text.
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
    "SWE_B1_SYSTEM_V2",
    "SWE_TASK_V1",
    "SWE_TASK_V2",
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

# -- v2 (owner review of Stage 2): B1 = B0's guidance + tool mechanics only.
#
# Each section follows mini-swe-agent 2.4.6's config/benchmarks/swebench.yaml
# (B0's prompt) in order; only what B0's single `bash` tool and patch.txt
# submission make different is changed. docs/DECISIONS.md lists every change.

SWE_B1_SYSTEM_V2 = PromptTemplate(
    prompt_id="swe_b1.system",
    version="v2",
    description="B1 system prompt: mini-swe-agent's SWE-bench system prompt, tools for shell (W2).",
    text="""\
You are a helpful assistant that can interact with a computer through tools to solve \
programming tasks.
""",
)

SWE_TASK_V2 = PromptTemplate(
    prompt_id="swe.task",
    version="v2",
    description=(
        "The task input for DevAgent conditions: mini-swe-agent's SWE-bench instance "
        "template adapted to DevAgent's tools (W2). Placeholders: {issue}, {workdir}."
    ),
    text="""\
<pr_description>
Consider the following PR description:
{issue}
</pr_description>

<instructions>
# Task Instructions

## Overview

You're a software engineer interacting continuously with a computer by calling tools.
You'll be helping implement necessary changes to meet requirements in the PR description.
Your task is specifically to make changes to non-test files in the current directory in \
order to fix the issue described in the PR description in a way that is general and \
consistent with the codebase.
<IMPORTANT>This is an interactive process where you will think and make AT LEAST ONE tool \
call, see the result, then think and make your next tool call(s).</important>

For each response:

1. Include a THOUGHT section explaining your reasoning and what you're trying to accomplish
2. Provide one or more tool calls

## Important Boundaries

- MODIFY: Regular source code files in {workdir} (this is the working directory for all \
your subsequent commands)
- DO NOT MODIFY: Tests, configuration files (pyproject.toml, setup.cfg, etc.)

## Recommended Workflow

1. Analyze the codebase by finding and reading relevant files
2. Create a script to reproduce the issue
3. Edit the source code to resolve the issue
4. Verify your fix works by running your script again
5. Test edge cases to ensure your fix is robust

## Tool Call Rules

You are operating in an environment where

1. You make at least one tool call
2. The system executes the tool call(s); `run` executes its command in a subshell
3. You see the result(s)
4. You make your next tool call(s)

Each response should include:

1. **Reasoning text** where you explain your analysis and plan
2. At least one tool call

**CRITICAL REQUIREMENTS:**

- Your response SHOULD include reasoning text explaining what you're doing
- Your response MUST include AT LEAST ONE tool call. You can make MULTIPLE tool calls in a \
single response when the calls are independent (e.g., searching multiple files, reading \
different parts of the codebase).
- Directory or environment variable changes are not persistent. Every `run` command is \
executed in a new subshell.
- However, you can prefix any command with `MY_ENV_VAR=MY_VALUE cd /path/to/working/dir && \
...` or write/load environment variables from files

Example of a CORRECT response:
<example_response>
I need to understand the Builder-related code. Let me find relevant files and check the \
project structure.

[Makes multiple tool calls: run {{"command": "ls -la"}}, search {{"pattern": "Builder"}}, \
view {{"path": "README.md", "end_line": 50}}]
</example_response>

## Environment Details

- You have a full Linux shell environment
- Always use non-interactive flags (-y, -f) for commands
- Avoid interactive tools like vi, nano, or any that require user input
- You can use bash commands or invoke any tool that is available in the environment
- You can also create new tools or scripts to help you with the task
- If a tool isn't available, you can also install it

## Submission

When you've completed your work, call `submit`. Your changes are collected from the \
repository automatically.

Do NOT commit your changes.

<IMPORTANT>
The submission must only contain changes to the specific source files you modified to fix \
the issue. Before submitting, remove any file creations or changes to the following files:

- test and reproduction files
- helper scripts, tests, or tools that you created
- installation, build, packaging, configuration, or setup scripts unless they are directly \
part of the issue you were fixing (you can assume that the environment is already set up \
for your client)
- binary or compiled files
</IMPORTANT>

Before submitting, check your changes (for example with `git status` and `git diff`) to \
confirm they only contain your intended changes.

If you cannot resolve the issue, call `abstain` and give the reason.

<CRITICAL>
- You CANNOT continue working (reading, editing, testing) in any way on this task after \
submitting or abstaining.
</CRITICAL>
</instructions>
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
    system: PromptTemplate = SWE_B1_SYSTEM_V2,
    template: PromptTemplate = SWE_TASK_V2,
    patch_rule: str = PATCH_RULE_VERSION,
) -> TaskPrompt:
    """Render the task input for ``task``.

    ``patch_rule`` is the attempt's T2 rule version; it is recorded, not shown.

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
        patch_rule_version=patch_rule,
    )
