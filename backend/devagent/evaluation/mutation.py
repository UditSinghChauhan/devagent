"""Deterministic fault injection for controlled debugging tasks.

The study needs buggy programs whose bugs are *known*, *reproducible* and
*small*. Asking a model to write a bug would give none of those properties, and
hand-writing them does not scale past a pilot. So faults are injected by a
fixed set of AST operators: each one rewrites a single syntactic site, the
sites are enumerated in a deterministic traversal order, and the identifier of
a mutation is derived from the original source, the operator and the site index
-- never from a clock or a counter. The same program mutated on two machines
yields byte-identical mutants with identical ids.

This is deliberately **not** a mutation-testing framework. There is no
equivalence detection, no mutant scheduling, no coverage integration. Four
operators, a stable id, and a mapping back to the task is the whole scope.

One caveat, stated because it shows in the output: mutants are produced by
``ast.unparse``, so a mutant is a *normalised* rendering of the original --
comments and original formatting are not preserved. The behaviour is what is
being varied, and the artifact hash records exactly which bytes were run.
"""

from __future__ import annotations

import ast
import copy
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar, Optional, Sequence

from devagent.schemas import GeneratedArtifact, Mutant, MutationRecord
from devagent.utils.hashing import short_hash

__all__ = [
    "MutationError",
    "MutationSite",
    "MutationOperator",
    "ArithmeticOperatorReplacement",
    "ComparisonOperatorReplacement",
    "BooleanOperatorReplacement",
    "ConstantPerturbation",
    "OPERATORS",
    "get_operator",
    "mutation_sites",
    "generate_mutants",
    "apply_mutation",
    "build_mutation_id",
]


class MutationError(ValueError):
    """The source could not be parsed, or the requested site does not exist."""


@dataclass(frozen=True)
class MutationSite:
    """One place a specific operator could inject a fault."""

    operator_id: str
    site_index: int
    lineno: Optional[int]
    original_snippet: str
    mutant_snippet: str
    description: str


class MutationOperator(ABC):
    """One deterministic source-to-source fault.

    Subclasses enumerate their own candidate positions in a fixed traversal
    order and mutate exactly one of them. They never choose randomly, and they
    never mutate more than one site per mutant: a mutant with two faults cannot
    tell you which one a debugger fixed.
    """

    operator_id: ClassVar[str]
    description: ClassVar[str]

    @abstractmethod
    def positions(self, tree: ast.AST) -> list[tuple[ast.AST, Any]]:
        """Candidate ``(node, key)`` pairs, in deterministic traversal order."""

    @abstractmethod
    def apply(self, node: ast.AST, key: Any) -> str:
        """Mutate ``node`` in place. Returns a short description of the change."""

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"{type(self).__name__}(operator_id={self.operator_id!r})"


def _walk(node: ast.AST) -> list[ast.AST]:
    """Pre-order depth-first traversal.

    Deterministic and source-ordered, unlike :func:`ast.walk`, which is
    breadth-first -- site indices must mean the same thing every time they are
    computed, on every machine.
    """
    ordered: list[ast.AST] = []

    def _visit(current: ast.AST) -> None:
        ordered.append(current)
        for child in ast.iter_child_nodes(current):
            _visit(child)

    _visit(node)
    return ordered


def _is_texty(node: ast.AST) -> bool:
    """True for operands where arithmetic mutation only produces a TypeError."""
    if isinstance(node, ast.JoinedStr):
        return True
    return isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes))


class ArithmeticOperatorReplacement(MutationOperator):
    """Replace one arithmetic operator with a different one.

    The classic off-by-operation fault: a total that subtracts, an average that
    multiplies. String concatenation is skipped -- mutating it yields a
    ``TypeError`` at the first call, which is a crash rather than a wrong
    answer, and crashes are a much weaker debugging stimulus.
    """

    operator_id = "arithmetic_operator_replacement"
    description = "Replace an arithmetic operator (+ - * / // % **)."

    _REPLACEMENTS: ClassVar[dict[type, type]] = {
        ast.Add: ast.Sub,
        ast.Sub: ast.Add,
        ast.Mult: ast.Add,
        ast.Div: ast.Mult,
        ast.FloorDiv: ast.Mult,
        ast.Mod: ast.Mult,
        ast.Pow: ast.Mult,
    }

    def positions(self, tree: ast.AST) -> list[tuple[ast.AST, Any]]:
        found = []
        for node in _walk(tree):
            if not isinstance(node, ast.BinOp):
                continue
            if type(node.op) not in self._REPLACEMENTS:
                continue
            if _is_texty(node.left) or _is_texty(node.right):
                continue
            found.append((node, None))
        return found

    def apply(self, node: ast.AST, key: Any) -> str:
        assert isinstance(node, ast.BinOp)
        before = type(node.op)
        node.op = self._REPLACEMENTS[before]()
        return (
            f"{_OP_SYMBOLS.get(before, before.__name__)} -> "
            f"{_OP_SYMBOLS.get(type(node.op), type(node.op).__name__)}"
        )


