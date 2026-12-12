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
    SWE_B1_SYSTEM_V1,
    SWE_TASK_V1,
    build_task_prompt,
)
from devagent.swe.tasks import SweTaskPublic, normalise_row, read_rows_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"


@pytest.fixture(scope="module")
def tasks():
    rows = read_rows_jsonl(FIXTURE)
    return [normalise_row(row, split=split) for split, items in rows.items() for row in items]


def test_prompt_carries_the_issue_and_repo(tasks):
    task = tasks[0]
    prompt = build_task_prompt(task.public)
    assert task.public.problem_statement in prompt.user
    assert task.public.repo in prompt.user
    assert prompt.system == SWE_B1_SYSTEM_V1.text
    assert "/testbed" in prompt.user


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
        (prompt.system_key, prompt.system_fingerprint, SWE_B1_SYSTEM_V1),
        (prompt.task_key, prompt.task_fingerprint, SWE_TASK_V1),
    ):
        assert key == template.key
        assert fingerprint == hashlib.sha256(template.text.encode()).hexdigest()[:16]
    described = prompt.describe()
    assert described["system"]["key"] == "swe_b1.system@v1"
    assert described["task"]["key"] == "swe.task@v1"
    json.dumps(described)


def test_the_same_task_renders_identically_and_braces_survive(tasks):
    public = tasks[0].public.model_copy(update={"problem_statement": "use {x} and {{y}} here"})
    a, b = build_task_prompt(public), build_task_prompt(public)
    assert a == b
    assert "use {x} and {{y}} here" in a.user


def test_the_b1_prompt_adds_no_instruction_beyond_the_tool_set():
    # B1's prompts stay short: what to change (as in B0's prompt), how to finish
    # and what the harness collects. A longer prompt is a new version and a review.
    assert len(SWE_B1_SYSTEM_V1.text) < 200
    assert len(SWE_TASK_V1.text) < 1000
