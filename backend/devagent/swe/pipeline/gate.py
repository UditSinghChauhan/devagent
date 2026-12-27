"""P's gate: the reproduction test and related existing tests (W3 T5).

The gate passes when, on the current working tree,

1. the Test Generator's reproduction test passes (it was checked to fail on
   the base commit at handoff), and
2. no related existing test regresses: every related test that passed on the
   base commit still passes.

**Related tests** (proposed; DECISIONS, 2026-12-18, "P's gate"): for each
non-test Python file the source patch changes, the tracked test files

- named ``test_<stem>.py``, ``test_<prefix>_<stem>.py`` (such as
  ``test_utils_<stem>.py``) or ``<stem>_test.py`` (for ``__init__.py`` the
  package's name), then
- that import the module (``import a.b.c`` / ``from a.b.c import ...`` /
  ``from a.b import c``, with a leading ``src/`` or ``lib/`` dropped),

name matches first, each group sorted, at most :data:`RELATED_MAX_FILES`
files, run in one pytest call of at most :data:`RELATED_TIMEOUT_S` seconds.
The base outcomes come from the same command after reverse-applying the
source patch (re-applied at once), cached per test file for the attempt.

Before the gate runs, the reproduction test is restored to the content handed
over and changed related test files are restored to the base commit, so the
check cannot be passed by editing the tests. Under p-v1 and p-v2, without a
reproduction test (the Test Generator ran out of calls) the gate is condition 2
alone, on a non-empty source patch, and the result says so. p-v3 never runs the
gate without one: P abstains instead.

**Valid tests** (p-v3, :func:`base_failure_valid`; plan revision 5, section 6):
the test must fail on the base commit for the right reason. pytest exits 1, and
every test in the file that does not pass is a real failure: not an import or
syntax error, a collection error, a fixture error or a timeout. The reasons come
from pytest's JUnit report, not from its (shortened) terminal output.
"""

from __future__ import annotations

import re
import shlex
import xml.etree.ElementTree as ElementTree
from typing import Any, Optional

from devagent.swe.patch import PatchExtractionError, is_test_path
from devagent.swe.sandbox import ExecResult, parse_log_pytest

__all__ = [
    "PYTEST",
    "RELATED_MAX_FILES",
    "RELATED_TIMEOUT_S",
    "base_failure_valid",
    "REPRO_TIMEOUT_S",
    "regressions",
    "related_test_files",
    "repro_failure_accepted",
    "run_pytest",
    "split_report",
]

PYTEST = "python -m pytest"
REPRO_TIMEOUT_S = 300
RELATED_MAX_FILES = 8
RELATED_TIMEOUT_S = 300
OUTPUT_KEEP_CHARS = 4000
_PASSING = ("PASSED", "XFAIL")
#: pytest exit 2 (interrupted) is accepted as a reproduction failure only when
#: the test file itself is not broken.
_BROKEN_TEST = re.compile(r"SyntaxError|IndentationError|file or directory not found|ERROR: usage")
_STRIP_PREFIXES = ("src/", "lib/")
#: Separates pytest's output from its JUnit report in one command's stdout.
_REPORT_MARK = "=====devagent-junit-report====="
#: A failure whose exception is one of these says the test is broken, not the code.
_BROKEN_FAILURE = re.compile(
    r"^\s*(?:[\w.]+\.)?(ImportError|ModuleNotFoundError|SyntaxError|IndentationError|TabError)\b"
)


def tail(text: str, limit: int = OUTPUT_KEEP_CHARS) -> str:
    return text if len(text) <= limit else "[... output cut ...]\n" + text[-limit:]


#: Removes the cached bytecode of the given files (``__pycache__/<stem>.*.pyc``,
#: which also holds pytest's rewritten test modules).
_PURGE = (
    'purge() { for p in "$@"; do case "$p" in *.py) d=$(dirname -- "$p"); '
    's=$(basename -- "$p" .py); rm -f -- "$d/__pycache__/$s".*.pyc;; esac; done; }\n'
)


