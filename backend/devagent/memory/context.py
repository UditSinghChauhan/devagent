"""Turning a retrieval into the ``memory_context`` an agent receives.

The formatting is part of the fixed policy: the same layout, the same order and
the same character budget under every scope. If S2 rendered its episodes any
differently from S1, a measured difference could be the formatting rather than
the eligibility rule.

Two absences are load-bearing:

* **S0 gets ``None``.** Not an empty list with a special code path -- the same
  pipeline, with nothing to inject. ``BaseAgent.render_context`` renders empty
  context to an empty string, so the S0 prompt is byte-identical to a prompt
  built before memory existed.
* **No stored source code.** An entry describes what happened, not what the
  answer was; see :mod:`devagent.memory.episodes`.
"""

from __future__ import annotations

from typing import Optional

from devagent.schemas import MemoryConfig, RetrievalMatch, RetrievalResult

__all__ = ["format_match", "build_memory_context", "MEMORY_CONTEXT_VERSION"]

#: Bumped when the entry layout changes. Recorded alongside a run, because a
#: prompt's contents changed even though no prompt template did.
MEMORY_CONTEXT_VERSION = "memctx-v1"


def format_match(match: RetrievalMatch, *, max_chars: int) -> str:
    """One retrieved episode, as the agent sees it.

    The role and the similarity are shown. The model is being told where the
    material came from and how confident the match was, which is the honest
    framing for reference material -- and it keeps a reader of a stored prompt
    able to see exactly what memory contributed.
    """
    episode = match.episode
    header = (
        f"Past {match.role.value if match.role else 'agent'} episode "
        f"(similarity {match.score:.2f}, "
        f"{'succeeded' if match.success else 'did not succeed'})"
    )
    if episode is None:
        body = match.snippet
    else:
        body = "\n".join(
            [
                f"Task: {episode.input_summary}",
                f"Action: {episode.action_summary}",
                f"Outcome: {episode.outcome_summary}",
                f"Failure class: {episode.error_class or 'none'}",
            ]
        )
    entry = f"{header}\n{body}".strip()
    if max_chars and len(entry) > max_chars:
        entry = entry[: max_chars - 1].rstrip() + "…"
    return entry


def build_memory_context(
    result: RetrievalResult, config: MemoryConfig
) -> Optional[list[str]]:
    """The ``memory_context`` for one retrieval, or ``None`` under S0.

    Returns ``None`` only when no retrieval was performed. An empty list means
    retrieval ran and abstained -- a different fact about the run, even though
    both produce the same prompt.
    """
    if not result.scope.retrieves:
        return None
    limit = config.max_context_entries or len(result.matches)
    return [
        format_match(match, max_chars=config.max_episode_chars)
        for match in result.matches[:limit]
    ]
