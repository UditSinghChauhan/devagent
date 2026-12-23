"""P's role tools: B1's tools (v2) per role, plus the handoff tools the harness checks.

| Role | B1 tools | Its own tools |
|---|---|---|
| Code Explainer | view, view_symbol, search, run | localise, handoff(spans, summary) |
| Test Generator | view, view_symbol, search, run, edit*, create* | handoff(path) |
| Test Reviewer (p-v3) | none | review(verdict, reason, revised_test) |
| Code Generator | view, view_symbol, search, run, edit, create | done, abstain |
| Debugger | view, view_symbol, search, run, edit, create | done |

\\* test files only (the patch rule's test paths). The Documentation Writer has
no tools. Every handoff is checked by the harness before it is accepted; a
refused handoff is a tool error the role sees, and the role goes on.

**p-v2 narrowing** (owner, 18 Dec 2026). When a third of a role's calls or
fewer are left, its tools narrow to ``view_symbol``, ``edit`` and ``create``
(those the role has) plus its finishing tool: ``handoff`` for the Explainer and
the Test Generator, ``done`` for the Code Generator and the Debugger (so the
Code Generator cannot ``abstain`` then). See :func:`narrowed_tools`.

**p-v3 test review** (plan revision 5, section 6). The reviewer sees the issue and
the test only, and has one tool, ``review``. Under p-v3 a test is handed over only
if it is valid (:func:`~.gate.base_failure_valid`).
"""

from __future__ import annotations

import re
import shlex
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from pydantic import Field, ValidationError, model_validator

from devagent.schemas import ToolSpec
from devagent.swe.localise import Span, localise, render_spans
from devagent.swe.patch import is_test_path
from devagent.swe.pipeline.gate import (
    PYTEST,
    REPRO_TIMEOUT_S,
    base_failure_valid,
    repro_failure_accepted,
    run_pytest,
    split_report,
    tail,
)
from devagent.swe.pipeline.state import HandoffSpanItem, ReproTest, SpanHandoff
from devagent.swe.sandbox import ExecResult
from devagent.swe.tools import (
    OUTPUT_LIMIT_CHARS,
    ToolBox,
    ToolCallRecord,
    ToolOutcome,
    _Args,
    _ToolError,
    parameters_schema,
    truncate,
)

__all__ = [
    "HANDOFF_MAX_LINES",
    "HANDOFF_MAX_SPANS",
    "HANDOFF_SPAN_MAX_LINES",
    "NARROWED_TOOLS",
    "ROLE_TOOLS",
    "ReviewArgs",
    "RoleOutcome",
    "RoleTools",
    "check_base_failure",
    "is_narrowed",
    "narrowed_tools",
    "parse_span_lines",
    "render_handoff_spans",
]

_READ = ("view", "view_symbol", "search", "run")
ROLE_TOOLS: dict[str, tuple[str, ...]] = {
    "explainer": _READ + ("localise", "handoff"),
    "testgen": _READ + ("edit", "create", "handoff"),
    "test_review": ("review",),
    "codegen": _READ + ("edit", "create", "done", "abstain"),
    "debugger": _READ + ("edit", "create", "done"),
    "docwriter": (),
}

#: p-v2: the tools left when a third of the role's calls or fewer remain, plus
#: the role's finishing tool (:data:`_FINISH`).
NARROWED_TOOLS = ("view_symbol", "edit", "create")
_FINISH = {
    "explainer": "handoff", "testgen": "handoff", "test_review": "review", "codegen": "done",
    "debugger": "done",
}  # fmt: skip


def is_narrowed(left: int, budget: int) -> bool:
    """p-v2: whether a turn with ``left`` of ``budget`` calls remaining gets the narrowed tools."""
    return 3 * left <= budget


def narrowed_tools(role: str) -> tuple[str, ...]:
    """The role's narrowed tools, in its tool order."""
    keep = set(NARROWED_TOOLS) | {_FINISH[role]}
    return tuple(name for name in ROLE_TOOLS[role] if name in keep)


HANDOFF_MAX_SPANS = 8
HANDOFF_SPAN_MAX_LINES = 100
HANDOFF_MAX_LINES = 400
_SPAN_LINE = re.compile(r"^\s*(?:[-*•]\s*)?`?([^\s:`]+):(\d+)-(\d+)`?\s*$")


class LocaliseArgs(_Args):
    pass


class SpanHandoffArgs(_Args):
    spans: str = Field(
        min_length=1,
        description="The code spans that have to change or explain the issue, one "
        "`path:start-end` per line (1-based, inclusive).",
    )
    summary: str = Field(
        min_length=1, description="What has to change and why, for the next engineer."
    )


