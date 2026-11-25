"""Where retrieval meets an agent -- outside the agent.

The rule this module exists to enforce: an agent receives memory and never
fetches it. Agents do not query the store, do not embed anything, do not choose
a scope and do not decide what is relevant. They are handed a
``memory_context`` and render it verbatim.

That separation is what makes the ablation possible at all. S0 is not a
different agent or a different code path; it is this pipeline returning
``None``, and the same ``agent.run(task, memory_context=...)`` call proceeding
exactly as before.

The context is also routed through the Milestone 4 leakage choke point on its
way in, so a retrieved episode that somehow carried evaluator material is
stopped at the same place a hand-written prompt would be.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from devagent.evaluation.leakage import build_agent_request
from devagent.memory.context import build_memory_context
from devagent.memory.retrieval import MemoryRetriever, build_query
from devagent.schemas import (
    AgentRequest,
    AgentRole,
    EpisodeSplit,
    EvaluationTask,
    MemoryConfig,
    RetrievalResult,
    RetrievalScope,
)

__all__ = ["MemoryContextBundle", "MemoryPipeline"]


@dataclass(frozen=True)
class MemoryContextBundle:
    """What one retrieval produced: the injectable context and its record.

    ``context`` is ``None`` under S0 and a list otherwise -- possibly empty,
    when retrieval ran and abstained. ``retrieval`` is always present, because
    "no retrieval was performed" is itself a fact worth recording.
    """

    context: Optional[list[str]]
    retrieval: RetrievalResult

    @property
    def scope(self) -> RetrievalScope:
        return self.retrieval.scope

    @property
    def injected(self) -> int:
        return len(self.context or [])


class MemoryPipeline:
    """Builds ``memory_context`` for an agent call. Never calls an agent.

    Args:
        retriever: The single retriever, holding the one store and the one
            embedding model shared by every condition.
        config: The resolved configuration. ``scope`` is the default condition;
            :meth:`context_for` takes a per-call override so the same pipeline
            can serve S0, S1 and S2 against an identical corpus.
    """

    def __init__(self, retriever: MemoryRetriever, config: Optional[MemoryConfig] = None) -> None:
        self.retriever = retriever
        self.config = config or retriever.config

    def context_for(
        self,
        task: EvaluationTask,
        *,
        role: AgentRole,
        scope: Optional[RetrievalScope] = None,
        error_class: Optional[str] = None,
        split: Optional[EpisodeSplit] = EpisodeSplit.WARMUP,
        exclude_self: bool = True,
    ) -> MemoryContextBundle:
        """Retrieve for ``task`` and render the result into injectable context.

        The query is built from public material only. ``exclude_self`` keeps an
        item from retrieving an episode about itself even if one was indexed by
        mistake -- belt as well as the braces in
        :class:`~devagent.memory.corpus.MemoryCorpus`.
        """
        active_scope = scope or self.config.scope
        query = build_query(
            role=role,
            task_type=task.task_type,
            title=task.public.title,
            statement=task.public.problem_statement,
            language=task.public.language,
            error_class=error_class,
        )
        result = self.retriever.retrieve(
            query,
            role=role,
            scope=active_scope,
            task_id=task.task_id,
            task_family_id=task.task_family_id,
            split=split,
            exclude_task_ids=(task.task_id,) if exclude_self else (),
        )
        context = build_memory_context(result, self.config)
        return MemoryContextBundle(context=context, retrieval=result)

    def build_request(
        self,
        task: EvaluationTask,
        *,
        role: AgentRole,
        run_id: str,
        scope: Optional[RetrievalScope] = None,
        instruction: str = "",
        source_code: Optional[str] = None,
        failing_test: Optional[str] = None,
        failure_output: Optional[str] = None,
        error_class: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> tuple[AgentRequest, MemoryContextBundle]:
        """Retrieve, then build the agent request with the retrieved context.

        Goes through :func:`devagent.evaluation.leakage.build_agent_request`,
        which scans the context it is given: retrieved memory enters a prompt
        through the same audited door as everything else, and a leaked answer
        key raises there rather than being sent to a provider.
        """
        bundle = self.context_for(
            task, role=role, scope=scope, error_class=error_class
        )
        request = build_agent_request(
            task,
            role=role,
            run_id=run_id,
            instruction=instruction,
            context=bundle.context or (),
            source_code=source_code,
            failing_test=failing_test,
            failure_output=failure_output,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return request, bundle
