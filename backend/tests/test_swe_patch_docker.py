"""The T2 rule on real task images: a run that changes nothing submits nothing.

Local only (``pytest -m docker -s``). For each of the 10 development tasks W1
validated, in a fresh container: record the untracked files present at start,
run pytest (which writes ``__pycache__`` and ``.pytest_cache``), extract the
patch, and require it to be empty. The image's ``HEAD`` must also be the
dataset's ``base_commit``, because the rule diffs against ``base_commit``.

Needs Docker, the images already present (tests never pull) and the pinned
dataset revision in the local Hugging Face cache (read offline). Each task
prints one JSON line with what was found, for the week report.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from devagent.swe.patch import extract_patch, untracked_files
from devagent.swe.sandbox import DockerSandbox, modified_files, run_process

pytestmark = pytest.mark.docker

W1 = Path(__file__).resolve().parents[2] / "experiments" / "w1"
VALIDATED = [
    r["instance_id"] for r in json.loads((W1 / "harness_validation.json").read_text())["tasks"]
]


@pytest.fixture(scope="module")
def dev_tasks():
    if not shutil.which("docker"):
        pytest.skip("docker is not available")
    os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    try:
        from devagent.swe.tasks import load_split_rows, tasks_from_splits

        tasks = {t.instance_id: t for t in tasks_from_splits(load_split_rows())}
    except Exception as exc:  # noqa: BLE001 - the dataset cache is optional
        pytest.skip(f"the pinned dataset is not loadable offline: {exc}")
    dev = json.loads((W1 / "swe_pools_draft.json").read_text())["development"]
    dev_ids = {e["instance_id"] for e in dev}
    assert set(VALIDATED) <= dev_ids, "only development-pool tasks may be used"
    return {i: tasks[i] for i in VALIDATED}


@pytest.mark.parametrize("instance_id", VALIDATED)
def test_a_test_run_leaves_an_empty_patch(dev_tasks, instance_id):
    task = dev_tasks[instance_id]
    image = task.public.docker_image
    if run_process(["docker", "image", "inspect", image], timeout=60).returncode != 0:
        pytest.skip(f"{image} is not present locally (tests never pull)")
    base = task.public.base_commit
    with DockerSandbox(image) as box:
        head = box.exec("git rev-parse HEAD", activate=False).stdout.strip()
        dirty = box.exec("git status --porcelain --untracked-files=no", activate=False)
        start = untracked_files(box)
        existing = [
            f
            for f in modified_files(task.evaluation.test_patch)
            if box.exec(f"test -f {f}", activate=False).ok
        ]
        command = (
            "python -m pytest -q -x " + " ".join(existing)
            if existing
            else "python -m pytest -q --co"
        )
        run = box.exec(command, timeout=600)
        after = untracked_files(box)
        # Artifacts the repository's .gitignore hides: proof the run wrote them.
        gitignored = box.exec(
            "git ls-files --others --ignored --exclude-standard --directory "
            "| grep -cE '(__pycache__|\\.pytest_cache|\\.pyc)' || true",
            activate=False,
        )
        patch = extract_patch(box, base, preexisting=start)
    print(
        json.dumps(
            {
                "instance_id": instance_id,
                "head_is_base": head == base,
                "tracked_dirty_at_start": dirty.stdout.splitlines(),
                "untracked_at_start": len(start),
                "untracked_after_pytest": len(after),
                "gitignored_artifact_entries_after_pytest": int(gitignored.stdout.strip() or 0),
                "pytest_exit": run.exit_code,
                "pytest_timed_out": run.timed_out,
                "patch_files": list(patch.files),
                "excluded": list(patch.excluded),
                "ignored_count": len(patch.ignored),
                "ignored_sample": list(patch.ignored[:5]),
            }
        )
    )
    assert head == base
    assert patch.empty, patch.describe()
