"""T3: the task input is built from public material only."""

from __future__ import annotations

import hashlib
import inspect
import json
import typing
from pathlib import Path

import pytest

from devagent.swe.prompting import (
    INTERFACE_SHOWN,
    SWE_B1_SYSTEM_V2,
    SWE_TASK_V2,
    build_task_prompt,
)
from devagent.swe.tasks import SweTaskPublic, normalise_row, read_rows_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"


@pytest.fixture(scope="module")
def tasks():
    rows = read_rows_jsonl(FIXTURE)
    return [normalise_row(row, split=split) for split, items in rows.items() for row in items]


def test_prompt_carries_the_issue_and_the_working_directory(tasks):
    task = tasks[0]
    prompt = build_task_prompt(task.public)
    assert task.public.problem_statement in prompt.user
    assert prompt.system == SWE_B1_SYSTEM_V2.text
    assert "/testbed" in prompt.user
    # v2: like B0's prompt, it names neither the repository nor the environment.
    assert task.public.repo not in prompt.user
    assert "activated" not in prompt.user


@pytest.mark.parametrize("which", ["evaluation", "task"])
def test_evaluation_material_is_refused_by_type(tasks, which):
    task = tasks[0]
    with pytest.raises(TypeError, match="SweTaskPublic only"):
        build_task_prompt(task.evaluation if which == "evaluation" else task)


def test_a_subclass_or_lookalike_is_refused(tasks):
    class Sneaky(SweTaskPublic):
        pass

    data = tasks[0].public.model_dump()
    with pytest.raises(TypeError):
        build_task_prompt(Sneaky(**data))
    with pytest.raises(TypeError):
        build_task_prompt(dict(data))


def test_the_signature_names_the_public_type():
    hints = typing.get_type_hints(build_task_prompt)
    assert hints["task"] is SweTaskPublic
    assert list(inspect.signature(build_task_prompt).parameters)[0] == "task"


def test_no_evaluation_text_reaches_the_prompt(tasks):
    for task in tasks:
        prompt = build_task_prompt(task.public)
        rendered = prompt.system + prompt.user
        ev = task.evaluation
        for text in (ev.patch, ev.test_patch, ev.test_cmd):
            if text.strip():
                assert text.strip() not in rendered
        for test_id in (*ev.FAIL_TO_PASS, *ev.PASS_TO_PASS):
            if len(test_id) > 20 and test_id not in task.public.problem_statement:
                assert test_id not in rendered


def test_interface_is_not_shown_and_the_rule_is_recorded(tasks):
    prompt = build_task_prompt(tasks[0].public)
    assert INTERFACE_SHOWN is False
    assert prompt.interface_shown is False and "issue-only" in prompt.interface_rule
    assert "interface" not in SweTaskPublic.model_fields


def test_fingerprints_are_the_sha256_of_the_template_text(tasks):
    prompt = build_task_prompt(tasks[0].public)
    for key, fingerprint, template in (
        (prompt.system_key, prompt.system_fingerprint, SWE_B1_SYSTEM_V2),
        (prompt.task_key, prompt.task_fingerprint, SWE_TASK_V2),
    ):
        assert key == template.key
        assert fingerprint == hashlib.sha256(template.text.encode()).hexdigest()[:16]
    described = prompt.describe()
    assert described["system"]["key"] == "swe_b1.system@v2"
    assert described["task"]["key"] == "swe.task@v2"
    json.dumps(described)


def test_the_same_task_renders_identically_and_braces_survive(tasks):
    public = tasks[0].public.model_copy(update={"problem_statement": "use {x} and {{y}} here"})
    a, b = build_task_prompt(public), build_task_prompt(public)
    assert a == b
    assert "use {x} and {{y}} here" in a.user


