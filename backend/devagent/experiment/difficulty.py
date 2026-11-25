"""Objective difficulty criteria, fixed before any task is written.

Pilot-01 hit a ceiling: every held-out item succeeded under every condition, so
the run measured the apparatus rather than the effect of retrieval scope. The
obvious fix -- keep the items the model got wrong -- is the one thing that
cannot be done, because selecting tasks on observed outcomes turns a controlled
comparison into a search for a difference.

So difficulty is defined *structurally*, by properties of the task itself, and
checked by this module before a single model call is made. The criteria are
deterministic functions of the reference implementation and its test suite.
Nothing here consults, imports, or is informed by any model result.

**Code generation.** A candidate qualifies only if all six hold:

1. at least two interacting top-level definitions (a helper called by another
   function, or a class with several methods);
2. at least twelve non-blank lines of reference implementation;
3. at least four branch points (``if`` / loop / ``except`` / boolean operator);
4. a non-trivial data structure -- a dict, set, class or nested container;
5. at least four evaluator-only cases, including at least one boundary case and
   at least one that requires raising on invalid input;
6. the reference implementation passes its own suite.

**Debugging.** The seed program must satisfy the same six, and the injected
fault must additionally be *observable*, *deterministic* and *partial*: the
visible suite fails on it, the full suite fails on it, and at least one test
still passes, so the repair is a localisation problem rather than a rewrite.

The last property is checked by executing the tests, not by asking a model.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

__all__ = [
    "DIFFICULTY_PROTOCOL_VERSION",
    "MIN_DEFINITIONS",
    "MIN_REFERENCE_LINES",
    "MIN_BRANCH_POINTS",
    "MIN_HIDDEN_CASES",
    "CodeShape",
    "DifficultyReport",
    "analyse_source",
    "assess_code_generation",
    "describe_criteria",
]

#: Bumped if a criterion changes. Recorded in the experiment configuration:
#: two pilots screened under different rules are not comparable.
#:
#: v1.1 corrected the data-structure detector, which recognised ``{...}`` and
#: ``{k: v}`` literals but not ``set()`` and ``dict()`` constructor calls -- a
#: gap in the measurement, not a relaxation of the criterion. Made before any
#: model call, like every other decision in this protocol.
DIFFICULTY_PROTOCOL_VERSION = "difficulty-2026-09-08-v1.1"

MIN_DEFINITIONS = 2
MIN_REFERENCE_LINES = 12
MIN_BRANCH_POINTS = 4
MIN_HIDDEN_CASES = 4

#: Nodes that make a program branch. Boolean operators count: they are where
#: off-by-one and precedence faults live.
_BRANCH_NODES = (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.BoolOp, ast.IfExp)


@dataclass(frozen=True)
class CodeShape:
    """Structural facts about a reference implementation. All AST-derived."""

    definitions: int
    functions: tuple[str, ...]
    classes: tuple[str, ...]
    methods: int
    lines: int
    branch_points: int
    max_nesting: int
    uses_dict: bool
    uses_set: bool
    uses_comprehension: bool
    raises: bool
    handles_exceptions: bool
    internal_calls: tuple[str, ...]

    @property
    def has_interaction(self) -> bool:
        """True when one definition in the module calls another, or a class
        groups several methods. This is what "multiple interacting functions"
        means operationally."""
        return bool(self.internal_calls) or self.methods >= 2

    @property
    def has_data_structure(self) -> bool:
        return self.uses_dict or self.uses_set or bool(self.classes)


@dataclass(frozen=True)
class DifficultyReport:
    """Which criteria a candidate met, and whether it qualifies.

    Serialised into the manifest, so a reader can check the screening rather
    than trust it.
    """

    problem_id: str
    kind: str
    shape: Optional[CodeShape]
    criteria: dict[str, bool] = field(default_factory=dict)
    failures: tuple[str, ...] = ()

    @property
    def qualifies(self) -> bool:
        return not self.failures

    def as_metadata(self) -> dict[str, Any]:
        shape = self.shape
        return {
            "protocol": DIFFICULTY_PROTOCOL_VERSION,
            "qualifies": self.qualifies,
            "criteria": dict(self.criteria),
            "failures": list(self.failures),
            "shape": (
                {
                    "definitions": shape.definitions,
                    "functions": list(shape.functions),
                    "classes": list(shape.classes),
                    "methods": shape.methods,
                    "lines": shape.lines,
                    "branch_points": shape.branch_points,
                    "max_nesting": shape.max_nesting,
                    "uses_dict": shape.uses_dict,
                    "uses_set": shape.uses_set,
                    "raises": shape.raises,
                    "handles_exceptions": shape.handles_exceptions,
                    "internal_calls": list(shape.internal_calls),
                }
                if shape
                else None
            ),
        }


def _nesting_depth(node: ast.AST, depth: int = 0) -> int:
    """Deepest nesting of loops and conditionals inside ``node``."""
    best = depth
    for child in ast.iter_child_nodes(node):
        step = 1 if isinstance(child, (ast.If, ast.For, ast.While, ast.Try)) else 0
        best = max(best, _nesting_depth(child, depth + step))
    return best


def _uses_container(tree: ast.AST, literal_nodes: tuple, constructor: str) -> bool:
    """True when the source builds this container, by literal or constructor.

    ``set()`` is a set as much as ``{1, 2}`` is; a detector that sees only the
    literal measures syntax rather than structure.
    """
    for node in ast.walk(tree):
        if isinstance(node, literal_nodes):
            return True
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == constructor
        ):
            return True
    return False


def analyse_source(source: str) -> CodeShape:
    """Structural facts about ``source``. Pure AST inspection, no execution."""
    tree = ast.parse(source)
    functions = tuple(
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    classes = tuple(node.name for node in tree.body if isinstance(node, ast.ClassDef))
    methods = sum(
        1
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        for child in node.body
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    defined = set(functions) | {
        child.name
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        for child in node.body
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    called = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    } | {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    return CodeShape(
        definitions=len(functions) + len(classes),
        functions=functions,
        classes=classes,
        methods=methods,
        lines=sum(1 for line in source.splitlines() if line.strip()),
        branch_points=sum(1 for node in ast.walk(tree) if isinstance(node, _BRANCH_NODES)),
        max_nesting=_nesting_depth(tree),
        uses_dict=_uses_container(tree, (ast.Dict, ast.DictComp), "dict"),
        uses_set=_uses_container(tree, (ast.Set, ast.SetComp), "set"),
        uses_comprehension=any(
            isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
            for node in ast.walk(tree)
        ),
        raises=any(isinstance(node, ast.Raise) for node in ast.walk(tree)),
        handles_exceptions=any(
            isinstance(node, ast.Try) for node in ast.walk(tree)
        ),
        internal_calls=tuple(sorted(defined & called)),
    )


def assess_code_generation(
    *,
    problem_id: str,
    kind: str,
    reference: str,
    hidden_cases: Sequence[Any],
    boundary_cases: int,
    error_cases: int,
) -> DifficultyReport:
    """Screen one candidate against the six structural criteria.

    Args:
        boundary_cases: Evaluator-only cases the author marked as boundary
            conditions (empty input, first/last element, exact limit).
        error_cases: Evaluator-only cases that require raising on invalid input.
    """
    shape = analyse_source(reference)
    criteria = {
        "interacting_definitions": shape.definitions >= MIN_DEFINITIONS
        and shape.has_interaction,
        "substantial_implementation": shape.lines >= MIN_REFERENCE_LINES,
        "branching": shape.branch_points >= MIN_BRANCH_POINTS,
        "data_structure": shape.has_data_structure,
        "evaluator_cases": len(hidden_cases) >= MIN_HIDDEN_CASES
        and boundary_cases >= 1
        and error_cases >= 1,
        "validates_input": shape.raises or shape.handles_exceptions,
    }
    failures = tuple(name for name, met in criteria.items() if not met)
    return DifficultyReport(
        problem_id=problem_id, kind=kind, shape=shape, criteria=criteria, failures=failures
    )


def describe_criteria() -> dict[str, Any]:
    """The protocol as data, for the experiment manifest."""
    return {
        "protocol": DIFFICULTY_PROTOCOL_VERSION,
        "outcome_blind": True,
        "code_generation": {
            "interacting_definitions": (
                f">= {MIN_DEFINITIONS} top-level definitions, with one calling "
                "another or a class of >= 2 methods"
            ),
            "substantial_implementation": f">= {MIN_REFERENCE_LINES} non-blank lines",
            "branching": f">= {MIN_BRANCH_POINTS} branch points",
            "data_structure": "uses a dict, set or class",
            "evaluator_cases": (
                f">= {MIN_HIDDEN_CASES} evaluator-only cases, including >= 1 "
                "boundary case and >= 1 invalid-input case"
            ),
            "validates_input": "raises or handles exceptions",
            "reference_passes": "the reference implementation passes its own suite",
        },
        "debugging": {
            "seed_criteria": "the seed program meets every code-generation criterion",
            "observable": "the visible suite fails on the mutant",
            "scoreable": "the full suite fails on the mutant",
            "partial": (
                "at least one test still passes, so the repair is a localisation "
                "problem rather than a rewrite"
            ),
            "deterministic": "mutation id is content-derived and stable",
        },
        "explicitly_excluded": (
            "model outcomes. No candidate is selected, rejected or ranked using "
            "any observed model result."
        ),
    }