class ComparisonOperatorReplacement(MutationOperator):
    """Replace one comparison operator, usually creating an off-by-one boundary."""

    operator_id = "comparison_operator_replacement"
    description = "Replace a comparison operator (< <= > >= == != is in)."

    _REPLACEMENTS: ClassVar[dict[type, type]] = {
        ast.Lt: ast.LtE,
        ast.LtE: ast.Lt,
        ast.Gt: ast.GtE,
        ast.GtE: ast.Gt,
        ast.Eq: ast.NotEq,
        ast.NotEq: ast.Eq,
        ast.Is: ast.IsNot,
        ast.IsNot: ast.Is,
        ast.In: ast.NotIn,
        ast.NotIn: ast.In,
    }

    def positions(self, tree: ast.AST) -> list[tuple[ast.AST, Any]]:
        found = []
        for node in _walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            for index, op in enumerate(node.ops):
                if type(op) in self._REPLACEMENTS:
                    found.append((node, index))
        return found

    def apply(self, node: ast.AST, key: Any) -> str:
        assert isinstance(node, ast.Compare)
        before = type(node.ops[key])
        node.ops[key] = self._REPLACEMENTS[before]()
        return (
            f"{_OP_SYMBOLS.get(before, before.__name__)} -> "
            f"{_OP_SYMBOLS.get(type(node.ops[key]), type(node.ops[key]).__name__)}"
        )


class BooleanOperatorReplacement(MutationOperator):
    """Swap ``and`` for ``or`` (and back): a condition that is too permissive."""

    operator_id = "boolean_operator_replacement"
    description = "Replace a boolean operator (and <-> or)."

    def positions(self, tree: ast.AST) -> list[tuple[ast.AST, Any]]:
        return [(node, None) for node in _walk(tree) if isinstance(node, ast.BoolOp)]

    def apply(self, node: ast.AST, key: Any) -> str:
        assert isinstance(node, ast.BoolOp)
        before = "and" if isinstance(node.op, ast.And) else "or"
        node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        after = "and" if isinstance(node.op, ast.And) else "or"
        return f"{before} -> {after}"


class ConstantPerturbation(MutationOperator):
    """Shift a numeric literal by one.

    Restricted to plain ``int`` and ``float`` literals. Strings and booleans
    are left alone: perturbing a string is not a subtle fault, and ``True``
    is an ``int`` subclass whose "+1" would be nonsense.
    """

    operator_id = "constant_perturbation"
    description = "Add one to a numeric literal."

    def positions(self, tree: ast.AST) -> list[tuple[ast.AST, Any]]:
        found = []
        for node in _walk(tree):
            if not isinstance(node, ast.Constant):
                continue
            value = node.value
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if isinstance(value, complex):  # pragma: no cover - defensive
                continue
            found.append((node, None))
        return found

    def apply(self, node: ast.AST, key: Any) -> str:
        assert isinstance(node, ast.Constant)
        before = node.value
        node.value = before + 1
        return f"{before!r} -> {node.value!r}"


#: Rendered forms for the operator classes, for readable mutation descriptions.
_OP_SYMBOLS: dict[type, str] = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.Div: "/",
    ast.FloorDiv: "//",
    ast.Mod: "%",
    ast.Pow: "**",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Is: "is",
    ast.IsNot: "is not",
    ast.In: "in",
    ast.NotIn: "not in",
}

#: The complete operator set, in a fixed order. Site indices are assigned
#: within an operator, so adding an operator never renumbers existing mutants.
OPERATORS: tuple[MutationOperator, ...] = (
    ArithmeticOperatorReplacement(),
    ComparisonOperatorReplacement(),
    BooleanOperatorReplacement(),
    ConstantPerturbation(),
)

_OPERATORS_BY_ID = {operator.operator_id: operator for operator in OPERATORS}


def get_operator(operator_id: str) -> MutationOperator:
    """Look up an operator by id.

    Raises:
        MutationError: No operator with that id is registered.
    """
    try:
        return _OPERATORS_BY_ID[operator_id]
    except KeyError as exc:
        raise MutationError(
            f"unknown mutation operator {operator_id!r}; "
            f"available: {', '.join(sorted(_OPERATORS_BY_ID))}"
        ) from exc


