"""Specialised software-development agents (Milestone 3).

The fixed multi-agent architecture the retrieval-scope study holds constant:
a deterministic router selects a role, and the agent for that role answers
through the provider-agnostic LLM gateway.

Implemented here: :class:`CodeGeneratorAgent` and :class:`DebuggerAgent`.
:attr:`~devagent.schemas.AgentRole.TEST_GENERATOR` exists in the contract but
has no implementation yet.

Nothing in this package imports a vendor SDK or names a provider. Nothing here
implements memory, retrieval, code execution, or evaluation -- ``context`` is an
inert input that a later milestone populates.
"""

from __future__ import annotations

from devagent.agents.base import CONTEXT_FOOTER, CONTEXT_HEADER, BaseAgent
from devagent.agents.code_generator import CodeGeneratorAgent
from devagent.agents.debugger import DebuggerAgent
from devagent.agents.extraction import (
    CodeBlock,
    ExtractedCode,
    ExtractionStrategy,
    extract_code,
    extract_code_blocks,
)
from devagent.agents.prompts import (
    CODE_GENERATOR_SYSTEM_V1,
    DEBUGGER_SYSTEM_V1,
    PROMPT_REGISTRY,
    PromptNotFoundError,
    PromptTemplate,
    available_prompts,
    get_prompt,
)
from devagent.agents.registry import (
    AGENT_REGISTRY,
    AgentNotAvailableError,
    available_roles,
    build_agent,
    get_agent_class,
    register_agent,
)
from devagent.agents.router import (
    ROLE_TO_TASK_TYPE,
    TASK_TYPE_TO_ROLE,
    Router,
    RoutingDecision,
    UnknownTaskTypeError,
    role_for_task_type,
)

__all__ = [
    # agents
    "BaseAgent",
    "CodeGeneratorAgent",
    "DebuggerAgent",
    "CONTEXT_HEADER",
    "CONTEXT_FOOTER",
    # routing
    "Router",
    "RoutingDecision",
    "UnknownTaskTypeError",
    "role_for_task_type",
    "TASK_TYPE_TO_ROLE",
    "ROLE_TO_TASK_TYPE",
    # registry
    "AGENT_REGISTRY",
    "AgentNotAvailableError",
    "available_roles",
    "build_agent",
    "get_agent_class",
    "register_agent",
    # prompts
    "PromptTemplate",
    "PROMPT_REGISTRY",
    "PromptNotFoundError",
    "available_prompts",
    "get_prompt",
    "CODE_GENERATOR_SYSTEM_V1",
    "DEBUGGER_SYSTEM_V1",
    # extraction
    "extract_code",
    "extract_code_blocks",
    "ExtractedCode",
    "ExtractionStrategy",
    "CodeBlock",
]
