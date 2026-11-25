"""Turning pilot problems into evaluation items.

A manifest is the exact task set a run was executed against, identified by a
version and a content hash. Results computed against different manifests are
not comparable, and the hash is how that is noticed rather than assumed.

Two item shapes:

**Code generation.** Public material is the statement, a starter stub and one
visible example test. Evaluator-only material is the reference solution and the
hidden tests. The agent writes the module; the hidden tests score it.

**Debugging.** Public material is the statement, the visible test and a
*buggy* implementation produced by applying one deterministic mutation operator
to a seed implementation. The buggy source is public — it is the thing the
agent is asked to repair — so the seed is **not** attached to the task as a
reference solution: a program one operator away from the reference cannot be
scanned against it, and a guard that cannot fire is worse than no guard. The
seed's hash is recorded instead, which is what provenance actually needs.

Mutant selection is screened, not assumed: a mutant is used only when the
visible suite fails on it (so the failure evidence handed to the agent is
public) *and* the full suite fails on it (so a repair is scoreable). An
unscreened mutant that no test detects would silently become an item that
cannot be failed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from devagent.evaluation.harness import EvaluationHarness, build_specification
from devagent.evaluation.mutation import generate_mutants
from devagent.experiment.difficulty import (
    DIFFICULTY_PROTOCOL_VERSION,
    assess_code_generation,
)
from devagent.experiment.errors import ManifestError
from devagent.experiment.pilot_tasks import MANIFEST_VERSION, Problem, problems_for
from devagent.schemas import (
    AgentRole,
    EvaluationOnlyMaterial,
    EvaluationTask,
    GeneratedArtifact,
    PublicTaskMaterial,
    TaskType,
    TestArtifact,
    TestVisibility,
)
from devagent.utils.hashing import combined_hash, content_hash

__all__ = [
    "PilotItem",
    "PilotManifest",
    "build_task",
    "build_manifest",
    "ENTRYPOINT",
    "MAX_FAILURE_OUTPUT_CHARS",
]

#: Every problem is a single module under this name, and every test imports it
#: as ``solution``. Fixed, so a candidate is never simply not imported.
ENTRYPOINT = "solution.py"

#: Failure evidence handed to a debugger agent is truncated. It comes from the
#: *visible* suite only, so truncation is about prompt size, not disclosure.
MAX_FAILURE_OUTPUT_CHARS = 2_000

_TASK_TYPES = {
    "code_generation": TaskType.CODE_GENERATION,
    "debugging": TaskType.DEBUGGING,
}
_ROLES = {
    "code_generation": AgentRole.CODE_GENERATOR,
    "debugging": AgentRole.DEBUGGER,
}


@dataclass(frozen=True)
class PilotItem:
    """One evaluation item, with everything needed to run and score it."""

    item_id: str
    problem_id: str
    task: EvaluationTask
    task_type: TaskType
    role: AgentRole
    family: str
    split: str
    procedure: str
    #: Debugging only.
    buggy_source: Optional[str] = None
    mutation_id: Optional[str] = None
    operator_id: Optional[str] = None
    seed_hash: Optional[str] = None
    failing_test: Optional[str] = None
    failure_output: Optional[str] = None
    #: Screening evidence: which criteria the task met, and the structural
    #: facts they were derived from. Serialised into the manifest so a reader
    #: can check the screen rather than trust it.
    difficulty: dict[str, Any] = field(default_factory=dict)
    #: Debugging only: whether at least one test still passes on the mutant, so
    #: the repair is a localisation problem rather than a rewrite.
    partial_failure: Optional[bool] = None

    @property
    def identity(self) -> str:
        """The fields that make this item what it is, for the manifest hash."""
        return "|".join(
            [
                self.item_id,
                self.task_type.value,
                self.role.value,
                self.family,
                self.split,
                self.procedure,
                self.mutation_id or "-",
                self.seed_hash or "-",
                str(self.difficulty.get("protocol", "-")),
                str(self.difficulty.get("qualifies", "-")),
                content_hash(self.task.public.model_dump_json()),
                content_hash(self.task.evaluation.model_dump_json()),
            ]
        )


@dataclass(frozen=True)
class PilotManifest:
    """The resolved task set for one campaign."""

    version: str
    items: tuple[PilotItem, ...]
    split: str

    @property
    def manifest_hash(self) -> str:
        return combined_hash(item.identity for item in self.items)

    @property
    def task_ids(self) -> tuple[str, ...]:
        return tuple(item.task.task_id for item in self.items)

    @property
    def families(self) -> tuple[str, ...]:
        return tuple(sorted({item.family for item in self.items}))

    def of_type(self, task_type: TaskType) -> tuple[PilotItem, ...]:
        return tuple(item for item in self.items if item.task_type is task_type)

    def distribution(self) -> dict[str, int]:
        """Item counts by task type, for the pilot's task-distribution table."""
        counts: dict[str, int] = {}
        for item in self.items:
            counts[item.task_type.value] = counts.get(item.task_type.value, 0) + 1
        return counts

    def family_distribution(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.items:
            counts[item.family] = counts.get(item.family, 0) + 1
        return counts

    @property
    def screened(self) -> bool:
        """True when every item carries a difficulty report."""
        return bool(self.items) and all(item.difficulty for item in self.items)

    def describe(self) -> dict[str, object]:
        return {
            "manifest_version": self.version,
            "difficulty_screened": self.screened,
            "difficulty_protocol": (
                DIFFICULTY_PROTOCOL_VERSION if self.screened else None
            ),
            "manifest_hash": self.manifest_hash,
            "split": self.split,
            "item_count": len(self.items),
            "by_task_type": self.distribution(),
            "by_family": self.family_distribution(),
            "item_ids": list(self.task_ids),
        }


def build_task(problem: Problem) -> EvaluationTask:
    """Build the typed task for ``problem``, public and evaluator halves apart."""
    task_type = _TASK_TYPES[problem.kind]
    visible = TestArtifact(
        test_id=f"{problem.problem_id}-visible",
        task_id=problem.problem_id,
        filename="test_visible.py",
        visibility=TestVisibility.PUBLIC,
        source=problem.visible_test(),
    )
    hidden = TestArtifact(
        test_id=f"{problem.problem_id}-hidden",
        task_id=problem.problem_id,
        filename="test_hidden.py",
        visibility=TestVisibility.HIDDEN,
        source=problem.hidden_test(),
    )
    public = PublicTaskMaterial(
        task_id=problem.problem_id,
        title=problem.title,
        problem_statement=problem.statement,
        # A debugging item's starter is the buggy source, handed to the agent
        # as `source_code` rather than pasted into the statement twice.
        starter_code=problem.starter if problem.kind == "code_generation" else None,
        visible_tests=[visible],
        entrypoint_filename=ENTRYPOINT,
        task_family_id=problem.family,
        language="python",
    )
    evaluation = EvaluationOnlyMaterial(
        task_id=problem.problem_id,
        # See the module docstring: a debugging item's seed is one operator
        # away from its public buggy source, so it is recorded by hash, never
        # attached as scannable reference material.
        reference_solution=(
            problem.reference if problem.kind == "code_generation" else None
        ),
        hidden_tests=[hidden],
    )
    return EvaluationTask(
        task_id=problem.problem_id,
        public=public,
        evaluation=evaluation,
        task_type=task_type,
        tags=list(problem.tags),
    )


def _screen_mutant(
    harness: EvaluationHarness,
    task: EvaluationTask,
    problem: Problem,
    *,
    require_partial: bool = False,
) -> tuple[GeneratedArtifact, str, str, str, bool]:
    """Pick the first mutant the visible *and* the full suite both detect.

    Deterministic: operators are applied in a fixed order, sites in a fixed
    pre-order, and the first qualifying mutant wins. Two builds of the manifest
    therefore choose the same defect.

    Args:
        require_partial: Prefer a mutant that leaves at least one test passing,
            so the repair is a localisation problem rather than a rewrite. A
            first pass demands it; if no mutant of the problem qualifies, a
            second pass accepts a total failure and records
            ``partial_failure=False`` rather than silently dropping the item.
    """
    seed = GeneratedArtifact(
        artifact_id=f"{problem.problem_id}-seed",
        task_id=task.task_id,
        filename=ENTRYPOINT,
        source=problem.reference,
    )
    visible_only = build_specification(task, include_hidden=False)
    full = build_specification(task)

    fallback = None
    for mutant in generate_mutants(seed):
        visible_run = harness.run_tests(
            task, mutant.artifact, specification=visible_only
        )
        if visible_run.all_passed or _crashed(visible_run):
            continue
        full_run = harness.run_tests(task, mutant.artifact, specification=full)
        if full_run.all_passed or _crashed(full_run):
            continue
        partial = full_run.passed > 0
        chosen = (
            mutant.artifact,
            mutant.record.mutation_id,
            mutant.record.operator_id,
            _failure_evidence(visible_run),
            partial,
        )
        if partial or not require_partial:
            return chosen
        if fallback is None:
            fallback = chosen

    if fallback is not None:
        return fallback
    raise ManifestError(
        "no mutant of this problem is detected by both suites",
        detail=problem.problem_id,
    )


def _crashed(run) -> bool:
    """True when the process failed rather than the assertions."""
    from devagent.evaluation.harness import execution_failed

    return execution_failed(run)


def _failure_evidence(run) -> str:
    """Public failure output for the prompt: the visible suite's own report."""
    text = (run.stdout or "").strip() or (run.stderr or "").strip()
    if len(text) > MAX_FAILURE_OUTPUT_CHARS:
        text = text[:MAX_FAILURE_OUTPUT_CHARS].rstrip() + "\n... (truncated)"
    return text


def build_manifest(
    *,
    split: str,
    harness: Optional[EvaluationHarness] = None,
    kinds: Sequence[str] = ("code_generation", "debugging"),
    problems: Optional[Sequence[Problem]] = None,
    version: Optional[str] = None,
    screen_difficulty: bool = False,
    require_partial_failure: bool = False,
) -> PilotManifest:
    """Build the manifest for one split.

    Args:
        harness: Used to screen debugging mutants. Required whenever the split
            contains debugging problems -- screening runs real tests, because
            an unscreened mutant is not a debugging task.
        screen_difficulty: Apply the pre-specified difficulty criteria and
            refuse any candidate that fails them. Off by default so the
            Milestone 6 manifest stays reproducible; pilot-02 turns it on.
        require_partial_failure: Prefer mutants that leave at least one test
            passing. See :func:`_screen_mutant`.

    Raises:
        ManifestError: A debugging problem has no detectable mutant, a harness
            was not supplied for a split that needs one, or -- under
            ``screen_difficulty`` -- a candidate does not meet the criteria.
    """
    selected = [
        problem
        for problem in (problems if problems is not None else problems_for(split=split))
        if problem.kind in kinds
    ]
    if not selected:
        raise ManifestError("the manifest would be empty", detail=f"split={split!r}")

    items: list[PilotItem] = []
    for problem in selected:
        task = build_task(problem)
        difficulty: dict[str, Any] = {}
        if screen_difficulty:
            report = assess_code_generation(
                problem_id=problem.problem_id,
                kind=problem.kind,
                reference=problem.reference,
                hidden_cases=problem.hidden_cases,
                boundary_cases=getattr(problem, "boundary_case_count", 0),
                error_cases=getattr(problem, "error_case_count", 0),
            )
            if not report.qualifies:
                raise ManifestError(
                    "candidate does not meet the difficulty criteria",
                    detail=f"{problem.problem_id}: {', '.join(report.failures)}",
                )
            difficulty = report.as_metadata()

        if problem.kind == "code_generation":
            items.append(
                PilotItem(
                    item_id=problem.problem_id,
                    problem_id=problem.problem_id,
                    task=task,
                    task_type=TaskType.CODE_GENERATION,
                    role=AgentRole.CODE_GENERATOR,
                    family=problem.family,
                    split=problem.split,
                    procedure="generate_then_score_against_hidden_tests",
                    difficulty=difficulty,
                )
            )
            continue

        if harness is None:
            raise ManifestError(
                "a harness is required to screen debugging mutants",
                detail=problem.problem_id,
            )
        buggy, mutation_id, operator_id, evidence, partial = _screen_mutant(
            harness, task, problem, require_partial=require_partial_failure
        )
        items.append(
            PilotItem(
                item_id=problem.problem_id,
                problem_id=problem.problem_id,
                task=task,
                task_type=TaskType.DEBUGGING,
                role=AgentRole.DEBUGGER,
                family=problem.family,
                split=problem.split,
                procedure="run_buggy_then_repair_then_score",
                buggy_source=buggy.source,
                mutation_id=mutation_id,
                operator_id=operator_id,
                seed_hash=content_hash(problem.reference),
                failing_test=problem.visible_test(),
                failure_output=evidence,
                difficulty=difficulty,
                partial_failure=partial,
            )
        )

    return PilotManifest(
        version=version or MANIFEST_VERSION, items=tuple(items), split=split
    )