class TestHandoffArgs(_Args):
    __test__ = False  # not a pytest class
    path: str = Field(description="The reproduction test file, relative to the repository root.")


class ReviewArgs(_Args):
    verdict: str = Field(
        pattern="^(keep|revise|reject)$",
        description="`keep`, `revise` (give the full new test in `revised_test`) or `reject`.",
    )
    reason: str = Field(min_length=1, description="Why, in one or two sentences.")
    revised_test: str = Field(
        default="", description="Only with `revise`: the complete new content of the test file."
    )

    @model_validator(mode="after")
    def _revision_has_a_test(self) -> "ReviewArgs":
        if self.verdict == "revise" and not self.revised_test.strip():
            raise ValueError("`revise` needs the full new test in `revised_test`")
        return self


class DoneArgs(_Args):
    pass


class AbstainArgs(_Args):
    reason: str = Field(min_length=1, description="Why you are not submitting a fix.")


_OWN: dict[str, dict[str, tuple[type[_Args], str]]] = {
    "explainer": {
        "localise": (
            LocaliseArgs,
            "Rank the repository's functions and classes against the PR description "
            "(BM25 with exact identifier matches) and show the best matches with their code.",
        ),
        "handoff": (SpanHandoffArgs, "Finish your step: hand the code spans and a summary over."),
    },
    "testgen": {
        "handoff": (
            TestHandoffArgs,
            "Finish your step: hand the reproduction test over. The harness runs it; it must "
            "fail on the current code.",
        ),
    },
    "test_review": {
        "review": (ReviewArgs, "Finish your step: give your verdict on the test."),
    },
    "codegen": {
        "done": (DoneArgs, "Finish: your changes are collected and checked."),
        "abstain": (AbstainArgs, "Finish without submitting a fix, and say why."),
    },
    "debugger": {"done": (DoneArgs, "Finish: your changes are collected and checked again.")},
}


@dataclass(frozen=True)
class RoleOutcome:
    response: dict[str, Any]
    record: ToolCallRecord
    #: "handoff", "review", "done" or "abstain" when the call ends the role's step.
    terminal: Optional[str] = None
    spans: Optional[SpanHandoff] = None
    repro: Optional[ReproTest] = None
    review: Optional[ReviewArgs] = None
    abstain_reason: Optional[str] = None
    localised: Optional[list[dict[str, Any]]] = None


def parse_span_lines(text: str) -> tuple[list[tuple[str, int, int]], list[str]]:
    """``(spans, problems)`` from the handoff's ``path:start-end`` lines."""
    spans, problems = [], []
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _SPAN_LINE.match(line)
        if not match:
            problems.append(f"not `path:start-end`: {line.strip()[:120]!r}")
            continue
        path, start, end = match[1], int(match[2]), int(match[3])
        if start < 1 or end < start:
            problems.append(f"bad line range: {line.strip()[:120]!r}")
            continue
        spans.append((path, start, end))
    if not spans and not problems:
        problems.append("no spans given")
    if len(spans) > HANDOFF_MAX_SPANS:
        problems.append(f"{len(spans)} spans given; at most {HANDOFF_MAX_SPANS}")
    return spans, problems


def render_handoff_spans(handoff: SpanHandoff) -> str:
    parts = ['<handoff from="Code Explainer">']
    if handoff.forced and handoff.explored is not None:
        found = len(handoff.spans) - handoff.explored
        parts.append(
            "The Code Explainer ran out of calls before handing over. "
            + (
                f"The first {handoff.explored} span(s) are code it viewed, most recent first"
                if handoff.explored
                else "It viewed no code"
            )
            + (
                f"; the other {found} are the localisation tool's best matches for the PR "
                "description."
                if found
                else "."
            )
        )
    elif handoff.forced:
        parts.append(
            "The Code Explainer did not hand over; these are the localisation tool's best "
            "matches for the PR description."
        )
    if handoff.summary:
        parts.append(f"Summary: {handoff.summary}")
    for item in handoff.spans:
        parts.append(f"\n{item.path}:{item.start}-{item.end}\n{item.code}")
    parts.append("</handoff>")
    return "\n".join(parts) + "\n"


def render_test_for_review(repro: ReproTest) -> str:
    """The test alone: no output, no summary, nothing another role found."""
    return f'<test path="{repro.path}">\n{repro.content}\n</test>\n'