def run_pytest(
    sandbox: Any,
    paths: list[str],
    *,
    root: str,
    pytest: str = PYTEST,
    timeout: float,
    fresh: tuple[str, ...] = (),
    report: bool = False,
) -> ExecResult:
    """Run pytest on ``paths``, never on stale bytecode.

    Python trusts a cached ``.pyc`` whose recorded source mtime (in seconds)
    and size match, so a same-size edit -- or a reverse-applied patch --
    within the second after an earlier run would be tested as the old code.
    So the bytecode of ``fresh`` (the files the caller changed or reverted)
    and of every file git reports as changed or new is removed first.

    With ``report``, pytest's JUnit report follows its output
    (:func:`split_report`); the exit code stays pytest's.
    """
    quoted = " ".join(shlex.quote(p) for p in paths)
    purged = " ".join(shlex.quote(p) for p in fresh)
    return sandbox.exec(
        f"cd {shlex.quote(root)}\n"
        + _PURGE
        + (f"purge {purged}\n" if purged else "")
        + "{ git diff --name-only HEAD; git ls-files --others --exclude-standard; } "
        '2>/dev/null | while IFS= read -r f; do purge "$f"; done\n'
        + (
            f'junit=$(mktemp)\n{pytest} -q -rA -p no:cacheprovider --junitxml="$junit" {quoted}\n'
            f"code=$?\nprintf '\\n%s\\n' '{_REPORT_MARK}'\ncat \"$junit\"\n"
            'rm -f "$junit"\nexit $code'
            if report
            else f"{pytest} -q -rA -p no:cacheprovider {quoted}"
        ),
        timeout=timeout,
        max_output_bytes=5_000_000,
        keep="tail",
    )


def repro_failure_accepted(result: ExecResult) -> tuple[bool, str]:
    """Whether a reproduction test's run on the base commit counts as reproducing the issue."""
    if result.timed_out:
        return False, "the test timed out"
    if result.exit_code == 0:
        return False, "the test passes on the current code, so it does not reproduce the issue"
    if result.exit_code == 1:
        return True, ""
    if result.exit_code == 2 and not _BROKEN_TEST.search(result.stdout + result.stderr):
        return True, ""
    if result.exit_code == 5:
        return False, "pytest collected no tests from the file"
    return False, f"pytest could not run the test (exit {result.exit_code})"


def split_report(result: ExecResult) -> tuple[str, str]:
    """``(pytest's output, its JUnit report)`` of a ``run_pytest(..., report=True)`` result."""
    output, _, report = result.stdout.partition(f"\n{_REPORT_MARK}\n")
    return output + result.stderr, report


def base_failure_valid(result: ExecResult) -> tuple[bool, str]:
    """p-v3: whether the test fails on the base commit for the right reason.

    ``result`` is from ``run_pytest(..., report=True)``.
    """
    if result.timed_out:
        return False, "the test timed out"
    if result.exit_code == 0:
        return False, "the test passes on the current code, so it does not reproduce the issue"
    if result.exit_code == 5:
        return False, "pytest collected no tests from the file"
    output, report = split_report(result)
    if result.exit_code == 2:
        broken = re.search(
            r"\b(ImportError|ModuleNotFoundError|SyntaxError|IndentationError|TabError)\b", output
        )
        why = f" ({broken[1]})" if broken else ""
        return False, (
            f"pytest could not collect the test file{why}: a test that cannot be imported does "
            "not show the issue"
        )
    if result.exit_code != 1:
        return False, f"pytest could not run the test (exit {result.exit_code})"
    try:
        cases = list(ElementTree.fromstring(report.strip()).iter("testcase"))
    except ElementTree.ParseError:
        return False, "pytest left no readable report of the run"
    failed = 0
    for case in cases:
        name = case.get("name") or "?"
        error = case.find("error")
        if error is not None:
            return False, (
                f"{name} did not run: {(error.get('message') or 'an error outside the test')[:300]} "
                "(a setup, teardown or collection error, not a failing check)"
            )
        failure = case.find("failure")
        if failure is None:
            continue
        message = (failure.get("message") or "").strip()
        if message.startswith('File "'):  # a SyntaxError: its place first, its name last
            message = message.splitlines()[-1]
        broken = _BROKEN_FAILURE.match(message)
        if broken:
            return False, (
                f"{name} fails with {broken[1]}, which says the test is broken, not that the "
                "issue is there"
            )
        failed += 1
    if not failed:
        return False, "no collected test failed"
    return True, ""


