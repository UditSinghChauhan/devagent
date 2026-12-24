"""The sandbox against a real SWE-rebench image. Local only: ``pytest -m docker``.

The image is ``SWE_SANDBOX_TEST_IMAGE`` or the first development-pool task in
``experiments/w1/swe_pools_draft.json``. Tests skip unless Docker is reachable
and the image is already present; they never pull.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from devagent.swe.sandbox import (
    LABEL,
    DockerSandbox,
    TestPlan,
    cleanup_campaign,
    cleanup_containers,
    run_process,
)

pytestmark = pytest.mark.docker

POOLS = Path(__file__).resolve().parents[2] / "experiments" / "w1" / "swe_pools_draft.json"


def _image() -> str:
    if os.environ.get("SWE_SANDBOX_TEST_IMAGE"):
        return os.environ["SWE_SANDBOX_TEST_IMAGE"]
    if POOLS.exists():
        dev = json.loads(POOLS.read_text(encoding="utf-8")).get("development") or []
        if dev:
            return dev[0]["docker_image"]
    return ""


@pytest.fixture(scope="module")
def image() -> str:
    name = _image()
    if not shutil.which("docker") or not name:
        pytest.skip("docker or a test image is not available")
    if run_process(["docker", "image", "inspect", name], timeout=60).returncode != 0:
        pytest.skip(f"{name} is not present locally (tests never pull)")
    return name


@pytest.fixture
def box(image):
    with DockerSandbox(image, cpus=1.0, memory="2g") as sandbox:
        yield sandbox


def test_the_repo_is_at_testbed_with_the_conda_env(box):
    result = box.exec("pwd && git rev-parse --is-inside-work-tree && which python")
    assert result.ok, result.stderr
    assert result.stdout.split() == ["/testbed", "true", "/opt/conda/envs/testbed/bin/python"]


def test_without_activation_the_image_env_puts_base_python_first(box):
    # Why exec() activates: the image ENV resolves a bare `python` to base conda.
    assert box.exec("which python", activate=False).stdout.strip() == "/opt/conda/bin/python"


def test_the_graders_test_command_runs_in_testbed(box):
    # On some images (yt-project__unyt-560) pytest is found only once activated.
    plan = TestPlan(
        base_commit="HEAD", test_files=(), test_command="which python pytest",
        log_parser="parse_log_pytest",
    )  # fmt: skip
    log = box.run_tests(plan, []).log
    assert "/opt/conda/envs/testbed/bin/python" in log
    assert "/opt/conda/envs/testbed/bin/pytest" in log


def test_the_container_has_no_network(box):
    result = box.exec(
        "python -c \"import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)\"",
        timeout=30,
    )
    assert not result.ok


def test_limits_and_label_are_applied(box):
    proc = run_process(["docker", "inspect", box.container_id], timeout=60)
    host = json.loads(proc.stdout)[0]["HostConfig"]
    labels = json.loads(proc.stdout)[0]["Config"]["Labels"]
    assert host["NetworkMode"] == "none"
    assert host["NanoCpus"] == 1_000_000_000
    assert host["Memory"] == 2 * 1024**3
    assert host["Privileged"] is False
    assert labels.get(LABEL[0]) == LABEL[1]


def test_a_timeout_stops_the_command(box):
    result = box.exec("sleep 30", timeout=2)
    assert result.timed_out and result.seconds < 20


def test_output_is_capped(box):
    result = box.exec("yes | head -c 100000", max_output_bytes=1000)
    assert result.truncated and len(result.stdout) == 1000


def test_a_patch_applies_and_reverts(box):
    box.exec("git config user.email t@t && git config user.name t", activate=False)
    readme = box.exec("git ls-files | head -1", activate=False).stdout.strip()
    diff = box.exec(
        f"echo devagent-marker >> {readme} && git diff && git checkout -- {readme}",
        activate=False,
    ).stdout
    result = box.apply_patch(diff)
    assert result.applied and result.method == "git apply --verbose"
    assert "devagent-marker" in box.exec(f"tail -1 {readme}", activate=False).stdout


def test_cleanup_removes_a_leftover_container(image):
    leftover = DockerSandbox(image)
    leftover.start()
    removed = cleanup_containers()
    # `docker ps -q` lists short ids; `docker run -d` returns the full one.
    assert any(leftover.container_id.startswith(short) for short in removed)
    ps = run_process(["docker", "ps", "-aq", "--filter", f"label={LABEL[0]}={LABEL[1]}"])
    assert ps.stdout.strip() == b""


def test_a_campaign_removes_its_own_leftovers_and_no_other_container(image):
    names = ["devagent-test-own", "sweb.eval.org__t-1.camp-Org__t-1__B1__1-abc"]
    others = ["devagent-test-unlabelled", "devagent-test-other"]
    own = DockerSandbox(image, name=names[0], campaign="camp")
    official = DockerSandbox(image, name=names[1])  # named as the official grader names its own
    plain = DockerSandbox(image, name=others[0])
    other = DockerSandbox(image, name=others[1], campaign="camp-2")
    boxes = [own, official, plain, other]
    try:
        for box in boxes:
            box.start()
        run_process(["docker", "kill", names[0]])  # a stopped one, as after a shutdown
        assert sorted(cleanup_campaign("camp", ["Org__t-1"])) == sorted(names)
        left = run_process(["docker", "ps", "-a", "--format", "{{.Names}}"]).stdout.decode()
        assert set(others) <= set(left.split()) and not set(names) & set(left.split())
        assert cleanup_campaign("camp", ["Org__t-1"]) == []
    finally:
        for box in boxes:
            box.stop()
