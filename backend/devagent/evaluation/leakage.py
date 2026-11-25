"""Leakage controls: the boundary between task material and evaluator material.

This is the research-critical part of the milestone. The study compares what a
model produces with and without retrieved memory. If a reference solution or a
hidden test reaches a prompt -- directly, or later through a stored episode
that memory retrieves -- the comparison measures recall of the answer key
rather than the effect of retrieval scope, and the result is void.

Three mechanisms, in order of strength:

1. **Types.** Public and evaluator-only material are different classes.
   Prompt-building takes :class:`~devagent.schemas.PublicTaskMaterial`; there is
   no field on it that could hold a reference solution.
2. **Choke points.** :func:`build_agent_request` and :func:`build_episode` are
   the only functions in this milestone that produce a prompt-facing or a
   memory-facing object from an :class:`~devagent.schemas.EvaluationTask`.
3. **A scan.** Both choke points check the object they are about to return
   against every protected fragment of the task, and raise rather than emit.

The scan is a backstop for the first two, not a replacement: it catches
verbatim copies, not paraphrase. It exists because the failure it guards
against is silent, and would be discovered only after the results were written
up.

Captured process output gets special treatment. A traceback from a hidden test
quotes that test's source, so :func:`build_episode` records execution *facts*
(status, counts, timing) and drops stdout and stderr entirely.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional, Sequence

from devagent.schemas import (
    AgentRequest,
    AgentRole,
    Episode,
    EvaluationOnlyMaterial,
    EvaluationTask,
    ExecutionResult,
)
from devagent.utils.ids import new_run_id

__all__ = [
    "LeakageError",
    "MIN_FRAGMENT_CHARS",
    "MIN_LINE_CHARS",
    "protected_fragments",
    "find_leaks",
    "public_texts",
    "assert_no_leakage",
    "build_agent_request",
    "build_episode",
    "redacted_execution",
]

#: A whole protected value shorter than this is not scanned for. Below it,
#: false positives dominate: "pass", "return 0" and "assert x" appear in
#: perfectly innocent prompts, and an evaluator that cries wolf gets disabled.
MIN_FRAGMENT_CHARS = 12

#: Individual lines are scanned too, with a higher bar -- a single distinctive
#: line of a hidden test is a leak even when the rest of the file is absent.
MIN_LINE_CHARS = 24

#: How much of a matched fragment is shown in the error. Enough to locate it,
#: not enough to reproduce the answer key into a log file.
_PREVIEW_CHARS = 60


class LeakageError(RuntimeError):
    """Evaluator-only material was about to enter a prompt or an episode."""

    def __init__(self, where: str, fragments: Sequence[str]) -> None:
        previews = ", ".join(f"{fragment[:_PREVIEW_CHARS]!r}" for fragment in fragments)
        super().__init__(
            f"evaluation-only material would have leaked into {where}: {previews}"
        )
        self.where = where
        self.fragments = list(fragments)


def _normalise(text: str) -> str:
    """Collapse whitespace, so reindented copies are still recognised."""
    return " ".join(text.split())


def protected_fragments(material: EvaluationOnlyMaterial) -> list[str]:
    """Every fragment of ``material`` worth scanning for.

    Whole values plus their individually distinctive lines, so that quoting one
    assertion out of a hidden test is caught as readily as pasting the file.
    """
    fragments: list[str] = []
    for value in material.protected_strings():
        normalised = _normalise(value)
        if len(normalised) >= MIN_FRAGMENT_CHARS:
            fragments.append(normalised)
        for line in value.splitlines():
            line_normalised = _normalise(line)
            if len(line_normalised) >= MIN_LINE_CHARS:
                fragments.append(line_normalised)
    # Deduplicate while keeping order, so the error message is stable.
    seen: set[str] = set()
    return [f for f in fragments if not (f in seen or seen.add(f))]


def find_leaks(
    texts: Iterable[str],
    material: EvaluationOnlyMaterial,
    *,
    allowed: Iterable[str] = (),
) -> list[str]:
    """Protected fragments that appear in ``texts``. Empty means clean.

    Args:
        allowed: Public material for the same task. A fragment that already
            appears there is not a leak -- a hidden test and a visible test
            share their import lines and their fixture names, and flagging that
            boilerplate would make the guard fire on every well-formed task
            until someone switched it off.
    """
    fragments = protected_fragments(material)
    if not fragments:
        return []
    haystack = _normalise(" \n ".join(text for text in texts if text))
    if not haystack:
        return []
    public = _normalise(" \n ".join(text for text in allowed if text))
    return [
        fragment
        for fragment in fragments
        if fragment in haystack and not (public and fragment in public)
    ]


def public_texts(task: EvaluationTask) -> list[str]:
    """Every text a model is allowed to see for ``task``.

    Used as the ``allowed`` set when scanning, so shared boilerplate between a
    visible and a hidden test does not register as a leak.
    """
    material = task.public
    texts = [material.title, material.problem_statement, material.starter_code or ""]
    texts.extend(test.source for test in material.visible_tests)
    return texts


def assert_no_leakage(
    texts: Iterable[str],
    material: EvaluationOnlyMaterial,
    *,
    where: str,
    allowed: Iterable[str] = (),
) -> None:
    """Raise :class:`LeakageError` if any protected fragment appears in ``texts``."""
    leaks = find_leaks(texts, material, allowed=allowed)
    if leaks:
        raise LeakageError(where, leaks)


def build_agent_request(
    task: EvaluationTask,
    *,
    role: AgentRole,
    run_id: str,
    request_id: Optional[str] = None,
    instruction: str = "",
    context: Sequence[str] = (),
    source_code: Optional[str] = None,
    failing_test: Optional[str] = None,
    failure_output: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
) -> AgentRequest:
    """Build the prompt-facing request for ``task``. Public material only.

    ``context`` is scanned as well as the task text. That is the point: when a
    later milestone fills it from retrieved episodes, this function is already
    the place where a retrieved reference solution stops.

    Raises:
        LeakageError: Any field of the resulting request contains evaluator-only
            material.
    """
    request = AgentRequest(
        request_id=request_id or new_run_id(prefix="req"),
        run_id=run_id,
        role=role,
        task=task.to_task_item(),
        instruction=instruction,
        context=list(context),
        source_code=source_code,
        failing_test=failing_test,
        failure_output=failure_output,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    assert_no_leakage(
        _request_texts(request),
        task.evaluation,
        where="an agent request",
        allowed=public_texts(task),
    )
    return request


def _request_texts(request: AgentRequest) -> list[str]:
    """Every free-text field of a request, which is every route into a prompt."""
    texts = [
        request.task.title,
        request.task.description,
        request.instruction,
        *request.context,
        request.source_code or "",
        request.failing_test or "",
        request.failure_output or "",
    ]
    texts.extend(str(value) for value in request.task.metadata.values())
    texts.extend(str(value) for value in request.metadata.values())
    return texts


def redacted_execution(execution: ExecutionResult) -> ExecutionResult:
    """The same result with captured output removed.

    A failing hidden test prints its own source in the traceback. Storing that
    verbatim would put the answer key into memory through the back door, so the
    facts are kept and the transcript is not.
    """
    return ExecutionResult(
        **{
            **execution.model_dump(),
            "stdout": "",
            "stderr": "",
            "collected_files": {},
            "workspace_listing": [],
            "metadata": {
                **execution.metadata,
                "output_redacted": True,
                "output_redaction_reason": (
                    "captured output may quote evaluation-only tests"
                ),
            },
        }
    )


def build_episode(
    task: EvaluationTask,
    *,
    role: AgentRole,
    run_id: str,
    prompt: str,
    response: str,
    episode_id: Optional[str] = None,
    execution: Optional[ExecutionResult] = None,
    success: bool = False,
    score: Optional[float] = None,
    tags: Sequence[str] = (),
    **episode_fields: Any,
) -> Episode:
    """Build a storable episode for ``task``, with evaluator material excluded.

    Nothing writes episodes to a store in this milestone -- memory arrives
    later. The function exists now so that when it does, the only constructor
    available already refuses to record an answer key.

    ``episode_fields`` carries the Milestone 5 additions -- the deterministic
    summary triple, the task family, the split, the model and prompt
    attribution. They are scanned exactly like the prompt and the response:
    this stayed the single memory-facing constructor when memory arrived, so
    there is still only one place an answer key could get in, and it refuses.

    Raises:
        LeakageError: The prompt, the response, a summary or the episode
            metadata contains evaluator-only material.
    """
    safe_execution = redacted_execution(execution) if execution is not None else None
    episode = Episode(
        episode_id=episode_id or new_run_id(prefix="ep"),
        run_id=run_id,
        role=role,
        task_id=task.task_id,
        prompt=prompt,
        response=response,
        execution=safe_execution,
        success=success,
        score=score,
        tags=list(tags),
        metadata={"task_material": "public_only", **episode_fields.pop("metadata", {})},
        **episode_fields,
    )
    assert_no_leakage(
        _episode_texts(episode),
        task.evaluation,
        where="an episode payload",
        allowed=public_texts(task),
    )
    return episode


def _episode_texts(episode: Episode) -> list[str]:
    """Every free-text field of an episode -- every route back into a prompt.

    An episode is retrieved and rendered into a later prompt verbatim, so the
    fields worth scanning are the same ones a prompt would be scanned for.
    """
    texts = [
        episode.prompt,
        episode.response,
        episode.input_summary,
        episode.action_summary,
        episode.outcome_summary,
        episode.error_class or "",
        *episode.tags,
    ]
    texts.extend(str(value) for value in episode.metadata.values())
    return texts