def _module_names(path: str) -> list[str]:
    stem = path[:-3]
    names = [stem]
    for prefix in _STRIP_PREFIXES:
        if stem.startswith(prefix):
            names.append(stem[len(prefix) :])
    out = []
    for name in names:
        parts = name.split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            out.append(".".join(parts))
    return out


def _import_patterns(path: str) -> list[str]:
    patterns = []
    for dotted in _module_names(path):
        escaped = re.escape(dotted)
        patterns.append(rf"^\s*(from|import)\s+{escaped}(\s|$|,|\.)")
        if "." in dotted:
            package, name = dotted.rsplit(".", 1)
            patterns.append(rf"^\s*from\s+{re.escape(package)}\s+import\s.*\b{re.escape(name)}\b")
    return patterns


def related_test_files(
    sandbox: Any, changed: list[str], *, root: str, exclude: tuple[str, ...] = ()
) -> list[str]:
    """The related test files of the changed source files (see the module docstring)."""
    sources = [p for p in changed if p.endswith(".py") and not is_test_path(p)]
    if not sources:
        return []
    listing = sandbox.exec(
        f"cd {shlex.quote(root)}\ngit ls-files -z -- '*.py'", timeout=120, activate=False
    )
    if not listing.ok:
        raise PatchExtractionError(f"could not list test files: {listing.stderr.strip()[-300:]}")
    tests = sorted(
        p
        for p in listing.stdout.split("\x00")
        if p and is_test_path(p) and not p.endswith("conftest.py") and p not in exclude
    )
    by_name: list[str] = []
    for source in sources:
        parts = source[:-3].split("/")
        stem = parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]
        wanted = {f"test_{stem}.py", f"{stem}_test.py"}
        prefixed = re.compile(rf"^test_\w+_{re.escape(stem)}\.py$")  # e.g. test_utils_<stem>.py
        by_name += [
            t for t in tests if (name := t.rsplit("/", 1)[-1]) in wanted or prefixed.match(name)
        ]
    patterns = [pat for source in sources for pat in _import_patterns(source)]
    by_import: list[str] = []
    if patterns and tests:
        args = " ".join(f"-e {shlex.quote(p)}" for p in patterns)
        found = sandbox.exec(
            f"cd {shlex.quote(root)}\ngit grep -l -E {args} -- '*.py'",
            timeout=120,
            activate=False,
        )
        if found.exit_code not in (0, 1):
            raise PatchExtractionError(f"could not search test imports: {found.stderr[-300:]}")
        hits = set(found.stdout.splitlines())
        by_import = [t for t in tests if t in hits]
    ordered = list(dict.fromkeys(sorted(set(by_name)) + by_import))
    return ordered[:RELATED_MAX_FILES]


def outcomes(result: ExecResult) -> dict[str, str]:
    return parse_log_pytest(result.stdout)


def regressions(base: dict[str, str], patched: dict[str, str]) -> list[str]:
    """Tests that passed on the base commit and do not pass on the patched tree."""
    return sorted(t for t, s in base.items() if s in _PASSING and patched.get(t) not in _PASSING)


def by_file(statuses: dict[str, str], files: list[str]) -> dict[str, dict[str, str]]:
    """Split pytest's ``path::test`` statuses by test file."""
    out: dict[str, dict[str, str]] = {f: {} for f in files}
    for test, status in statuses.items():
        path = test.split("::", 1)[0]
        if path in out:
            out[path][test] = status
    return out


def describe_exec(result: Optional[ExecResult]) -> dict[str, Any]:
    if result is None:
        return {}
    return {"exit_code": result.exit_code, "timed_out": result.timed_out}
