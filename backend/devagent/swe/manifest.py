"""Seeded, cutoff-filtered task pools and their draft manifest.

The batches are drawn again once the candidates are validated
(:func:`validated_manifest`): batch A is then the first 30 valid ones.

Eligible tasks (created after the evaluation model's knowledge cutoff) are put
in a fixed draw order and split into two disjoint pools:

* an **evaluation candidate list** of 50 tasks in a fixed order, labelled
  batch A (positions 1-30) and batch B (positions 31-50);
* a **development pool** of everything else, which must be at least 15 tasks.

The draw order sorts tasks by ``sha256("<seed>:<instance_id>")``. Unlike a
shuffle it does not depend on Python's RNG or on the order rows arrive in, and
adding a task later never reorders the tasks already drawn. The evaluation
list is filled first, so if the development pool is later grown by moving the
last batch-B task across, batch A is untouched.

The manifest is a **draft**: it is frozen in W4, after every task has passed
gold/empty validation. Its hash follows :mod:`devagent.experiment.manifest`:
:func:`~devagent.utils.hashing.combined_hash` over each entry's identity,
including content hashes of both task halves. ``status`` is not part of the
hash, so freezing an unchanged draft keeps it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping, Optional, Sequence

from devagent.experiment.errors import ManifestError
from devagent.swe.tasks import (
    DATASET_NAME,
    DATASET_REVISION,
    Cutoff,
    SweTask,
    UnpinnedRevision,
    require_pinned,
)
from devagent.utils.hashing import combined_hash, content_hash

__all__ = [
    "BATCHES",
    "DEV_MIN",
    "EVAL_SIZE",
    "POOLS_SCHEMA",
    "PoolEntry",
    "SwePools",
    "build_pools",
    "draw_order",
    "pools_from_manifest",
    "rehearsal_manifest",
    "validated_manifest",
]

POOLS_SCHEMA = "devagent.swe.pools/v1"

#: Batch labels and sizes of the evaluation candidate list, in order.
BATCHES: tuple[tuple[str, int], ...] = (("A", 30), ("B", 20))
EVAL_SIZE = sum(size for _, size in BATCHES)
DEV_MIN = 15


@dataclass(frozen=True)
class PoolEntry:
    instance_id: str
    pool: str  # "evaluation" or "development"
    position: int  # 1-based, within its pool
    batch: Optional[str]
    repo: str
    created_at: str
    docker_image: str
    public_hash: str
    evaluation_hash: str

    @property
    def identity(self) -> str:
        return "|".join(
            [
                self.instance_id,
                self.pool,
                str(self.position),
                self.batch or "-",
                self.public_hash,
                self.evaluation_hash,
            ]
        )

    def describe(self) -> dict[str, object]:
        return {
            "position": self.position,
            "batch": self.batch,
            "instance_id": self.instance_id,
            "repo": self.repo,
            "created_at": self.created_at,
            "docker_image": self.docker_image,
        }


@dataclass(frozen=True)
class SwePools:
    cutoff: Cutoff
    seed: int
    eligible_count: int
    evaluation: tuple[PoolEntry, ...]
    development: tuple[PoolEntry, ...]
    dataset: str = DATASET_NAME
    revision: str = DATASET_REVISION
    status: str = "draft"

    def __post_init__(self) -> None:
        # A pool drawn from a moving branch could change under a frozen manifest.
        try:
            require_pinned(self.revision)
        except UnpinnedRevision as error:
            raise ManifestError(
                "the manifest's dataset revision is not pinned", detail=str(error)
            ) from error

    @property
    def required(self) -> int:
        return EVAL_SIZE + DEV_MIN

    @property
    def shortfall(self) -> int:
        return max(0, self.required - self.eligible_count)

    @property
    def manifest_hash(self) -> str:
        header = [
            POOLS_SCHEMA,
            self.dataset,
            self.revision,
            self.cutoff.value,
            self.cutoff.eligible_from.isoformat(),
            str(self.seed),
        ]
        return combined_hash(header + [e.identity for e in self.evaluation + self.development])

    def batch(self, label: str) -> tuple[PoolEntry, ...]:
        return tuple(e for e in self.evaluation if e.batch == label)

    def describe(self) -> dict[str, object]:
        return {
            "schema": POOLS_SCHEMA,
            "status": self.status,
            "manifest_hash": self.manifest_hash,
            "dataset": self.dataset,
            "revision": self.revision,
            "cutoff": self.cutoff.describe(),
            "seed": self.seed,
            "draw_order": "ascending sha256('<seed>:<instance_id>')",
            "eligible_count": self.eligible_count,
            "required": {"evaluation": EVAL_SIZE, "development_min": DEV_MIN},
            "shortfall": self.shortfall,
            "counts": {
                "evaluation": len(self.evaluation),
                **{f"batch_{label}": len(self.batch(label)) for label, _ in BATCHES},
                "development": len(self.development),
            },
            "evaluation": [e.describe() for e in self.evaluation],
            "development": [e.describe() for e in self.development],
        }


def draw_order(instance_ids: Sequence[str], seed: int) -> list[str]:
    """The seeded order tasks are drawn in. See the module docstring."""
    return sorted(set(instance_ids), key=lambda i: (content_hash(f"{seed}:{i}"), i))


def _entry(task: SweTask, pool: str, position: int, batch: Optional[str]) -> PoolEntry:
    return PoolEntry(
        instance_id=task.instance_id,
        pool=pool,
        position=position,
        batch=batch,
        repo=task.public.repo,
        created_at=task.public.created_at.isoformat(),
        docker_image=task.public.docker_image,
        public_hash=content_hash(task.public.model_dump_json()),
        evaluation_hash=content_hash(task.evaluation.model_dump_json()),
    )


def pools_from_manifest(data: Mapping[str, Any], tasks: Mapping[str, SweTask]) -> SwePools:
    """Rebuild a written manifest from the tasks it lists, to check its hash.

    Each entry's content hashes are recomputed from ``tasks``, so a task whose
    data changed since the manifest was written changes the hash.

    Raises:
        ManifestError: a listed task is missing from ``tasks``.
    """
    missing = [
        e["instance_id"]
        for pool in ("evaluation", "development")
        for e in data[pool]
        if e["instance_id"] not in tasks
    ]
    if missing:
        raise ManifestError("manifest tasks missing from the dataset", detail=", ".join(missing))

    def entries(pool: str) -> tuple[PoolEntry, ...]:
        return tuple(
            _entry(tasks[e["instance_id"]], pool, e["position"], e.get("batch")) for e in data[pool]
        )

    cutoff = data["cutoff"]
    return SwePools(
        cutoff=Cutoff(
            value=cutoff["value"],
            eligible_from=datetime.fromisoformat(cutoff["eligible_from"]),
            source=cutoff.get("source", ""),
        ),
        seed=data["seed"],
        eligible_count=data["eligible_count"],
        evaluation=entries("evaluation"),
        development=entries("development"),
        dataset=data["dataset"],
        revision=data["revision"],
        status=data.get("status", "draft"),
    )


def validated_manifest(
    draft: Mapping[str, Any],
    report: Mapping[str, Any],
    tasks: Mapping[str, SweTask],
    *,
    status: str = "draft",
) -> dict[str, Any]:
    """The draft manifest with its batches drawn from the validation report.

    Batch A is the first 30 valid candidates in draw order and batch B the other
    valid ones. An invalid candidate keeps its position and has no batch.

    Raises:
        ManifestError: the draft does not match its own hash; the report covers other
            candidates or another dataset copy; a candidate is not classified yet; or
            fewer than 30 are valid.
    """
    if pools_from_manifest(draft, tasks).manifest_hash != draft["manifest_hash"]:
        raise ManifestError("the draft manifest's hash does not match its tasks")
    section = report["pools"]["evaluation"]
    order = [e["instance_id"] for e in draft["evaluation"]]
    if section["order"] != order:
        raise ManifestError("the validation report covers a different candidate list")
    if report["dataset"]["revision"] != draft["revision"]:
        raise ManifestError("the validation used another dataset revision")
    found = {t["instance_id"]: t.get("status") for t in section["tasks"]}
    waiting = [n for n, i in enumerate(order, 1) if found.get(i) not in ("valid", "invalid")]
    if waiting:
        raise ManifestError("not every candidate is validated", detail=f"positions {waiting}")
    valid = [i for i in order if found[i] == "valid"]
    size = BATCHES[0][1]
    if len(valid) < size:
        raise ManifestError("too few valid candidates", detail=f"{len(valid)}, {size} needed")
    batch = {i: ("A" if n < size else "B") for n, i in enumerate(valid)}

    manifest: dict[str, Any] = {
        **draft,
        "status": status,
        "evaluation": [{**e, "batch": batch.get(e["instance_id"])} for e in draft["evaluation"]],
        "counts": {**draft["counts"], "batch_A": size, "batch_B": len(valid) - size},
        "validation": {
            "draft_manifest_hash": draft["manifest_hash"],
            "valid": len(valid),
            "invalid_positions": [n for n, i in enumerate(order, 1) if found[i] == "invalid"],
        },
    }
    manifest["manifest_hash"] = pools_from_manifest(manifest, tasks).manifest_hash
    return manifest


def rehearsal_manifest(source: Mapping[str, Any], task: SweTask) -> dict[str, Any]:
    """A manifest that sends one development task down the evaluation's path.

    ``source`` is the pools file that lists the task as a development one. The status
    is ``rehearsal``, which the campaign runner and the tables keep apart from
    ``frozen``.
    """
    if task.instance_id not in {e["instance_id"] for e in source["development"]}:
        raise ManifestError("a rehearsal takes development tasks only")
    cutoff = source["cutoff"]
    pools = SwePools(
        cutoff=Cutoff(
            value=cutoff["value"],
            eligible_from=datetime.fromisoformat(cutoff["eligible_from"]),
            source=cutoff.get("source", ""),
        ),
        seed=source["seed"],
        eligible_count=1,
        evaluation=(_entry(task, "evaluation", 1, "A"),),
        development=(),
        dataset=source["dataset"],
        revision=source["revision"],
        status="rehearsal",
    )
    about = "REHEARSAL. One development task, to exercise --mode eval. Not the evaluation."
    return {"_about": about, **pools.describe()}


def build_pools(
    tasks: Sequence[SweTask],
    cutoff: Cutoff,
    *,
    seed: int,
    allow_shortfall: bool = False,
    dataset: str = DATASET_NAME,
    revision: str = DATASET_REVISION,
) -> SwePools:
    """Draw the evaluation list and the development pool from eligible tasks.

    Raises:
        ManifestError: fewer than ``EVAL_SIZE + DEV_MIN`` tasks are eligible
            and ``allow_shortfall`` is not set, or two tasks share an id.
            With ``allow_shortfall`` the draft is still written, the
            evaluation list is filled first, and ``shortfall`` records the gap
            for the owner to decide on.
    """
    by_id: dict[str, SweTask] = {}
    for task in tasks:
        if task.instance_id in by_id:
            raise ManifestError("duplicate task", detail=task.instance_id)
        by_id[task.instance_id] = task

    eligible = [i for i, t in by_id.items() if cutoff.admits(t.public.created_at)]
    needed = EVAL_SIZE + DEV_MIN
    if len(eligible) < needed and not allow_shortfall:
        raise ManifestError(
            "too few eligible tasks for the pools",
            detail=f"{len(eligible)} eligible after cutoff {cutoff.value}, {needed} required",
        )

    order = draw_order(eligible, seed)
    labels = [label for label, size in BATCHES for _ in range(size)]
    evaluation = tuple(
        _entry(by_id[i], "evaluation", n, labels[n - 1]) for n, i in enumerate(order[:EVAL_SIZE], 1)
    )
    development = tuple(
        _entry(by_id[i], "development", n, None) for n, i in enumerate(order[EVAL_SIZE:], 1)
    )
    return SwePools(
        cutoff=cutoff,
        seed=seed,
        eligible_count=len(eligible),
        evaluation=evaluation,
        development=development,
        dataset=dataset,
        revision=revision,
    )
