"""Deterministic episode construction.

An episode is written from structured results -- counts, statuses, hashes,
public task text -- and never by asking a model to summarise. Two reasons:

* **Reproducibility.** The same attempt must yield the same episode, or the
  corpus differs between runs of the "same" experiment and the comparison is
  not controlled. :attr:`Episode.episode_hash` is the check.
* **Cost and confounds.** A summarising model call would add an uncontrolled
  variable and a bill to every stored episode.

What goes in is the public half of a task, what the agent did, and what
happened when it was executed. What stays out is everything in
:class:`~devagent.schemas.EvaluationOnlyMaterial` -- enforced not here but at
the choke point this module calls,
:func:`devagent.evaluation.leakage.build_episode`.
"""

from __future__ import annotations

import re
from typing import Optional, Sequence

from devagent.evaluation.leakage import build_episode
from devagent.schemas import (
    AgentRole,
    DebuggingEvaluation,
    Episode,
    EpisodeSplit,
    EvaluationTask,
    ExecutionFailureKind,
    GeneratedArtifact,
    GenerationEvaluation,
    TaskType,
    TestRunResult,
    TestStatus,
)
from devagent.utils.hashing import short_hash

__all__ = [
    "ERROR_CLASS_BY_FAILURE",
    "KNOWN_EXCEPTIONS",
    "classify_error",
    "summarise_input",
    "summarise_action",
    "summarise_outcome",
    "episode_document",
    "episode_from_generation",
    "episode_from_debugging",
]

#: Coarse failure families derived from the sandbox's own classification.
#: Deliberately few: this is a retrieval feature and a grouping key, not a
#: diagnosis.
ERROR_CLASS_BY_FAILURE: dict[ExecutionFailureKind, str] = {
    ExecutionFailureKind.NONE: "none",
    ExecutionFailureKind.NONZERO_EXIT: "nonzero_exit",
    ExecutionFailureKind.TEST_FAILURE: "test_failure",
    ExecutionFailureKind.COLLECTION_ERROR: "collection_error",
    ExecutionFailureKind.TIMEOUT: "timeout",
    ExecutionFailureKind.KILLED_BY_SIGNAL: "killed_by_signal",
    ExecutionFailureKind.RESOURCE_LIMIT: "resource_limit",
    ExecutionFailureKind.INTERPRETER_MISSING: "interpreter_missing",
    ExecutionFailureKind.SANDBOX_ERROR: "sandbox_error",
    ExecutionFailureKind.NO_TESTS_COLLECTED: "no_tests_collected",
}

#: Exception names that may be lifted out of a failure message. An allow-list,
#: not a regex over free text: the message can quote a hidden test, and only a
#: name from this fixed vocabulary is ever copied out of it.
KNOWN_EXCEPTIONS = (
    "AssertionError",
    "AttributeError",
    "ImportError",
    "IndentationError",
    "IndexError",
    "KeyError",
    "ModuleNotFoundError",
    "NameError",
    "NotImplementedError",
    "OverflowError",
    "RecursionError",
    "RuntimeError",
    "StopIteration",
    "SyntaxError",
    "TypeError",
    "ValueError",
    "ZeroDivisionError",
)

_EXCEPTION_PATTERN = re.compile(r"\b([A-Z][A-Za-z]*Error|StopIteration)\b")


def classify_error(run: Optional[TestRunResult]) -> str:
    """The coarse failure family for a test run.

    Prefers the exception name when the run failed a test and the name is one
    this module knows; otherwise falls back to the sandbox's classification.
    Nothing is invented: an unrecognised exception name is reported as the
    generic family rather than copied through.
    """
    if run is None:
        return "not_run"
    if run.test_status is TestStatus.PASSED:
        return "none"
    for case in run.test_cases:
        if case.outcome in ("failed", "error"):
            match = _EXCEPTION_PATTERN.search(case.message or "")
            if match and match.group(1) in KNOWN_EXCEPTIONS:
                return _snake(match.group(1))
    return ERROR_CLASS_BY_FAILURE.get(run.execution.failure_kind, "unknown")


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def summarise_input(task: EvaluationTask, *, max_chars: int = 400) -> str:
    """What was asked, from public material only."""
    public = task.public
    statement = " ".join(public.problem_statement.split())
    return _clip(f"{public.title}. {statement}", max_chars)


def summarise_action(
    *,
    role: AgentRole,
    artifact: Optional[GeneratedArtifact] = None,
    note: str = "",
    max_chars: int = 300,
) -> str:
    """What the agent did, in structural terms rather than as code.

    The artifact's *shape* is recorded (name, size, hash prefix), not its
    source. A stored solution would be a template for the next attempt at the
    same family, which is a different experiment from the one being run.
    """
    parts = [f"{role.value} produced"]
    if artifact is not None:
        lines = artifact.source.count("\n") + 1 if artifact.source else 0
        parts.append(
            f"{artifact.filename} ({lines} lines, {short_hash(artifact.source_hash, 8)})"
        )
    else:
        parts.append("no artifact")
    if note:
        parts.append(f"-- {note}")
    return _clip(" ".join(parts), max_chars)


