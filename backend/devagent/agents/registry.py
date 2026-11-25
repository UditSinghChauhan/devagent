"""Agent registry: role -> agent implementation.

Kept separate from the router so that routing stays pure logic with no
dependency on a gateway, and so that "which roles exist" (a contract, fixed
since Milestone 1) stays distinct from "which roles are implemented" (a fact
about the current milestone).

Asking for an unimplemented role raises :class:`AgentNotAvailableError` naming
the milestone that will provide it, rather than silently substituting a
different agent -- a substitution would corrupt an experiment's role labels.
"""

from __future__ import annotations

from typing import Optional, Type

from devagent.agents.base import BaseAgent
from devagent.agents.code_generator import CodeGeneratorAgent
from devagent.agents.debugger import DebuggerAgent
from devagent.llm.gateway import LLMGateway
from devagent.schemas import AgentRole

__all__ = [
    "AgentNotAvailableError",
    "AGENT_REGISTRY",
    "available_roles",
    "register_agent",
    "build_agent",
    "get_agent_class",
]


class AgentNotAvailableError(NotImplementedError):
    """A role that exists in the contract has no implementation yet."""


#: Roles declared in Milestone 1 but not implemented yet, with where they land.
_PLANNED_ROLES: dict[AgentRole, str] = {
    AgentRole.TEST_GENERATOR: "a later milestone",
}

AGENT_REGISTRY: dict[AgentRole, Type[BaseAgent]] = {
    CodeGeneratorAgent.role: CodeGeneratorAgent,
    DebuggerAgent.role: DebuggerAgent,
}


def register_agent(role: AgentRole, agent_class: Type[BaseAgent]) -> None:
    """Register (or replace) the implementation for ``role``."""
    AGENT_REGISTRY[role] = agent_class


def available_roles() -> tuple[AgentRole, ...]:
    """Roles that have an implementation, in declaration order."""
    return tuple(role for role in AgentRole if role in AGENT_REGISTRY)


def get_agent_class(role: AgentRole) -> Type[BaseAgent]:
    """The class implementing ``role``.

    Raises:
        AgentNotAvailableError: The role is part of the contract but has no
            implementation in this milestone.
    """
    agent_class = AGENT_REGISTRY.get(role)
    if agent_class is None:
        planned = _PLANNED_ROLES.get(role)
        detail = f" It is planned for {planned}." if planned else ""
        implemented = ", ".join(r.value for r in available_roles())
        raise AgentNotAvailableError(
            f"No agent is implemented for role {role.value!r}.{detail} "
            f"Implemented roles: {implemented}."
        )
    return agent_class


def build_agent(
    role: AgentRole,
    gateway: LLMGateway,
    *,
    prompt_version: Optional[str] = None,
    **kwargs,
) -> BaseAgent:
    """Construct the agent for ``role``, bound to ``gateway``."""
    return get_agent_class(role)(gateway, prompt_version=prompt_version, **kwargs)
