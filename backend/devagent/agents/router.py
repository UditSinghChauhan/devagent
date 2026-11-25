"""Deterministic role routing.

The router decides which agent answers a task. It is **deterministic and
rule-based**: no model call, no randomness, no learned component. The same
inputs always produce the same decision, and every decision names the rule that
produced it.

That property is not a convenience. The study varies retrieval scope while
holding the architecture fixed; if routing were itself a model call, a change in
measured performance could not be attributed to retrieval scope rather than to
the router having chosen differently that day. A rule-based router is a
controlled constant, and the recorded ``rule`` makes it auditable after the fact.

Rules are evaluated in a fixed priority order, most explicit first. An explicit
declaration always wins over inference, because a caller who states the task
type has more information than any heuristic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from devagent.schemas import AgentRole, TaskItem, TaskType

__all__ = [
    "RoutingDecision",
    "Router",
    "UnknownTaskTypeError",
    "role_for_task_type",
    "TASK_TYPE_TO_ROLE",
    "ROLE_TO_TASK_TYPE",
]


class UnknownTaskTypeError(ValueError):
    """A task type the router cannot map onto a role.

    Raised rather than defaulted. A silent fallback would file the result under
    the wrong role, and role labels are the independent variable of the study --
    a mislabelled row is worse than a failed run.
    """


#: The fixed architecture: one agent per kind of work.
TASK_TYPE_TO_ROLE: dict[TaskType, AgentRole] = {
    TaskType.CODE_GENERATION: AgentRole.CODE_GENERATOR,
    TaskType.DEBUGGING: AgentRole.DEBUGGER,
    TaskType.TEST_GENERATION: AgentRole.TEST_GENERATOR,
}

ROLE_TO_TASK_TYPE: dict[AgentRole, TaskType] = {
    role: task_type for task_type, role in TASK_TYPE_TO_ROLE.items()
}

#: Word-boundary matched so "retesting" does not read as a test-generation task.
_TEST_SIGNALS = re.compile(
    r"\b(?:write|add|generate|create|produce)\s+(?:unit\s+|integration\s+)?tests?\b"
    r"|\btest\s+(?:suite|cases?|coverage)\b"
    r"|\bpytest\s+tests?\b",
    re.IGNORECASE,
)

_DEBUG_SIGNALS = re.compile(
    r"\b(?:debug|fix|repair|resolve|diagnose)\b"
    r"|\b(?:bug|defect|regression|traceback|stack\s*trace)\b"
    r"|\b(?:failing|broken|crashes|throws|raises)\b"
    r"|\b(?:error|exception)\b",
    re.IGNORECASE,
)

#: Tags are authored, not prose, so an exact match is a stronger signal.
_TAG_TASK_TYPES: dict[str, TaskType] = {
    "debug": TaskType.DEBUGGING,
    "debugging": TaskType.DEBUGGING,
    "bugfix": TaskType.DEBUGGING,
    "bug-fix": TaskType.DEBUGGING,
    "repair": TaskType.DEBUGGING,
    "test": TaskType.TEST_GENERATION,
    "tests": TaskType.TEST_GENERATION,
    "test-generation": TaskType.TEST_GENERATION,
    "testgen": TaskType.TEST_GENERATION,
    "codegen": TaskType.CODE_GENERATION,
    "code-generation": TaskType.CODE_GENERATION,
    "synthesis": TaskType.CODE_GENERATION,
}


def role_for_task_type(task_type: TaskType) -> AgentRole:
    """The role that answers ``task_type``.

    Raises:
        UnknownTaskTypeError: ``task_type`` is not a task type this router
            knows how to route -- either not a :class:`TaskType` at all, or a
            member added to the enum without a corresponding role.
    """
    try:
        return TASK_TYPE_TO_ROLE[task_type]
    except (KeyError, TypeError):
        known = ", ".join(sorted(t.value for t in TASK_TYPE_TO_ROLE))
        raise UnknownTaskTypeError(
            f"Cannot route task type {task_type!r}: it maps to no agent role. "
            f"Routable task types: {known}."
        ) from None


@dataclass(frozen=True)
class RoutingDecision:
    """Which agent should answer, and why.

    ``rule`` is the machine-readable identifier of the branch that fired;
    ``reason`` is its human-readable form. Both are recorded so a routing
    distribution can be audited without re-running the router.
    """

    role: AgentRole
    task_type: TaskType
    rule: str
    reason: str

    def as_metadata(self) -> dict[str, str]:
        """Flat form for logging and for an episode's metadata."""
        return {
            "routed_role": self.role.value,
            "routed_task_type": self.task_type.value,
            "routing_rule": self.rule,
            "routing_reason": self.reason,
        }