def render_repro(repro: Optional[ReproTest], *, required: bool = False) -> str:
    """The test for the Code Generator and the Debugger; ``required`` is p-v3's rule."""
    if repro is None and required:
        return (
            '<handoff from="Test Generator">\nNo valid reproduction test was handed over.\n'
            "</handoff>\n"
        )
    if repro is None:
        return (
            '<handoff from="Test Generator">\nNo reproduction test was handed over; the check '
            "runs related existing tests only.\n</handoff>\n"
        )
    return (
        f'<handoff from="Test Generator">\nReproduction test: {repro.path} (run with '
        f"`{repro.command}`; it fails on the original code)\n{repro.content}\n"
        f"Its output on the original code:\n{repro.base_output}\n</handoff>\n"
    )


def check_base_failure(
    toolbox: ToolBox, path: str, pytest: str, *, strict: bool
) -> tuple[bool, str, ExecResult, str]:
    """Run the test at ``path`` on the current (base) source: ``(accepted, why, result, output)``.

    ``strict`` applies p-v3's validity rule; otherwise p-v1's and p-v2's.
    """
    result = run_pytest(
        toolbox.sandbox, [path], root=toolbox.root, pytest=pytest, timeout=REPRO_TIMEOUT_S,
        report=strict,
    )  # fmt: skip
    if strict:
        accepted, why = base_failure_valid(result)
        return accepted, why, result, tail(split_report(result)[0])
    accepted, why = repro_failure_accepted(result)
    return accepted, why, result, tail(result.stdout + result.stderr)


