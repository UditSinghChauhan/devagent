"""The code-generation agent.

Given a task specification, produce a candidate solution. That is the whole
responsibility: this agent does not evaluate what it wrote, does not run it, and
does not call a sandbox. Those belong to a later milestone, and keeping them out
is what makes a generation result attributable to generation alone.
"""

from __future__ import annotations

from typing import Optional

from devagent.agents.base import BaseAgent
from devagent.agents.prompts import CODE_GENERATOR_SYSTEM_V1
from devagent.schemas import AgentRequest, AgentRole, TaskType

__all__ = ["CodeGeneratorAgent"]


class CodeGeneratorAgent(BaseAgent):
    """Produces a candidate solution for a programming task."""

    role = AgentRole.CODE_GENERATOR
    task_type = TaskType.CODE_GENERATION
    prompt_id = CODE_GENERATOR_SYSTEM_V1.prompt_id

    def build_user_prompt(self, request: AgentRequest) -> str:
        """Render the task as a specification for the model.

        Sections are fixed and labelled: the same task always produces the same
        prompt, which is what makes the response cache meaningful and two
        experimental conditions comparable.
        """
        task = request.task
        sections = [
            f"Language: {task.language}",
            f"Task: {task.title}",
        ]
        if task.description.strip():
            sections.append(f"Specification:\n{task.description.strip()}")
        if task.tags:
            sections.append(f"Tags: {', '.join(task.tags)}")
        if request.source_code and request.source_code.strip():
            # Generation can legitimately be handed existing code to extend.
            sections.append(
                "Existing code to build on:\n"
                f"```{task.language}\n{request.source_code.strip()}\n```"
            )
        sections.append(
            f"Write the {task.language} solution now. "
            "Reply with exactly one fenced code block and no other text."
        )
        return "\n\n".join(sections)
