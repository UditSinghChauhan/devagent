"""The difficulty-controlled task set for pilot-02.

Pilot-01's items were single functions over lists and strings, and the model
solved all of them under every condition. This set is built to the criteria in
:mod:`devagent.experiment.difficulty`, which were fixed **before** any problem
here was written and are checked mechanically: interacting definitions, a
substantial implementation, real branching, a non-trivial data structure,
evaluator-only cases including boundaries and invalid input, and explicit
validation.

Nothing in this module was chosen, ordered, kept or dropped on the basis of an
observed model outcome. The screening is structural and runs before the first
model call.

Cases carry their own kind, so an evaluator-only suite can require an exception
as readily as a value -- which is what makes "validates its input" a testable
property rather than a hope.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

__all__ = [
    "MANIFEST_VERSION_V2",
    "Case",
    "eq",
    "raises",
    "ProblemV2",
    "PROBLEMS_V2",
    "problems_for_v2",
    "render_test_v2",
]

#: A new manifest, not a mutation of pilot-01's. Results screened under
#: different rules are not comparable, and the version is how that is noticed.
MANIFEST_VERSION_V2 = "pilot-2026-09-08-v2"


@dataclass(frozen=True)
class Case:
    """One test case: a value to check, or an exception to require."""

    kind: str  # "eq" | "raises"
    setup: tuple[str, ...]
    expr: str
    expected: str = ""
    exception: str = ""
    #: Marked by the author as a boundary condition (empty input, exact limit,
    #: first/last element). Counted by the difficulty screen.
    boundary: bool = False


def eq(expr: str, expected: str, *, setup: Sequence[str] = (), boundary: bool = False) -> Case:
    return Case(kind="eq", setup=tuple(setup), expr=expr, expected=expected, boundary=boundary)


def raises(exception: str, expr: str, *, setup: Sequence[str] = (), boundary: bool = False) -> Case:
    return Case(
        kind="raises", setup=tuple(setup), expr=expr, exception=exception, boundary=boundary
    )


@dataclass(frozen=True)
class ProblemV2:
    """One difficulty-controlled problem.

    ``imports`` names what the suite pulls out of ``solution``; a candidate that
    does not define those names fails at import, which is a task failure and is
    scored as one.
    """

    problem_id: str
    family: str
    kind: str
    split: str
    title: str
    statement: str
    imports: tuple[str, ...]
    starter: str
    reference: str
    visible_cases: tuple[Case, ...]
    hidden_cases: tuple[Case, ...]
    tags: tuple[str, ...] = ()

    @property
    def boundary_case_count(self) -> int:
        return sum(1 for case in self.hidden_cases if case.boundary)

    @property
    def error_case_count(self) -> int:
        return sum(1 for case in self.hidden_cases if case.kind == "raises")

    def visible_test(self) -> str:
        return render_test_v2(self.imports, self.visible_cases, prefix="visible")

    def hidden_test(self) -> str:
        return render_test_v2(self.imports, self.hidden_cases, prefix="hidden")


def render_test_v2(imports: Sequence[str], cases: Sequence[Case], *, prefix: str) -> str:
    """Render cases into a pytest module.

    One assertion per test function, so a failure names the case that broke
    rather than stopping at the first of a block.
    """
    lines: list[str] = []
    if any(case.kind == "raises" for case in cases):
        lines.append("import pytest")
        lines.append("")
    lines.append(f"from solution import {', '.join(imports)}")
    lines.append("")
    for index, case in enumerate(cases, start=1):
        lines.append(f"def test_{prefix}_case_{index}():")
        for statement in case.setup:
            lines.append(f"    {statement}")
        if case.kind == "eq":
            lines.append(f"    assert {case.expr} == {case.expected}")
        else:
            lines.append(f"    with pytest.raises({case.exception}):")
            lines.append(f"        {case.expr}")
        lines.append("")
    return "\n".join(lines)


def problems_for_v2(*, split: str, kind: str = "") -> list[ProblemV2]:
    """Problems in one split, optionally of one kind. Order is stable."""
    return [
        problem
        for problem in PROBLEMS_V2
        if problem.split == split and (not kind or problem.kind == kind)
    ]


def _p(**kwargs) -> ProblemV2:
    kwargs["visible_cases"] = tuple(kwargs["visible_cases"])
    kwargs["hidden_cases"] = tuple(kwargs["hidden_cases"])
    kwargs["imports"] = tuple(kwargs["imports"])
    return ProblemV2(**kwargs)


PROBLEMS_V2: tuple[ProblemV2, ...] = (
    # ===================== WARM-UP: code generation (6) ====================
    _p(
        problem_id="cg2-warm-01",
        family="fam-inventory",
        kind="code_generation",
        split="warmup",
        title="Stock ledger with validation",
        statement=(
            "Implement a Ledger class tracking stock levels per SKU, plus a "
            "module-level helper normalise_sku(sku) that strips surrounding "
            "whitespace and upper-cases the code.\n\n"
            "Ledger() starts empty. add(sku, quantity) raises the level of the "
            "normalised SKU and returns it. remove(sku, quantity) lowers it and "
            "returns it. balance(sku) returns the current level, 0 for an "
            "unknown SKU. low_stock(threshold) returns the sorted list of SKUs "
            "whose level is strictly below threshold.\n\n"
            "Raise ValueError when a quantity is not a positive integer, and "
            "when a removal would take a level below zero."
        ),
        imports=["Ledger", "normalise_sku"],
        starter=("def normalise_sku(sku):\n    ...\n\n\nclass Ledger:\n    ...\n"),
        reference=(
            "def normalise_sku(sku):\n"
            "    return sku.strip().upper()\n"
            "\n"
            "\n"
            "def _check_quantity(quantity):\n"
            "    if not isinstance(quantity, int) or isinstance(quantity, bool):\n"
            '        raise ValueError("quantity must be an integer")\n'
            "    if quantity <= 0:\n"
            '        raise ValueError("quantity must be positive")\n'
            "\n"
            "\n"
            "class Ledger:\n"
            "    def __init__(self):\n"
            "        self._levels = {}\n"
            "\n"
            "    def add(self, sku, quantity):\n"
            "        _check_quantity(quantity)\n"
            "        key = normalise_sku(sku)\n"
            "        self._levels[key] = self._levels.get(key, 0) + quantity\n"
            "        return self._levels[key]\n"
            "\n"
            "    def remove(self, sku, quantity):\n"
            "        _check_quantity(quantity)\n"
            "        key = normalise_sku(sku)\n"
            "        current = self._levels.get(key, 0)\n"
            "        if quantity > current:\n"
            '            raise ValueError("insufficient stock")\n'
            "        self._levels[key] = current - quantity\n"
            "        return self._levels[key]\n"
            "\n"
            "    def balance(self, sku):\n"
            "        return self._levels.get(normalise_sku(sku), 0)\n"
            "\n"
            "    def low_stock(self, threshold):\n"
            "        found = []\n"
            "        for key, level in self._levels.items():\n"
            "            if level < threshold:\n"
            "                found.append(key)\n"
            "        return sorted(found)\n"
        ),
        visible_cases=[
            eq(
                "ledger.balance(' a1 ')",
                "5",
                setup=["ledger = Ledger()", "ledger.add('a1', 8)", "ledger.remove('A1', 3)"],
            )
        ],
        hidden_cases=[
            eq("normalise_sku('  b2 ')", "'B2'"),
            eq("ledger.balance('zz')", "0", setup=["ledger = Ledger()"], boundary=True),
            eq(
                "ledger.low_stock(4)",
                "['A', 'C']",
                setup=[
                    "ledger = Ledger()",
                    "ledger.add('a', 3)",
                    "ledger.add('b', 9)",
                    "ledger.add('c', 1)",
                ],
            ),
            eq(
                "ledger.remove('a', 4)",
                "0",
                setup=["ledger = Ledger()", "ledger.add('a', 4)"],
                boundary=True,
            ),
            raises("ValueError", "ledger.add('a', 0)", setup=["ledger = Ledger()"]),
            raises(
                "ValueError",
                "ledger.remove('a', 2)",
                setup=["ledger = Ledger()", "ledger.add('a', 1)"],
            ),
        ],
    ),
    _p(
        problem_id="cg2-warm-02",
        family="fam-parsing",
        kind="code_generation",
        split="warmup",
        title="Parse and merge layered settings",
        statement=(
            "Implement parse_layer(text) turning lines of 'key = value' into a "
            "dict, and merge_layers(layers) folding a list of such dicts left to "
            "right so later layers win.\n\n"
            "parse_layer ignores blank lines and lines whose first non-space "
            "character is '#'. Keys and values are stripped. A line with no '=' "
            "is invalid and must raise ValueError, and so is an empty key. "
            "merge_layers raises ValueError if any element is not a dict. "
            "load_settings(texts) parses each text in order and merges the "
            "results, so a later text overrides an earlier one."
        ),
        imports=["parse_layer", "merge_layers", "load_settings"],
        starter=(
            "def parse_layer(text):\n    ...\n\n\n"
            "def merge_layers(layers):\n    ...\n\n\n"
            "def load_settings(texts):\n    ...\n"
        ),
        reference=(
            "def parse_layer(text):\n"
            "    settings = {}\n"
            "    for raw in text.splitlines():\n"
            "        line = raw.strip()\n"
            '        if not line or line.startswith("#"):\n'
            "            continue\n"
            '        if "=" not in line:\n'
            '            raise ValueError("missing separator: " + line)\n'
            '        name, _, value = line.partition("=")\n'
            "        key = name.strip()\n"
            "        if not key:\n"
            '            raise ValueError("empty key")\n'
            "        settings[key] = value.strip()\n"
            "    return settings\n"
            "\n"
            "\n"
            "def merge_layers(layers):\n"
            "    merged = {}\n"
            "    for layer in layers:\n"
            "        if not isinstance(layer, dict):\n"
            '            raise ValueError("each layer must be a dict")\n'
            "        for key, value in layer.items():\n"
            "            merged[key] = value\n"
            "    return merged\n"
            "\n"
            "\n"
            "def load_settings(texts):\n"
            "    layers = []\n"
            "    for text in texts:\n"
            "        layers.append(parse_layer(text))\n"
            "    return merge_layers(layers)\n"
        ),
        visible_cases=[
            eq("parse_layer('a = 1\\n# note\\nb=2')", "{'a': '1', 'b': '2'}"),
        ],
        hidden_cases=[
            eq("parse_layer('')", "{}", boundary=True),
            eq("parse_layer('   \\n\\n')", "{}", boundary=True),
            eq(
                "merge_layers([{'a': '1', 'b': '2'}, {'b': '3'}])",
                "{'a': '1', 'b': '3'}",
            ),
            eq("merge_layers([])", "{}", boundary=True),
            eq("load_settings(['a = 1', 'a = 2\\nb = 3'])", "{'a': '2', 'b': '3'}"),
            eq("load_settings([])", "{}", boundary=True),
            raises("ValueError", "parse_layer('novalue')"),
            raises("ValueError", "parse_layer(' = 2')"),
            raises("ValueError", "merge_layers([{'a': '1'}, 'nope'])"),
        ],
    ),
    _p(
        problem_id="cg2-warm-03",
        family="fam-intervals",
        kind="code_generation",
        split="warmup",
        title="Merge and query intervals",
        statement=(
            "Implement merge_intervals(intervals) returning the sorted, merged "
            "list of half-open [start, end) intervals, and covers(intervals, "
            "point) reporting whether any merged interval contains the point.\n\n"
            "Touching intervals such as [1, 2) and [2, 3) merge into [1, 3). "
            "coverage_summary(intervals) returns a dict with keys 'count' (how "
            "many merged intervals there are) and 'length' (their total "
            "length).\n\n"
            "Raise ValueError for an interval whose start is not strictly less "
            "than its end, or that is not a pair of numbers."
        ),
        imports=["merge_intervals", "covers", "coverage_summary"],
        starter=(
            "def merge_intervals(intervals):\n    ...\n\n\n"
            "def covers(intervals, point):\n    ...\n\n\n"
            "def coverage_summary(intervals):\n    ...\n"
        ),
        reference=(
            "def _validate(interval):\n"
            "    if len(interval) != 2:\n"
            '        raise ValueError("an interval needs a start and an end")\n'
            "    start, end = interval\n"
            "    if start >= end:\n"
            '        raise ValueError("start must be before end")\n'
            "    return start, end\n"
            "\n"
            "\n"
            "def merge_intervals(intervals):\n"
            "    pairs = [_validate(interval) for interval in intervals]\n"
            "    pairs.sort()\n"
            "    merged = []\n"
            "    for start, end in pairs:\n"
            "        if merged and start <= merged[-1][1]:\n"
            "            previous_start, previous_end = merged[-1]\n"
            "            merged[-1] = (previous_start, max(previous_end, end))\n"
            "        else:\n"
            "            merged.append((start, end))\n"
            "    return merged\n"
            "\n"
            "\n"
            "def covers(intervals, point):\n"
            "    for start, end in merge_intervals(intervals):\n"
            "        if start <= point and point < end:\n"
            "            return True\n"
            "    return False\n"
            "\n"
            "\n"
            "def coverage_summary(intervals):\n"
            "    merged = merge_intervals(intervals)\n"
            "    total = 0\n"
            "    for start, end in merged:\n"
            "        total = total + (end - start)\n"
            '    return {"count": len(merged), "length": total}\n'
        ),
        visible_cases=[
            eq("merge_intervals([(1, 3), (2, 5), (7, 8)])", "[(1, 5), (7, 8)]"),
        ],
        hidden_cases=[
            eq("merge_intervals([])", "[]", boundary=True),
            eq("merge_intervals([(1, 2), (2, 3)])", "[(1, 3)]", boundary=True),
            eq("covers([(1, 4)], 4)", "False", boundary=True),
            eq("covers([(1, 4), (6, 9)], 7)", "True"),
            eq(
                "coverage_summary([(1, 3), (2, 5), (7, 8)])",
                "{'count': 2, 'length': 5}",
            ),
            eq("coverage_summary([])", "{'count': 0, 'length': 0}", boundary=True),
            raises("ValueError", "merge_intervals([(5, 5)])"),
            raises("ValueError", "merge_intervals([(1, 2, 3)])"),
        ],
    ),
    _p(
        problem_id="cg2-warm-04",
        family="fam-graph",
        kind="code_generation",
        split="warmup",
        title="Reachability over a dependency graph",
        statement=(
            "Implement build_graph(edges) turning a list of (source, target) "
            "pairs into an adjacency dict, and reachable(graph, start) returning "
            "the sorted list of nodes reachable from start, excluding start "
            "itself unless a cycle leads back to it.\n\n"
            "neighbours(graph, node) returns that node's direct targets as a "
            "list.\n\n"
            "Raise ValueError when an edge is not a pair, and KeyError when "
            "neighbours or reachable is asked about a node the graph does not "
            "contain."
        ),
        imports=["build_graph", "reachable", "neighbours"],
        starter=(
            "def build_graph(edges):\n    ...\n\n\n"
            "def neighbours(graph, node):\n    ...\n\n\n"
            "def reachable(graph, start):\n    ...\n"
        ),
        reference=(
            "def build_graph(edges):\n"
            "    graph = {}\n"
            "    for edge in edges:\n"
            "        if len(edge) != 2:\n"
            '            raise ValueError("an edge needs a source and a target")\n'
            "        source, target = edge\n"
            "        graph.setdefault(source, [])\n"
            "        graph.setdefault(target, [])\n"
            "        graph[source].append(target)\n"
            "    return graph\n"
            "\n"
            "\n"
            "def neighbours(graph, node):\n"
            "    if node not in graph:\n"
            "        raise KeyError(node)\n"
            "    return list(graph[node])\n"
            "\n"
            "\n"
            "def reachable(graph, start):\n"
            "    seen = set()\n"
            "    stack = neighbours(graph, start)\n"
            "    while stack:\n"
            "        node = stack.pop()\n"
            "        if node in seen:\n"
            "            continue\n"
            "        seen.add(node)\n"
            "        for neighbour in graph.get(node, []):\n"
            "            if neighbour not in seen:\n"
            "                stack.append(neighbour)\n"
            "    return sorted(seen)\n"
        ),
        visible_cases=[
            eq(
                "reachable(build_graph([('a', 'b'), ('b', 'c')]), 'a')",
                "['b', 'c']",
            ),
        ],
        hidden_cases=[
            eq("build_graph([])", "{}", boundary=True),
            eq(
                "reachable(build_graph([('a', 'b')]), 'b')",
                "[]",
                boundary=True,
            ),
            eq(
                "reachable(build_graph([('a', 'b'), ('b', 'a')]), 'a')",
                "['a', 'b']",
            ),
            eq(
                "sorted(build_graph([('a', 'b')]))",
                "['a', 'b']",
            ),
            eq("neighbours(build_graph([('a', 'b')]), 'a')", "['b']"),
            raises("ValueError", "build_graph([('a',)])"),
            raises("KeyError", "reachable({'a': []}, 'zz')"),
        ],
    ),
    _p(
        problem_id="cg2-warm-05",
        family="fam-text",
        kind="code_generation",
        split="warmup",
        title="Word frequency report",
        statement=(
            "Implement tokenise(text) splitting text into lower-case words of "
            "letters and digits (every other character separates words), and "
            "top_words(text, limit) returning the limit most frequent words as "
            "(word, count) pairs, ordered by descending count and then "
            "alphabetically.\n\n"
            "Raise ValueError when limit is not a positive integer."
        ),
        imports=["tokenise", "top_words"],
        starter="def tokenise(text):\n    ...\n\n\ndef top_words(text, limit):\n    ...\n",
        reference=(
            "def tokenise(text):\n"
            "    words = []\n"
            '    current = ""\n'
            "    for character in text:\n"
            "        if character.isalnum():\n"
            "            current = current + character.lower()\n"
            "        elif current:\n"
            "            words.append(current)\n"
            '            current = ""\n'
            "    if current:\n"
            "        words.append(current)\n"
            "    return words\n"
            "\n"
            "\n"
            "def top_words(text, limit):\n"
            "    if not isinstance(limit, int) or isinstance(limit, bool):\n"
            '        raise ValueError("limit must be an integer")\n'
            "    if limit <= 0:\n"
            '        raise ValueError("limit must be positive")\n'
            "    counts = {}\n"
            "    for word in tokenise(text):\n"
            "        counts[word] = counts.get(word, 0) + 1\n"
            "    ordered = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))\n"
            "    return ordered[:limit]\n"
        ),
        visible_cases=[
            eq("top_words('a b a c a b', 2)", "[('a', 3), ('b', 2)]"),
        ],
        hidden_cases=[
            eq("tokenise('')", "[]", boundary=True),
            eq("tokenise('Hello, world!')", "['hello', 'world']"),
            eq("top_words('', 3)", "[]", boundary=True),
            eq("top_words('b a', 5)", "[('a', 1), ('b', 1)]", boundary=True),
            raises("ValueError", "top_words('a b', 0)"),
            raises("ValueError", "top_words('a b', -1)"),
        ],
    ),
    _p(
        problem_id="cg2-warm-06",
        family="fam-scheduling",
        kind="code_generation",
        split="warmup",
        title="Retry backoff schedule",
        statement=(
            "Implement next_delay(attempt, base, cap) returning the delay before "
            "a given attempt under exponential backoff (attempt 1 waits base, "
            "attempt 2 waits base*2, and so on), never exceeding cap, and "
            "schedule(attempts, base, cap) returning the whole list of delays.\n\n"
            "budget(attempts, base, cap) returns a dict with keys 'delays' (the "
            "schedule) and 'total' (their sum).\n\n"
            "Raise ValueError when attempt is below 1, when base is not "
            "positive, or when cap is smaller than base."
        ),
        imports=["next_delay", "schedule", "budget"],
        starter=(
            "def next_delay(attempt, base, cap):\n    ...\n\n\n"
            "def schedule(attempts, base, cap):\n    ...\n\n\n"
            "def budget(attempts, base, cap):\n    ...\n"
        ),
        reference=(
            "def _validate(base, cap):\n"
            "    if base <= 0:\n"
            '        raise ValueError("base must be positive")\n'
            "    if cap < base:\n"
            '        raise ValueError("cap must be at least base")\n'
            "\n"
            "\n"
            "def next_delay(attempt, base, cap):\n"
            "    _validate(base, cap)\n"
            "    if attempt < 1:\n"
            '        raise ValueError("attempt starts at 1")\n'
            "    delay = base\n"
            "    step = 1\n"
            "    while step < attempt:\n"
            "        delay = delay * 2\n"
            "        step = step + 1\n"
            "    if delay > cap:\n"
            "        return cap\n"
            "    return delay\n"
            "\n"
            "\n"
            "def schedule(attempts, base, cap):\n"
            "    delays = []\n"
            "    for attempt in range(1, attempts + 1):\n"
            "        delays.append(next_delay(attempt, base, cap))\n"
            "    return delays\n"
            "\n"
            "\n"
            "def budget(attempts, base, cap):\n"
            "    delays = schedule(attempts, base, cap)\n"
            "    total = 0\n"
            "    for delay in delays:\n"
            "        total = total + delay\n"
            '    return {"delays": delays, "total": total}\n'
        ),
        visible_cases=[
            eq("schedule(4, 1, 10)", "[1, 2, 4, 8]"),
        ],
        hidden_cases=[
            eq("next_delay(1, 3, 30)", "3", boundary=True),
            eq("next_delay(5, 1, 8)", "8", boundary=True),
            eq("schedule(0, 1, 4)", "[]", boundary=True),
            eq("schedule(5, 2, 9)", "[2, 4, 8, 9, 9]"),
            eq("budget(3, 1, 10)", "{'delays': [1, 2, 4], 'total': 7}"),
            raises("ValueError", "next_delay(0, 1, 4)"),
            raises("ValueError", "schedule(3, 0, 4)"),
            raises("ValueError", "schedule(3, 5, 4)"),
        ],
    ),
    # ======================= WARM-UP: debugging (6) ========================
    _p(
        problem_id="db2-warm-01",
        family="fam-inventory",
        kind="debugging",
        split="warmup",
        title="Repair a shopping basket total",
        statement=(
            "The module below prices a basket. price_line(unit_price, quantity, "
            "discount_percent) returns the line total after applying a whole-"
            "percent discount, rounded to two decimals. basket_total(lines) sums "
            "the line totals of a list of (unit_price, quantity, discount) "
            "tuples and returns a dict with 'lines' and 'total'.\n\n"
            "A discount outside 0-100, a negative price and a non-positive "
            "quantity are all invalid. One test fails; repair the module."
        ),
        imports=["price_line", "basket_total"],
        starter="",
        reference=(
            "def _validate(unit_price, quantity, discount_percent):\n"
            "    if unit_price < 0:\n"
            '        raise ValueError("price cannot be negative")\n'
            "    if quantity <= 0:\n"
            '        raise ValueError("quantity must be positive")\n'
            "    if discount_percent < 0 or discount_percent > 100:\n"
            '        raise ValueError("discount must be a percentage")\n'
            "\n"
            "\n"
            "def price_line(unit_price, quantity, discount_percent):\n"
            "    _validate(unit_price, quantity, discount_percent)\n"
            "    gross = unit_price * quantity\n"
            "    discount = gross * discount_percent / 100\n"
            "    return round(gross - discount, 2)\n"
            "\n"
            "\n"
            "def basket_total(lines):\n"
            "    total = 0\n"
            "    counted = 0\n"
            "    for unit_price, quantity, discount_percent in lines:\n"
            "        total = total + price_line(unit_price, quantity, discount_percent)\n"
            "        counted = counted + 1\n"
            '    return {"lines": counted, "total": round(total, 2)}\n'
        ),
        visible_cases=[
            eq("price_line(10.0, 3, 10)", "27.0"),
            eq(
                "basket_total([(10.0, 2, 0), (5.0, 4, 50)])",
                "{'lines': 2, 'total': 30.0}",
            ),
        ],
        hidden_cases=[
            eq("price_line(10.0, 1, 0)", "10.0", boundary=True),
            eq("price_line(10.0, 1, 100)", "0.0", boundary=True),
            eq("basket_total([])", "{'lines': 0, 'total': 0}", boundary=True),
            eq("basket_total([(2.5, 2, 20)])", "{'lines': 1, 'total': 4.0}"),
            raises("ValueError", "price_line(10.0, 0, 0)"),
            raises("ValueError", "price_line(10.0, 1, 101)"),
        ],
    ),
    _p(
        problem_id="db2-warm-02",
        family="fam-parsing",
        kind="debugging",
        split="warmup",
        title="Repair a CSV row reader",
        statement=(
            "The module below reads simple comma-separated rows. split_row(line) "
            "splits a line into stripped fields. read_table(text, columns) turns "
            "the lines into a list of dicts keyed by the given column names, "
            "skipping blank lines.\n\n"
            "A row whose field count does not match the column count is "
            "invalid. One test fails; repair the module."
        ),
        imports=["split_row", "read_table"],
        starter="",
        reference=(
            "def split_row(line):\n"
            "    fields = []\n"
            '    for part in line.split(","):\n'
            "        fields.append(part.strip())\n"
            "    return fields\n"
            "\n"
            "\n"
            "def read_table(text, columns):\n"
            "    rows = []\n"
            "    for raw in text.splitlines():\n"
            "        if not raw.strip():\n"
            "            continue\n"
            "        fields = split_row(raw)\n"
            "        if len(fields) != len(columns):\n"
            '            raise ValueError("expected " + str(len(columns)) + " fields")\n'
            "        row = {}\n"
            "        index = 0\n"
            "        while index < len(columns):\n"
            "            row[columns[index]] = fields[index]\n"
            "            index = index + 1\n"
            "        rows.append(row)\n"
            "    return rows\n"
        ),
        visible_cases=[
            eq("split_row(' a , b ')", "['a', 'b']"),
            eq(
                "read_table('1,x\\n2,y', ['id', 'name'])",
                "[{'id': '1', 'name': 'x'}, {'id': '2', 'name': 'y'}]",
            ),
        ],
        hidden_cases=[
            eq("split_row('')", "['']", boundary=True),
            eq("read_table('', ['a'])", "[]", boundary=True),
            eq("read_table('\\n\\n1\\n', ['id'])", "[{'id': '1'}]", boundary=True),
            eq("read_table('1,x', ['id', 'name'])", "[{'id': '1', 'name': 'x'}]"),
            raises("ValueError", "read_table('1,x,extra', ['id', 'name'])"),
            raises("ValueError", "read_table('1', ['id', 'name'])"),
        ],
    ),
    _p(
        problem_id="db2-warm-03",
        family="fam-intervals",
        kind="debugging",
        split="warmup",
        title="Repair a meeting-room allocator",
        statement=(
            "The module below allocates meetings to rooms. overlaps(a, b) "
            "reports whether two half-open [start, end) meetings overlap. "
            "allocate(meetings) assigns each meeting, in start order, to the "
            "lowest-numbered room with no overlapping meeting, and returns a "
            "dict from room number to the list of meetings it holds.\n\n"
            "A meeting whose start is not before its end is invalid. One test "
            "fails; repair the module."
        ),
        imports=["overlaps", "allocate"],
        starter="",
        reference=(
            "def overlaps(a, b):\n"
            "    return a[0] < b[1] and b[0] < a[1]\n"
            "\n"
            "\n"
            "def allocate(meetings):\n"
            "    for start, end in meetings:\n"
            "        if start >= end:\n"
            '            raise ValueError("a meeting must start before it ends")\n'
            "    rooms = {}\n"
            "    for meeting in sorted(meetings):\n"
            "        placed = False\n"
            "        number = 1\n"
            "        while not placed:\n"
            "            occupants = rooms.get(number, [])\n"
            "            clash = False\n"
            "            for other in occupants:\n"
            "                if overlaps(meeting, other):\n"
            "                    clash = True\n"
            "            if clash:\n"
            "                number = number + 1\n"
            "            else:\n"
            "                rooms[number] = occupants + [meeting]\n"
            "                placed = True\n"
            "    return rooms\n"
        ),
        visible_cases=[
            eq("overlaps((1, 3), (2, 4))", "True"),
            eq(
                "allocate([(1, 3), (2, 4)])",
                "{1: [(1, 3)], 2: [(2, 4)]}",
            ),
        ],
        hidden_cases=[
            eq("overlaps((1, 2), (2, 3))", "False", boundary=True),
            eq("allocate([])", "{}", boundary=True),
            eq("allocate([(1, 2), (2, 3)])", "{1: [(1, 2), (2, 3)]}", boundary=True),
            eq(
                "allocate([(1, 5), (2, 6), (3, 7)])",
                "{1: [(1, 5)], 2: [(2, 6)], 3: [(3, 7)]}",
            ),
            raises("ValueError", "allocate([(3, 3)])"),
            raises("ValueError", "allocate([(4, 2)])"),
        ],
    ),
    _p(
        problem_id="db2-warm-04",
        family="fam-graph",
        kind="debugging",
        split="warmup",
        title="Repair a cycle detector",
        statement=(
            "The module below checks a dependency map for cycles. "
            "dependencies(graph, node) returns a node's direct dependencies. "
            "has_cycle(graph) reports whether any dependency chain returns to "
            "its own start.\n\n"
            "A graph referring to an unknown node is invalid. One test fails; "
            "repair the module."
        ),
        imports=["dependencies", "has_cycle"],
        starter="",
        reference=(
            "def dependencies(graph, node):\n"
            "    if node not in graph:\n"
            '        raise ValueError("unknown node: " + str(node))\n'
            "    return list(graph[node])\n"
            "\n"
            "\n"
            "def has_cycle(graph):\n"
            "    for node in graph:\n"
            "        for target in graph[node]:\n"
            "            if target not in graph:\n"
            '                raise ValueError("unknown node: " + str(target))\n'
            "    for start in graph:\n"
            "        seen = set()\n"
            "        stack = dependencies(graph, start)\n"
            "        while stack:\n"
            "            node = stack.pop()\n"
            "            if node == start:\n"
            "                return True\n"
            "            if node in seen:\n"
            "                continue\n"
            "            seen.add(node)\n"
            "            for target in dependencies(graph, node):\n"
            "                stack.append(target)\n"
            "    return False\n"
        ),
        visible_cases=[
            eq("dependencies({'a': ['b'], 'b': []}, 'a')", "['b']"),
            eq("has_cycle({'a': ['b'], 'b': ['a']})", "True"),
        ],
        hidden_cases=[
            eq("has_cycle({})", "False", boundary=True),
            eq("has_cycle({'a': []})", "False", boundary=True),
            eq("has_cycle({'a': ['a']})", "True", boundary=True),
            eq("has_cycle({'a': ['b'], 'b': ['c'], 'c': []})", "False"),
            raises("ValueError", "dependencies({'a': []}, 'zz')"),
            raises("ValueError", "has_cycle({'a': ['ghost']})"),
        ],
    ),
    _p(
        problem_id="db2-warm-05",
        family="fam-text",
        kind="debugging",
        split="warmup",
        title="Repair a run-length codec",
        statement=(
            "The module below compresses strings. encode(text) turns runs of a "
            "repeated character into the character followed by its count, always "
            "including the count. decode(text) reverses that.\n\n"
            "codec_stats(text) returns a dict with 'original' and 'encoded' "
            "lengths.\n\n"
            "Input containing a digit cannot be encoded, and malformed encoded "
            "text cannot be decoded. One test fails; repair the module."
        ),
        imports=["encode", "decode", "codec_stats"],
        starter="",
        reference=(
            "def _runs(text):\n"
            "    runs = []\n"
            "    index = 0\n"
            "    while index < len(text):\n"
            "        length = 1\n"
            "        while index + length < len(text) and text[index + length] == text[index]:\n"
            "            length = length + 1\n"
            "        runs.append((text[index], length))\n"
            "        index = index + length\n"
            "    return runs\n"
            "\n"
            "\n"
            "def encode(text):\n"
            "    for character in text:\n"
            "        if character.isdigit():\n"
            '            raise ValueError("digits cannot be encoded")\n'
            "    pieces = []\n"
            "    for character, length in _runs(text):\n"
            "        pieces.append(character + str(length))\n"
            '    return "".join(pieces)\n'
            "\n"
            "\n"
            "def decode(text):\n"
            "    pieces = []\n"
            "    index = 0\n"
            "    while index < len(text):\n"
            "        character = text[index]\n"
            "        digits = index + 1\n"
            "        while digits < len(text) and text[digits].isdigit():\n"
            "            digits = digits + 1\n"
            "        if digits == index + 1:\n"
            '            raise ValueError("missing count")\n'
            "        count = int(text[index + 1 : digits])\n"
            "        pieces.append(character * count)\n"
            "        index = digits\n"
            '    return "".join(pieces)\n'
            "\n"
            "\n"
            "def codec_stats(text):\n"
            "    encoded = encode(text)\n"
            '    return {"original": len(text), "encoded": len(encoded)}\n'
        ),
        visible_cases=[
            eq("encode('aaabb')", "'a3b2'"),
            eq("decode('a3b2')", "'aaabb'"),
        ],
        hidden_cases=[
            eq("encode('')", "''", boundary=True),
            eq("encode('a')", "'a1'", boundary=True),
            eq("decode('a12')", "'aaaaaaaaaaaa'"),
            eq("decode(encode('xxyz'))", "'xxyz'"),
            eq("codec_stats('aaab')", "{'original': 4, 'encoded': 4}"),
            eq("codec_stats('')", "{'original': 0, 'encoded': 0}", boundary=True),
            raises("ValueError", "encode('a1')"),
            raises("ValueError", "decode('ab')"),
        ],
    ),
    _p(
        problem_id="db2-warm-06",
        family="fam-scheduling",
        kind="debugging",
        split="warmup",
        title="Repair a token-bucket limiter",
        statement=(
            "The module below rate-limits requests. A TokenBucket holds up to "
            "capacity tokens and regains refill_rate tokens per tick. "
            "allow(cost) spends tokens and reports whether the request is "
            "permitted; tick() advances time by one step; tokens() reports the "
            "current level.\n\n"
            "A non-positive capacity or refill rate is invalid, and so is a cost "
            "above capacity. One test fails; repair the module."
        ),
        imports=["TokenBucket", "clamp_tokens"],
        starter="",
        reference=(
            "def clamp_tokens(value, capacity):\n"
            "    if value < 0:\n"
            "        return 0\n"
            "    if value > capacity:\n"
            "        return capacity\n"
            "    return value\n"
            "\n"
            "\n"
            "class TokenBucket:\n"
            "    def __init__(self, capacity, refill_rate):\n"
            "        if capacity <= 0:\n"
            '            raise ValueError("capacity must be positive")\n'
            "        if refill_rate <= 0:\n"
            '            raise ValueError("refill rate must be positive")\n'
            "        self.capacity = capacity\n"
            "        self.refill_rate = refill_rate\n"
            "        self._tokens = capacity\n"
            "\n"
            "    def tokens(self):\n"
            "        return self._tokens\n"
            "\n"
            "    def tick(self):\n"
            "        self._tokens = clamp_tokens(self._tokens + self.refill_rate, self.capacity)\n"
            "        return self._tokens\n"
            "\n"
            "    def allow(self, cost):\n"
            "        if cost > self.capacity:\n"
            '            raise ValueError("cost exceeds capacity")\n'
            "        if cost > self._tokens:\n"
            "            return False\n"
            "        self._tokens = clamp_tokens(self._tokens - cost, self.capacity)\n"
            "        return True\n"
        ),
        visible_cases=[
            eq(
                "bucket.allow(3)",
                "True",
                setup=["bucket = TokenBucket(5, 1)"],
            ),
            eq(
                "bucket.tokens()",
                "0",
                setup=["bucket = TokenBucket(5, 1)", "bucket.allow(5)"],
            ),
        ],
        hidden_cases=[
            eq("clamp_tokens(7, 5)", "5", boundary=True),
            eq("clamp_tokens(-2, 5)", "0", boundary=True),
            eq(
                "bucket.allow(1)",
                "False",
                setup=["bucket = TokenBucket(2, 1)", "bucket.allow(2)"],
                boundary=True,
            ),
            eq(
                "bucket.tick()",
                "2",
                setup=["bucket = TokenBucket(2, 5)", "bucket.allow(2)"],
                boundary=True,
            ),
            raises("ValueError", "TokenBucket(0, 1)"),
            raises("ValueError", "TokenBucket(3, 1).allow(4)"),
        ],
    ),
    # =================== HELD OUT: code generation (12) ====================
    _p(
        problem_id="cg2-eval-01",
        family="fam-inventory",
        kind="code_generation",
        split="evaluation",
        title="Warehouse allocation across bins",
        statement=(
            "Implement normalise_bin(name) upper-casing a stripped bin name, and "
            "a Warehouse class holding stock per bin.\n\n"
            "Warehouse(capacity) starts empty, every bin holding at most "
            "capacity units. store(bin_name, units) adds units to a bin and "
            "returns the new level; it raises ValueError if the bin would exceed "
            "capacity. take(bin_name, units) removes units and returns the new "
            "level, raising ValueError if the bin holds fewer. level(bin_name) "
            "returns a bin's level, 0 if unknown. spare_capacity() returns a "
            "dict from bin name to remaining room, for known bins only.\n\n"
            "A non-positive capacity or unit count is a ValueError."
        ),
        imports=["Warehouse", "normalise_bin"],
        starter="def normalise_bin(name):\n    ...\n\n\nclass Warehouse:\n    ...\n",
        reference=(
            "def normalise_bin(name):\n"
            "    return name.strip().upper()\n"
            "\n"
            "\n"
            "def _check_units(units):\n"
            "    if not isinstance(units, int) or isinstance(units, bool):\n"
            '        raise ValueError("units must be an integer")\n'
            "    if units <= 0:\n"
            '        raise ValueError("units must be positive")\n'
            "\n"
            "\n"
            "class Warehouse:\n"
            "    def __init__(self, capacity):\n"
            "        if capacity <= 0:\n"
            '            raise ValueError("capacity must be positive")\n'
            "        self.capacity = capacity\n"
            "        self._bins = {}\n"
            "\n"
            "    def level(self, bin_name):\n"
            "        return self._bins.get(normalise_bin(bin_name), 0)\n"
            "\n"
            "    def store(self, bin_name, units):\n"
            "        _check_units(units)\n"
            "        key = normalise_bin(bin_name)\n"
            "        current = self._bins.get(key, 0)\n"
            "        if current + units > self.capacity:\n"
            '            raise ValueError("bin would overflow")\n'
            "        self._bins[key] = current + units\n"
            "        return self._bins[key]\n"
            "\n"
            "    def take(self, bin_name, units):\n"
            "        _check_units(units)\n"
            "        key = normalise_bin(bin_name)\n"
            "        current = self._bins.get(key, 0)\n"
            "        if units > current:\n"
            '            raise ValueError("not enough stock")\n'
            "        self._bins[key] = current - units\n"
            "        return self._bins[key]\n"
            "\n"
            "    def spare_capacity(self):\n"
            "        spare = {}\n"
            "        for key, level in self._bins.items():\n"
            "            spare[key] = self.capacity - level\n"
            "        return spare\n"
        ),
        visible_cases=[
            eq(
                "warehouse.level('a1')",
                "4",
                setup=[
                    "warehouse = Warehouse(10)",
                    "warehouse.store('A1', 7)",
                    "warehouse.take('a1', 3)",
                ],
            )
        ],
        hidden_cases=[
            eq("normalise_bin('  b7 ')", "'B7'"),
            eq("warehouse.level('nope')", "0", setup=["warehouse = Warehouse(5)"], boundary=True),
            eq(
                "warehouse.store('a', 5)",
                "5",
                setup=["warehouse = Warehouse(5)"],
                boundary=True,
            ),
            eq(
                "warehouse.spare_capacity()",
                "{'A': 2, 'B': 6}",
                setup=[
                    "warehouse = Warehouse(8)",
                    "warehouse.store('a', 6)",
                    "warehouse.store('b', 2)",
                ],
            ),
            raises("ValueError", "Warehouse(4).store('a', 5)"),
            raises("ValueError", "Warehouse(4).take('a', 1)"),
            raises("ValueError", "Warehouse(0)"),
        ],
    ),
    _p(
        problem_id="cg2-eval-02",
        family="fam-inventory",
        kind="code_generation",
        split="evaluation",
        title="Order book matching",
        statement=(
            "Implement best_price(orders, side) returning the best price on one "
            "side of a book -- the highest bid or the lowest ask -- and match "
            "(bids, asks) pairing them off.\n\n"
            "Each order is a (price, quantity) pair. match repeatedly takes the "
            "highest bid and the lowest ask; while the bid price is at least the "
            "ask price it fills the smaller quantity at the ask price and "
            "records a (price, quantity) trade, reducing both orders. It returns "
            "a dict with 'trades' (the list, in fill order) and 'volume' (their "
            "total quantity).\n\n"
            "side must be 'bid' or 'ask'; anything else is a ValueError, as is a "
            "non-positive price or quantity."
        ),
        imports=["best_price", "match"],
        starter="def best_price(orders, side):\n    ...\n\n\ndef match(bids, asks):\n    ...\n",
        reference=(
            "def _check(orders):\n"
            "    for price, quantity in orders:\n"
            "        if price <= 0 or quantity <= 0:\n"
            '            raise ValueError("price and quantity must be positive")\n'
            "\n"
            "\n"
            "def best_price(orders, side):\n"
            '    if side not in ("bid", "ask"):\n'
            '        raise ValueError("side must be bid or ask")\n'
            "    _check(orders)\n"
            "    if not orders:\n"
            "        return None\n"
            "    prices = [price for price, _quantity in orders]\n"
            '    if side == "bid":\n'
            "        return max(prices)\n"
            "    return min(prices)\n"
            "\n"
            "\n"
            "def match(bids, asks):\n"
            "    _check(bids)\n"
            "    _check(asks)\n"
            "    open_bids = sorted(bids, reverse=True)\n"
            "    open_asks = sorted(asks)\n"
            "    trades = []\n"
            "    volume = 0\n"
            "    while open_bids and open_asks:\n"
            "        bid_price, bid_quantity = open_bids[0]\n"
            "        ask_price, ask_quantity = open_asks[0]\n"
            "        if bid_price < ask_price:\n"
            "            break\n"
            "        filled = min(bid_quantity, ask_quantity)\n"
            "        trades.append((ask_price, filled))\n"
            "        volume = volume + filled\n"
            "        if bid_quantity == filled:\n"
            "            open_bids.pop(0)\n"
            "        else:\n"
            "            open_bids[0] = (bid_price, bid_quantity - filled)\n"
            "        if ask_quantity == filled:\n"
            "            open_asks.pop(0)\n"
            "        else:\n"
            "            open_asks[0] = (ask_price, ask_quantity - filled)\n"
            '    return {"trades": trades, "volume": volume}\n'
        ),
        visible_cases=[
            eq(
                "match([(10, 5)], [(9, 3)])",
                "{'trades': [(9, 3)], 'volume': 3}",
            )
        ],
        hidden_cases=[
            eq("best_price([(3, 1), (7, 2)], 'bid')", "7"),
            eq("best_price([], 'ask')", "None", boundary=True),
            eq(
                "match([(10, 2)], [(10, 2)])",
                "{'trades': [(10, 2)], 'volume': 2}",
                boundary=True,
            ),
            eq("match([(5, 1)], [(6, 1)])", "{'trades': [], 'volume': 0}", boundary=True),
            eq(
                "match([(10, 4)], [(8, 1), (9, 2)])",
                "{'trades': [(8, 1), (9, 2)], 'volume': 3}",
            ),
            raises("ValueError", "best_price([(1, 1)], 'middle')"),
            raises("ValueError", "match([(0, 1)], [(1, 1)])"),
        ],
    ),
    _p(
        problem_id="cg2-eval-03",
        family="fam-parsing",
        kind="code_generation",
        split="evaluation",
        title="Query-string parser with typed values",
        statement=(
            "Implement coerce(value) turning a string into an int when it is all "
            "digits (with an optional leading minus), into True/False for 'true' "
            "and 'false' ignoring case, and leaving it a string otherwise; and "
            "parse_query(text) turning 'a=1&b=true&a=2' into a dict where a "
            "repeated key maps to a list of its coerced values in order, and a "
            "single occurrence maps to the coerced value itself.\n\n"
            "A leading '?' is ignored. An empty query is an empty dict. A "
            "fragment with no '=' or an empty name raises ValueError."
        ),
        imports=["coerce", "parse_query"],
        starter="def coerce(value):\n    ...\n\n\ndef parse_query(text):\n    ...\n",
        reference=(
            "def coerce(value):\n"
            "    lowered = value.lower()\n"
            '    if lowered == "true":\n'
            "        return True\n"
            '    if lowered == "false":\n'
            "        return False\n"
            "    candidate = value\n"
            '    if candidate.startswith("-"):\n'
            "        candidate = candidate[1:]\n"
            "    if candidate.isdigit():\n"
            "        return int(value)\n"
            "    return value\n"
            "\n"
            "\n"
            "def parse_query(text):\n"
            '    stripped = text[1:] if text.startswith("?") else text\n'
            "    if not stripped:\n"
            "        return {}\n"
            "    collected = {}\n"
            "    order = []\n"
            '    for fragment in stripped.split("&"):\n'
            '        if "=" not in fragment:\n'
            '            raise ValueError("fragment has no value: " + fragment)\n'
            '        name, _, value = fragment.partition("=")\n'
            "        if not name:\n"
            '            raise ValueError("fragment has no name")\n'
            "        if name not in collected:\n"
            "            collected[name] = []\n"
            "            order.append(name)\n"
            "        collected[name].append(coerce(value))\n"
            "    result = {}\n"
            "    for name in order:\n"
            "        values = collected[name]\n"
            "        result[name] = values[0] if len(values) == 1 else values\n"
            "    return result\n"
        ),
        visible_cases=[
            eq("parse_query('a=1&b=hello')", "{'a': 1, 'b': 'hello'}"),
        ],
        hidden_cases=[
            eq("coerce('-12')", "-12"),
            eq("coerce('TRUE')", "True"),
            eq("parse_query('')", "{}", boundary=True),
            eq("parse_query('?x=1')", "{'x': 1}", boundary=True),
            eq("parse_query('a=1&a=2')", "{'a': [1, 2]}"),
            eq("parse_query('a=')", "{'a': ''}", boundary=True),
            raises("ValueError", "parse_query('a')"),
            raises("ValueError", "parse_query('=1')"),
        ],
    ),
    _p(
        problem_id="cg2-eval-04",
        family="fam-parsing",
        kind="code_generation",
        split="evaluation",
        title="Version comparison and constraints",
        statement=(
            "Implement parse_version(text) turning '1.4.2' into a (1, 4, 2) "
            "tuple, compare_versions(left, right) returning -1, 0 or 1, and "
            "satisfies(version, constraint) checking a constraint such as "
            "'>=1.4.0' or '==2.0.0'.\n\n"
            "constraint_report(version, constraints) returns a dict mapping each "
            "constraint to whether the version satisfies it.\n\n"
            "Supported operators are ==, !=, >=, <=, > and <. A version with a "
            "non-numeric or missing part, and a constraint with an unknown "
            "operator, both raise ValueError."
        ),
        imports=["parse_version", "compare_versions", "satisfies", "constraint_report"],
        starter=(
            "def parse_version(text):\n    ...\n\n\n"
            "def compare_versions(left, right):\n    ...\n\n\n"
            "def satisfies(version, constraint):\n    ...\n\n\n"
            "def constraint_report(version, constraints):\n    ...\n"
        ),
        reference=(
            "def parse_version(text):\n"
            '    parts = text.split(".")\n'
            "    if len(parts) != 3:\n"
            '        raise ValueError("a version needs three parts")\n'
            "    numbers = []\n"
            "    for part in parts:\n"
            "        if not part.isdigit():\n"
            '            raise ValueError("version parts must be numbers")\n'
            "        numbers.append(int(part))\n"
            "    return tuple(numbers)\n"
            "\n"
            "\n"
            "def compare_versions(left, right):\n"
            "    first = parse_version(left)\n"
            "    second = parse_version(right)\n"
            "    if first < second:\n"
            "        return -1\n"
            "    if first > second:\n"
            "        return 1\n"
            "    return 0\n"
            "\n"
            "\n"
            "def satisfies(version, constraint):\n"
            '    operators = ("==", "!=", ">=", "<=", ">", "<")\n'
            "    for operator in operators:\n"
            "        if constraint.startswith(operator):\n"
            "            wanted = constraint[len(operator) :].strip()\n"
            "            order = compare_versions(version, wanted)\n"
            '            if operator == "==":\n'
            "                return order == 0\n"
            '            if operator == "!=":\n'
            "                return order != 0\n"
            '            if operator == ">=":\n'
            "                return order >= 0\n"
            '            if operator == "<=":\n'
            "                return order <= 0\n"
            '            if operator == ">":\n'
            "                return order > 0\n"
            "            return order < 0\n"
            '    raise ValueError("unknown operator in " + constraint)\n'
            "\n"
            "\n"
            "def constraint_report(version, constraints):\n"
            "    report = {}\n"
            "    for constraint in constraints:\n"
            "        report[constraint] = satisfies(version, constraint)\n"
            "    return report\n"
        ),
        visible_cases=[
            eq("satisfies('1.4.2', '>=1.4.0')", "True"),
        ],
        hidden_cases=[
            eq("parse_version('0.0.1')", "(0, 0, 1)", boundary=True),
            eq("compare_versions('1.2.3', '1.2.3')", "0", boundary=True),
            eq("compare_versions('1.10.0', '1.9.0')", "1"),
            eq("satisfies('2.0.0', '<2.0.0')", "False", boundary=True),
            eq("satisfies('2.0.0', '!=1.0.0')", "True"),
            eq(
                "constraint_report('1.5.0', ['>=1.0.0', '<1.5.0'])",
                "{'>=1.0.0': True, '<1.5.0': False}",
            ),
            eq("constraint_report('1.0.0', [])", "{}", boundary=True),
            raises("ValueError", "parse_version('1.2')"),
            raises("ValueError", "parse_version('1.2.x')"),
            raises("ValueError", "satisfies('1.0.0', '~1.0.0')"),
        ],
    ),
    _p(
        problem_id="cg2-eval-05",
        family="fam-intervals",
        kind="code_generation",
        split="evaluation",
        title="Booking calendar with cancellation",
        statement=(
            "Implement a Calendar class over half-open [start, end) bookings, "
            "plus a helper conflicts(existing, candidate) reporting whether a "
            "candidate overlaps any existing booking.\n\n"
            "book(name, start, end) records a booking and returns True, or "
            "raises ValueError when it clashes with one already held, when the "
            "name is already booked, or when start is not before end. "
            "cancel(name) removes a booking and returns True, or False when the "
            "name is unknown. free_between(start, end) returns the sorted list "
            "of names whose bookings lie entirely inside the window. busy() "
            "returns the total booked length."
        ),
        imports=["Calendar", "conflicts"],
        starter="def conflicts(existing, candidate):\n    ...\n\n\nclass Calendar:\n    ...\n",
        reference=(
            "def conflicts(existing, candidate):\n"
            "    for start, end in existing:\n"
            "        if candidate[0] < end and start < candidate[1]:\n"
            "            return True\n"
            "    return False\n"
            "\n"
            "\n"
            "class Calendar:\n"
            "    def __init__(self):\n"
            "        self._bookings = {}\n"
            "\n"
            "    def book(self, name, start, end):\n"
            "        if start >= end:\n"
            '            raise ValueError("start must be before end")\n'
            "        if name in self._bookings:\n"
            '            raise ValueError("already booked: " + str(name))\n'
            "        if conflicts(list(self._bookings.values()), (start, end)):\n"
            '            raise ValueError("clashes with an existing booking")\n'
            "        self._bookings[name] = (start, end)\n"
            "        return True\n"
            "\n"
            "    def cancel(self, name):\n"
            "        if name not in self._bookings:\n"
            "            return False\n"
            "        del self._bookings[name]\n"
            "        return True\n"
            "\n"
            "    def free_between(self, start, end):\n"
            "        found = []\n"
            "        for name, booking in self._bookings.items():\n"
            "            if booking[0] >= start and booking[1] <= end:\n"
            "                found.append(name)\n"
            "        return sorted(found)\n"
            "\n"
            "    def busy(self):\n"
            "        total = 0\n"
            "        for start, end in self._bookings.values():\n"
            "            total = total + (end - start)\n"
            "        return total\n"
        ),
        visible_cases=[
            eq(
                "calendar.busy()",
                "5",
                setup=[
                    "calendar = Calendar()",
                    "calendar.book('a', 1, 4)",
                    "calendar.book('b', 6, 8)",
                ],
            )
        ],
        hidden_cases=[
            eq("conflicts([], (1, 2))", "False", boundary=True),
            eq("conflicts([(1, 3)], (3, 5))", "False", boundary=True),
            eq(
                "calendar.cancel('ghost')",
                "False",
                setup=["calendar = Calendar()"],
                boundary=True,
            ),
            eq(
                "calendar.free_between(0, 5)",
                "['a']",
                setup=[
                    "calendar = Calendar()",
                    "calendar.book('a', 1, 4)",
                    "calendar.book('b', 6, 9)",
                ],
            ),
            eq(
                "calendar.book('b', 4, 6)",
                "True",
                setup=["calendar = Calendar()", "calendar.book('a', 1, 4)"],
                boundary=True,
            ),
            raises(
                "ValueError",
                "calendar.book('b', 2, 5)",
                setup=["calendar = Calendar()", "calendar.book('a', 1, 4)"],
            ),
            raises(
                "ValueError",
                "calendar.book('a', 9, 10)",
                setup=["calendar = Calendar()", "calendar.book('a', 1, 4)"],
            ),
            raises("ValueError", "Calendar().book('a', 5, 5)"),
        ],
    ),
    _p(
        problem_id="cg2-eval-06",
        family="fam-intervals",
        kind="code_generation",
        split="evaluation",
        title="Coverage gaps in a window",
        statement=(
            "Implement clip(interval, window) trimming a half-open interval to a "
            "window and returning None when nothing is left, and "
            "gaps(intervals, window) returning the sorted list of uncovered "
            "sub-intervals of the window.\n\n"
            "coverage_report(intervals, window) returns a dict with 'covered' "
            "(how much of the window is covered) and 'gaps' (how many "
            "uncovered stretches there are).\n\n"
            "Intervals may overlap and arrive in any order. A window or interval "
            "whose start is not before its end raises ValueError."
        ),
        imports=["clip", "gaps", "coverage_report"],
        starter=(
            "def clip(interval, window):\n    ...\n\n\n"
            "def gaps(intervals, window):\n    ...\n\n\n"
            "def coverage_report(intervals, window):\n    ...\n"
        ),
        reference=(
            "def _check(pair):\n"
            "    start, end = pair\n"
            "    if start >= end:\n"
            '        raise ValueError("start must be before end")\n'
            "    return start, end\n"
            "\n"
            "\n"
            "def clip(interval, window):\n"
            "    start, end = _check(interval)\n"
            "    low, high = _check(window)\n"
            "    trimmed_start = max(start, low)\n"
            "    trimmed_end = min(end, high)\n"
            "    if trimmed_start >= trimmed_end:\n"
            "        return None\n"
            "    return (trimmed_start, trimmed_end)\n"
            "\n"
            "\n"
            "def gaps(intervals, window):\n"
            "    low, high = _check(window)\n"
            "    covered = []\n"
            "    for interval in intervals:\n"
            "        trimmed = clip(interval, window)\n"
            "        if trimmed is not None:\n"
            "            covered.append(trimmed)\n"
            "    covered.sort()\n"
            "    found = []\n"
            "    cursor = low\n"
            "    for start, end in covered:\n"
            "        if start > cursor:\n"
            "            found.append((cursor, start))\n"
            "        if end > cursor:\n"
            "            cursor = end\n"
            "    if cursor < high:\n"
            "        found.append((cursor, high))\n"
            "    return found\n"
            "\n"
            "\n"
            "def coverage_report(intervals, window):\n"
            "    low, high = _check(window)\n"
            "    uncovered = 0\n"
            "    holes = gaps(intervals, window)\n"
            "    for start, end in holes:\n"
            "        uncovered = uncovered + (end - start)\n"
            '    return {"covered": (high - low) - uncovered, "gaps": len(holes)}\n'
        ),
        visible_cases=[
            eq("gaps([(2, 4)], (0, 6))", "[(0, 2), (4, 6)]"),
        ],
        hidden_cases=[
            eq("clip((1, 5), (2, 3))", "(2, 3)"),
            eq("clip((1, 2), (5, 9))", "None", boundary=True),
            eq("gaps([], (0, 3))", "[(0, 3)]", boundary=True),
            eq("gaps([(0, 3)], (0, 3))", "[]", boundary=True),
            eq("gaps([(0, 2), (1, 4)], (0, 4))", "[]"),
            eq(
                "coverage_report([(2, 4)], (0, 6))",
                "{'covered': 2, 'gaps': 2}",
            ),
            eq("coverage_report([], (0, 5))", "{'covered': 0, 'gaps': 1}", boundary=True),
            raises("ValueError", "clip((3, 3), (0, 5))"),
            raises("ValueError", "gaps([], (5, 1))"),
        ],
    ),
    _p(
        problem_id="cg2-eval-07",
        family="fam-graph",
        kind="code_generation",
        split="evaluation",
        title="Topological build order",
        statement=(
            "Implement indegrees(graph) returning a dict from node to how many "
            "nodes depend on it being built first, and build_order(graph) "
            "returning a list of nodes in dependency order.\n\n"
            "graph maps a node to the list of nodes it depends on. Among nodes "
            "that are ready, pick the alphabetically smallest, so the order is "
            "deterministic. An unknown dependency and a cycle both raise "
            "ValueError."
        ),
        imports=["indegrees", "build_order"],
        starter="def indegrees(graph):\n    ...\n\n\ndef build_order(graph):\n    ...\n",
        reference=(
            "def indegrees(graph):\n"
            "    counts = {}\n"
            "    for node in graph:\n"
            "        counts[node] = 0\n"
            "    for node in graph:\n"
            "        for dependency in graph[node]:\n"
            "            if dependency not in graph:\n"
            '                raise ValueError("unknown dependency: " + str(dependency))\n'
            "            counts[node] = counts[node] + 1\n"
            "    return counts\n"
            "\n"
            "\n"
            "def build_order(graph):\n"
            "    remaining = indegrees(graph)\n"
            "    order = []\n"
            "    while remaining:\n"
            "        ready = []\n"
            "        for node, count in remaining.items():\n"
            "            if count == 0:\n"
            "                ready.append(node)\n"
            "        if not ready:\n"
            '            raise ValueError("the graph has a cycle")\n'
            "        chosen = sorted(ready)[0]\n"
            "        order.append(chosen)\n"
            "        del remaining[chosen]\n"
            "        for node in remaining:\n"
            "            if chosen in graph[node]:\n"
            "                remaining[node] = remaining[node] - 1\n"
            "    return order\n"
        ),
        visible_cases=[
            eq("build_order({'app': ['lib'], 'lib': []})", "['lib', 'app']"),
        ],
        hidden_cases=[
            eq("indegrees({'a': [], 'b': ['a']})", "{'a': 0, 'b': 1}"),
            eq("build_order({})", "[]", boundary=True),
            eq("build_order({'a': []})", "['a']", boundary=True),
            eq("build_order({'b': [], 'a': []})", "['a', 'b']"),
            eq("build_order({'c': ['a', 'b'], 'a': [], 'b': ['a']})", "['a', 'b', 'c']"),
            raises("ValueError", "build_order({'a': ['ghost']})"),
            raises("ValueError", "build_order({'a': ['b'], 'b': ['a']})"),
        ],
    ),
    _p(
        problem_id="cg2-eval-08",
        family="fam-graph",
        kind="code_generation",
        split="evaluation",
        title="Shortest hop count",
        statement=(
            "Implement neighbours_of(graph, node) returning a node's neighbours "
            "sorted, and hops(graph, start, goal) returning the fewest edges "
            "between two nodes, or None when the goal is unreachable.\n\n"
            "graph maps a node to a list of neighbours and the edges are "
            "one-way. hops(graph, x, x) is 0. An unknown start or goal raises "
            "KeyError."
        ),
        imports=["neighbours_of", "hops"],
        starter=(
            "def neighbours_of(graph, node):\n    ...\n\n\ndef hops(graph, start, goal):\n    ...\n"
        ),
        reference=(
            "def neighbours_of(graph, node):\n"
            "    if node not in graph:\n"
            "        raise KeyError(node)\n"
            "    return sorted(graph[node])\n"
            "\n"
            "\n"
            "def hops(graph, start, goal):\n"
            "    if start not in graph:\n"
            "        raise KeyError(start)\n"
            "    if goal not in graph:\n"
            "        raise KeyError(goal)\n"
            "    if start == goal:\n"
            "        return 0\n"
            "    seen = set()\n"
            "    seen.add(start)\n"
            "    frontier = [start]\n"
            "    distance = 0\n"
            "    while frontier:\n"
            "        distance = distance + 1\n"
            "        following = []\n"
            "        for node in frontier:\n"
            "            for neighbour in neighbours_of(graph, node):\n"
            "                if neighbour == goal:\n"
            "                    return distance\n"
            "                if neighbour not in seen:\n"
            "                    seen.add(neighbour)\n"
            "                    following.append(neighbour)\n"
            "        frontier = following\n"
            "    return None\n"
        ),
        visible_cases=[
            eq("hops({'a': ['b'], 'b': ['c'], 'c': []}, 'a', 'c')", "2"),
        ],
        hidden_cases=[
            eq("neighbours_of({'a': ['c', 'b']}, 'a')", "['b', 'c']"),
            eq("hops({'a': []}, 'a', 'a')", "0", boundary=True),
            eq("hops({'a': [], 'b': []}, 'a', 'b')", "None", boundary=True),
            eq("hops({'a': ['b'], 'b': ['a']}, 'a', 'b')", "1", boundary=True),
            raises("KeyError", "neighbours_of({'a': []}, 'zz')"),
            raises("KeyError", "hops({'a': []}, 'a', 'zz')"),
        ],
    ),
    _p(
        problem_id="cg2-eval-09",
        family="fam-text",
        kind="code_generation",
        split="evaluation",
        title="Template rendering with defaults",
        statement=(
            "Implement find_placeholders(template) returning the placeholder "
            "names in '{name}' braces, in first-seen order without repeats, and "
            "render(template, values, defaults) substituting them.\n\n"
            "resolve(template, values, defaults) returns the dict of the "
            "template's placeholder names to the values that will be "
            "substituted, and render uses it.\n\n"
            "A placeholder missing from values falls back to defaults; one "
            "missing from both raises KeyError. An unclosed brace raises "
            "ValueError. Literal braces are not supported and need not be "
            "handled."
        ),
        imports=["find_placeholders", "render", "resolve"],
        starter=(
            "def find_placeholders(template):\n    ...\n\n\n"
            "def resolve(template, values, defaults):\n    ...\n\n\n"
            "def render(template, values, defaults):\n    ...\n"
        ),
        reference=(
            "def find_placeholders(template):\n"
            "    names = []\n"
            "    index = 0\n"
            "    while index < len(template):\n"
            '        if template[index] == "{":\n'
            '            close = template.find("}", index)\n'
            "            if close == -1:\n"
            '                raise ValueError("unclosed placeholder")\n'
            "            name = template[index + 1 : close]\n"
            "            if name not in names:\n"
            "                names.append(name)\n"
            "            index = close + 1\n"
            "        else:\n"
            "            index = index + 1\n"
            "    return names\n"
            "\n"
            "\n"
            "def resolve(template, values, defaults):\n"
            "    resolved = {}\n"
            "    for name in find_placeholders(template):\n"
            "        if name in values:\n"
            "            resolved[name] = values[name]\n"
            "        elif name in defaults:\n"
            "            resolved[name] = defaults[name]\n"
            "        else:\n"
            "            raise KeyError(name)\n"
            "    return resolved\n"
            "\n"
            "\n"
            "def render(template, values, defaults):\n"
            "    rendered = template\n"
            "    for name, value in resolve(template, values, defaults).items():\n"
            '        rendered = rendered.replace("{" + name + "}", str(value))\n'
            "    return rendered\n"
        ),
        visible_cases=[
            eq(
                "render('hi {name}', {'name': 'ada'}, {})",
                "'hi ada'",
            ),
        ],
        hidden_cases=[
            eq("find_placeholders('')", "[]", boundary=True),
            eq("find_placeholders('{a} {b} {a}')", "['a', 'b']"),
            eq("render('{a}{a}', {}, {'a': 2})", "'22'", boundary=True),
            eq("render('none here', {}, {})", "'none here'", boundary=True),
            eq("resolve('{a}', {'a': 1}, {'a': 2})", "{'a': 1}"),
            raises("ValueError", "find_placeholders('{oops')"),
            raises("KeyError", "render('{missing}', {}, {})"),
        ],
    ),
    _p(
        problem_id="cg2-eval-10",
        family="fam-text",
        kind="code_generation",
        split="evaluation",
        title="Log line summary",
        statement=(
            "Implement parse_line(line) turning 'LEVEL message' into a "
            "(level, message) pair with the level upper-cased, and "
            "summarise(lines, minimum_level) returning a dict with 'counts' (a "
            "dict from level to how many lines had it, at or above the minimum) "
            "and 'first' (the first such message, or None).\n\n"
            "The severity order is DEBUG, INFO, WARNING, ERROR. An unknown level "
            "and a line with no message both raise ValueError."
        ),
        imports=["parse_line", "summarise"],
        starter=(
            "def parse_line(line):\n    ...\n\n\ndef summarise(lines, minimum_level):\n    ...\n"
        ),
        reference=(
            'LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]\n'
            "\n"
            "\n"
            "def parse_line(line):\n"
            "    parts = line.split(None, 1)\n"
            "    if len(parts) != 2:\n"
            '        raise ValueError("a line needs a level and a message")\n'
            "    level = parts[0].upper()\n"
            "    if level not in LEVELS:\n"
            '        raise ValueError("unknown level: " + parts[0])\n'
            "    return level, parts[1]\n"
            "\n"
            "\n"
            "def summarise(lines, minimum_level):\n"
            "    minimum = minimum_level.upper()\n"
            "    if minimum not in LEVELS:\n"
            '        raise ValueError("unknown level: " + minimum_level)\n'
            "    threshold = LEVELS.index(minimum)\n"
            "    counts = {}\n"
            "    first = None\n"
            "    for line in lines:\n"
            "        level, message = parse_line(line)\n"
            "        if LEVELS.index(level) < threshold:\n"
            "            continue\n"
            "        counts[level] = counts.get(level, 0) + 1\n"
            "        if first is None:\n"
            "            first = message\n"
            '    return {"counts": counts, "first": first}\n'
        ),
        visible_cases=[
            eq(
                "summarise(['info started', 'error boom'], 'warning')",
                "{'counts': {'ERROR': 1}, 'first': 'boom'}",
            ),
        ],
        hidden_cases=[
            eq("parse_line('Error disk full')", "('ERROR', 'disk full')"),
            eq("summarise([], 'debug')", "{'counts': {}, 'first': None}", boundary=True),
            eq(
                "summarise(['debug a', 'info b'], 'debug')",
                "{'counts': {'DEBUG': 1, 'INFO': 1}, 'first': 'a'}",
                boundary=True,
            ),
            eq(
                "summarise(['debug a'], 'error')",
                "{'counts': {}, 'first': None}",
                boundary=True,
            ),
            raises("ValueError", "parse_line('INFO')"),
            raises("ValueError", "parse_line('TRACE something')"),
            raises("ValueError", "summarise([], 'loud')"),
        ],
    ),
    _p(
        problem_id="cg2-eval-11",
        family="fam-scheduling",
        kind="code_generation",
        split="evaluation",
        title="Least-recently-used cache",
        statement=(
            "Implement an LruCache class with a fixed capacity, plus a helper "
            "evict_order(cache) returning its keys from least to most recently "
            "used.\n\n"
            "get(key) returns the value and marks it most recently used, or "
            "raises KeyError. put(key, value) inserts or updates, marking it "
            "most recently used and evicting the least recently used entry when "
            "the capacity is exceeded. size() returns the number of entries. A "
            "capacity below 1 raises ValueError."
        ),
        imports=["LruCache", "evict_order"],
        starter="class LruCache:\n    ...\n\n\ndef evict_order(cache):\n    ...\n",
        reference=(
            "class LruCache:\n"
            "    def __init__(self, capacity):\n"
            "        if capacity < 1:\n"
            '            raise ValueError("capacity must be at least 1")\n'
            "        self.capacity = capacity\n"
            "        self._values = {}\n"
            "        self._order = []\n"
            "\n"
            "    def _touch(self, key):\n"
            "        if key in self._order:\n"
            "            self._order.remove(key)\n"
            "        self._order.append(key)\n"
            "\n"
            "    def size(self):\n"
            "        return len(self._values)\n"
            "\n"
            "    def keys_by_age(self):\n"
            "        return list(self._order)\n"
            "\n"
            "    def get(self, key):\n"
            "        if key not in self._values:\n"
            "            raise KeyError(key)\n"
            "        self._touch(key)\n"
            "        return self._values[key]\n"
            "\n"
            "    def put(self, key, value):\n"
            "        self._values[key] = value\n"
            "        self._touch(key)\n"
            "        while len(self._values) > self.capacity:\n"
            "            oldest = self._order.pop(0)\n"
            "            del self._values[oldest]\n"
            "        return self.size()\n"
            "\n"
            "\n"
            "def evict_order(cache):\n"
            "    return cache.keys_by_age()\n"
        ),
        visible_cases=[
            eq(
                "evict_order(cache)",
                "['b', 'a']",
                setup=[
                    "cache = LruCache(2)",
                    "cache.put('a', 1)",
                    "cache.put('b', 2)",
                    "cache.get('a')",
                ],
            ),
        ],
        hidden_cases=[
            eq(
                "cache.size()",
                "1",
                setup=["cache = LruCache(1)", "cache.put('a', 1)", "cache.put('b', 2)"],
                boundary=True,
            ),
            eq(
                "evict_order(cache)",
                "['b']",
                setup=["cache = LruCache(1)", "cache.put('a', 1)", "cache.put('b', 2)"],
                boundary=True,
            ),
            eq(
                "cache.get('a')",
                "9",
                setup=["cache = LruCache(2)", "cache.put('a', 1)", "cache.put('a', 9)"],
            ),
            eq("evict_order(LruCache(3))", "[]", boundary=True),
            raises("ValueError", "LruCache(0)"),
            raises("KeyError", "LruCache(2).get('nope')"),
        ],
    ),
    _p(
        problem_id="cg2-eval-12",
        family="fam-scheduling",
        kind="code_generation",
        split="evaluation",
        title="Round-robin worker assignment",
        statement=(
            "Implement plan(tasks, workers) handing tasks to workers in "
            "round-robin order and returning a dict from worker to their list of "
            "tasks, in order, and load_balance(assignment) returning a dict with "
            "'busiest', 'idlest' and 'spread' (their difference in task count), "
            "breaking ties alphabetically.\n\n"
            "task_counts(assignment) returns (worker, count) pairs sorted by "
            "worker, and load_balance uses it.\n\n"
            "Every worker appears in the plan even with no tasks. An empty "
            "worker list, or a duplicated worker name, raises ValueError."
        ),
        imports=["plan", "load_balance", "task_counts"],
        starter=(
            "def plan(tasks, workers):\n    ...\n\n\n"
            "def task_counts(assignment):\n    ...\n\n\n"
            "def load_balance(assignment):\n    ...\n"
        ),
        reference=(
            "def plan(tasks, workers):\n"
            "    if not workers:\n"
            '        raise ValueError("at least one worker is required")\n'
            "    if len(set(workers)) != len(workers):\n"
            '        raise ValueError("worker names must be unique")\n'
            "    assignment = {}\n"
            "    for worker in workers:\n"
            "        assignment[worker] = []\n"
            "    position = 0\n"
            "    for task in tasks:\n"
            "        worker = workers[position % len(workers)]\n"
            "        assignment[worker].append(task)\n"
            "        position = position + 1\n"
            "    return assignment\n"
            "\n"
            "\n"
            "def task_counts(assignment):\n"
            "    counts = []\n"
            "    for worker in sorted(assignment):\n"
            "        counts.append((worker, len(assignment[worker])))\n"
            "    return counts\n"
            "\n"
            "\n"
            "def load_balance(assignment):\n"
            "    if not assignment:\n"
            '        raise ValueError("assignment must not be empty")\n'
            "    counts = task_counts(assignment)\n"
            "    busiest = counts[0]\n"
            "    idlest = counts[0]\n"
            "    for worker, count in counts:\n"
            "        if count > busiest[1]:\n"
            "            busiest = (worker, count)\n"
            "        if count < idlest[1]:\n"
            "            idlest = (worker, count)\n"
            "    return {\n"
            '        "busiest": busiest[0],\n'
            '        "idlest": idlest[0],\n'
            '        "spread": busiest[1] - idlest[1],\n'
            "    }\n"
        ),
        visible_cases=[
            eq(
                "plan(['t1', 't2', 't3'], ['a', 'b'])",
                "{'a': ['t1', 't3'], 'b': ['t2']}",
            ),
        ],
        hidden_cases=[
            eq("plan([], ['a'])", "{'a': []}", boundary=True),
            eq(
                "load_balance({'a': ['x', 'y'], 'b': []})",
                "{'busiest': 'a', 'idlest': 'b', 'spread': 2}",
            ),
            eq(
                "load_balance({'a': ['x'], 'b': ['y']})",
                "{'busiest': 'a', 'idlest': 'a', 'spread': 0}",
                boundary=True,
            ),
            eq("plan(['t1'], ['a', 'b'])", "{'a': ['t1'], 'b': []}", boundary=True),
            eq("task_counts({'b': [], 'a': ['x']})", "[('a', 1), ('b', 0)]"),
            raises("ValueError", "plan(['t'], [])"),
            raises("ValueError", "plan(['t'], ['a', 'a'])"),
            raises("ValueError", "load_balance({})"),
        ],
    ),
    # ====================== HELD OUT: debugging (12) =======================
    _p(
        problem_id="db2-eval-01",
        family="fam-inventory",
        kind="debugging",
        split="evaluation",
        title="Repair a reorder-point report",
        statement=(
            "The module below decides what to reorder. reorder_quantity(level, "
            "reorder_point, target) returns how many units to order so a line "
            "reaches its target, or 0 when the level is above the reorder point. "
            "report(stock, reorder_point, target) returns a dict from SKU to the "
            "quantity to order, omitting SKUs that need nothing.\n\n"
            "A negative level, or a target below the reorder point, is invalid. "
            "One test fails; repair the module."
        ),
        imports=["reorder_quantity", "report"],
        starter="",
        reference=(
            "def _validate(level, reorder_point, target):\n"
            "    if level < 0:\n"
            '        raise ValueError("level cannot be negative")\n'
            "    if target < reorder_point:\n"
            '        raise ValueError("target must be at least the reorder point")\n'
            "\n"
            "\n"
            "def reorder_quantity(level, reorder_point, target):\n"
            "    _validate(level, reorder_point, target)\n"
            "    if level > reorder_point:\n"
            "        return 0\n"
            "    return target - level\n"
            "\n"
            "\n"
            "def report(stock, reorder_point, target):\n"
            "    needed = {}\n"
            "    for sku, level in stock.items():\n"
            "        quantity = reorder_quantity(level, reorder_point, target)\n"
            "        if quantity > 0:\n"
            "            needed[sku] = quantity\n"
            "    return needed\n"
        ),
        visible_cases=[
            eq("reorder_quantity(2, 5, 10)", "8"),
            eq("report({'a': 2, 'b': 9}, 5, 10)", "{'a': 8}"),
        ],
        hidden_cases=[
            eq("reorder_quantity(5, 5, 10)", "5", boundary=True),
            eq("reorder_quantity(6, 5, 10)", "0", boundary=True),
            eq("reorder_quantity(10, 5, 10)", "0", boundary=True),
            eq("report({}, 1, 2)", "{}", boundary=True),
            raises("ValueError", "reorder_quantity(-1, 5, 10)"),
            raises("ValueError", "reorder_quantity(1, 5, 4)"),
        ],
    ),
    _p(
        problem_id="db2-eval-02",
        family="fam-inventory",
        kind="debugging",
        split="evaluation",
        title="Repair a tiered pricing calculator",
        statement=(
            "The module below prices by volume tier. tier_for(quantity, tiers) "
            "picks the highest tier whose minimum quantity the order reaches, "
            "where tiers is a list of (minimum, unit_price) pairs in ascending "
            "order. quote(quantity, tiers) returns a dict with 'unit_price' and "
            "'total'.\n\n"
            "A non-positive quantity, and an order below the first tier, are "
            "invalid. One test fails; repair the module."
        ),
        imports=["tier_for", "quote"],
        starter="",
        reference=(
            "def tier_for(quantity, tiers):\n"
            "    if quantity <= 0:\n"
            '        raise ValueError("quantity must be positive")\n'
            "    chosen = None\n"
            "    for minimum, unit_price in tiers:\n"
            "        if quantity >= minimum:\n"
            "            chosen = (minimum, unit_price)\n"
            "    if chosen is None:\n"
            '        raise ValueError("quantity is below the lowest tier")\n'
            "    return chosen\n"
            "\n"
            "\n"
            "def quote(quantity, tiers):\n"
            "    minimum, unit_price = tier_for(quantity, tiers)\n"
            "    total = unit_price * quantity\n"
            '    return {"unit_price": unit_price, "total": total}\n'
        ),
        visible_cases=[
            eq("tier_for(12, [(1, 10), (10, 8)])", "(10, 8)"),
            eq("quote(12, [(1, 10), (10, 8)])", "{'unit_price': 8, 'total': 96}"),
        ],
        hidden_cases=[
            eq("tier_for(1, [(1, 10), (10, 8)])", "(1, 10)", boundary=True),
            eq("tier_for(10, [(1, 10), (10, 8)])", "(10, 8)", boundary=True),
            eq("tier_for(9, [(1, 10), (10, 8)])", "(1, 10)", boundary=True),
            eq("quote(2, [(1, 5)])", "{'unit_price': 5, 'total': 10}"),
            raises("ValueError", "tier_for(0, [(1, 5)])"),
            raises("ValueError", "tier_for(2, [(5, 5)])"),
        ],
    ),
    _p(
        problem_id="db2-eval-03",
        family="fam-parsing",
        kind="debugging",
        split="evaluation",
        title="Repair a fixed-width record reader",
        statement=(
            "The module below reads fixed-width records. field_slices(widths) "
            "turns a list of column widths into (start, end) slices. "
            "read_record(line, widths, names) returns a dict from name to the "
            "stripped field at each slice.\n\n"
            "A line shorter than the total width, and mismatched widths and "
            "names, are invalid. One test fails; repair the module."
        ),
        imports=["field_slices", "read_record"],
        starter="",
        reference=(
            "def field_slices(widths):\n"
            "    slices = []\n"
            "    start = 0\n"
            "    for width in widths:\n"
            "        if width <= 0:\n"
            '            raise ValueError("widths must be positive")\n'
            "        slices.append((start, start + width))\n"
            "        start = start + width\n"
            "    return slices\n"
            "\n"
            "\n"
            "def read_record(line, widths, names):\n"
            "    if len(widths) != len(names):\n"
            '        raise ValueError("widths and names must match")\n'
            "    slices = field_slices(widths)\n"
            "    total = 0\n"
            "    for width in widths:\n"
            "        total = total + width\n"
            "    if len(line) < total:\n"
            '        raise ValueError("line is too short")\n'
            "    record = {}\n"
            "    index = 0\n"
            "    while index < len(names):\n"
            "        start, end = slices[index]\n"
            "        record[names[index]] = line[start:end].strip()\n"
            "        index = index + 1\n"
            "    return record\n"
        ),
        visible_cases=[
            eq("field_slices([2, 3])", "[(0, 2), (2, 5)]"),
            eq("read_record('ab cde', [2, 4], ['x', 'y'])", "{'x': 'ab', 'y': 'cde'}"),
        ],
        hidden_cases=[
            eq("field_slices([])", "[]", boundary=True),
            eq("read_record('ab', [2], ['x'])", "{'x': 'ab'}", boundary=True),
            eq("read_record('a  b ', [1, 4], ['p', 'q'])", "{'p': 'a', 'q': 'b'}"),
            eq("read_record('', [], [])", "{}", boundary=True),
            raises("ValueError", "read_record('a', [2], ['x'])"),
            raises("ValueError", "read_record('abc', [1, 2], ['x'])"),
            raises("ValueError", "field_slices([0])"),
        ],
    ),
    _p(
        problem_id="db2-eval-04",
        family="fam-parsing",
        kind="debugging",
        split="evaluation",
        title="Repair a duration parser",
        statement=(
            "The module below parses durations such as '1h30m15s' into seconds. "
            "parse_part(number, unit) converts one component; parse_duration"
            "(text) sums the components in order.\n\n"
            "Valid units are h, m and s. An unknown unit, an empty string and a "
            "component with no digits are all invalid. One test fails; repair "
            "the module."
        ),
        imports=["parse_part", "parse_duration"],
        starter="",
        reference=(
            'UNITS = {"h": 3600, "m": 60, "s": 1}\n'
            "\n"
            "\n"
            "def parse_part(number, unit):\n"
            "    if unit not in UNITS:\n"
            '        raise ValueError("unknown unit: " + unit)\n'
            "    if not number:\n"
            '        raise ValueError("missing number")\n'
            "    return int(number) * UNITS[unit]\n"
            "\n"
            "\n"
            "def parse_duration(text):\n"
            "    if not text:\n"
            '        raise ValueError("empty duration")\n'
            "    total = 0\n"
            '    digits = ""\n'
            "    for character in text:\n"
            "        if character.isdigit():\n"
            "            digits = digits + character\n"
            "        else:\n"
            "            total = total + parse_part(digits, character)\n"
            '            digits = ""\n'
            "    if digits:\n"
            '        raise ValueError("trailing number without a unit")\n'
            "    return total\n"
        ),
        visible_cases=[
            eq("parse_part('2', 'm')", "120"),
            eq("parse_duration('1h30m')", "5400"),
        ],
        hidden_cases=[
            eq("parse_duration('45s')", "45", boundary=True),
            eq("parse_duration('1h')", "3600", boundary=True),
            eq("parse_duration('0s')", "0", boundary=True),
            eq("parse_duration('1h30m15s')", "5415"),
            raises("ValueError", "parse_duration('')"),
            raises("ValueError", "parse_duration('10')"),
            raises("ValueError", "parse_duration('5x')"),
        ],
    ),
    _p(
        problem_id="db2-eval-05",
        family="fam-intervals",
        kind="debugging",
        split="evaluation",
        title="Repair an overlap-count sweep",
        statement=(
            "The module below counts concurrent events. boundaries(intervals) "
            "turns half-open [start, end) intervals into sorted (position, "
            "delta) events, where a start is +1 and an end is -1 and an end at a "
            "position is processed before a start there. peak_overlap"
            "(intervals) returns the greatest number of intervals open at once.\n\n"
            "overlap_report(intervals) returns a dict with 'peak' and 'events' "
            "(how many boundary events there were).\n\n"
            "An interval whose start is not before its end is invalid. One test "
            "fails; repair the module."
        ),
        imports=["boundaries", "peak_overlap", "overlap_report"],
        starter="",
        reference=(
            "def boundaries(intervals):\n"
            "    events = []\n"
            "    for start, end in intervals:\n"
            "        if start >= end:\n"
            '            raise ValueError("start must be before end")\n'
            "        events.append((start, 1))\n"
            "        events.append((end, -1))\n"
            "    events.sort(key=lambda event: (event[0], event[1]))\n"
            "    return events\n"
            "\n"
            "\n"
            "def peak_overlap(intervals):\n"
            "    open_count = 0\n"
            "    peak = 0\n"
            "    for _position, delta in boundaries(intervals):\n"
            "        open_count = open_count + delta\n"
            "        if open_count > peak:\n"
            "            peak = open_count\n"
            "    return peak\n"
            "\n"
            "\n"
            "def overlap_report(intervals):\n"
            "    events = boundaries(intervals)\n"
            '    return {"peak": peak_overlap(intervals), "events": len(events)}\n'
        ),
        visible_cases=[
            eq("boundaries([(1, 3)])", "[(1, 1), (3, -1)]"),
            eq("peak_overlap([(1, 4), (2, 5), (6, 7)])", "2"),
        ],
        hidden_cases=[
            eq("peak_overlap([])", "0", boundary=True),
            eq("peak_overlap([(1, 2), (2, 3)])", "1", boundary=True),
            eq("peak_overlap([(1, 9)])", "1", boundary=True),
            eq("peak_overlap([(1, 5), (2, 6), (3, 7)])", "3"),
            eq("overlap_report([(1, 4), (2, 5)])", "{'peak': 2, 'events': 4}"),
            eq("overlap_report([])", "{'peak': 0, 'events': 0}", boundary=True),
            raises("ValueError", "peak_overlap([(2, 2)])"),
            raises("ValueError", "boundaries([(5, 1)])"),
        ],
    ),
    _p(
        problem_id="db2-eval-06",
        family="fam-intervals",
        kind="debugging",
        split="evaluation",
        title="Repair a billing-window splitter",
        statement=(
            "The module below splits a usage window into billing periods. "
            "period_bounds(start, end, size) returns the list of half-open "
            "periods of length size covering [start, end), with a final short "
            "period if the window does not divide evenly. usage_by_period"
            "(start, end, size) returns a dict from period start to that "
            "period's length.\n\n"
            "A non-positive size, and a window whose start is not before its "
            "end, are invalid. One test fails; repair the module."
        ),
        imports=["period_bounds", "usage_by_period"],
        starter="",
        reference=(
            "def period_bounds(start, end, size):\n"
            "    if size <= 0:\n"
            '        raise ValueError("size must be positive")\n'
            "    if start >= end:\n"
            '        raise ValueError("start must be before end")\n'
            "    periods = []\n"
            "    cursor = start\n"
            "    while cursor < end:\n"
            "        stop = cursor + size\n"
            "        if stop > end:\n"
            "            stop = end\n"
            "        periods.append((cursor, stop))\n"
            "        cursor = stop\n"
            "    return periods\n"
            "\n"
            "\n"
            "def usage_by_period(start, end, size):\n"
            "    usage = {}\n"
            "    for period_start, period_end in period_bounds(start, end, size):\n"
            "        usage[period_start] = period_end - period_start\n"
            "    return usage\n"
        ),
        visible_cases=[
            eq("period_bounds(0, 5, 2)", "[(0, 2), (2, 4), (4, 5)]"),
            eq("usage_by_period(0, 5, 2)", "{0: 2, 2: 2, 4: 1}"),
        ],
        hidden_cases=[
            eq("period_bounds(0, 4, 2)", "[(0, 2), (2, 4)]", boundary=True),
            eq("period_bounds(0, 1, 5)", "[(0, 1)]", boundary=True),
            eq("usage_by_period(3, 4, 1)", "{3: 1}", boundary=True),
            eq("usage_by_period(0, 6, 3)", "{0: 3, 3: 3}"),
            raises("ValueError", "period_bounds(0, 5, 0)"),
            raises("ValueError", "period_bounds(5, 5, 1)"),
        ],
    ),
    _p(
        problem_id="db2-eval-07",
        family="fam-graph",
        kind="debugging",
        split="evaluation",
        title="Repair a transitive-closure builder",
        statement=(
            "The module below expands direct permissions into inherited ones. "
            "direct(graph, role) returns a role's direct parents. "
            "all_roles(graph, role) returns the sorted list of every role "
            "inherited transitively, including the role itself.\n\n"
            "An unknown role raises KeyError, and cycles must not loop forever. "
            "One test fails; repair the module."
        ),
        imports=["direct", "all_roles"],
        starter="",
        reference=(
            "def direct(graph, role):\n"
            "    if role not in graph:\n"
            "        raise KeyError(role)\n"
            "    return list(graph[role])\n"
            "\n"
            "\n"
            "def all_roles(graph, role):\n"
            "    seen = set()\n"
            "    seen.add(role)\n"
            "    pending = direct(graph, role)\n"
            "    while pending:\n"
            "        current = pending.pop()\n"
            "        if current in seen:\n"
            "            continue\n"
            "        seen.add(current)\n"
            "        for parent in direct(graph, current):\n"
            "            if parent not in seen:\n"
            "                pending.append(parent)\n"
            "    return sorted(seen)\n"
        ),
        visible_cases=[
            eq("direct({'a': ['b'], 'b': []}, 'a')", "['b']"),
            eq("all_roles({'a': ['b'], 'b': ['c'], 'c': []}, 'a')", "['a', 'b', 'c']"),
        ],
        hidden_cases=[
            eq("all_roles({'a': []}, 'a')", "['a']", boundary=True),
            eq("all_roles({'a': ['a']}, 'a')", "['a']", boundary=True),
            eq("all_roles({'a': ['b'], 'b': ['a']}, 'b')", "['a', 'b']", boundary=True),
            eq(
                "all_roles({'a': ['b', 'c'], 'b': [], 'c': ['b']}, 'a')",
                "['a', 'b', 'c']",
            ),
            raises("KeyError", "direct({'a': []}, 'zz')"),
            raises("KeyError", "all_roles({'a': ['ghost']}, 'a')"),
        ],
    ),
    _p(
        problem_id="db2-eval-08",
        family="fam-graph",
        kind="debugging",
        split="evaluation",
        title="Repair a connected-component labeller",
        statement=(
            "The module below groups nodes of an undirected graph. "
            "adjacency(edges) turns (a, b) pairs into a symmetric adjacency "
            "dict. components(edges) returns the components as a sorted list of "
            "sorted node lists.\n\n"
            "An edge that is not a pair is invalid. One test fails; repair the "
            "module."
        ),
        imports=["adjacency", "components"],
        starter="",
        reference=(
            "def adjacency(edges):\n"
            "    graph = {}\n"
            "    for edge in edges:\n"
            "        if len(edge) != 2:\n"
            '            raise ValueError("an edge needs two nodes")\n'
            "        first, second = edge\n"
            "        graph.setdefault(first, [])\n"
            "        graph.setdefault(second, [])\n"
            "        graph[first].append(second)\n"
            "        graph[second].append(first)\n"
            "    return graph\n"
            "\n"
            "\n"
            "def components(edges):\n"
            "    graph = adjacency(edges)\n"
            "    seen = set()\n"
            "    found = []\n"
            "    for node in sorted(graph):\n"
            "        if node in seen:\n"
            "            continue\n"
            "        group = []\n"
            "        stack = [node]\n"
            "        while stack:\n"
            "            current = stack.pop()\n"
            "            if current in seen:\n"
            "                continue\n"
            "            seen.add(current)\n"
            "            group.append(current)\n"
            "            for neighbour in graph[current]:\n"
            "                if neighbour not in seen:\n"
            "                    stack.append(neighbour)\n"
            "        found.append(sorted(group))\n"
            "    return sorted(found)\n"
        ),
        visible_cases=[
            eq("adjacency([('a', 'b')])", "{'a': ['b'], 'b': ['a']}"),
            eq("components([('a', 'b'), ('c', 'd')])", "[['a', 'b'], ['c', 'd']]"),
        ],
        hidden_cases=[
            eq("components([])", "[]", boundary=True),
            eq("components([('a', 'a')])", "[['a']]", boundary=True),
            eq("components([('a', 'b'), ('b', 'c')])", "[['a', 'b', 'c']]"),
            eq(
                "components([('x', 'y'), ('a', 'b'), ('y', 'z')])",
                "[['a', 'b'], ['x', 'y', 'z']]",
            ),
            raises("ValueError", "adjacency([('a',)])"),
            raises("ValueError", "components([('a', 'b', 'c')])"),
        ],
    ),
    _p(
        problem_id="db2-eval-09",
        family="fam-text",
        kind="debugging",
        split="evaluation",
        title="Repair a column formatter",
        statement=(
            "The module below lays out a table. column_widths(rows) returns the "
            "widest cell in each column. format_table(rows) pads every cell to "
            "its column width and joins them with ' | ', returning the list of "
            "formatted lines.\n\n"
            "layout(rows) returns a dict with 'widths' and 'lines' (the number "
            "of formatted lines).\n\n"
            "Rows of differing lengths, and an empty table, are invalid. One "
            "test fails; repair the module."
        ),
        imports=["column_widths", "format_table", "layout"],
        starter="",
        reference=(
            "def column_widths(rows):\n"
            "    if not rows:\n"
            '        raise ValueError("no rows")\n'
            "    expected = len(rows[0])\n"
            "    widths = []\n"
            "    for _index in range(expected):\n"
            "        widths.append(0)\n"
            "    for row in rows:\n"
            "        if len(row) != expected:\n"
            '            raise ValueError("rows must have the same length")\n'
            "        position = 0\n"
            "        while position < expected:\n"
            "            size = len(str(row[position]))\n"
            "            if size > widths[position]:\n"
            "                widths[position] = size\n"
            "            position = position + 1\n"
            "    return widths\n"
            "\n"
            "\n"
            "def format_table(rows):\n"
            "    widths = column_widths(rows)\n"
            "    lines = []\n"
            "    for row in rows:\n"
            "        cells = []\n"
            "        position = 0\n"
            "        for cell in row:\n"
            "            cells.append(str(cell).ljust(widths[position]))\n"
            "            position = position + 1\n"
            '        lines.append(" | ".join(cells))\n'
            "    return lines\n"
            "\n"
            "\n"
            "def layout(rows):\n"
            "    widths = column_widths(rows)\n"
            "    lines = format_table(rows)\n"
            '    return {"widths": widths, "lines": len(lines)}\n'
        ),
        visible_cases=[
            eq("column_widths([['a', 'bbb'], ['cc', 'd']])", "[2, 3]"),
            eq("format_table([['a', 'bbb'], ['cc', 'd']])", "['a  | bbb', 'cc | d  ']"),
        ],
        hidden_cases=[
            eq("column_widths([['x']])", "[1]", boundary=True),
            eq("format_table([['x']])", "['x']", boundary=True),
            eq("column_widths([[1, 22], [333, 4]])", "[3, 2]"),
            eq("format_table([['', 'a']])", "[' | a']", boundary=True),
            eq("layout([['a', 'bb']])", "{'widths': [1, 2], 'lines': 1}"),
            raises("ValueError", "column_widths([])"),
            raises("ValueError", "format_table([['a'], ['b', 'c']])"),
        ],
    ),
    _p(
        problem_id="db2-eval-10",
        family="fam-text",
        kind="debugging",
        split="evaluation",
        title="Repair a word-wrapper",
        statement=(
            "The module below wraps text. fits(line, word, width) reports "
            "whether a word can be appended to a line without exceeding width, "
            "counting the joining space. wrap(text, width) returns the list of "
            "wrapped lines, breaking only between words.\n\n"
            "wrap_report(text, width) returns a dict with 'lines' (how many "
            "were produced) and 'longest' (the longest line's length).\n\n"
            "A width below 1 is invalid, and so is a word longer than the "
            "width. One test fails; repair the module."
        ),
        imports=["fits", "wrap", "wrap_report"],
        starter="",
        reference=(
            "def fits(line, word, width):\n"
            "    if not line:\n"
            "        return len(word) <= width\n"
            "    return len(line) + 1 + len(word) <= width\n"
            "\n"
            "\n"
            "def wrap(text, width):\n"
            "    if width < 1:\n"
            '        raise ValueError("width must be at least 1")\n'
            "    lines = []\n"
            '    current = ""\n'
            "    for word in text.split():\n"
            "        if len(word) > width:\n"
            '            raise ValueError("word is wider than the width: " + word)\n'
            "        if fits(current, word, width):\n"
            "            if current:\n"
            '                current = current + " " + word\n'
            "            else:\n"
            "                current = word\n"
            "        else:\n"
            "            lines.append(current)\n"
            "            current = word\n"
            "    if current:\n"
            "        lines.append(current)\n"
            "    return lines\n"
            "\n"
            "\n"
            "def wrap_report(text, width):\n"
            "    lines = wrap(text, width)\n"
            "    longest = 0\n"
            "    for line in lines:\n"
            "        if len(line) > longest:\n"
            "            longest = len(line)\n"
            '    return {"lines": len(lines), "longest": longest}\n'
        ),
        visible_cases=[
            eq("fits('ab', 'cd', 5)", "True"),
            eq("wrap('aa bb cc', 5)", "['aa bb', 'cc']"),
        ],
        hidden_cases=[
            eq("fits('', 'abc', 3)", "True", boundary=True),
            eq("fits('ab', 'cd', 4)", "False", boundary=True),
            eq("wrap('', 5)", "[]", boundary=True),
            eq("wrap('a b c', 1)", "['a', 'b', 'c']", boundary=True),
            eq("wrap_report('aa bb cc', 5)", "{'lines': 2, 'longest': 5}"),
            eq("wrap_report('', 4)", "{'lines': 0, 'longest': 0}", boundary=True),
            raises("ValueError", "wrap('abc', 0)"),
            raises("ValueError", "wrap('abcdef', 3)"),
        ],
    ),
    _p(
        problem_id="db2-eval-11",
        family="fam-scheduling",
        kind="debugging",
        split="evaluation",
        title="Repair a deadline-ordered queue",
        statement=(
            "The module below orders work by deadline. urgency(job, now) returns "
            "how long remains before a job's deadline. next_jobs(jobs, now, "
            "limit) returns the limit jobs closest to their deadline, as a list "
            "of names, dropping any already overdue and breaking ties "
            "alphabetically.\n\n"
            "queue_report(jobs, now, limit) returns a dict with 'next' (the "
            "chosen names) and 'overdue' (how many were dropped).\n\n"
            "A non-positive limit is invalid, and so is a job with no deadline. "
            "One test fails; repair the module."
        ),
        imports=["urgency", "next_jobs", "queue_report"],
        starter="",
        reference=(
            "def urgency(job, now):\n"
            '    if "deadline" not in job:\n'
            '        raise ValueError("a job needs a deadline")\n'
            '    return job["deadline"] - now\n'
            "\n"
            "\n"
            "def next_jobs(jobs, now, limit):\n"
            "    if limit <= 0:\n"
            '        raise ValueError("limit must be positive")\n'
            "    ready = []\n"
            "    for job in jobs:\n"
            "        remaining = urgency(job, now)\n"
            "        if remaining < 0:\n"
            "            continue\n"
            '        ready.append((remaining, job["name"]))\n'
            "    ready.sort()\n"
            "    names = []\n"
            "    for _remaining, name in ready:\n"
            "        names.append(name)\n"
            "    return names[:limit]\n"
            "\n"
            "\n"
            "def queue_report(jobs, now, limit):\n"
            "    chosen = next_jobs(jobs, now, limit)\n"
            "    overdue = 0\n"
            "    for job in jobs:\n"
            "        if urgency(job, now) < 0:\n"
            "            overdue = overdue + 1\n"
            '    return {"next": chosen, "overdue": overdue}\n'
        ),
        visible_cases=[
            eq("urgency({'name': 'a', 'deadline': 10}, 4)", "6"),
            eq(
                "next_jobs([{'name': 'a', 'deadline': 10}, {'name': 'b', 'deadline': 6}], 4, 1)",
                "['b']",
            ),
        ],
        hidden_cases=[
            eq("next_jobs([], 0, 2)", "[]", boundary=True),
            eq(
                "next_jobs([{'name': 'a', 'deadline': 3}], 3, 1)",
                "['a']",
                boundary=True,
            ),
            eq(
                "next_jobs([{'name': 'a', 'deadline': 2}], 3, 1)",
                "[]",
                boundary=True,
            ),
            eq(
                "next_jobs([{'name': 'b', 'deadline': 5}, {'name': 'a', 'deadline': 5}], 0, 5)",
                "['a', 'b']",
            ),
            eq(
                "queue_report([{'name': 'a', 'deadline': 1}], 5, 2)",
                "{'next': [], 'overdue': 1}",
            ),
            raises("ValueError", "next_jobs([], 0, 0)"),
            raises("ValueError", "urgency({'name': 'a'}, 0)"),
        ],
    ),
    _p(
        problem_id="db2-eval-12",
        family="fam-scheduling",
        kind="debugging",
        split="evaluation",
        title="Repair a sliding-window rate counter",
        statement=(
            "The module below counts events in a sliding window. "
            "within_window(timestamp, now, window) reports whether a timestamp "
            "falls inside the half-open window ending at now. "
            "count_recent(timestamps, now, window) returns a dict with 'count' "
            "(how many are inside) and 'oldest' (the earliest such timestamp, or "
            "None).\n\n"
            "A non-positive window is invalid. One test fails; repair the "
            "module."
        ),
        imports=["within_window", "count_recent"],
        starter="",
        reference=(
            "def within_window(timestamp, now, window):\n"
            "    if window <= 0:\n"
            '        raise ValueError("window must be positive")\n'
            "    if timestamp > now:\n"
            "        return False\n"
            "    return now - timestamp < window\n"
            "\n"
            "\n"
            "def count_recent(timestamps, now, window):\n"
            "    inside = []\n"
            "    for timestamp in timestamps:\n"
            "        if within_window(timestamp, now, window):\n"
            "            inside.append(timestamp)\n"
            "    oldest = None\n"
            "    for timestamp in inside:\n"
            "        if oldest is None or timestamp < oldest:\n"
            "            oldest = timestamp\n"
            '    return {"count": len(inside), "oldest": oldest}\n'
        ),
        visible_cases=[
            eq("within_window(8, 10, 5)", "True"),
            eq("count_recent([1, 8, 9], 10, 5)", "{'count': 2, 'oldest': 8}"),
        ],
        hidden_cases=[
            eq("within_window(5, 10, 5)", "False", boundary=True),
            eq("within_window(6, 10, 5)", "True", boundary=True),
            eq("within_window(11, 10, 5)", "False", boundary=True),
            eq("count_recent([], 10, 5)", "{'count': 0, 'oldest': None}", boundary=True),
            raises("ValueError", "within_window(1, 10, 0)"),
            raises("ValueError", "count_recent([1], 10, -5)"),
        ],
    ),
)
