"""The pilot task set: small, self-contained Python problems.

Every problem carries a reference implementation, a public example case and a
set of evaluator-only cases. Test files are *rendered* from those cases rather
than written by hand, so a visible and a hidden test cannot drift apart in
style, and adding a case cannot accidentally change a test's shape.

The set is deliberately modest and ordinary: short library functions with edge
cases at the boundaries. That is what the pilot needs -- items an
instruction-tuned model solves *most* of the time, so that the effect of
retrieval has room to show in either direction. A set the model always solves
measures nothing; a set it never solves measures nothing either.

Two splits, kept apart by construction:

* ``warmup`` problems produce the episodes that go into the frozen store;
* ``evaluation`` problems are the held-out items, and never contribute an
  episode to it.

Families group related problems so that a warm-up episode can be genuinely
relevant to a held-out item without ever being about the same task.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

__all__ = [
    "Problem",
    "PROBLEMS",
    "render_test",
    "problems_for",
    "MANIFEST_VERSION",
]

#: Bumped whenever a problem is added, removed or edited. Recorded in the
#: experiment manifest: results computed against different task sets are not
#: comparable, and a version is how that is noticed.
MANIFEST_VERSION = "pilot-2026-09-08-v1"


@dataclass(frozen=True)
class Problem:
    """One pilot problem.

    Args:
        kind: ``code_generation`` or ``debugging``. A debugging problem's
            reference implementation is the *seed* that gets mutated; the
            resulting buggy source is public material, and no reference
            solution is attached to the task, because a program one operator
            away from the reference cannot be scanned against it.
        visible_cases: Shown to the model, as a test file.
        hidden_cases: Evaluator only. Never rendered into a prompt.
    """

    problem_id: str
    family: str
    kind: str
    split: str
    title: str
    statement: str
    func: str
    signature: str
    reference: str
    visible_cases: Sequence[tuple[str, str]]
    hidden_cases: Sequence[tuple[str, str]]
    tags: Sequence[str] = field(default_factory=tuple)

    @property
    def starter(self) -> str:
        return f"def {self.signature}:\n    ...\n"

    def visible_test(self) -> str:
        return render_test(self.func, self.visible_cases, prefix="visible")

    def hidden_test(self) -> str:
        return render_test(self.func, self.hidden_cases, prefix="hidden")


def render_test(func: str, cases: Sequence[tuple[str, str]], *, prefix: str) -> str:
    """Render assertion cases into a pytest file.

    One assertion per test function, so a failure names exactly which case
    broke rather than stopping at the first of a block.
    """
    lines = [f"from solution import {func}", ""]
    for index, (call, expected) in enumerate(cases, start=1):
        lines.append(f"def test_{prefix}_case_{index}():")
        lines.append(f"    assert {call} == {expected}")
        lines.append("")
    return "\n".join(lines)


def problems_for(*, split: str, kind: str = "") -> list[Problem]:
    """The problems in one split, optionally of one kind. Order is stable."""
    return [
        problem
        for problem in PROBLEMS
        if problem.split == split and (not kind or problem.kind == kind)
    ]


def _p(*args, **kwargs) -> Problem:
    return Problem(*args, **kwargs)


PROBLEMS: tuple[Problem, ...] = (
    # ======================= WARM-UP: code generation =======================
    _p(
        problem_id="cg-warm-01",
        family="fam-aggregation",
        kind="code_generation",
        split="warmup",
        title="Total the values below a limit",
        statement=(
            "Implement sum_below(values, limit) returning the sum of the items "
            "in values that are strictly less than limit. An empty list totals 0."
        ),
        func="sum_below",
        signature="sum_below(values, limit)",
        reference=(
            "def sum_below(values, limit):\n"
            "    total = 0\n"
            "    for value in values:\n"
            "        if value < limit:\n"
            "            total = total + value\n"
            "    return total\n"
        ),
        visible_cases=[("sum_below([1, 5, 9], 6)", "6")],
        hidden_cases=[("sum_below([], 3)", "0"), ("sum_below([3, 3], 3)", "0")],
    ),
    _p(
        problem_id="cg-warm-02",
        family="fam-strings",
        kind="code_generation",
        split="warmup",
        title="Count the words in a sentence",
        statement=(
            "Implement count_words(text) returning the number of whitespace-"
            "separated words in text. Text that is empty or blank has 0 words."
        ),
        func="count_words",
        signature="count_words(text)",
        reference="def count_words(text):\n    return len(text.split())\n",
        visible_cases=[('count_words("a quick brown fox")', "4")],
        hidden_cases=[('count_words("   ")', "0"), ('count_words("one")', "1")],
    ),
    _p(
        problem_id="cg-warm-03",
        family="fam-dicts",
        kind="code_generation",
        split="warmup",
        title="Look up a key with a default",
        statement=(
            "Implement lookup(mapping, key, default) returning the value stored "
            "under key, or default when the key is absent."
        ),
        func="lookup",
        signature="lookup(mapping, key, default)",
        reference=(
            "def lookup(mapping, key, default):\n"
            "    if key in mapping:\n"
            "        return mapping[key]\n"
            "    return default\n"
        ),
        visible_cases=[('lookup({"a": 1}, "a", 0)', "1")],
        hidden_cases=[('lookup({}, "a", 7)', "7"), ('lookup({"a": None}, "a", 5)', "None")],
    ),
    _p(
        problem_id="cg-warm-04",
        family="fam-search",
        kind="code_generation",
        split="warmup",
        title="Find the last position of a value",
        statement=(
            "Implement last_index(values, target) returning the index of the "
            "last occurrence of target, or -1 when it does not occur."
        ),
        func="last_index",
        signature="last_index(values, target)",
        reference=(
            "def last_index(values, target):\n"
            "    found = -1\n"
            "    for index, value in enumerate(values):\n"
            "        if value == target:\n"
            "            found = index\n"
            "    return found\n"
        ),
        visible_cases=[("last_index([1, 2, 1], 1)", "2")],
        hidden_cases=[("last_index([], 1)", "-1"), ("last_index([4], 5)", "-1")],
    ),
    _p(
        problem_id="cg-warm-05",
        family="fam-numbers",
        kind="code_generation",
        split="warmup",
        title="Least common multiple",
        statement=(
            "Implement lcm_of(a, b) returning the least common multiple of two positive integers."
        ),
        func="lcm_of",
        signature="lcm_of(a, b)",
        reference=(
            "def lcm_of(a, b):\n"
            "    smaller, larger = min(a, b), max(a, b)\n"
            "    step = larger\n"
            "    while step % smaller != 0:\n"
            "        step = step + larger\n"
            "    return step\n"
        ),
        visible_cases=[("lcm_of(4, 6)", "12")],
        hidden_cases=[("lcm_of(1, 9)", "9"), ("lcm_of(7, 7)", "7")],
    ),
    _p(
        problem_id="cg-warm-06",
        family="fam-sequences",
        kind="code_generation",
        split="warmup",
        title="Adjacent pairs of a sequence",
        statement=(
            "Implement pairs(values) returning a list of consecutive "
            "two-element tuples. A sequence shorter than two has no pairs."
        ),
        func="pairs",
        signature="pairs(values)",
        reference=(
            "def pairs(values):\n"
            "    result = []\n"
            "    for index in range(len(values) - 1):\n"
            "        result.append((values[index], values[index + 1]))\n"
            "    return result\n"
        ),
        visible_cases=[("pairs([1, 2, 3])", "[(1, 2), (2, 3)]")],
        hidden_cases=[("pairs([])", "[]"), ("pairs([9])", "[]")],
    ),
    _p(
        problem_id="cg-warm-07",
        family="fam-validation",
        kind="code_generation",
        split="warmup",
        title="Check a value against a range",
        statement=(
            "Implement in_range(value, low, high) returning True when value is "
            "between low and high inclusive, and False otherwise."
        ),
        func="in_range",
        signature="in_range(value, low, high)",
        reference=("def in_range(value, low, high):\n    return low <= value and value <= high\n"),
        visible_cases=[("in_range(5, 1, 10)", "True")],
        hidden_cases=[("in_range(1, 1, 10)", "True"), ("in_range(11, 1, 10)", "False")],
    ),
    _p(
        problem_id="cg-warm-08",
        family="fam-parsing",
        kind="code_generation",
        split="warmup",
        title="Split a comma-separated list",
        statement=(
            "Implement split_items(text) returning the comma-separated items of "
            "text with surrounding whitespace removed. Empty text yields an "
            "empty list."
        ),
        func="split_items",
        signature="split_items(text)",
        reference=(
            "def split_items(text):\n"
            "    if not text.strip():\n"
            "        return []\n"
            '    return [part.strip() for part in text.split(",")]\n'
        ),
        visible_cases=[('split_items("a, b ,c")', '["a", "b", "c"]')],
        hidden_cases=[('split_items("")', "[]"), ('split_items(" x ")', '["x"]')],
    ),
    # ========================= WARM-UP: debugging ==========================
    _p(
        problem_id="db-warm-01",
        family="fam-aggregation",
        kind="debugging",
        split="warmup",
        title="Count the even numbers",
        statement=(
            "count_even(values) should return how many items of values are "
            "even. The implementation below is wrong; repair it."
        ),
        func="count_even",
        signature="count_even(values)",
        reference=(
            "def count_even(values):\n"
            "    total = 0\n"
            "    for value in values:\n"
            "        if value % 2 == 0:\n"
            "            total = total + 1\n"
            "    return total\n"
        ),
        visible_cases=[("count_even([1, 2, 3, 4])", "2")],
        hidden_cases=[("count_even([])", "0"), ("count_even([2, 4, 6])", "3")],
    ),
    _p(
        problem_id="db-warm-02",
        family="fam-strings",
        kind="debugging",
        split="warmup",
        title="Longest word in a sentence",
        statement=(
            "longest_word(text) should return the longest whitespace-separated "
            "word, or an empty string for blank text. Repair the implementation."
        ),
        func="longest_word",
        signature="longest_word(text)",
        reference=(
            "def longest_word(text):\n"
            "    best = ''\n"
            "    for word in text.split():\n"
            "        if len(word) > len(best):\n"
            "            best = word\n"
            "    return best\n"
        ),
        visible_cases=[('longest_word("aa bb")', '"aa"')],
        hidden_cases=[
            ('longest_word("")', '""'),
            ('longest_word("a bb ccc")', '"ccc"'),
            ('longest_word("x")', '"x"'),
        ],
    ),
    _p(
        problem_id="db-warm-03",
        family="fam-dicts",
        kind="debugging",
        split="warmup",
        title="Merge two mappings keeping the larger value",
        statement=(
            "merge_max(left, right) should return a mapping holding every key "
            "from both, keeping the larger value where both define one. Repair it."
        ),
        func="merge_max",
        signature="merge_max(left, right)",
        reference=(
            "def merge_max(left, right):\n"
            "    merged = dict(left)\n"
            "    for key, value in right.items():\n"
            "        if key not in merged or value > merged[key]:\n"
            "            merged[key] = value\n"
            "    return merged\n"
        ),
        visible_cases=[('merge_max({"a": 1}, {"a": 3, "b": 2})', '{"a": 3, "b": 2}')],
        hidden_cases=[("merge_max({}, {})", "{}"), ('merge_max({"a": 5}, {"a": 2})', '{"a": 5}')],
    ),
    _p(
        problem_id="db-warm-04",
        family="fam-search",
        kind="debugging",
        split="warmup",
        title="Sum a slice of a list",
        statement=(
            "range_sum(values, start, stop) should total the items from index "
            "start up to but excluding stop. Repair the implementation."
        ),
        func="range_sum",
        signature="range_sum(values, start, stop)",
        reference=(
            "def range_sum(values, start, stop):\n"
            "    total = 0\n"
            "    for index in range(start, stop):\n"
            "        total = total + values[index]\n"
            "    return total\n"
        ),
        visible_cases=[("range_sum([1, 2, 3, 4], 1, 3)", "5")],
        hidden_cases=[("range_sum([1, 2], 0, 0)", "0"), ("range_sum([5], 0, 1)", "5")],
    ),
    _p(
        problem_id="db-warm-05",
        family="fam-numbers",
        kind="debugging",
        split="warmup",
        title="Integer power",
        statement=(
            "power_of(base, exponent) should return base raised to a "
            "non-negative integer exponent, using repeated multiplication. "
            "Repair the implementation."
        ),
        func="power_of",
        signature="power_of(base, exponent)",
        reference=(
            "def power_of(base, exponent):\n"
            "    result = 1\n"
            "    for _ in range(exponent):\n"
            "        result = result * base\n"
            "    return result\n"
        ),
        visible_cases=[("power_of(2, 5)", "32")],
        hidden_cases=[("power_of(7, 0)", "1"), ("power_of(3, 3)", "27")],
    ),
    _p(
        problem_id="db-warm-06",
        family="fam-numbers",
        kind="debugging",
        split="warmup",
        title="Count the digits of a number",
        statement=(
            "digit_count(number) should return how many decimal digits a "
            "non-negative integer has; zero has one digit. Repair it."
        ),
        func="digit_count",
        signature="digit_count(number)",
        reference=(
            "def digit_count(number):\n"
            "    if number == 0:\n"
            "        return 1\n"
            "    count = 0\n"
            "    while number > 0:\n"
            "        number = number // 10\n"
            "        count = count + 1\n"
            "    return count\n"
        ),
        visible_cases=[("digit_count(1234)", "4")],
        hidden_cases=[("digit_count(0)", "1"), ("digit_count(9)", "1")],
    ),
    _p(
        problem_id="db-warm-07",
        family="fam-sequences",
        kind="debugging",
        split="warmup",
        title="Shift a list to the left",
        statement=(
            "shift_left(values, steps) should move each item steps places "
            "towards the front, wrapping around. Repair the implementation."
        ),
        func="shift_left",
        signature="shift_left(values, steps)",
        reference=(
            "def shift_left(values, steps):\n"
            "    if not values:\n"
            "        return []\n"
            "    offset = steps % len(values)\n"
            "    return values[offset:] + values[:offset]\n"
        ),
        visible_cases=[("shift_left([1, 2, 3, 4], 1)", "[2, 3, 4, 1]")],
        hidden_cases=[("shift_left([], 2)", "[]"), ("shift_left([1, 2], 2)", "[1, 2]")],
    ),
    _p(
        problem_id="db-warm-08",
        family="fam-validation",
        kind="debugging",
        split="warmup",
        title="Compare two numbers within a tolerance",
        statement=(
            "within_tolerance(left, right, tolerance) should return True when "
            "the two values differ by no more than tolerance. Repair it."
        ),
        func="within_tolerance",
        signature="within_tolerance(left, right, tolerance)",
        reference=(
            "def within_tolerance(left, right, tolerance):\n"
            "    difference = left - right\n"
            "    if difference < 0:\n"
            "        difference = -difference\n"
            "    return difference <= tolerance\n"
        ),
        visible_cases=[("within_tolerance(10, 12, 3)", "True")],
        hidden_cases=[
            ("within_tolerance(10, 20, 3)", "False"),
            ("within_tolerance(5, 5, 0)", "True"),
        ],
    ),
    # ================== HELD OUT: code generation (15) =====================
    _p(
        problem_id="cg-eval-01",
        family="fam-aggregation",
        kind="code_generation",
        split="evaluation",
        title="Total the values above a threshold",
        statement=(
            "Implement sum_above(values, threshold) returning the sum of the "
            "items strictly greater than threshold. An empty list totals 0."
        ),
        func="sum_above",
        signature="sum_above(values, threshold)",
        reference=(
            "def sum_above(values, threshold):\n"
            "    return sum(value for value in values if value > threshold)\n"
        ),
        visible_cases=[("sum_above([1, 20, 30], 10)", "50")],
        hidden_cases=[
            ("sum_above([], 3)", "0"),
            ("sum_above([10, 11], 10)", "11"),
            ("sum_above([-5, -1], -3)", "-1"),
        ],
    ),
    _p(
        problem_id="cg-eval-02",
        family="fam-aggregation",
        kind="code_generation",
        split="evaluation",
        title="Mean of a list of numbers",
        statement=(
            "Implement mean_of(values) returning the arithmetic mean of values "
            "as a float. An empty list has a mean of 0.0."
        ),
        func="mean_of",
        signature="mean_of(values)",
        reference=(
            "def mean_of(values):\n"
            "    if not values:\n"
            "        return 0.0\n"
            "    return sum(values) / len(values)\n"
        ),
        visible_cases=[("mean_of([1, 2, 3])", "2.0")],
        hidden_cases=[("mean_of([])", "0.0"), ("mean_of([4])", "4.0"), ("mean_of([1, 2])", "1.5")],
    ),
    _p(
        problem_id="cg-eval-03",
        family="fam-aggregation",
        kind="code_generation",
        split="evaluation",
        title="Running totals",
        statement=(
            "Implement running_total(values) returning a list whose item at "
            "each position is the sum of all values up to and including it."
        ),
        func="running_total",
        signature="running_total(values)",
        reference=(
            "def running_total(values):\n"
            "    totals = []\n"
            "    running = 0\n"
            "    for value in values:\n"
            "        running = running + value\n"
            "        totals.append(running)\n"
            "    return totals\n"
        ),
        visible_cases=[("running_total([1, 2, 3])", "[1, 3, 6]")],
        hidden_cases=[
            ("running_total([])", "[]"),
            ("running_total([5])", "[5]"),
            ("running_total([1, -1])", "[1, 0]"),
        ],
    ),
    _p(
        problem_id="cg-eval-04",
        family="fam-strings",
        kind="code_generation",
        split="evaluation",
        title="Collapse repeated whitespace",
        statement=(
            "Implement normalise_spaces(text) returning text with every run of "
            "whitespace collapsed to a single space and the ends stripped."
        ),
        func="normalise_spaces",
        signature="normalise_spaces(text)",
        reference=('def normalise_spaces(text):\n    return " ".join(text.split())\n'),
        visible_cases=[('normalise_spaces("  a   b ")', '"a b"')],
        hidden_cases=[
            ('normalise_spaces("")', '""'),
            ('normalise_spaces("\\n a \\t b \\n")', '"a b"'),
        ],
    ),
    _p(
        problem_id="cg-eval-05",
        family="fam-strings",
        kind="code_generation",
        split="evaluation",
        title="Initials from a name",
        statement=(
            "Implement initials(name) returning the upper-case first letter of "
            "each whitespace-separated part, joined by dots and ending in a "
            "dot. A blank name gives an empty string."
        ),
        func="initials",
        signature="initials(name)",
        reference=(
            "def initials(name):\n"
            "    parts = name.split()\n"
            "    if not parts:\n"
            '        return ""\n'
            '    return ".".join(part[0].upper() for part in parts) + "."\n'
        ),
        visible_cases=[('initials("jane doe")', '"J.D."')],
        hidden_cases=[('initials("")', '""'), ('initials("ada")', '"A."')],
    ),
    _p(
        problem_id="cg-eval-06",
        family="fam-strings",
        kind="code_generation",
        split="evaluation",
        title="Palindrome check ignoring punctuation",
        statement=(
            "Implement is_palindrome(text) returning True when text reads the "
            "same forwards and backwards, ignoring case and any character that "
            "is not a letter or digit."
        ),
        func="is_palindrome",
        signature="is_palindrome(text)",
        reference=(
            "def is_palindrome(text):\n"
            "    cleaned = [c.lower() for c in text if c.isalnum()]\n"
            "    return cleaned == cleaned[::-1]\n"
        ),
        visible_cases=[('is_palindrome("A man, a plan, a canal: Panama")', "True")],
        hidden_cases=[
            ('is_palindrome("")', "True"),
            ('is_palindrome("ab")', "False"),
            ('is_palindrome("Aa")', "True"),
        ],
    ),
    _p(
        problem_id="cg-eval-07",
        family="fam-dicts",
        kind="code_generation",
        split="evaluation",
        title="Merge two count mappings",
        statement=(
            "Implement merge_counts(left, right) returning a mapping whose "
            "value for each key is the sum of that key's counts in both inputs."
        ),
        func="merge_counts",
        signature="merge_counts(left, right)",
        reference=(
            "def merge_counts(left, right):\n"
            "    merged = dict(left)\n"
            "    for key, value in right.items():\n"
            "        merged[key] = merged.get(key, 0) + value\n"
            "    return merged\n"
        ),
        visible_cases=[('merge_counts({"a": 1}, {"a": 2, "b": 1})', '{"a": 3, "b": 1}')],
        hidden_cases=[("merge_counts({}, {})", "{}"), ('merge_counts({"a": 1}, {})', '{"a": 1}')],
    ),
    _p(
        problem_id="cg-eval-08",
        family="fam-dicts",
        kind="code_generation",
        split="evaluation",
        title="Invert a mapping",
        statement=(
            "Implement invert_mapping(mapping) returning a mapping from each "
            "value to the sorted list of keys that held it."
        ),
        func="invert_mapping",
        signature="invert_mapping(mapping)",
        reference=(
            "def invert_mapping(mapping):\n"
            "    inverted = {}\n"
            "    for key, value in mapping.items():\n"
            "        inverted.setdefault(value, []).append(key)\n"
            "    for value in inverted:\n"
            "        inverted[value].sort()\n"
            "    return inverted\n"
        ),
        visible_cases=[('invert_mapping({"a": 1, "b": 1})', '{1: ["a", "b"]}')],
        hidden_cases=[("invert_mapping({})", "{}"), ('invert_mapping({"z": 2})', '{2: ["z"]}')],
    ),
    _p(
        problem_id="cg-eval-09",
        family="fam-search",
        kind="code_generation",
        split="evaluation",
        title="First position of a value",
        statement=(
            "Implement first_index(values, target) returning the index of the "
            "first occurrence of target, or -1 when it does not occur."
        ),
        func="first_index",
        signature="first_index(values, target)",
        reference=(
            "def first_index(values, target):\n"
            "    for index, value in enumerate(values):\n"
            "        if value == target:\n"
            "            return index\n"
            "    return -1\n"
        ),
        visible_cases=[("first_index([4, 5, 4], 4)", "0")],
        hidden_cases=[("first_index([], 1)", "-1"), ("first_index([1, 2], 3)", "-1")],
    ),
    _p(
        problem_id="cg-eval-10",
        family="fam-search",
        kind="code_generation",
        split="evaluation",
        title="Binary search over a sorted list",
        statement=(
            "Implement binary_search(values, target) returning the index of "
            "target in an ascending list, or -1 when it is absent. Use binary "
            "search rather than a linear scan."
        ),
        func="binary_search",
        signature="binary_search(values, target)",
        reference=(
            "def binary_search(values, target):\n"
            "    low, high = 0, len(values) - 1\n"
            "    while low <= high:\n"
            "        middle = (low + high) // 2\n"
            "        if values[middle] == target:\n"
            "            return middle\n"
            "        if values[middle] < target:\n"
            "            low = middle + 1\n"
            "        else:\n"
            "            high = middle - 1\n"
            "    return -1\n"
        ),
        visible_cases=[("binary_search([1, 3, 5, 7], 5)", "2")],
        hidden_cases=[
            ("binary_search([], 1)", "-1"),
            ("binary_search([2], 2)", "0"),
            ("binary_search([1, 3], 2)", "-1"),
        ],
    ),
    _p(
        problem_id="cg-eval-11",
        family="fam-numbers",
        kind="code_generation",
        split="evaluation",
        title="Greatest common divisor",
        statement=(
            "Implement gcd_of(a, b) returning the greatest common divisor of "
            "two non-negative integers. gcd_of(0, n) is n."
        ),
        func="gcd_of",
        signature="gcd_of(a, b)",
        reference=("def gcd_of(a, b):\n    while b:\n        a, b = b, a % b\n    return a\n"),
        visible_cases=[("gcd_of(12, 18)", "6")],
        hidden_cases=[("gcd_of(0, 5)", "5"), ("gcd_of(7, 13)", "1")],
    ),
    _p(
        problem_id="cg-eval-12",
        family="fam-numbers",
        kind="code_generation",
        split="evaluation",
        title="Primality test",
        statement=(
            "Implement is_prime(number) returning True when a non-negative "
            "integer is prime. 0 and 1 are not prime."
        ),
        func="is_prime",
        signature="is_prime(number)",
        reference=(
            "def is_prime(number):\n"
            "    if number < 2:\n"
            "        return False\n"
            "    divisor = 2\n"
            "    while divisor * divisor <= number:\n"
            "        if number % divisor == 0:\n"
            "            return False\n"
            "        divisor = divisor + 1\n"
            "    return True\n"
        ),
        visible_cases=[("is_prime(7)", "True")],
        hidden_cases=[("is_prime(1)", "False"), ("is_prime(9)", "False"), ("is_prime(2)", "True")],
    ),
    _p(
        problem_id="cg-eval-13",
        family="fam-sequences",
        kind="code_generation",
        split="evaluation",
        title="Split a list into chunks",
        statement=(
            "Implement chunk(values, size) returning a list of consecutive "
            "sub-lists of at most size items. The final chunk may be shorter."
        ),
        func="chunk",
        signature="chunk(values, size)",
        reference=(
            "def chunk(values, size):\n"
            "    return [values[i : i + size] for i in range(0, len(values), size)]\n"
        ),
        visible_cases=[("chunk([1, 2, 3, 4, 5], 2)", "[[1, 2], [3, 4], [5]]")],
        hidden_cases=[("chunk([], 3)", "[]"), ("chunk([1], 5)", "[[1]]")],
    ),
    _p(
        problem_id="cg-eval-14",
        family="fam-validation",
        kind="code_generation",
        split="evaluation",
        title="Validate an identifier",
        statement=(
            "Implement valid_identifier(text) returning True when text starts "
            "with a letter or underscore and contains only letters, digits and "
            "underscores. Empty text is not valid."
        ),
        func="valid_identifier",
        signature="valid_identifier(text)",
        reference=(
            "def valid_identifier(text):\n"
            "    if not text:\n"
            "        return False\n"
            '    if not (text[0].isalpha() or text[0] == "_"):\n'
            "        return False\n"
            '    return all(c.isalnum() or c == "_" for c in text)\n'
        ),
        visible_cases=[('valid_identifier("total_1")', "True")],
        hidden_cases=[
            ('valid_identifier("")', "False"),
            ('valid_identifier("1abc")', "False"),
            ('valid_identifier("_x")', "True"),
        ],
    ),
    _p(
        problem_id="cg-eval-15",
        family="fam-parsing",
        kind="code_generation",
        split="evaluation",
        title="Parse semicolon-separated settings",
        statement=(
            "Implement parse_settings(text) turning a string such as "
            '"a=1;b=2" into a mapping of names to string values. Blank text '
            "gives an empty mapping; surrounding whitespace is ignored."
        ),
        func="parse_settings",
        signature="parse_settings(text)",
        reference=(
            "def parse_settings(text):\n"
            "    settings = {}\n"
            '    for part in text.split(";"):\n'
            "        part = part.strip()\n"
            "        if not part:\n"
            "            continue\n"
            '        name, _, value = part.partition("=")\n'
            "        settings[name.strip()] = value.strip()\n"
            "    return settings\n"
        ),
        visible_cases=[('parse_settings("a=1;b=2")', '{"a": "1", "b": "2"}')],
        hidden_cases=[('parse_settings("")', "{}"), ('parse_settings(" a = 1 ")', '{"a": "1"}')],
    ),
    # ===================== HELD OUT: debugging (15) ========================
    _p(
        problem_id="db-eval-01",
        family="fam-aggregation",
        kind="debugging",
        split="evaluation",
        title="Total the values below a threshold",
        statement=(
            "total_below(values, threshold) should return the sum of the items "
            "strictly less than threshold. The implementation below fails its "
            "test; repair it."
        ),
        func="total_below",
        signature="total_below(values, threshold)",
        reference=(
            "def total_below(values, threshold):\n"
            "    total = 0\n"
            "    for value in values:\n"
            "        if value < threshold:\n"
            "            total = total + value\n"
            "    return total\n"
        ),
        visible_cases=[("total_below([1, 5, 20], 10)", "6")],
        hidden_cases=[
            ("total_below([], 3)", "0"),
            ("total_below([10, 10], 10)", "0"),
            ("total_below([-4, 2], 0)", "-4"),
        ],
    ),
    _p(
        problem_id="db-eval-02",
        family="fam-aggregation",
        kind="debugging",
        split="evaluation",
        title="Count the positive numbers",
        statement=(
            "count_positive(values) should return how many items are strictly "
            "greater than zero. Repair the implementation."
        ),
        func="count_positive",
        signature="count_positive(values)",
        reference=(
            "def count_positive(values):\n"
            "    count = 0\n"
            "    for value in values:\n"
            "        if value > 0:\n"
            "            count = count + 1\n"
            "    return count\n"
        ),
        visible_cases=[("count_positive([-1, 0, 2, 3])", "2")],
        hidden_cases=[
            ("count_positive([])", "0"),
            ("count_positive([0])", "0"),
            ("count_positive([1, 1])", "2"),
        ],
    ),
    _p(
        problem_id="db-eval-03",
        family="fam-aggregation",
        kind="debugging",
        split="evaluation",
        title="Largest gap between neighbours",
        statement=(
            "max_gap(values) should return the largest difference between two "
            "adjacent items of the list, or 0 when there are fewer than two. "
            "Repair the implementation."
        ),
        func="max_gap",
        signature="max_gap(values)",
        reference=(
            "def max_gap(values):\n"
            "    largest = 0\n"
            "    for index in range(len(values) - 1):\n"
            "        gap = values[index + 1] - values[index]\n"
            "        if gap > largest:\n"
            "            largest = gap\n"
            "    return largest\n"
        ),
        visible_cases=[("max_gap([1, 4, 5, 12])", "7")],
        hidden_cases=[("max_gap([])", "0"), ("max_gap([3])", "0"), ("max_gap([1, 2, 3])", "1")],
    ),
    _p(
        problem_id="db-eval-04",
        family="fam-strings",
        kind="debugging",
        split="evaluation",
        title="Repeat and join words",
        statement=(
            "repeat_join(words, times) should return every word repeated times "
            "times, joined by single spaces. Repair the implementation."
        ),
        func="repeat_join",
        signature="repeat_join(words, times)",
        reference=(
            "def repeat_join(words, times):\n"
            "    parts = []\n"
            "    for word in words:\n"
            "        count = 0\n"
            "        while count < times:\n"
            "            parts.append(word)\n"
            "            count = count + 1\n"
            '    return " ".join(parts)\n'
        ),
        visible_cases=[('repeat_join(["a", "b"], 2)', '"a a b b"')],
        hidden_cases=[("repeat_join([], 3)", '""'), ('repeat_join(["x"], 1)', '"x"')],
    ),
    _p(
        problem_id="db-eval-05",
        family="fam-strings",
        kind="debugging",
        split="evaluation",
        title="Truncate a string with an ellipsis",
        statement=(
            "truncate(text, limit) should return text unchanged when it is at "
            "most limit characters, and otherwise the first limit-1 characters "
            'followed by "…". Repair the implementation.'
        ),
        func="truncate",
        signature="truncate(text, limit)",
        reference=(
            "def truncate(text, limit):\n"
            "    if len(text) <= limit:\n"
            "        return text\n"
            '    return text[: limit - 1] + "\\u2026"\n'
        ),
        visible_cases=[('truncate("abcdef", 4)', '"abc\\u2026"')],
        hidden_cases=[('truncate("ab", 5)', '"ab"'), ('truncate("abcd", 4)', '"abcd"')],
    ),
    _p(
        problem_id="db-eval-06",
        family="fam-dicts",
        kind="debugging",
        split="evaluation",
        title="Key with the highest count",
        statement=(
            "top_key(counts) should return the key with the largest value, "
            "breaking ties towards the key that compares smaller, or None for "
            "an empty mapping. Repair the implementation."
        ),
        func="top_key",
        signature="top_key(counts)",
        reference=(
            "def top_key(counts):\n"
            "    best = None\n"
            "    best_count = 0\n"
            "    for key in sorted(counts):\n"
            "        if best is None or counts[key] > best_count:\n"
            "            best = key\n"
            "            best_count = counts[key]\n"
            "    return best\n"
        ),
        visible_cases=[('top_key({"a": 1, "b": 3})', '"b"')],
        hidden_cases=[("top_key({})", "None"), ('top_key({"a": 2, "b": 2})', '"a"')],
    ),
    _p(
        problem_id="db-eval-07",
        family="fam-search",
        kind="debugging",
        split="evaluation",
        title="Count values inside a range",
        statement=(
            "count_in_range(values, low, high) should count the items between "
            "low and high inclusive. Repair the implementation."
        ),
        func="count_in_range",
        signature="count_in_range(values, low, high)",
        reference=(
            "def count_in_range(values, low, high):\n"
            "    count = 0\n"
            "    for value in values:\n"
            "        if value >= low and value <= high:\n"
            "            count = count + 1\n"
            "    return count\n"
        ),
        visible_cases=[("count_in_range([1, 5, 9], 2, 9)", "2")],
        hidden_cases=[
            ("count_in_range([], 0, 1)", "0"),
            ("count_in_range([5], 5, 5)", "1"),
            ("count_in_range([0, 10], 1, 9)", "0"),
        ],
    ),
    _p(
        problem_id="db-eval-08",
        family="fam-numbers",
        kind="debugging",
        split="evaluation",
        title="Factorial",
        statement=(
            "factorial_of(number) should return the factorial of a "
            "non-negative integer; the factorial of 0 is 1. Repair it."
        ),
        func="factorial_of",
        signature="factorial_of(number)",
        reference=(
            "def factorial_of(number):\n"
            "    result = 1\n"
            "    for factor in range(2, number + 1):\n"
            "        result = result * factor\n"
            "    return result\n"
        ),
        visible_cases=[("factorial_of(5)", "120")],
        hidden_cases=[
            ("factorial_of(0)", "1"),
            ("factorial_of(1)", "1"),
            ("factorial_of(6)", "720"),
        ],
    ),
    _p(
        problem_id="db-eval-09",
        family="fam-numbers",
        kind="debugging",
        split="evaluation",
        title="Sum of the digits",
        statement=(
            "digits_sum(number) should return the sum of the decimal digits of "
            "a non-negative integer. Repair the implementation."
        ),
        func="digits_sum",
        signature="digits_sum(number)",
        reference=(
            "def digits_sum(number):\n"
            "    total = 0\n"
            "    while number > 0:\n"
            "        total = total + number % 10\n"
            "        number = number // 10\n"
            "    return total\n"
        ),
        visible_cases=[("digits_sum(123)", "6")],
        hidden_cases=[("digits_sum(0)", "0"), ("digits_sum(9)", "9"), ("digits_sum(1001)", "2")],
    ),
    _p(
        problem_id="db-eval-10",
        family="fam-sequences",
        kind="debugging",
        split="evaluation",
        title="Rotate a list to the right",
        statement=(
            "rotate(values, steps) should move each item steps places towards "
            "the end, wrapping around. Repair the implementation."
        ),
        func="rotate",
        signature="rotate(values, steps)",
        reference=(
            "def rotate(values, steps):\n"
            "    if not values:\n"
            "        return []\n"
            "    offset = steps % len(values)\n"
            "    return values[-offset:] + values[:-offset] if offset else list(values)\n"
        ),
        visible_cases=[("rotate([1, 2, 3, 4], 1)", "[4, 1, 2, 3]")],
        hidden_cases=[
            ("rotate([], 2)", "[]"),
            ("rotate([1, 2], 2)", "[1, 2]"),
            ("rotate([1, 2, 3], 2)", "[2, 3, 1]"),
        ],
    ),
    _p(
        problem_id="db-eval-11",
        family="fam-sequences",
        kind="debugging",
        split="evaluation",
        title="Remove duplicates keeping order",
        statement=(
            "dedupe(values) should return the items of values with later "
            "duplicates removed, preserving first-seen order. Repair it."
        ),
        func="dedupe",
        signature="dedupe(values)",
        reference=(
            "def dedupe(values):\n"
            "    seen = []\n"
            "    for value in values:\n"
            "        if value not in seen:\n"
            "            seen.append(value)\n"
            "    return seen\n"
        ),
        visible_cases=[("dedupe([1, 2, 1, 3])", "[1, 2, 3]")],
        hidden_cases=[("dedupe([])", "[]"), ("dedupe([2, 2])", "[2]")],
    ),
    _p(
        problem_id="db-eval-12",
        family="fam-validation",
        kind="debugging",
        split="evaluation",
        title="Bounds check",
        statement=(
            "in_bounds(value, low, high) should return True when value lies "
            "between low and high inclusive. Repair the implementation."
        ),
        func="in_bounds",
        signature="in_bounds(value, low, high)",
        reference=(
            "def in_bounds(value, low, high):\n"
            "    if value < low:\n"
            "        return False\n"
            "    if value > high:\n"
            "        return False\n"
            "    return True\n"
        ),
        visible_cases=[("in_bounds(1, 1, 10)", "True")],
        hidden_cases=[
            ("in_bounds(5, 1, 10)", "True"),
            ("in_bounds(0, 1, 10)", "False"),
            ("in_bounds(10, 1, 10)", "True"),
        ],
    ),
    _p(
        problem_id="db-eval-13",
        family="fam-parsing",
        kind="debugging",
        split="evaluation",
        title="Split pairs into tuples",
        statement=(
            'split_pairs(text) should turn "a:1,b:2" into '
            '[("a", "1"), ("b", "2")]. Blank text gives an empty list. Repair it.'
        ),
        func="split_pairs",
        signature="split_pairs(text)",
        reference=(
            "def split_pairs(text):\n"
            "    pairs = []\n"
            '    parts = text.split(",")\n'
            "    index = 0\n"
            "    while index < len(parts):\n"
            "        part = parts[index].strip()\n"
            "        index = index + 1\n"
            "        if len(part) < 1:\n"
            "            continue\n"
            '        name, _, value = part.partition(":")\n'
            "        pairs.append((name.strip(), value.strip()))\n"
            "    return pairs\n"
        ),
        visible_cases=[('split_pairs("a:1,b:2")', '[("a", "1"), ("b", "2")]')],
        hidden_cases=[('split_pairs("")', "[]"), ('split_pairs(" a : 1 ")', '[("a", "1")]')],
    ),
    _p(
        problem_id="db-eval-14",
        family="fam-aggregation",
        kind="debugging",
        split="evaluation",
        title="Weighted sum of two lists",
        statement=(
            "weighted_sum(values, weights) should total each value multiplied "
            "by the weight at the same position. Repair the implementation."
        ),
        func="weighted_sum",
        signature="weighted_sum(values, weights)",
        reference=(
            "def weighted_sum(values, weights):\n"
            "    total = 0\n"
            "    for value, weight in zip(values, weights):\n"
            "        total = total + value * weight\n"
            "    return total\n"
        ),
        visible_cases=[("weighted_sum([1, 2, 3], [2, 2, 2])", "12")],
        hidden_cases=[
            ("weighted_sum([], [])", "0"),
            ("weighted_sum([5], [0])", "0"),
            ("weighted_sum([2, 3], [1, 2])", "8"),
        ],
    ),
    _p(
        problem_id="db-eval-15",
        family="fam-numbers",
        kind="debugging",
        split="evaluation",
        title="Clamp a value to a range",
        statement=(
            "clamp(value, low, high) should return value limited to the range "
            "[low, high]. Repair the implementation."
        ),
        func="clamp",
        signature="clamp(value, low, high)",
        reference=(
            "def clamp(value, low, high):\n"
            "    span = high - low\n"
            "    offset = value - low\n"
            "    if offset < 0:\n"
            "        return low\n"
            "    if offset > span:\n"
            "        return high\n"
            "    return value\n"
        ),
        visible_cases=[("clamp(1, 2, 10)", "2")],
        hidden_cases=[
            ("clamp(15, 0, 10)", "10"),
            ("clamp(-3, 0, 10)", "0"),
            ("clamp(5, 0, 10)", "5"),
        ],
    ),
)