class Router:
    """Maps a task onto the agent role that should answer it.

    Args:
        default_task_type: What an unclassifiable task falls back to. Code
            generation, because it is the only role that needs no evidence
            beyond the specification itself.
    """

    def __init__(self, *, default_task_type: TaskType = TaskType.CODE_GENERATION) -> None:
        # Validated at construction rather than at the first unclassifiable
        # task, so a misconfigured router fails before a run starts.
        role_for_task_type(default_task_type)
        self.default_task_type = default_task_type

    def route(
        self,
        task: TaskItem,
        *,
        source_code: Optional[str] = None,
        failing_test: Optional[str] = None,
        failure_output: Optional[str] = None,
    ) -> RoutingDecision:
        """Choose the role for ``task``.

        The optional arguments are the same failure evidence an
        :class:`~devagent.schemas.AgentRequest` carries. Their *presence* is a
        routing signal: code plus a recorded failure is a repair, whatever the
        prose says.
        """
        # 1. An explicit declaration is authoritative.
        if task.task_type is not None:
            return self._decide(
                task.task_type,
                "explicit_task_type",
                f"task.task_type is {task.task_type.value!r}",
            )

        # 2. An authored tag is a deliberate label, unlike prose.
        for tag in task.tags:
            matched = _TAG_TASK_TYPES.get(tag.strip().lower())
            if matched is not None:
                return self._decide(
                    matched, "tag_match", f"tag {tag!r} maps to {matched.value!r}"
                )

        # 3. Failure evidence outranks prose: you cannot repair nothing, and
        #    code that arrives with a recorded failure is a repair job.
        has_failure = bool(
            (failure_output and failure_output.strip())
            or (failing_test and failing_test.strip())
        )
        has_source = bool(source_code and source_code.strip())
        if has_source and has_failure:
            return self._decide(
                TaskType.DEBUGGING,
                "failure_evidence",
                "source code was supplied together with failure evidence",
            )

        # 4. Prose signals, most specific pattern first.
        haystack = f"{task.title}\n{task.description}"
        if _TEST_SIGNALS.search(haystack):
            return self._decide(
                TaskType.TEST_GENERATION,
                "text_signal_tests",
                "task text asks for tests to be written",
            )
        if _DEBUG_SIGNALS.search(haystack):
            # Prose about a bug without any code is still a repair request only
            # if something is there to repair; otherwise it is a fresh build.
            if has_source or has_failure:
                return self._decide(
                    TaskType.DEBUGGING,
                    "text_signal_debug",
                    "task text describes a failure and material was supplied",
                )
            return self._decide(
                TaskType.CODE_GENERATION,
                "debug_text_without_material",
                "task text mentions a failure but no code or failure output was supplied",
            )

        # 5. Fall back to the default.
        return self._decide(
            self.default_task_type,
            "default",
            "no explicit type, tag, evidence, or text signal matched",
        )

    def _decide(self, task_type: TaskType, rule: str, reason: str) -> RoutingDecision:
        return RoutingDecision(
            role=role_for_task_type(task_type),
            task_type=task_type,
            rule=rule,
            reason=reason,
        )