def build_mutation_id(source_hash: str, operator_id: str, site_index: int) -> str:
    """The stable identifier for one mutation.

    Derived from *what was mutated*, not from when. Two runs of the same
    operator over the same source produce the same id, which is what lets a
    debugging result be compared across conditions and across machines.
    """
    return f"mut_{operator_id}_{site_index:03d}_{short_hash(source_hash, 8)}"


def _parse(source: str) -> ast.AST:
    try:
        return ast.parse(source)
    except SyntaxError as exc:
        raise MutationError(f"cannot mutate source that does not parse: {exc}") from exc


def mutation_sites(
    source: str, *, operators: Optional[Sequence[MutationOperator]] = None
) -> list[MutationSite]:
    """Enumerate every mutation this operator set could make to ``source``.

    Each site is materialised once (the mutation is applied to a copy) so the
    caller can see the concrete before/after without committing to it.
    """
    chosen = tuple(operators) if operators is not None else OPERATORS
    tree = _parse(source)
    sites: list[MutationSite] = []
    for operator in chosen:
        for index in range(len(operator.positions(tree))):
            working = copy.deepcopy(tree)
            node, key = operator.positions(working)[index]
            before = ast.unparse(node)
            change = operator.apply(node, key)
            ast.fix_missing_locations(working)
            sites.append(
                MutationSite(
                    operator_id=operator.operator_id,
                    site_index=index,
                    lineno=getattr(node, "lineno", None),
                    original_snippet=before,
                    mutant_snippet=ast.unparse(node),
                    description=f"{operator.operator_id}: {change}",
                )
            )
    return sites


def apply_mutation(artifact: GeneratedArtifact, operator_id: str, site_index: int) -> Mutant:
    """Produce the single mutant identified by ``(operator_id, site_index)``.

    Raises:
        MutationError: The source does not parse, or the site does not exist.
    """
    operator = get_operator(operator_id)
    tree = _parse(artifact.source)
    positions = operator.positions(tree)
    if not 0 <= site_index < len(positions):
        raise MutationError(
            f"{operator_id} has {len(positions)} site(s) in artifact "
            f"{artifact.artifact_id!r}; site {site_index} does not exist"
        )
    node, key = positions[site_index]
    before = ast.unparse(node)
    change = operator.apply(node, key)
    ast.fix_missing_locations(tree)
    after = ast.unparse(node)
    mutated_source = ast.unparse(tree) + "\n"

    mutation_id = build_mutation_id(artifact.source_hash, operator_id, site_index)
    mutant_artifact = GeneratedArtifact(
        artifact_id=f"{artifact.artifact_id}::{mutation_id}",
        task_id=artifact.task_id,
        run_id=artifact.run_id,
        role=artifact.role,
        language=artifact.language,
        filename=artifact.filename,
        source=mutated_source,
        parent_artifact_id=artifact.artifact_id,
        mutation_id=mutation_id,
        metadata={"mutation_operator": operator_id, "mutation_site": site_index},
    )
    record = MutationRecord(
        mutation_id=mutation_id,
        operator_id=operator_id,
        task_id=artifact.task_id,
        original_artifact_id=artifact.artifact_id,
        mutant_artifact_id=mutant_artifact.artifact_id,
        original_source_hash=artifact.source_hash,
        mutant_source_hash=mutant_artifact.source_hash,
        site_index=site_index,
        lineno=getattr(node, "lineno", None),
        original_snippet=before,
        mutant_snippet=after,
        description=f"{operator_id}: {change}",
    )
    return Mutant(artifact=mutant_artifact, record=record)


def generate_mutants(
    artifact: GeneratedArtifact,
    *,
    operators: Optional[Sequence[MutationOperator]] = None,
    limit: Optional[int] = None,
) -> list[Mutant]:
    """Every mutant of ``artifact``, in deterministic order.

    Args:
        operators: Restrict to a subset. Defaults to :data:`OPERATORS`.
        limit: Stop after this many mutants. Applied after ordering, so the
            first *n* mutants are always the same *n*.
    """
    chosen = tuple(operators) if operators is not None else OPERATORS
    tree = _parse(artifact.source)
    mutants: list[Mutant] = []
    for operator in chosen:
        for index in range(len(operator.positions(tree))):
            mutants.append(apply_mutation(artifact, operator.operator_id, index))
            if limit is not None and len(mutants) >= limit:
                return mutants
    return mutants
