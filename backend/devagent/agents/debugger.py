"""The debugging agent.

Given failing source code and evidence of the failure, produce a corrected
version. This agent does not execute anything: it never runs the code, never
runs the test, and never calls a sandbox. Execution is a later milestone, and
the separation is deliberate -- a repair produced without running the code is a
clean measurement of what the model inferred from the evidence it was given.
"""

from __future__ import annotations

from devagent.agents.base import BaseAgent
from devagent.agents.prompts import DEBUGGER_SYSTEM_V1
from devagent.schemas import AgentRequest, AgentRole, TaskType

__all__ = ["DebuggerAgent"]


class DebuggerAgent(BaseAgent):
    """Produces a corrected candidate solution for failing code."""

    role = AgentRole.DEBUGGER
    task_type = TaskType.DEBUGGING
    prompt_id = DEBUGGER_SYSTEM_V1.prompt_id

    def build_user_prompt(self, request: AgentRequest) -> str:
        """Render the repair request: the code, the failure, the intent.

        Missing evidence is stated explicitly rather than omitted. A model told
        "no failure output was captured" behaves differently from one shown a
        prompt where the section silently vanished, and the difference should be
        visible in the prompt rather than hidden by a template.
        """
        task = request.task
        sections = [
            f"Language: {task.language}",
            f"Task the code is meant to satisfy: {task.title}",
        ]
        if task.description.strip():
            sections.append(f"Specification:\n{task.description.strip()}")

        if request.source_code and request.source_code.strip():
            sections.append(
                "Source code that fails:\n"
                f"```{task.language}\n{request.source_code.strip()}\n```"
            )
        else:
            sections.append(
                "Source code that fails: (none supplied -- write a correct "
                "implementation from the specification and the failure evidence)"
            )

        if request.failing_test and request.failing_test.strip():
            sections.append(
                "Failing test (do NOT modify it; make the source satisfy it):\n"
                f"```{task.language}\n{request.failing_test.strip()}\n```"
            )

        if request.failure_output and request.failure_output.strip():
            sections.append(
                f"Observed failure:\n```text\n{request.failure_output.strip()}\n```"
            )
        else:
            sections.append(
                "Observed failure: (no failure output was captured -- diagnose "
                "from the code and the specification)"
            )

        sections.append(
            "Diagnose the cause and return the COMPLETE corrected "
            f"{task.language} source. Reply with exactly one fenced code block "
            "and no other text."
        )
        return "\n\n".join(sections)
