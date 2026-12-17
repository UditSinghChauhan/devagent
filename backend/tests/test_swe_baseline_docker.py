"""B0 and B1 in a real task container, with a scripted model (no quota used).

Local only (``pytest -m docker``). Checks what the offline tests cannot: that
commands run in ``/testbed`` with the ``testbed`` environment active, that
mini-swe-agent's submission check sees the real output, and that the T2 patch
comes out of the real image. Uses one W1-validated development task, the
image already present, and the pinned dataset from the local cache.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeProvider, make_response

from devagent.llm.cache import ResponseCache
from devagent.llm.gateway import LLMGateway
from devagent.schemas import LLMRequest, LLMResponse, ToolCall
from devagent.swe.sandbox import DockerSandbox, run_process

pytestmark = pytest.mark.docker

W1 = Path(__file__).resolve().parents[2] / "experiments" / "w1"
TASK = "huggingface__huggingface_hub-4056"
MODEL = "gemini-3.1-flash-lite"


@pytest.fixture(scope="module")
def task():
    if not shutil.which("docker"):
        pytest.skip("docker is not available")
    dev = json.loads((W1 / "swe_pools_draft.json").read_text())["development"]
    assert TASK in {e["instance_id"] for e in dev}, "only development-pool tasks may be used"
    os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    try:
        from devagent.swe.tasks import load_split_rows, tasks_from_splits

        found = {t.instance_id: t for t in tasks_from_splits(load_split_rows())}[TASK]
    except Exception as exc:  # noqa: BLE001 - the dataset cache is optional
        pytest.skip(f"the pinned dataset is not loadable offline: {exc}")
    image = found.public.docker_image
    if run_process(["docker", "image", "inspect", image], timeout=60).returncode != 0:
        pytest.skip(f"{image} is not present locally (tests never pull)")
    return found.public


def calls(*pairs: tuple[str, dict[str, Any]]):
    def respond(request: LLMRequest) -> LLMResponse:
        response = make_response(request, text="", provider="gemini")
        tool_calls = [
            ToolCall(name=n, arguments=a, call_id=f"c{i}") for i, (n, a) in enumerate(pairs)
        ]
        parts = [{"functionCall": {"name": n, "args": a}} for n, a in pairs]
        return response.model_copy(update={"tool_calls": tool_calls, "parts": parts})

    return respond


def gateway(make_settings, script) -> LLMGateway:
    return LLMGateway(
        make_settings(),
        primary=FakeProvider("gemini", script=script),
        fallback=None,
        cache=ResponseCache(),
        rate_limiter=None,
    )


PROBE = "import sys, os; print(sys.prefix); print(os.getcwd())"


def test_b0_runs_in_the_activated_testbed_environment(make_settings, task):
    from devagent.swe.baseline_b0 import run_b0

    def bash(command: str):
        return calls(("bash", {"command": command}))

    script = [
        bash(f'python -c "{PROBE}"'),
        bash("printf 'X = 1\\n' > devagent_probe.py"),
        bash("git add -N devagent_probe.py && git diff -- devagent_probe.py > patch.txt"),
        bash("echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt"),
    ]
    with DockerSandbox(task.docker_image) as box:
        state = run_b0(task, gateway=gateway(make_settings, script), sandbox=box, model_name=MODEL)

    first_output = state.messages[3]["content"]
    assert "/opt/conda/envs/testbed" in first_output
    assert "/testbed" in first_output
    assert state.status == "submitted"
    assert "+X = 1" in state.native_submission
    assert state.patch_info["files"] == ["devagent_probe.py", "patch.txt"]


def test_b1_runs_in_the_activated_testbed_environment(make_settings, task):
    from devagent.swe.baseline import run_b1

    script = [
        calls(("run", {"command": f'python -c "{PROBE}"'})),
        calls(("create", {"path": "devagent_probe.py", "content": "X = 1\n"})),
        calls(("submit", {})),
    ]
    with DockerSandbox(task.docker_image) as box:
        state = run_b1(task, gateway=gateway(make_settings, script), sandbox=box, model_name=MODEL)

    first_output = state.history[1].tool_results[0].response["output"]
    assert "/opt/conda/envs/testbed" in first_output
    assert state.status == "submitted"
    assert state.patch_info["files"] == ["devagent_probe.py"]
    assert state.preexisting == []
