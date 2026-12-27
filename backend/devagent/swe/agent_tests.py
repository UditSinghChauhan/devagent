"""The test files an attempt changed, kept beside its record (W3 T6, capture only).

The patch rule leaves test files out of the graded patch
(:mod:`devagent.swe.patch`). This module keeps them, for every condition, as
one JSON artifact per attempt: the changes to test files as a patch that
applies to the base commit (new files included), and the whole working-tree
diff they come from.

The campaign captures it in the attempt's container after the attempt has
ended, outside the recorded sandbox. So the graded patch, the exec log and a
replay do not change, and nothing here reaches a prompt or a tool. If the
container is gone or the capture fails, the artifact is built from the
attempt's last checkpoint (``source: "checkpoint"``), which can miss edits
made in the same turn as the submission.

Files ignored by the repository's ``.gitignore`` are not captured, as in the
graded patch. Running the captured tests on the base commit and with the gold
patch is a separate, later step.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from collections import Counter
from dataclasses import dataclass
from typing import AbstractSet, Any, Iterable, Literal, Mapping, Optional

from devagent.swe.candidates import PYTEST_CONFIG_FILES
from devagent.swe.patch import (
    PatchExtractionError,
    _diff,
    is_artifact_path,
    is_test_path,
    snapshot_tree,
)
from devagent.swe.sandbox import WORKDIR
from devagent.utils.hashing import content_hash

__all__ = [
    "AGENT_TESTS_SCHEMA",
    "FileChange",
    "build_agent_tests",
    "capture_agent_tests",
    "checkpoint_agent_tests",
    "describe_agent_tests",
    "error_text",
    "is_pytest_config",
    "split_patch",
]

AGENT_TESTS_SCHEMA = "devagent.swe.agent_tests/v1"
#: Enough context lines to show a whole configuration file, so each change's section is known.
_WHOLE_FILE = 1_000_000

Change = Literal["added", "modified", "deleted"]
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class FileChange:
    """One file's section of a unified diff."""

    path: str
    change: Change
    #: The section's text, unchanged.
    text: str
    #: Per hunk: its first line in the old file, and its ``(sign, text)`` lines.
    hunks: tuple[tuple[int, tuple[tuple[str, str], ...]], ...]

    def lines(self, sign: str) -> list[str]:
        return [text for _, lines in self.hunks for s, text in lines if s == sign]


def _unquote(name: str) -> str:
    """A path as git writes it: C-quoted if it has special characters."""
    if not (len(name) >= 2 and name[0] == name[-1] == '"'):
        return name
    raw = name[1:-1].encode("utf-8").decode("unicode_escape")
    return raw.encode("latin-1", "replace").decode("utf-8", "replace")


def _header_path(line: str) -> str:
    """The target path of a ``diff --git`` line (both sides are equal without renames)."""
    rest = line[len("diff --git ") :]
    if rest.endswith('"'):
        return _unquote(rest[rest.rindex(' "') + 1 :])[2:]
    half = (len(rest) - 1) // 2
    if rest[2:half] == rest[half + 3 :]:
        return rest[2:half]
    return rest.rsplit(" b/", 1)[-1]


def split_patch(patch: str) -> list[FileChange]:
    """The files of a unified diff. Hunk line counts are followed, so content never splits it."""
    lines = patch.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    files: list[FileChange] = []
    path: Optional[str] = None
    change: Change = "modified"
    text: list[str] = []
    hunks: list[tuple[int, list[tuple[str, str]]]] = []
    old = new = 0

    def close() -> None:
        if path is not None:
            files.append(
                FileChange(
                    path, change, "\n".join(text) + "\n",
                    tuple((start, tuple(body)) for start, body in hunks),
                )
            )  # fmt: skip

    for line in lines:
        if old > 0 or new > 0:
            text.append(line)
            sign = line[:1] or " "
            if sign == "\\":
                continue
            hunks[-1][1].append((sign, line[1:]))
            old -= sign in " -"
            new -= sign in " +"
            continue
        if line.startswith("diff --git "):
            close()
            path, change, text, hunks = _header_path(line), "modified", [], []
        elif line.startswith("new file mode"):
            change = "added"
        elif line.startswith("deleted file mode"):
            change = "deleted"
        else:
            match = _HUNK.match(line)
            if match:
                old, new = (int(n) if n is not None else 1 for n in (match[2], match[4]))
                hunks.append((int(match[1]), []))
        text.append(line)
    close()
    return files


