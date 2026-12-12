"""The patch an attempt submits: one extraction rule for every condition (T2).

The submitted patch is ``git diff`` of the working tree against
``base_commit``, new files included, with **test files left out**. The rule is
applied by the harness, after the attempt ends, identically to B0, B1 and P,
so no condition's score depends on how carefully its agent built a diff.

Why test files are left out: the grader resets the files its ``test_patch``
modifies and then applies that patch. An agent-written file at a path the test
patch *adds* makes the test patch fail to apply, and an edited ``conftest.py``
changes how the hidden tests run. Neither the official grader nor
mini-swe-agent filters a submission (see ``docs/DECISIONS.md``, 2026-12-12,
"Patch extraction"), so the fallback rule from the W2 brief is used:

* any path with a directory component named ``tests``;
* a file named ``test_*.py`` or ``*_test.py``;
* a file named ``conftest.py``.

The diff is built in a throwaway git index (``GIT_INDEX_FILE``), so the
repository's own index is untouched and the extraction can run more than once.
Files ignored by the repository's ``.gitignore`` are not included, as with
``git add -A``.
"""

from __future__ import annotations

import hashlib
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Optional, Protocol

from devagent.swe.sandbox import WORKDIR, ExecResult

__all__ = [
    "PATCH_RULE",
    "PATCH_RULE_VERSION",
    "PatchExtraction",
    "PatchExtractionError",
    "extract_patch",
    "is_test_path",
]

#: Bumped whenever the rule changes, and recorded on every attempt.
PATCH_RULE_VERSION = "w2-v1"
PATCH_RULE = (
    "git diff against base_commit, new files included, excluding any path with a "
    "'tests' directory component and files named test_*.py, *_test.py or conftest.py"
)


class PatchExtractionError(RuntimeError):
    """The working tree could not be turned into a patch."""


class _Exec(Protocol):
    def exec(
        self,
        command: str,
        *,
        timeout: float = ...,
        max_output_bytes: int = ...,
        activate: bool = ...,
        stdin: Optional[bytes] = ...,
        keep: str = ...,
    ) -> ExecResult: ...


def is_test_path(path: str) -> bool:
    """Whether the T2 rule leaves ``path`` out of a submitted patch."""
    parts = PurePosixPath(path).parts
    if not parts:
        return False
    name = parts[-1]
    if "tests" in parts[:-1]:
        return True
    if name == "conftest.py":
        return True
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


@dataclass(frozen=True)
class PatchExtraction:
    patch: str
    #: Files in the patch, in git's order.
    files: tuple[str, ...]
    #: Changed files the rule left out.
    excluded: tuple[str, ...]
    rule_version: str = PATCH_RULE_VERSION

    @property
    def empty(self) -> bool:
        return not self.patch.strip()

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.patch.encode("utf-8")).hexdigest()

    def describe(self) -> dict[str, object]:
        return {
            "rule_version": self.rule_version,
            "files": list(self.files),
            "excluded": list(self.excluded),
            "bytes": len(self.patch.encode("utf-8")),
            "sha256": self.sha256,
        }


def _staged(base_commit: str) -> str:
    """Shell that stages the whole working tree in a throwaway index."""
    base = shlex.quote(base_commit)
    return (
        "set -e\n"
        'idx_dir="$(mktemp -d)"\n'
        "trap 'rm -rf \"$idx_dir\"' EXIT\n"
        'export GIT_INDEX_FILE="$idx_dir/index"\n'
        f"git read-tree {base}\n"
        "git add -A\n"
    )


def extract_patch(
    sandbox: _Exec, base_commit: str, *, root: str = WORKDIR, timeout: float = 300
) -> PatchExtraction:
    """Apply the T2 rule to the repository at ``root`` inside ``sandbox``."""
    cd = f"cd {shlex.quote(root)}\n"
    names = sandbox.exec(
        cd
        + _staged(base_commit)
        + f"git diff --cached --no-renames --name-only -z {shlex.quote(base_commit)}\n",
        timeout=timeout,
        activate=False,
    )
    if not names.ok or names.truncated:
        raise PatchExtractionError(
            f"could not list changed files (exit {names.exit_code}): {names.stderr.strip()[-300:]}"
        )
    changed = [n for n in names.stdout.split("\x00") if n]
    kept = [n for n in changed if not is_test_path(n)]
    excluded = tuple(n for n in changed if is_test_path(n))
    if not kept:
        return PatchExtraction(patch="", files=(), excluded=excluded)
    paths = " ".join(shlex.quote(p) for p in kept)
    diff = sandbox.exec(
        cd
        + _staged(base_commit)
        + "git --literal-pathspecs diff --cached --no-renames --binary "
        + f"{shlex.quote(base_commit)} -- {paths}\n",
        timeout=timeout,
        max_output_bytes=50_000_000,
        activate=False,
    )
    if not diff.ok or diff.truncated:
        raise PatchExtractionError(
            f"could not build the patch (exit {diff.exit_code}): {diff.stderr.strip()[-300:]}"
        )
    return PatchExtraction(patch=diff.stdout, files=tuple(kept), excluded=excluded)