#: B1 = B0's guidance + tool mechanics. Every line of mini-swe-agent's SWE-bench
#: instance template that B1's v2 prompt does not carry verbatim, and every line
#: B1 has that B0's lacks. A change to either side fails here and needs a new
#: version, a DECISIONS.md entry and a review.
MINI_ONLY = {
    "You're a software engineer interacting continuously with a computer by submitting commands.",
    "<IMPORTANT>This is an interactive process where you will think and issue AT LEAST ONE "
    "command, see the result, then think and issue your next command(s).</important>",
    "2. Provide one or more bash tool calls to execute",
    "## Command Execution Rules",
    "1. You issue at least one command",
    "2. The system executes the command(s) in a subshell",
    "4. You write your next command(s)",
    "2. At least one tool call with your command",
    "- Your response MUST include AT LEAST ONE bash tool call. You can make MULTIPLE tool calls "
    "in a single response when the commands are independent (e.g., searching multiple files, "
    "reading different parts of the codebase).",
    "- Directory or environment variable changes are not persistent. Every action is executed "
    "in a new subshell.",
    "- However, you can prefix any action with `MY_ENV_VAR=MY_VALUE cd /path/to/working/dir && "
    "...` or write/load environment variables from files",
    '[Makes multiple bash tool calls: {"command": "ls -la"}, {"command": "find src -name '
    '\'*.java\' | grep -i builder"}, {"command": "cat README.md | head -50"}]',
    "When you've completed your work, you MUST submit your changes as a git patch.",
    "Follow these steps IN ORDER, with SEPARATE commands:",
    "Step 1: Create the patch file",
    "Run `git diff -- path/to/file1 path/to/file2 > patch.txt` listing only the source files "
    "you modified.",
    "The patch must only contain changes to the specific source files you modified to fix the "
    "issue.",
    "Do not submit file creations or changes to any of the following files:",
    "Step 2: Verify your patch",
    "Inspect patch.txt to confirm it only contains your intended changes and headers show "
    "`--- a/` and `+++ b/` paths.",
    "Step 3: Submit (EXACT command required)",
    "You MUST use this EXACT command to submit:",
    "```bash",
    "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt",
    "```",
    "If the command fails (nonzero exit status), it will not submit.",
    "- Creating/viewing the patch and submitting it MUST be separate commands (not combined "
    "with &&).",
    "- If you modify patch.txt after verifying, you SHOULD verify again before submitting.",
    "- You CANNOT continue working (reading, editing, testing) in any way on this task after "
    "submitting.",
}
B1_ONLY = {
    "You're a software engineer interacting continuously with a computer by calling tools.",
    "<IMPORTANT>This is an interactive process where you will think and make AT LEAST ONE tool "
    "call, see the result, then think and make your next tool call(s).</important>",
    "2. Provide one or more tool calls",
    "## Tool Call Rules",
    "1. You make at least one tool call",
    "2. The system executes the tool call(s); `run` executes its command in a subshell",
    "4. You make your next tool call(s)",
    "2. At least one tool call",
    "- Your response MUST include AT LEAST ONE tool call. You can make MULTIPLE tool calls in a "
    "single response when the calls are independent (e.g., searching multiple files, reading "
    "different parts of the codebase).",
    "- Directory or environment variable changes are not persistent. Every `run` command is "
    "executed in a new subshell.",
    "- However, you can prefix any command with `MY_ENV_VAR=MY_VALUE cd /path/to/working/dir && "
    "...` or write/load environment variables from files",
    '[Makes multiple tool calls: run {"command": "ls -la"}, search {"pattern": "Builder"}, '
    'view {"path": "README.md", "end_line": 50}]',
    "When you've completed your work, call `submit`. Your changes are collected from the "
    "repository automatically.",
    "The submission must only contain changes to the specific source files you modified to fix "
    "the issue. Before submitting, remove any file creations or changes to the following files:",
    "Before submitting, check your changes (for example with `git status` and `git diff`) to "
    "confirm they only contain your intended changes.",
    "If you cannot resolve the issue, call `abstain` and give the reason.",
    "- You CANNOT continue working (reading, editing, testing) in any way on this task after "
    "submitting or abstaining.",
}


def _lines(text: str) -> set[str]:
    return {line for line in text.splitlines() if line.strip()}


def test_b1_v2_is_mini_swe_agents_prompt_plus_tool_mechanics_only():
    import yaml
    from jinja2 import Template

    from devagent.swe.baseline_b0 import CONFIG_FILE

    config = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
    mini = _lines(Template(config["agent"]["instance_template"]).render(task="ISSUE"))
    ours = _lines(SWE_TASK_V2.text.format(issue="ISSUE", workdir="/testbed"))

    assert mini - ours == MINI_ONLY
    assert ours - mini == B1_ONLY
    system = Template(config["agent"]["system_template"]).render()
    assert system.replace("a computer shell", "a computer through tools") + "\n" == (
        SWE_B1_SYSTEM_V2.text
    )
