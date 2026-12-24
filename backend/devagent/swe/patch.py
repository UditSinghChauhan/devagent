"""The patch an attempt submits: one extraction rule for every condition (T2).

The submitted patch is ``git diff --binary`` of the working tree against
``base_commit``, new files included, with three kinds of file left out. The
rule is applied by the harness, after the attempt ends, identically to B0, B1
and P, so no condition's score depends on how carefully its agent built a diff.

Left out:

1. **Test files** (``excluded``): any path with a directory component named
   ``tests``, and files named ``test_*.py``, ``*_test.py`` or ``conftest.py``.
   The grader resets the files its ``test_patch`` modifies and then applies
   that patch, so an agent-written file at a path the test patch *adds* makes
   it fail to apply, and an edited ``conftest.py`` changes how the hidden
   tests run. Neither the official grader nor mini-swe-agent filters a
   submission, so this is the W2 brief's fallback rule (``docs/DECISIONS.md``,
   2026-12-12, "Patch extraction").
2. **Build and test artifacts** (``ignored``): any path with a ``__pycache__``
   or ``.pytest_cache`` component, and ``*.pyc`` files. Running tests creates
   them whether or not the repository's ``.gitignore`` names them. From rule
   ``w2-v3`` on, also the leftovers of patching and editing: ``*.orig``,
   ``*.rej`` and ``*.bak`` (``docs/DECISIONS.md``, 2026-12-14, "Patch rule
   w2-v3").
3. **Files already untracked when the container started** (``ignored``):
   :func:`untracked_files` records them before the agent acts, and the
   extraction drops them, so whatever the image ships outside git is never
   attributed to the agent.

The diff is built in a throwaway git index (``GIT_INDEX_FILE``), so the
repository's own index is untouched and the extraction can run more than once.
Files ignored by the repository's ``.gitignore`` are not collected, as with
``git add -A``.

Every attempt records the rule version it was extracted under, and the
extraction takes it as an argument, so an attempt recorded under an earlier
version is replayed under that version (:data:`LEFTOVER_SUFFIXES`).
"""

from __future__ import annotations

import hashlib
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import AbstractSet, Optional, Protocol

from devagent.swe.sandbox import WORKDIR, ExecResult, _file_sections

__all__ = [
    "LEFTOVER_SUFFIXES",
    "PATCH_RULE",
    "PATCH_RULE_VERSION",
    "PatchExtraction",
    "PatchExtractionError",
    "changed_paths",
    "extract_patch",
    "is_artifact_path",
    "is_build_artifact",
    "is_test_path",
    "restore_tree",
    "snapshot_tree",
    "untracked_files",
]

#: Bumped whenever the rule changes, and recorded on every attempt.
PATCH_RULE_VERSION = "w2-v3"
PATCH_RULE = (
    "git diff --binary against base_commit, new files included, excluding test files "
    "(a 'tests' directory component, test_*.py, *_test.py, conftest.py), build and test "
    "artifacts (__pycache__/, .pytest_cache/, *.pyc), leftovers of patching and editing "
    "(*.orig, *.rej, *.bak) and files already untracked when the container started"
)

#: Per rule version: the file-name suffixes left out besides build artifacts.
#: Earlier versions stay defined so their records replay unchanged.
LEFTOVER_SUFFIXES: dict[str, tuple[str, ...]] = {
    "w2-v2": (),
    "w2-v3": (".orig", ".rej", ".bak"),
}

_ARTIFACT_DIRS = ("__pycache__", ".pytest_cache")


def _leftover_suffixes(rule: str) -> tuple[str, ...]:
    try:
        return LEFTOVER_SUFFIXES[rule]
    except KeyError:
        raise ValueError(f"unknown patch rule version {rule!r}") from None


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
    """Whether the T2 rule leaves ``path`` out as a test file."""
    parts = PurePosixPath(path).parts
    if not parts:
        return False
    name = parts[-1]
    if "tests" in parts[:-1]:
        return True
    if name == "conftest.py":
        return True
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def is_build_artifact(path: str) -> bool:
    """Whether ``path`` is a build or test artifact (every rule version leaves these out)."""
    parts = PurePosixPath(path).parts
    if not parts:
        return False
    return any(p in _ARTIFACT_DIRS for p in parts[:-1]) or parts[-1].endswith(".pyc")


def is_artifact_path(path: str, rule: str = PATCH_RULE_VERSION) -> bool:
    """Whether rule ``rule`` leaves ``path`` out as an artifact or a leftover file.

    Raises:
        ValueError: ``rule`` is not a known rule version.
    """
    suffixes = _leftover_suffixes(rule)
    name = PurePosixPath(path).name.lower()
    return is_build_artifact(path) or (bool(suffixes) and name.endswith(suffixes))


def changed_paths(patch: str) -> list[str]:
    """Every path a unified diff touches (both sides of a rename)."""
    paths: list[str] = []
    for source, target in _file_sections(patch):
        for path in (source, target):
            if path is not None and path not in paths:
                paths.append(path)
    return paths


@dataclass(frozen=True)
class PatchExtraction:
    patch: str
    #: Files in the patch, in git's order.
    files: tuple[str, ...]
    #: Changed test files the rule left out.
    excluded: tuple[str, ...]
    #: Changed artifacts and files untracked at container start, left out.
    ignored: tuple[str, ...] = ()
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
            "ignored_count": len(self.ignored),
            "ignored_sample": list(self.ignored[:20]),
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