def summarise_outcome(run: Optional[TestRunResult], *, max_chars: int = 300) -> str:
    """What happened when it was executed. Counts and statuses, never output.

    Captured stdout/stderr is excluded on purpose: a traceback from a hidden
    test quotes that test.
    """
    if run is None:
        return "not executed"
    status = run.test_status.value
    return _clip(
        f"tests {status}: {run.passed} passed, {run.failed} failed, "
        f"{run.errors} errors of {run.collected} collected "
        f"in {run.duration_ms:.0f} ms"
        + (" (timed out)" if run.timed_out else ""),
        max_chars,
    )


def _clip(text: str, max_chars: int) -> str:
    text = text.strip()
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return text[: max(0, max_chars - 1)].rstrip() + "…"


def episode_document(episode: Episode) -> str:
    """The text that gets embedded. One fixed layout, for every episode.

    Retrieval quality depends on this being stable: change the layout and every
    stored vector means something slightly different from every new query.
    The layout is therefore part of the frozen policy, and the store records
    its version.
    """
    lines = [
        f"role: {episode.role.value}",
        f"task_type: {episode.task_type.value if episode.task_type else 'unknown'}",
        f"language: {episode.language}",
        f"task: {episode.input_summary}",
        f"action: {episode.action_summary}",
        f"outcome: {episode.outcome_summary}",
        f"error_class: {episode.error_class or 'none'}",
        f"success: {str(episode.success).lower()}",
    ]
    return "\n".join(lines)


def episode_from_generation(
    task: EvaluationTask,
    evaluation: GenerationEvaluation,
    *,
    role: AgentRole = AgentRole.CODE_GENERATOR,
    run_id: str,
    artifact: Optional[GeneratedArtifact] = None,
    split: EpisodeSplit = EpisodeSplit.WARMUP,
    task_family_id: Optional[str] = None,
    prompt: str = "",
    response: str = "",
    tags: Sequence[str] = (),
    **attribution: object,
) -> Episode:
    """An episode recorded from a code-generation attempt.

    The episode id is derived from the content, not from a clock: two runs that
    produced the same attempt produce the same id, and a re-index is idempotent.
    """
    run = evaluation.test_run
    episode = build_episode(
        task,
        role=role,
        run_id=run_id,
        prompt=prompt,
        response=response,
        execution=run.execution if run is not None else None,
        success=evaluation.task_success,
        tags=list(tags),
        task_type=task.task_type or TaskType.CODE_GENERATION,
        task_family_id=task_family_id or task.public.task_family_id,
        language=task.public.language,
        split=split,
        input_summary=summarise_input(task),
        action_summary=summarise_action(role=role, artifact=artifact),
        outcome_summary=summarise_outcome(run),
        error_class=classify_error(run),
        source_artifact_hash=evaluation.artifact_hash
        or (artifact.source_hash if artifact else None),
        **attribution,
    )
    return _with_derived_id(episode)


def episode_from_debugging(
    task: EvaluationTask,
    evaluation: DebuggingEvaluation,
    *,
    role: AgentRole = AgentRole.DEBUGGER,
    run_id: str,
    artifact: Optional[GeneratedArtifact] = None,
    split: EpisodeSplit = EpisodeSplit.WARMUP,
    task_family_id: Optional[str] = None,
    prompt: str = "",
    response: str = "",
    tags: Sequence[str] = (),
    **attribution: object,
) -> Episode:
    """An episode recorded from a repair attempt.

    Carries the mutation id in its tags, so a later analysis can tell which
    injected defect an episode is about without re-reading the artifact.
    """
    run = evaluation.after_run
    note = "repair fixed the failure" if evaluation.fixed_successfully else "repair did not fix the failure"
    all_tags = list(tags)
    if evaluation.mutation_id:
        all_tags.append(f"mutation:{evaluation.mutation_id}")
    episode = build_episode(
        task,
        role=role,
        run_id=run_id,
        prompt=prompt,
        response=response,
        execution=run.execution if run is not None else None,
        success=evaluation.fixed_successfully,
        tags=all_tags,
        task_type=TaskType.DEBUGGING,
        task_family_id=task_family_id or task.public.task_family_id,
        language=task.public.language,
        split=split,
        input_summary=summarise_input(task),
        action_summary=summarise_action(role=role, artifact=artifact, note=note),
        outcome_summary=summarise_outcome(run),
        error_class=classify_error(run),
        source_artifact_hash=evaluation.artifact_hash
        or (artifact.source_hash if artifact else None),
        **attribution,
    )
    return _with_derived_id(episode)


def _with_derived_id(episode: Episode) -> Episode:
    """Replace the generated id with one derived from the episode's content."""
    return episode.model_copy(
        update={"episode_id": f"ep_{short_hash(episode.episode_hash, 16)}"}
    )
