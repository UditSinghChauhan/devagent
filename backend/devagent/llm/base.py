"""The provider abstraction every LLM adapter implements.

Agent code (Milestone 3 onwards) depends on this interface and on the shared
:class:`~devagent.schemas.LLMRequest` / :class:`~devagent.schemas.LLMResponse`
contracts -- never on a vendor SDK. Swapping providers is then a configuration
change, not a code change.

The abstraction deliberately does **not** hide model identity: provider,
model name and model snapshot travel on both the request and the response, so
an experiment can always state which model produced a result.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from devagent.schemas import LLMRequest, LLMResponse

__all__ = ["ProviderCapabilities", "LLMProvider"]


@dataclass(frozen=True)
class ProviderCapabilities:
    """What an adapter (and the specific model it targets) supports.

    ``supports_temperature`` exists because it is not universal: several
    current models reject sampling parameters outright. The gateway records
    whether the requested temperature was actually applied, so a run cannot
    claim a temperature the model never used.
    """

    supports_temperature: bool = True
    supports_system_prompt: bool = True
    supports_stop_sequences: bool = True
    reports_token_usage: bool = True
    #: Function calling and multi-turn ``history`` with replayed model turns.
    supports_tools: bool = False


@runtime_checkable
class LLMProvider(Protocol):
    """A synchronous text-completion provider.

    Implementations must:

    * raise a :class:`~devagent.llm.errors.LLMError` subclass on failure -- the
      gateway's retry and fallback decisions read ``retryable`` and
      ``allows_fallback`` off that exception;
    * never retry internally (the gateway owns retry policy, so that attempts
      are counted and logged in one place);
    * never fabricate token usage that the provider did not report.

    An adapter may set ``response.metadata["provider_advisory"]`` to a short
    string to surface a non-fatal note about the call -- for example, that a
    requested parameter is outside the vendor's recommended range. The gateway
    logs it and stores it on the call record. It is advice, never a mutation:
    an adapter must not alter a caller's parameters to satisfy its own advice.
    """

    @property
    def name(self) -> str:
        """Provider identifier, matching the configured provider name."""
        ...

    def capabilities(self, model_name: str) -> ProviderCapabilities:
        """Describe what this provider supports for ``model_name``."""
        ...

    def complete(self, request: LLMRequest) -> LLMResponse:
        """Perform one model call. One attempt only -- no internal retries."""
        ...
