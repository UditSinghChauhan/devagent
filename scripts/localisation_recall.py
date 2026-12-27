#!/usr/bin/env python3
"""Recall of P's localisation tool on the validated development tasks (W3 T5; 0 model calls).

    python scripts/localisation_recall.py

Per task, in its own container (pulled if absent, removed afterwards unless it
was already present): the tool ranks spans against the problem statement, and
every indexed file's symbol spans are listed. The gold patch is read on the
host and used only to score; it never enters the container. Protocol:
``docs/DECISIONS.md``, 2026-12-18, "P's localisation tool".

Writes ``experiments/w3/localisation_recall.json`` and ``.md``. Development
tasks only: evaluation-pool IDs are refused before anything is loaded.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.candidates import pull_with_retries  # noqa: E402
from devagent.swe.localise import (  # noqa: E402
    LOCALISE_VERSION,
    TOP_K,
    all_spans,
    localise,
)
from devagent.swe.patch import is_test_path  # noqa: E402
from devagent.swe.sandbox import WORKDIR  # noqa: E402

POOLS = ROOT / "experiments" / "w1" / "swe_pools_draft.json"
W1_VALIDATION = ROOT / "experiments" / "w1" / "harness_validation.json"
T3_VALIDATION = ROOT / "experiments" / "w3" / "validation_report.json"
OUT = ROOT / "experiments" / "w3" / "localisation_recall.json"
CUTOFFS = (5, 10)
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def validated_dev_tasks(pools_file: Path, w1_file: Path, t3_file: Path) -> list[str]:
    """W1's validated tasks, then T3's validated development tasks; development pool only."""
    pools = json.loads(pools_file.read_text(encoding="utf-8"))
    development = {e["instance_id"] for e in pools["development"]}
    evaluation = {e["instance_id"] for e in pools["evaluation"]}
    ids = [t["instance_id"] for t in json.loads(w1_file.read_text())["tasks"] if t["valid"]]
    if t3_file.exists():
        t3 = json.loads(t3_file.read_text())["pools"].get("development", {"tasks": []})
        ids += [t["instance_id"] for t in t3["tasks"] if t.get("status") == "valid"]
    refused = [i for i in ids if i in evaluation or i not in development]
    if refused:
        raise SystemExit(f"error: not development-pool tasks: {refused}")
    return list(dict.fromkeys(ids))


def gold_targets(patch: str) -> dict[str, Any]:
    """Per gold file: whether it is new, and the base-side lines each hunk touches."""
    files: dict[str, dict[str, Any]] = {}
    current: Optional[dict[str, Any]] = None
    old_line = 0
    hunk_lines: list[int] = []
    hunk_removed = False
    insertion: Optional[int] = None

    def close_hunk() -> None:
        if current is None:
            return
        if hunk_removed:
            current["lines"].extend(hunk_lines)
        elif insertion is not None:
            current["lines"].append(max(1, insertion))

    for line in patch.splitlines():
        if line.startswith("diff --git "):
            close_hunk()
            hunk_lines, hunk_removed, insertion = [], False, None
            path = line.split(" b/", 1)[1] if " b/" in line else line.split()[-1]
            current = files.setdefault(path, {"new": False, "lines": []})
            continue
        if current is None:
            continue
        if line.startswith("--- /dev/null"):
            current["new"] = True
        elif line.startswith("@@"):
            close_hunk()
            match = _HUNK.match(line)
            old_line = int(match[1]) if match else 0
            hunk_lines, hunk_removed, insertion = [], False, None
        elif line.startswith("-") and not line.startswith("---"):
            hunk_lines.append(old_line)
            hunk_removed = True
            old_line += 1
        elif line.startswith("+") and not line.startswith("+++"):
            if insertion is None:
                insertion = old_line - 1
        elif line.startswith(" "):
            old_line += 1
    close_hunk()
    return files


def innermost(spans: Sequence[Sequence[Any]], line: int) -> Optional[str]:
    """The qualified name of the innermost symbol whose span holds ``line``."""
    holding = [s for s in spans if s[2] <= line <= s[3]]
    if not holding:
        return None
    return max(holding, key=lambda s: (s[2], -s[3]))[0]


def score_task(
    patch: str, ranked: Sequence[dict[str, Any]], spans: dict[str, list[list[Any]]]
) -> dict[str, Any]:
    targets = gold_targets(patch)
    gold_files, uncounted = [], []
    gold_symbols: set[tuple[str, str]] = set()
    module_level = 0
    for path, info in targets.items():
        if not path.endswith(".py") or is_test_path(path):
            uncounted.append(
                {"path": path, "why": "test file" if is_test_path(path) else "not Python"}
            )
            continue
        if info["new"]:
            uncounted.append({"path": path, "why": "new file"})
            continue
        gold_files.append(path)
        for line in info["lines"]:
            name = innermost(spans.get(path, []), line)
            if name is None:
                module_level += 1
            else:
                gold_symbols.add((path, name))
    out: dict[str, Any] = {
        "gold_files": gold_files,
        "gold_symbols": sorted(f"{p}::{n}" for p, n in gold_symbols),
        "module_level_lines": module_level,
        "uncounted_gold_files": uncounted,
    }
    for k in CUTOFFS:
        top = ranked[:k]
        files = {s["path"] for s in top}
        symbols = {(s["path"], s["symbol"]) for s in top}
        found_files = [f for f in gold_files if f in files]
        found_symbols = [s for s in gold_symbols if s in symbols]
        out[f"file_recall@{k}"] = len(found_files) / len(gold_files) if gold_files else None
        out[f"symbol_recall@{k}"] = len(found_symbols) / len(gold_symbols) if gold_symbols else None
        out[f"file_hit@{k}"] = bool(found_files) if gold_files else None
        out[f"symbol_hit@{k}"] = bool(found_symbols) if gold_symbols else None
    ranks = [
        i + 1
        for i, s in enumerate(ranked)
        if (s["path"], s["symbol"]) in gold_symbols or s["path"] in gold_files
    ]
    out["first_gold_rank"] = ranks[0] if ranks else None
    return out


def summarise(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = [r for r in rows if "error" not in r]
    summary: dict[str, Any] = {"tasks": len(rows)}
    for key in [f"{m}@{k}" for k in CUTOFFS for m in ("file_recall", "symbol_recall")]:
        values = [r[key] for r in rows if r[key] is not None]
        summary[key] = {
            "mean": round(statistics.fmean(values), 3) if values else None,
            "n": len(values),
        }
    for key in [f"{m}@{k}" for k in CUTOFFS for m in ("file_hit", "symbol_hit")]:
        values = [r[key] for r in rows if r[key] is not None]
        summary[key] = {"hits": sum(values), "n": len(values)}
    return summary


def render(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# Localisation recall (development tasks; 0 model calls)",
        "",
        f"Generated {report['generated_at']}. Tool `{report['localise_version']}`, top "
        f"{report['top_k']} spans per task, the problem statement as the query. The gold "
        "patch is used only to score, on the host. Protocol: docs/DECISIONS.md, 2026-12-18, "
        '"P\'s localisation tool".',
        "",
        "| Measure | @5 | @10 |",
        "|---|---|---|",
    ]
    for label, metric in (
        ("File recall (mean)", "file_recall"),
        ("Symbol recall (mean)", "symbol_recall"),
    ):
        cells = [f"{s[f'{metric}@{k}']['mean']} (n={s[f'{metric}@{k}']['n']})" for k in CUTOFFS]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    for label, metric in (
        ("Tasks with a gold file ranked", "file_hit"),
        ("Tasks with a gold symbol ranked", "symbol_hit"),
    ):
        cells = [f"{s[f'{metric}@{k}']['hits']}/{s[f'{metric}@{k}']['n']}" for k in CUTOFFS]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "| Task | Gold files | Gold symbols | File R@5 | Symbol R@5 | Symbol R@10 | First gold rank |",
        "|---|---|---|---|---|---|---|",
    ]

    def cell(value: Any) -> str:
        return (
            "-" if value is None else (f"{value:.2f}" if isinstance(value, float) else str(value))
        )

    for r in report["tasks"]:
        if "error" in r:
            lines.append(f"| `{r['task_id']}` | error: {r['error'][:80]} | | | | | |")
            continue
        lines.append(
            f"| `{r['task_id']}` | {len(r['gold_files'])} | {len(r['gold_symbols'])} | "
            f"{cell(r['file_recall@5'])} | {cell(r['symbol_recall@5'])} | "
            f"{cell(r['symbol_recall@10'])} | {cell(r['first_gold_rank'])} |"
        )
    return "\n".join(lines) + "\n"


def run_task(task, *, pull, sandbox_factory, remove, sleep=None) -> dict[str, Any]:
    image = task.public.docker_image
    info, failures = pull_with_retries(pull, image, **({"sleep": sleep} if sleep else {}))
    if info is None:
        return {"task_id": task.instance_id, "error": f"pull failed: {failures[-1]['error']}"}
    try:
        with sandbox_factory(image) as box:
            ranked, stats = localise(box, task.public.problem_statement, root=WORKDIR, top_k=TOP_K)
            spans = all_spans(box, root=WORKDIR)
    finally:
        if not info.already_present:
            remove(image)
    row = {
        "task_id": task.instance_id,
        "index": stats,
        "ranked": [s.describe() for s in ranked],
        **score_task(task.evaluation.patch, [s.describe() for s in ranked], spans),
    }
    return row


def main(
    argv: Optional[Sequence[str]] = None, *, deps: Optional[dict[str, Callable]] = None
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--dataset-dir", type=Path)
    parser.add_argument("--tasks", nargs="+", help="a subset (development pool only)")
    args = parser.parse_args(argv)

    ids = validated_dev_tasks(POOLS, W1_VALIDATION, T3_VALIDATION)
    if args.tasks:
        unknown = [t for t in args.tasks if t not in ids]
        if unknown:
            print(f"error: not validated development tasks: {unknown}", file=sys.stderr)
            return 2
        ids = list(args.tasks)
    deps = _real_deps(args.dataset_dir) if deps is None else deps
    tasks = deps["load_tasks"](ids)
    out = Path(args.out)
    report: dict[str, Any] = {
        "localise_version": LOCALISE_VERSION,
        "top_k": TOP_K,
        "model_calls": 0,
        "tasks": [],
    }
    for number, task_id in enumerate(ids, 1):
        problem = deps["infrastructure_check"]()
        if problem:
            print(f"stopped before {task_id}: {problem}", flush=True)
            return 3
        print(f"[{number}/{len(ids)}] {task_id}", flush=True)
        try:
            row = run_task(
                tasks[task_id], pull=deps["pull"], sandbox_factory=deps["sandbox"],
                remove=deps["remove"], sleep=deps.get("sleep"),
            )  # fmt: skip
        except Exception as exc:  # noqa: BLE001 - recorded per task, the run goes on
            row = {"task_id": task_id, "error": f"{type(exc).__name__}: {exc}"[:500]}
        print(
            f"    file R@5={row.get('file_recall@5')} symbol R@5={row.get('symbol_recall@5')}"
            + (f" error={row['error']}" if "error" in row else ""),
            flush=True,
        )
        report["tasks"].append(row)
    report["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report["summary"] = summarise(report["tasks"])
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(render(report), encoding="utf-8")
    print(json.dumps(report["summary"], indent=2), flush=True)
    return 0


def _real_deps(dataset_dir: Optional[Path]) -> dict[str, Callable]:  # pragma: no cover - Docker
    from devagent.swe.dataset_copy import open_dataset_copy, read_dataset_copy
    from devagent.swe.preflight import first_problem
    from devagent.swe.sandbox import DockerSandbox, pull_image, remove_image
    from devagent.swe.tasks import tasks_from_splits

    if dataset_dir is None:
        from devagent.config import get_settings

        dataset_dir = get_settings().state_dir / "datasets"

    def load_tasks(ids: Sequence[str]) -> dict[str, Any]:
        wanted = set(ids)
        rows = read_dataset_copy(open_dataset_copy(dataset_dir))
        rows = {s: [r for r in items if r["instance_id"] in wanted] for s, items in rows.items()}
        return {t.instance_id: t for t in tasks_from_splits(rows)}

    def check() -> Optional[str]:
        return first_problem(hosts=("registry-1.docker.io",))

    return {
        "load_tasks": load_tasks, "pull": pull_image, "sandbox": DockerSandbox,
        "remove": remove_image, "infrastructure_check": check,
    }  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
