"""P's state: the attempt, its roles, and the typed handoffs between them.

One :class:`PState` per attempt, as :class:`~devagent.swe.baseline.AttemptState`
is for B1: it is the checkpoint, the LangGraph state and the run record's
source. ``calls`` and ``tools`` are global and ordered, as B1's are, so caps
and metrics read the same fields; ``call_roles`` and ``tool_call_index`` say
which role made each call and which call ran each tool.

Context isolation: each role's conversation lives in its own :class:`RoleRun`
and is never sent to another role. A role sees only the task prompt and the
typed handoffs (:class:`SpanHandoff`, :class:`ReproTest`, :class:`GateResult`),
rendered by the harness.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from devagent.schemas import ConversationTurn, ThinkingLevel
from devagent.swe.baseline import TEMPERATURE_SETTING, Caps, ModelCall, ProviderEvent
from devagent.swe.patch import PATCH_RULE_VERSION
from devagent.swe.tools import TOOLS_VERSION, ToolCallRecord

__all__ = [
    "P_BUDGETS",
    "P_CONDITION",
    "P_GRAPH_VERSION",
    "P_GRAPH_VERSIONS",
    "ROLES",
    "GateResult",
    "PState",
    "ReproTest",
    "RoleBudgets",
    "RoleRun",
    "SpanHandoff",
    "Stage",
    "TestReview",
    "TestVersion",
]

P_CONDITION = "P"
ROLES = ("explainer", "testgen", "test_review", "codegen", "debugger", "docwriter")
#: P's versions: p-v1 ran the W3 P probe and smoke (and still replays them);
#: p-v2 adds the call display, the tool narrowing, the Explainer's explored spans
#: and new budgets (DECISIONS, 2026-12-18, "P v2"); p-v3 submits only with a valid,
#: once-reviewed reproduction test (plan revision 5, section 6).
P_GRAPH_VERSIONS = ("p-v1", "p-v2", "p-v3")
P_GRAPH_VERSION = "p-v3"

#: p-v3's ``abstain_reason`` when no valid reproduction test exists.
NO_VALID_TEST = "no_valid_reproduction_test"

Stage = Literal[
    "explainer", "testgen", "test_review", "codegen", "verify", "debugger", "docwriter", "done",
]  # fmt: skip
Status = Literal[
    "running", "submitted", "abstained", "budget_exhausted", "quota_paused", "infrastructure",
    "error",
]  # fmt: skip


class RoleBudgets(BaseModel):
    """Model calls per role, inside the attempt's call cap (DECISIONS, 2026-12-18).

    The defaults are p-v2's; :data:`P_BUDGETS` has each version's.
    """

    explainer: int = 12
    testgen: int = 8
    #: p-v3 only; 0 means the version has no test review.
    test_review: int = 0
    codegen: int = 22
    debugger_rounds: int = 3
    debugger: int = 5
    docwriter: int = 1

    @property
    def total(self) -> int:
        return (
            self.explainer + self.testgen + self.test_review + self.codegen
            + self.debugger_rounds * self.debugger + self.docwriter
        )  # fmt: skip

    def of(self, role: str) -> int:
        return int(getattr(self, role))


P_BUDGETS: dict[str, RoleBudgets] = {
    "p-v1": RoleBudgets(explainer=10, testgen=10, codegen=18, debugger_rounds=3, debugger=6),
    "p-v2": RoleBudgets(),
    "p-v3": RoleBudgets(
        explainer=10, testgen=14, test_review=3, codegen=20, debugger_rounds=3, debugger=4
    ),
}


class HandoffSpanItem(BaseModel):
    path: str
    start: int
    end: int
    #: Numbered lines, filled by the harness from the repository.
    code: str = ""


class SpanHandoff(BaseModel):
    """Code Explainer → every later role: code spans, not file names."""

    spans: list[HandoffSpanItem] = Field(default_factory=list)
    summary: str = ""
    #: True when the Explainer ran out of calls and the harness handed over
    #: the localisation tool's top spans instead.
    forced: bool = False
    #: p-v2, forced handoffs only: how many of ``spans`` (the first ones) are
    #: code the Explainer viewed; the rest are the localisation tool's. ``None``
    #: under p-v1, and left out of records then.
    explored: Optional[int] = None


class ReproTest(BaseModel):
    """Test Generator → Code Generator, Debugger and the gate."""

    path: str
    content: str
    command: str
    base_exit_code: int
    base_output: str


class TestVersion(BaseModel):
    """One version of the reproduction test, with its run on the base commit (p-v3)."""

    __test__ = False  # not a pytest class
    content: str
    sha256: str
    base_exit_code: Optional[int] = None
    base_output: str = ""


class TestReview(BaseModel):
    """p-v3's one review of the reproduction test, made before any patch exists."""

    __test__ = False
    #: ``None``: the reviewer ran out of calls.
    verdict: Optional[Literal["keep", "revise", "reject"]] = None
    reason: str = ""
    outcome: Literal["kept", "revised", "revision_invalid", "rejected", "out_of_calls"]
    #: Why the revised test is not valid (``revision_invalid``).
    problem: Optional[str] = None
    path: str
    original: TestVersion
    revised: Optional[TestVersion] = None
    calls: int