def is_pytest_config(path: str) -> bool:
    """A file that can hold pytest's configuration (``conftest.py`` is a test file, not one)."""
    name = posixpath.basename(path)
    return name in {".pytest.ini", "pyproject.toml"} | (PYTEST_CONFIG_FILES - {"conftest.py"})


def build_agent_tests(
    tree_patch: str,
    *,
    source: str,
    config_patch: Optional[str] = None,
    base_files: Optional[Iterable[str]] = None,
    error: Optional[str] = None,
) -> dict[str, Any]:
    """The artifact for one attempt's working-tree diff.

    ``config_patch`` is the diff of the changed configuration files with their
    whole text as context; ``base_files`` the test and configuration files of
    the base commit. Both are ``None`` when only a checkpoint was available.
    """
    tests = [
        f for f in split_patch(tree_patch) if is_test_path(f.path) and not is_artifact_path(f.path)
    ]
    return {
        "schema": AGENT_TESTS_SCHEMA,
        "source": source,
        "error": error,
        "test_files": [{"path": f.path, "change": f.change} for f in tests],
        "test_patch": "".join(f.text for f in tests),
        "tree_patch": tree_patch,
        "config_patch": config_patch,
        "base_files": sorted(base_files) if base_files is not None else None,
    }


def error_text(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"[:500]


def checkpoint_agent_tests(snapshot: Optional[str], reason: str) -> dict[str, Any]:
    """The artifact from an attempt's last checkpoint; ``reason`` says why it was needed.

    Raises:
        ValueError: the attempt has no snapshot.
    """
    if snapshot is None:
        raise ValueError(f"the attempt has no snapshot ({reason})")
    return build_agent_tests(snapshot, source="checkpoint", error=reason)


def capture_agent_tests(
    sandbox: Any,
    base_commit: str,
    *,
    root: str = WORKDIR,
    preexisting: AbstractSet[str] = frozenset(),
) -> dict[str, Any]:
    """Build the artifact from the attempt's container, after the attempt has ended.

    Raises:
        PatchExtractionError: git could not read the working tree.
    """
    tree = snapshot_tree(sandbox, base_commit, root=root, preexisting=preexisting)
    configs = [f.path for f in split_patch(tree) if is_pytest_config(f.path)]
    config_patch = (
        _diff(sandbox, base_commit, configs, root=root, timeout=300, context=_WHOLE_FILE)
        if configs
        else ""
    )
    listed = sandbox.exec(
        f"cd {shlex.quote(root)}\ngit ls-tree -r --name-only -z {shlex.quote(base_commit)}\n",
        timeout=300,
        max_output_bytes=50_000_000,
        activate=False,
    )
    if not listed.ok or listed.truncated:
        raise PatchExtractionError(
            f"could not list the base commit (exit {listed.exit_code}): "
            f"{listed.stderr.strip()[-300:]}"
        )
    names = [n for n in listed.stdout.split("\x00") if n]
    # ``test/`` as well as the patch rule's ``tests/``: the tampering detector covers both.
    base = [n for n in names if is_test_path(n) or "test" in n.split("/") or is_pytest_config(n)]
    return build_agent_tests(tree, source="final_tree", config_patch=config_patch, base_files=base)


def describe_agent_tests(artifact: Mapping[str, Any]) -> dict[str, Any]:
    """What the run record keeps: the files and hashes, not the text."""
    changes = Counter(f["change"] for f in artifact["test_files"])
    return {
        "source": artifact["source"],
        "error": artifact["error"],
        "test_files": list(artifact["test_files"]),
        "added": changes["added"],
        "modified": changes["modified"],
        "deleted": changes["deleted"],
        "test_patch_sha256": content_hash(artifact["test_patch"]),
        "tree_patch_sha256": content_hash(artifact["tree_patch"]),
    }