@dataclass
class RoleTools:
    """One role's tool set over the attempt's :class:`ToolBox`."""

    role: str
    toolbox: ToolBox
    problem_statement: str
    clock: Callable[[], float] = time.monotonic
    pytest: str = PYTEST
    #: p-v2: this turn offers :func:`narrowed_tools` only.
    narrowed: bool = False
    #: p-v3: the reproduction test must be valid (:func:`~.gate.base_failure_valid`).
    strict_test: bool = False
    _specs: list[ToolSpec] = field(default_factory=list, init=False)

    @property
    def names(self) -> tuple[str, ...]:
        """The tools this turn offers, in the role's order."""
        return narrowed_tools(self.role) if self.narrowed else ROLE_TOOLS[self.role]

    def specs(self) -> list[ToolSpec]:
        names = self.names
        base = [n for n in names if n not in _OWN.get(self.role, {})]
        specs = self.toolbox.specs(base) if base else []
        for name in names:
            if name in _OWN.get(self.role, {}):
                model, description = _OWN[self.role][name]
                specs.append(
                    ToolSpec(
                        name=name, description=description, parameters=parameters_schema(model)
                    )
                )
        # The spec order is the role's tool order.
        order = {n: i for i, n in enumerate(names)}
        return sorted(specs, key=lambda s: order[s.name])

    def call(self, name: str, arguments: Optional[dict[str, Any]] = None) -> RoleOutcome:
        arguments = dict(arguments or {})
        if name not in self.names:
            return self._error(
                name, arguments, f"unknown tool {name!r}; available: {', '.join(self.names)}"
            )
        own = _OWN.get(self.role, {}).get(name)
        if own is None:
            if self.role == "testgen" and name in ("edit", "create"):
                path = str(arguments.get("path", ""))
                if not is_test_path(path):
                    return self._error(
                        name, arguments,
                        "the Test Generator creates and edits test files only (under a `tests` "
                        "directory, or named test_*.py, *_test.py or conftest.py)",
                    )  # fmt: skip
            outcome: ToolOutcome = self.toolbox.call(name, arguments)
            return RoleOutcome(outcome.response, outcome.record)
        started = self.clock()
        model = own[0]
        try:
            args = model.model_validate(arguments)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()
            )
            return self._error(
                name, arguments, f"invalid arguments for {name}: {problems}", started
            )
        try:
            if isinstance(args, LocaliseArgs):
                spans, stats = localise(
                    self.toolbox.sandbox, self.problem_statement, root=self.toolbox.root
                )
                text = render_spans(spans, stats)
                return self._ok(
                    name, arguments, text, started, localised=[_span_dict(s) for s in spans]
                )
            if isinstance(args, SpanHandoffArgs):
                handoff = self._span_handoff(args)
                return self._ok(
                    name, arguments, f"Handed over {len(handoff.spans)} span(s).", started,
                    terminal="handoff", spans=handoff,
                )  # fmt: skip
            if isinstance(args, TestHandoffArgs):
                repro = self._test_handoff(args)
                return self._ok(
                    name, arguments, "Handed over: the test fails on the current code.", started,
                    terminal="handoff", repro=repro,
                )  # fmt: skip
            if isinstance(args, ReviewArgs):
                return self._ok(
                    name, arguments, "Review recorded.", started, terminal="review", review=args
                )
            if isinstance(args, DoneArgs):
                return self._ok(name, arguments, "Done.", started, terminal="done")
            if isinstance(args, AbstainArgs):
                return self._ok(
                    name, arguments, "Abstained.", started, terminal="abstain",
                    abstain_reason=args.reason,
                )  # fmt: skip
        except (_ToolError, RuntimeError) as exc:
            return self._error(name, arguments, str(exc), started)
        raise AssertionError(f"no handler for {name}")  # pragma: no cover

    # -- handoffs

    def _span_handoff(self, args: SpanHandoffArgs) -> SpanHandoff:
        spans, problems = parse_span_lines(args.spans)
        items: list[HandoffSpanItem] = []
        used = 0
        for path, start, end in spans if not problems else []:
            shown_end = min(end, start + HANDOFF_SPAN_MAX_LINES - 1)
            if used >= HANDOFF_MAX_LINES:
                problems.append(f"more than {HANDOFF_MAX_LINES} lines in all")
                break
            shown_end = min(shown_end, start + (HANDOFF_MAX_LINES - used) - 1)
            try:
                lines, total, _ = self.toolbox._numbered(self.toolbox._path(path), start, shown_end)
            except _ToolError as exc:
                problems.append(f"{path}: {exc}")
                continue
            if not lines:
                problems.append(f"{path}: line {start} is past the end ({total} lines)")
                continue
            code = "".join(lines)
            if shown_end < end:
                code += f"[... lines {shown_end + 1}-{end} of this span not shown ...]\n"
            used += len(lines)
            items.append(HandoffSpanItem(path=path, start=start, end=end, code=code))
        if problems:
            raise _ToolError("handoff refused: " + "; ".join(problems))
        return SpanHandoff(spans=items, summary=args.summary.strip())

    def _test_handoff(self, args: TestHandoffArgs) -> ReproTest:
        path = args.path.strip()
        if path.startswith("./"):
            path = path[2:]
        if not is_test_path(path):
            raise _ToolError(
                "handoff refused: the reproduction test must be a test file (under a `tests` "
                "directory, or named test_*.py or *_test.py)"
            )
        full = self.toolbox._path(path)
        root = shlex.quote(self.toolbox.root)
        status = self.toolbox.sandbox.exec(
            f"cd {root}\n[ -f {shlex.quote(full)} ] || exit 3\n"
            f"git status --porcelain -- {shlex.quote(path)}",
            timeout=60,
            activate=False,
        )
        if status.exit_code == 3:
            raise _ToolError(f"handoff refused: {path} does not exist")
        if not status.stdout.strip():
            raise _ToolError(
                f"handoff refused: {path} is unchanged from the original repository; hand over "
                "a test you wrote"
            )
        accepted, why, result, output = check_base_failure(
            self.toolbox, path, self.pytest, strict=self.strict_test
        )
        if not accepted:
            raise _ToolError(f"handoff refused: {why}.\n{output}")
        content = self.toolbox.sandbox.exec(
            f"cat {shlex.quote(full)}", timeout=60, activate=False
        ).stdout
        return ReproTest(
            path=path,
            content=content,
            command=f"{self.pytest} {path}",
            base_exit_code=result.exit_code,
            base_output=output,
        )

    # -- records

    def _ok(self, name, arguments, text, started, **extra) -> RoleOutcome:
        visible, cut = truncate(text, OUTPUT_LIMIT_CHARS)
        record = ToolCallRecord(
            tool=name, arguments=arguments, ok=True, exit_code=0, result_chars=len(text),
            truncated=cut, seconds=round(self.clock() - started, 3),
        )  # fmt: skip
        return RoleOutcome({"output": visible}, record, **extra)

    def _error(self, name, arguments, message, started=None) -> RoleOutcome:
        seconds = round(self.clock() - started, 3) if started is not None else 0.0
        record = ToolCallRecord(
            tool=name, arguments=arguments, ok=False, error=message[:2000],
            result_chars=len(message), truncated=False, seconds=seconds,
        )  # fmt: skip
        return RoleOutcome({"error": message[:OUTPUT_LIMIT_CHARS]}, record)


def _span_dict(span: Span) -> dict[str, Any]:
    return {**span.describe(), "code": span.code}
