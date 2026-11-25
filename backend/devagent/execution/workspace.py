"""The private working directory a sandboxed execution runs inside.

Every execution gets a fresh temporary directory, is launched with that
directory as its working directory, and the directory is removed afterwards.
A file name supplied by a caller is *validated*, never sanitised: a name that
resolves outside the workspace is refused, because rewriting it would hide the
fact that something tried.

A temporary directory is **not** a security boundary. A child process can still
read anything the user can read, using an absolute path. What the workspace
provides is containment of the *intended* file operations, a clean slate per
run, and the guarantee that nothing generated survives on disk afterwards.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from types import TracebackType
from typing import Mapping, Optional, Type

from devagent.execution.errors import UnsafePathError, WorkspaceError

__all__ = ["WORKSPACE_PREFIX", "SandboxWorkspace"]

#: Recognisable prefix, so a leaked directory can be attributed and cleaned up.
WORKSPACE_PREFIX = "devagent-sandbox-"

#: Ceiling on a single file read back out of a workspace (a machine-readable
#: test report). Large enough for a real suite, small enough that a runaway
#: writer cannot exhaust memory in the parent.
MAX_COLLECTED_FILE_BYTES = 4 * 1024 * 1024


class SandboxWorkspace:
    """A temporary directory with validated writes and guaranteed cleanup.

    Use as a context manager::

        with SandboxWorkspace() as workspace:
            workspace.write_files({"solution.py": source})
            ...

    Args:
        keep: Leave the directory in place on exit. For debugging a failing
            run by hand; never the default, because generated code would then
            accumulate on disk.
        parent: Directory to create the workspace in. Defaults to the system
            temporary directory, which is deliberately *outside* the repository
            so a stray run cannot be collected by the project's own tooling.
    """

    def __init__(self, *, keep: bool = False, parent: Optional[Path] = None) -> None:
        self.keep = keep
        self._parent = parent
        self._path: Optional[Path] = None
        self.removed = False

    # ---- lifecycle -------------------------------------------------------
    def create(self) -> "SandboxWorkspace":
        if self._path is not None:
            return self
        try:
            raw = tempfile.mkdtemp(prefix=WORKSPACE_PREFIX, dir=self._parent)
        except OSError as exc:
            raise WorkspaceError(f"could not create a sandbox workspace: {exc}") from exc
        # Resolve once: every later containment check compares against the real
        # path, so a symlinked temporary directory cannot defeat the check.
        self._path = Path(raw).resolve()
        self.removed = False
        return self

    def cleanup(self) -> bool:
        """Remove the workspace. Returns True when it is gone."""
        if self._path is None:
            return True
        if self.keep:
            return False
        shutil.rmtree(self._path, ignore_errors=True)
        self.removed = not self._path.exists()
        return self.removed

    def __enter__(self) -> "SandboxWorkspace":
        return self.create()

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        self.cleanup()

    # ---- paths -----------------------------------------------------------
    @property
    def path(self) -> Path:
        if self._path is None:
            raise WorkspaceError("workspace has not been created yet")
        return self._path

    def resolve(self, name: str) -> Path:
        """Resolve ``name`` inside the workspace, refusing any escape.

        Raises:
            UnsafePathError: The name is absolute, traverses upwards, or lands
                outside the workspace once symlinks are resolved.
        """
        root = self.path
        candidate = Path(name)
        if candidate.is_absolute():
            raise UnsafePathError(f"absolute paths are not allowed in a workspace: {name!r}")
        target = (root / candidate).resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise UnsafePathError(
                f"{name!r} resolves outside the sandbox workspace",
                detail=f"resolved to {target}",
            ) from exc
        return target

    # ---- contents --------------------------------------------------------
    def write_files(self, files: Mapping[str, str]) -> dict[str, Path]:
        """Materialise ``files`` (relative name -> body) inside the workspace."""
        written: dict[str, Path] = {}
        for name, body in files.items():
            target = self.resolve(name)
            if target.is_symlink():
                raise UnsafePathError(f"refusing to write through a symlink: {name!r}")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(body, encoding="utf-8")
            except OSError as exc:
                raise WorkspaceError(f"could not write {name!r}: {exc}") from exc
            written[name] = target
        return written

    def read_text(self, name: str, *, limit: int = MAX_COLLECTED_FILE_BYTES) -> Optional[str]:
        """Read a file back out of the workspace, bounded. None if absent."""
        target = self.resolve(name)
        if not target.is_file():
            return None
        try:
            with target.open("rb") as handle:
                data = handle.read(limit)
        except OSError:
            return None
        return data.decode("utf-8", errors="replace")

    def listing(self) -> list[str]:
        """Every file currently in the workspace, as relative paths, sorted."""
        root = self.path
        return sorted(
            str(item.relative_to(root)) for item in root.rglob("*") if item.is_file()
        )
