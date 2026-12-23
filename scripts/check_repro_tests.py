#!/usr/bin/env python3
"""Run P's reproduction tests on the base commit and with the gold patch (no model calls).

    python scripts/check_repro_tests.py --records experiments/w3/p_v3_check_records.jsonl

For every scored P attempt, each version of its reproduction test (the original,
and the reviewer's revision if there is one) runs in two fresh containers:

- on the base commit, judged by p-v3's rule (``gate.base_failure_valid``);
- with the gold patch applied before the test is written.

``right``: valid on base, and passes with the gold patch. ``wrong``: valid on
base, and does not pass with the gold patch. ``not_valid_on_base``: the rule
rejects it. This runs only after a campaign has ended: the gold patch never
reaches a prompt or a tool. Results go to ``<records stem>_repro_validity.json``.
An image that was not on disk before is removed again.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.campaign import RecordStore  # noqa: E402
from devagent.swe.candidates import pull_with_retries  # noqa: E402
from devagent.swe.dataset_copy import open_dataset_copy, read_dataset_copy  # noqa: E402
from devagent.swe.metrics import scored  # noqa: E402
from devagent.swe.pipeline import gate  # noqa: E402
from devagent.swe.sandbox import (  # noqa: E402
    WORKDIR,
    DockerSandbox,
    ExecResult,
    SandboxError,
    pull_image,
    remove_image,
)
from devagent.swe.tasks import tasks_from_splits  # noqa: E402
from devagent.utils.hashing import content_hash  # noqa: E402

REPORT_MARK = gate._REPORT_MARK


def versions_of(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every version of the attempt's reproduction test; ``final`` marks the one P used."""
    pipeline = record["pipeline"]
    repro, review = pipeline.get("repro"), pipeline.get("test_review")
    found: list[tuple[str, str, str]] = []
    if review:
        for name in ("original", "revised"):
            if review.get(name):
                found.append((name, review["path"], review[name]["content"]))
    elif repro:
        found.append(("original", repro["path"], repro["content"]))
    used = content_hash(repro["content"]) if repro else None
    return [
        {
            "version": name, "path": path, "content": content, "sha256": content_hash(content),
            "final": content_hash(content) == used,
        }
        for name, path, content in found
    ]  # fmt: skip


def _run(
    task: Any, path: str, content: str, *, gold: bool, sandbox_factory: Callable[[str], Any]
) -> ExecResult:
    with sandbox_factory(task.public.docker_image) as box:
        if gold:
            applied = box.apply_patch(task.evaluation.patch)
            if not applied.applied:
                raise SandboxError(f"the gold patch did not apply: {applied.output[-300:]}")
        quoted = shlex.quote(path)
        written = box.exec(
            f'cd {WORKDIR}\nmkdir -p "$(dirname {quoted})"\ncat > {quoted}',
            timeout=60, activate=False, stdin=content.encode("utf-8"),
        )  # fmt: skip
        if not written.ok:
            raise SandboxError(f"could not write the test: {written.stderr[-300:]}")
        return gate.run_pytest(box, [path], root=WORKDIR, timeout=gate.REPRO_TIMEOUT_S, report=True)


def check_version(
    task: Any, path: str, content: str, *, sandbox_factory: Callable[[str], Any] = DockerSandbox
) -> dict[str, Any]:
    base = _run(task, path, content, gold=False, sandbox_factory=sandbox_factory)
    gold = _run(task, path, content, gold=True, sandbox_factory=sandbox_factory)
    valid, why = gate.base_failure_valid(base)
    passes = gold.exit_code == 0 and not gold.timed_out
    return {
        "result": ("right" if passes else "wrong") if valid else "not_valid_on_base",
        "problem": why or None,
        "base_exit_code": base.exit_code,
        "gold_exit_code": gold.exit_code,
        "gold_timed_out": gold.timed_out,
        "base_output": gate.tail(gate.split_report(base)[0]),
        "gold_output": gate.tail(gate.split_report(gold)[0]),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--records", required=True)
    parser.add_argument("--out", help="default <records stem>_repro_validity.json")
    parser.add_argument("--dataset-dir", default=str(ROOT / "state" / "devagent" / "datasets"))
    args = parser.parse_args(argv)

    path = Path(args.records)
    out = Path(args.out) if args.out else path.with_name(f"{path.stem}_repro_validity.json")
    attempts = [r for r in scored(RecordStore(path).load()) if r["condition"] == "P"]
    wanted = {r["task_id"] for r in attempts}
    rows = {
        split: [r for r in items if r["instance_id"] in wanted]
        for split, items in read_dataset_copy(open_dataset_copy(Path(args.dataset_dir))).items()
    }
    tasks = {t.instance_id: t for t in tasks_from_splits(rows)}

    results: dict[str, list[dict[str, Any]]] = {}
    for record in attempts:
        versions = versions_of(record)
        results[record["attempt_id"]] = []
        if not versions:
            print(f"{record['attempt_id']}: no reproduction test", flush=True)
            continue
        task = tasks[record["task_id"]]
        info, failures = pull_with_retries(pull_image, task.public.docker_image)
        if info is None:
            print(f"error: image download: {failures[-1]['error']}", file=sys.stderr)
            return 3
        try:
            for v in versions:
                checked = check_version(task, v["path"], v["content"])
                row = {k: v[k] for k in ("version", "final", "path", "sha256")}
                results[record["attempt_id"]].append({**row, **checked})
                print(f"{record['attempt_id']} {v['version']}: {checked['result']}", flush=True)
        finally:
            if not info.already_present:
                remove_image(task.public.docker_image)
    out.write_text(
        json.dumps({"records": path.name, "attempts": results}, indent=2) + "\n", encoding="utf-8"
    )
    print(out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