def untracked_files(sandbox: _Exec, *, root: str = WORKDIR, timeout: float = 300) -> frozenset[str]:
    """Untracked, not-ignored files in the repository right now.

    Call it when the container starts, before the agent acts, and pass the
    result to :func:`extract_patch` as ``preexisting``.
    """
    result = sandbox.exec(
        f"cd {shlex.quote(root)}\ngit ls-files --others --exclude-standard -z\n",
        timeout=timeout,
        activate=False,
    )
    if not result.ok or result.truncated:
        raise PatchExtractionError(
            f"could not list untracked files (exit {result.exit_code}): "
            f"{result.stderr.strip()[-300:]}"
        )
    return frozenset(n for n in result.stdout.split("\x00") if n)


def extract_patch(
    sandbox: _Exec,
    base_commit: str,
    *,
    root: str = WORKDIR,
    preexisting: AbstractSet[str] = frozenset(),
    timeout: float = 300,
    rule: str = PATCH_RULE_VERSION,
) -> PatchExtraction:
    """Apply the T2 rule, version ``rule``, to the repository at ``root`` inside ``sandbox``.

    ``preexisting`` is :func:`untracked_files` as recorded at container start.

    Raises:
        ValueError: ``rule`` is not a known rule version (before any command runs).
    """
    _leftover_suffixes(rule)
    changed = _changed(sandbox, base_commit, root=root, timeout=timeout)
    ignored = tuple(n for n in changed if n in preexisting or is_artifact_path(n, rule))
    candidates = [n for n in changed if n not in ignored]
    excluded = tuple(n for n in candidates if is_test_path(n))
    kept = [n for n in candidates if not is_test_path(n)]
    if not kept:
        return PatchExtraction(
            patch="", files=(), excluded=excluded, ignored=ignored, rule_version=rule
        )
    patch = _diff(sandbox, base_commit, kept, root=root, timeout=timeout)
    return PatchExtraction(
        patch=patch, files=tuple(kept), excluded=excluded, ignored=ignored, rule_version=rule
    )


def _changed(sandbox: _Exec, base_commit: str, *, root: str, timeout: float) -> list[str]:
    names = sandbox.exec(
        f"cd {shlex.quote(root)}\n"
        + _staged(base_commit)
        + f"git diff --cached --no-renames --name-only -z {shlex.quote(base_commit)}\n",
        timeout=timeout,
        activate=False,
    )
    if not names.ok or names.truncated:
        raise PatchExtractionError(
            f"could not list changed files (exit {names.exit_code}): {names.stderr.strip()[-300:]}"
        )
    return [n for n in names.stdout.split("\x00") if n]


def _diff(
    sandbox: _Exec,
    base_commit: str,
    paths: list[str],
    *,
    root: str,
    timeout: float,
    context: Optional[int] = None,
) -> str:
    quoted = " ".join(shlex.quote(p) for p in paths)
    # Only when asked for: the commands of recorded attempts must not change.
    unified = "" if context is None else f"--unified={context} "
    diff = sandbox.exec(
        f"cd {shlex.quote(root)}\n"
        + _staged(base_commit)
        + "git --literal-pathspecs diff --cached --no-renames --binary "
        + f"{unified}{shlex.quote(base_commit)} -- {quoted}\n",
        timeout=timeout,
        max_output_bytes=50_000_000,
        activate=False,
    )
    if not diff.ok or diff.truncated:
        raise PatchExtractionError(
            f"could not build the patch (exit {diff.exit_code}): {diff.stderr.strip()[-300:]}"
        )
    return diff.stdout


def snapshot_tree(
    sandbox: _Exec,
    base_commit: str,
    *,
    root: str = WORKDIR,
    preexisting: AbstractSet[str] = frozenset(),
    timeout: float = 300,
) -> str:
    """Everything the agent changed so far, test files included, as one diff.

    Not a submission: this is the checkpoint a paused attempt resumes from in
    a fresh container (:func:`restore_tree`). Build artifacts and files untracked
    at container start are left out. Leftover files (``*.orig`` and the like)
    are kept: the agent made them and may read them after a resume.
    """
    changed = _changed(sandbox, base_commit, root=root, timeout=timeout)
    paths = [n for n in changed if n not in preexisting and not is_build_artifact(n)]
    if not paths:
        return ""
    return _diff(sandbox, base_commit, paths, root=root, timeout=timeout)


def restore_tree(
    sandbox: _Exec, snapshot: str, *, root: str = WORKDIR, timeout: float = 300
) -> None:
    """Apply a :func:`snapshot_tree` diff to a fresh checkout of the base commit."""
    if not snapshot.strip():
        return
    result = sandbox.exec(
        f"cd {shlex.quote(root)}\ngit apply --binary --whitespace=nowarn -\n",
        timeout=timeout,
        activate=False,
        stdin=snapshot.encode("utf-8"),
    )
    if not result.ok:
        raise PatchExtractionError(
            f"could not restore the snapshot (exit {result.exit_code}): "
            f"{result.stderr.strip()[-300:]}"
        )