class GateResult(BaseModel):
    """One run of the gate on the current working tree."""

    after: str  # "codegen" or "debugger-<n>"
    passed: bool
    repro_exit_code: Optional[int] = None
    repro_output: str = ""
    related_files: list[str] = Field(default_factory=list)
    regressions: list[str] = Field(default_factory=list)
    related_timed_out: bool = False
    reason: str = ""


class RoleRun(BaseModel):
    """One role's own conversation (a fresh context)."""

    role: str
    round: int = 0
    budget: int
    #: The handoffs the role received, rendered once when it starts (part of its prompt).
    handoff_text: str = ""
    history: list[ConversationTurn] = Field(default_factory=list)
    calls: int = 0
    no_tool_turns: int = 0
    status: Literal["running", "handed_off", "out_of_calls", "abstained"] = "running"
    #: Source files the harness reverted after a role that may not change them.
    reverted: list[str] = Field(default_factory=list)


class PState(BaseModel):
    """Everything about one P attempt; the checkpoint and the run record's source."""

    condition: str = P_CONDITION
    instance_id: str
    base_commit: str
    model_name: str
    #: One of :data:`P_GRAPH_VERSIONS`; a state from before versions is p-v1.
    graph_version: str = "p-v1"
    #: Fingerprints of the task prompt and of every role prompt.
    prompt: dict[str, Any]
    no_tool_prompt: dict[str, Any]
    caps: Caps
    budgets: RoleBudgets = Field(default_factory=RoleBudgets)
    patch_rule: str = PATCH_RULE_VERSION
    tools_version: str = TOOLS_VERSION
    temperature: str = TEMPERATURE_SETTING
    thinking_level: Optional[ThinkingLevel] = None
    max_output_tokens: Optional[int] = None
    status: Status = "running"
    cap_hit: Optional[Literal["calls", "tokens", "wall_time"]] = None
    infrastructure_reason: Optional[str] = None
    limiter_wait_s: float = 0.0
    #: Failed requests and the retry waits after them, also excluded from ``elapsed_s``.
    provider_failure_s: float = 0.0
    #: The original durations of calls the cache answered, included in ``elapsed_s``.
    cached_call_s: float = 0.0
    elapsed_s: float = 0.0

    stage: Stage = "explainer"
    current: Optional[RoleRun] = None
    finished_roles: list[RoleRun] = Field(default_factory=list)

    calls: list[ModelCall] = Field(default_factory=list)
    call_roles: list[str] = Field(default_factory=list)
    tools: list[ToolCallRecord] = Field(default_factory=list)
    tool_call_index: list[int] = Field(default_factory=list)
    provider_events: list[ProviderEvent] = Field(default_factory=list)
    no_tool_turns: int = 0

    preexisting: list[str] = Field(default_factory=list)
    snapshot: str = ""
    resumes: int = 0

    spans: Optional[SpanHandoff] = None
    #: The localisation tool's last result in this attempt (for a forced handoff).
    localised: Optional[list[dict[str, Any]]] = None
    repro: Optional[ReproTest] = None
    #: p-v3: ``None`` until the review ends, or when there was no test to review.
    test_review: Optional[TestReview] = None
    #: Related-test outcomes on the base commit, per test file: {file: {test id: status}}.
    related_base: dict[str, dict[str, str]] = Field(default_factory=dict)
    gate_runs: list[GateResult] = Field(default_factory=list)
    debug_rounds: int = 0

    #: P-pre: the Code Generator's first patch declared done (graded separately), or,
    #: with ``declared`` false, its diff when it ran out of calls. p-v3 also keeps the
    #: diff when it abstained (``codegen_abstained``) or a cap ended the attempt first.
    pre_patch: Optional[str] = None
    pre_patch_info: Optional[dict[str, Any]] = None
    patch: Optional[str] = None
    patch_info: Optional[dict[str, Any]] = None
    doc_summary: Optional[str] = None
    abstain_reason: Optional[str] = None
    error: Optional[str] = None
    quota_limit: Optional[str] = None
    quota_resets_at: Optional[str] = None

    @model_validator(mode="after")
    def _budgets_fit(self) -> "PState":
        if self.budgets.total > self.caps.calls:
            raise ValueError(
                f"role budgets ({self.budgets.total} calls) exceed the call cap ({self.caps.calls})"
            )
        return self

    @property
    def tokens_used(self) -> int:
        return sum((c.input_tokens or 0) + (c.output_tokens or 0) for c in self.calls)

    @property
    def finished(self) -> bool:
        return self.status in ("submitted", "abstained", "budget_exhausted")

    def cap_reached(self) -> Optional[Literal["calls", "tokens", "wall_time"]]:
        if len(self.calls) >= self.caps.calls:
            return "calls"
        if self.tokens_used >= self.caps.tokens:
            return "tokens"
        if self.elapsed_s >= self.caps.wall_time_s:
            return "wall_time"
        return None

    def role_usage(self) -> dict[str, dict[str, int]]:
        """Calls and tokens per role (the Debugger's rounds summed)."""
        usage: dict[str, dict[str, int]] = {}
        for call, role in zip(self.calls, self.call_roles):
            row = usage.setdefault(role, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
            row["calls"] += 1
            row["input_tokens"] += call.input_tokens or 0
            row["output_tokens"] += call.output_tokens or 0
        return usage
