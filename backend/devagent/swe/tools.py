"""The agent's tools for a SWE task (T1).

Seven tools, each with Pydantic-typed arguments and a JSON schema the gateway
sends as a function declaration:

``view``     numbered lines of a file
``search``   regular-expression search (ripgrep, or grep if the image lacks it)
``edit``     replace exactly one occurrence of a string in a file
``create``   write a new file; never overwrites
``run``      a shell command, with a timeout
``submit``   end the attempt; the harness extracts the patch (:mod:`devagent.swe.patch`)
``abstain``  end the attempt with no patch, giving a reason

Everything runs inside the task container through the sandbox's ``exec``.
Paths are checked twice: lexically here (``..`` and absolute paths outside the
repository are refused before anything runs), and inside the container with
``realpath``, so a symlink cannot lead outside either.

Every result the model sees is capped at fixed limits with a visible
truncation marker (see ``docs/DECISIONS.md``, 2026-12-12, "Tool limits"), and
every call -- refused, failed or successful -- produces one
:class:`ToolCallRecord`. A bad call is reported *to the model* as an error
result; it never raises out of :meth:`ToolBox.call`, because a malformed tool
call is agent behaviour, not a harness failure.
"""

from __future__ import annotations

import base64
import binascii
import posixpath
import shlex
import time
import types
import typing
from dataclasses import dataclass
from typing import AbstractSet, Any, Callable, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from devagent.schemas import ToolSpec
from devagent.swe.patch import PATCH_RULE_VERSION, PatchExtraction, extract_patch
from devagent.swe.sandbox import WORKDIR, ExecResult

__all__ = [
    "EDIT_MAX_FILE_BYTES",
    "OUTPUT_LIMIT_CHARS",
    "PATH_ESCAPE_EXIT",
    "RUN_DEFAULT_TIMEOUT_S",
    "RUN_MAX_TIMEOUT_S",
    "SEARCH_MAX_MATCHES",
    "TOOL_NAMES",
    "VIEW_MAX_LINES",
    "PathEscapeError",
    "ToolBox",
    "ToolCallRecord",
    "ToolOutcome",
    "resolve_path",
    "truncate",
]

# --- limits (recorded in DECISIONS.md; change them only with a new entry) ------

#: Characters of tool output the model sees per call: the first and last half.
OUTPUT_LIMIT_CHARS = 16_000
#: Lines one ``view`` call returns at most.
VIEW_MAX_LINES = 400
#: Matching lines one ``search`` call returns at most.
SEARCH_MAX_MATCHES = 100
#: ``run`` timeout when the model gives none, and the most it may ask for.
RUN_DEFAULT_TIMEOUT_S = 120
RUN_MAX_TIMEOUT_S = 600
#: ``edit`` refuses files larger than this (they are read whole).
EDIT_MAX_FILE_BYTES = 2_000_000
#: Bytes captured per stream from the container before the character cap.
_CAPTURE_BYTES = 1_000_000
_FS_TIMEOUT_S = 60

#: Exit code of the in-container path guard.
PATH_ESCAPE_EXIT = 98
_NOT_FOUND_EXIT = 3
_EXISTS_EXIT = 4
_TOO_LARGE_EXIT = 5

TOOL_NAMES = ("view", "search", "edit", "create", "run", "submit", "abstain")


class PathEscapeError(ValueError):
    """A path that resolves outside the repository root."""


def resolve_path(path: str, root: str = WORKDIR) -> str:
    """``path`` (relative to ``root``, or absolute) as a normalised absolute path.

    Raises:
        PathEscapeError: the path is empty, holds a NUL byte, or leaves ``root``.
    """
    if not path or not path.strip() or "\x00" in path:
        raise PathEscapeError("the path is empty or invalid")
    root = posixpath.normpath(root)
    joined = posixpath.normpath(posixpath.join(root, path))
    if joined != root and not joined.startswith(root.rstrip("/") + "/"):
        raise PathEscapeError(f"{path!r} is outside the repository ({root})")
    return joined


def truncate(text: str, limit: int = OUTPUT_LIMIT_CHARS) -> tuple[str, bool]:
    """Keep the first and last ``limit // 2`` characters, with a marker between."""
    if len(text) <= limit:
        return text, False
    half = limit // 2
    omitted = len(text) - 2 * half
    marker = f"\n[... {omitted} characters truncated by the harness ...]\n"
    return text[:half] + marker + text[-half:], True


# --- argument models -------------------------------------------------------------


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class ViewArgs(_Args):
    path: str = Field(description="File path, relative to the repository root.")
    start_line: int = Field(default=1, ge=1, description="First line to show (1-based).")
    end_line: Optional[int] = Field(
        default=None,
        ge=1,
        description=f"Last line to show. At most {VIEW_MAX_LINES} lines are shown per call.",
    )


class SearchArgs(_Args):
    pattern: str = Field(min_length=1, description="Regular expression to search for.")
    path: str = Field(
        default=".", description="File or directory to search, relative to the repository root."
    )


class EditArgs(_Args):
    path: str = Field(description="File path, relative to the repository root.")
    old: str = Field(
        min_length=1,
        description="Exact text to replace. It must occur exactly once in the file.",
    )
    new: str = Field(description="Replacement text.")


class CreateArgs(_Args):
    path: str = Field(description="New file path, relative to the repository root.")
    content: str = Field(description="The file's full content.")


class RunArgs(_Args):
    command: str = Field(
        min_length=1, description="Shell command, run with bash in the repository root."
    )
    timeout_s: int = Field(
        default=RUN_DEFAULT_TIMEOUT_S,
        ge=1,
        le=RUN_MAX_TIMEOUT_S,
        description=f"Seconds before the command is stopped (at most {RUN_MAX_TIMEOUT_S}).",
    )


class SubmitArgs(_Args):
    pass


class AbstainArgs(_Args):
    reason: str = Field(min_length=1, description="Why you are not submitting a fix.")


_DESCRIPTIONS = {
    "view": "Show numbered lines of a file in the repository.",
    "search": (
        f"Search files for a regular expression. Returns up to {SEARCH_MAX_MATCHES} "
        "matching lines as path:line:text."
    ),
    "edit": (
        "Replace one exact occurrence of `old` with `new` in a file. Fails, changing "
        "nothing, if `old` occurs zero times or more than once."
    ),
    "create": "Create a new file with the given content. Fails if the file already exists.",
    "run": (
        "Run a shell command in the repository root and return its exit code and output. "
        "Each call starts a new shell."
    ),
    "submit": "Finish: your changes to the repository are collected as the final patch.",
    "abstain": "Finish without submitting a fix, and say why.",
}

_ARGS: dict[str, type[_Args]] = {
    "view": ViewArgs,
    "search": SearchArgs,
    "edit": EditArgs,
    "create": CreateArgs,
    "run": RunArgs,
    "submit": SubmitArgs,
    "abstain": AbstainArgs,
}


def _json_type(annotation: Any) -> str:
    origin = typing.get_origin(annotation)
    if origin is Union or (hasattr(types, "UnionType") and origin is types.UnionType):
        members = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(members) != 1:
            raise TypeError(f"unsupported union {annotation!r}")
        annotation = members[0]
    if annotation is str:
        return "string"
    if annotation is int:
        return "integer"
    if annotation is bool:
        return "boolean"
    raise TypeError(f"unsupported argument type {annotation!r}")


def parameters_schema(model: type[BaseModel]) -> dict[str, Any]:
    """A plain JSON schema for ``model``: the subset function declarations accept.

    Built from the fields rather than ``model_json_schema()``, whose ``title``
    and ``anyOf`` keys are not part of that subset.
    """
    properties: dict[str, Any] = {}
    required: list[str] = []
    for name, info in model.model_fields.items():
        prop: dict[str, Any] = {"type": _json_type(info.annotation)}
        if info.description:
            prop["description"] = info.description
        for meta in info.metadata:
            if getattr(meta, "ge", None) is not None:
                prop["minimum"] = meta.ge
            if getattr(meta, "le", None) is not None:
                prop["maximum"] = meta.le
        properties[name] = prop
        if info.is_required():
            required.append(name)
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


# --- results -------------------------------------------------------------------


class ToolCallRecord(BaseModel):
    """One tool call, as the run record keeps it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool: str
    arguments: dict[str, Any]
    ok: bool
    error: Optional[str] = None
    exit_code: Optional[int] = None
    result_chars: int
    truncated: bool
    seconds: float


@dataclass(frozen=True)
class ToolOutcome:
    """What a call returns: the model-facing response and the record."""

    response: dict[str, Any]
    record: ToolCallRecord
    #: ``"submit"`` or ``"abstain"`` when the call ends the attempt.
    terminal: Optional[Literal["submit", "abstain"]] = None
    patch: Optional[PatchExtraction] = None
    abstain_reason: Optional[str] = None


class _ToolError(Exception):
    """A call the model made that cannot be carried out; reported back to it."""

    def __init__(self, message: str, exit_code: Optional[int] = None):
        super().__init__(message)
        self.exit_code = exit_code


# --- the tool box --------------------------------------------------------------


class ToolBox:
    """The tools of one attempt, bound to one sandbox and one base commit."""

    def __init__(
        self,
        sandbox: Any,
        base_commit: str,
        *,
        root: str = WORKDIR,
        preexisting: AbstractSet[str] = frozenset(),
        clock: Callable[[], float] = time.monotonic,
        patch_rule: str = PATCH_RULE_VERSION,
    ):
        """``preexisting``: :func:`~devagent.swe.patch.untracked_files` at container start.

        ``patch_rule``: the T2 rule version ``submit`` extracts under.
        """
        self.sandbox = sandbox
        self.base_commit = base_commit
        self.root = posixpath.normpath(root)
        self.preexisting = frozenset(preexisting)
        self._clock = clock
        self.patch_rule = patch_rule

    @staticmethod
    def specs() -> list[ToolSpec]:
        return [
            ToolSpec(
                name=name, description=_DESCRIPTIONS[name], parameters=parameters_schema(model)
            )
            for name, model in _ARGS.items()
        ]

    # -- dispatch

    def call(self, name: str, arguments: Optional[dict[str, Any]] = None) -> ToolOutcome:
        arguments = dict(arguments or {})
        started = self._clock()
        model = _ARGS.get(name)
        terminal: Optional[Literal["submit", "abstain"]] = None
        patch: Optional[PatchExtraction] = None
        reason: Optional[str] = None
        exit_code: Optional[int] = None
        try:
            if model is None:
                raise _ToolError(f"unknown tool {name!r}; available: {', '.join(TOOL_NAMES)}")
            try:
                args = model.model_validate(arguments)
            except ValidationError as exc:
                problems = "; ".join(
                    f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                    for e in exc.errors()
                )
                raise _ToolError(f"invalid arguments for {name}: {problems}") from None
            if isinstance(args, SubmitArgs):
                patch = extract_patch(
                    self.sandbox,
                    self.base_commit,
                    root=self.root,
                    preexisting=self.preexisting,
                    rule=self.patch_rule,
                )
                terminal = "submit"
                text = f"Submitted. The patch changes {len(patch.files)} file(s)."
                body: dict[str, Any] = {"output": text}
            elif isinstance(args, AbstainArgs):
                terminal, reason = "abstain", args.reason
                text = "Abstained."
                body = {"output": text}
            else:
                text, exit_code, extra = self._dispatch(args)
                body = {"output": text, **extra}
            visible, cut = truncate(body["output"])
            body["output"] = visible
            record = ToolCallRecord(
                tool=name,
                arguments=arguments,
                ok=True,
                exit_code=exit_code,
                result_chars=len(text),
                truncated=cut or bool(body.get("_captured_truncated")),
                seconds=round(self._clock() - started, 3),
            )
            body.pop("_captured_truncated", None)
            return ToolOutcome(body, record, terminal, patch, reason)
        except _ToolError as exc:
            message = str(exc)
            record = ToolCallRecord(
                tool=name,
                arguments=arguments,
                ok=False,
                error=message,
                exit_code=exc.exit_code,
                result_chars=len(message),
                truncated=False,
                seconds=round(self._clock() - started, 3),
            )
            return ToolOutcome({"error": message}, record)

    def _dispatch(self, args: _Args) -> tuple[str, Optional[int], dict[str, Any]]:
        if isinstance(args, ViewArgs):
            return self._view(args)
        if isinstance(args, SearchArgs):
            return self._search(args)
        if isinstance(args, EditArgs):
            return self._edit(args)
        if isinstance(args, CreateArgs):
            return self._create(args)
        if isinstance(args, RunArgs):
            return self._run(args)
        raise AssertionError(f"no handler for {type(args).__name__}")  # pragma: no cover

    # -- helpers

    def _path(self, path: str) -> str:
        try:
            return resolve_path(path, self.root)
        except PathEscapeError as exc:
            raise _ToolError(str(exc)) from None

    def _guard(self, path: str) -> str:
        """Shell that sets ``$p`` to the real path, or exits if it leaves the root."""
        root = shlex.quote(self.root)
        return (
            f"p=$(realpath -m -- {shlex.quote(path)}) || exit {PATH_ESCAPE_EXIT}\n"
            f'case "$p" in {root}|{root}/*) ;; *) '
            f"echo 'path is outside the repository' >&2; exit {PATH_ESCAPE_EXIT};; esac\n"
        )

    def _exec(self, script: str, **kwargs: Any) -> ExecResult:
        kwargs.setdefault("timeout", _FS_TIMEOUT_S)
        kwargs.setdefault("max_output_bytes", _CAPTURE_BYTES)
        return self.sandbox.exec(f"cd {shlex.quote(self.root)}\n" + script, **kwargs)

    @staticmethod
    def _fail(result: ExecResult, what: str) -> None:
        if result.exit_code == PATH_ESCAPE_EXIT:
            raise _ToolError("path is outside the repository", PATH_ESCAPE_EXIT)
        if result.timed_out:
            raise _ToolError(f"{what} timed out", result.exit_code)
        detail = result.stderr.strip()[-500:] or f"exit code {result.exit_code}"
        raise _ToolError(f"{what} failed: {detail}", result.exit_code)

    def _relative(self, path: str) -> str:
        return posixpath.relpath(path, self.root)

    # -- tools

    def _view(self, args: ViewArgs) -> tuple[str, Optional[int], dict[str, Any]]:
        path = self._path(args.path)
        start = args.start_line
        end = args.end_line if args.end_line is not None else start + VIEW_MAX_LINES - 1
        if end < start:
            raise _ToolError(f"end_line ({end}) is before start_line ({start})")
        clamped = end - start + 1 > VIEW_MAX_LINES
        end = min(end, start + VIEW_MAX_LINES - 1)
        script = (
            self._guard(path) + f'[ -f "$p" ] || {{ echo "not a file: {self._relative(path)}" >&2; '
            f"exit {_NOT_FOUND_EXIT}; }}\n"
            + f"awk -v s={start} -v e={end} "
            + '\'NR>=s && NR<=e {printf "%6d\\t%s\\n", NR, $0} END {print NR > "/dev/stderr"}\' '
            + '"$p"\n'
        )
        result = self._exec(script, activate=False)
        if not result.ok:
            self._fail(result, "view")
        try:
            total = int(result.stderr.strip().splitlines()[-1])
        except (IndexError, ValueError):
            total = None
        shown_end = min(end, total) if total is not None else end
        header = f"{self._relative(path)}: lines {start}-{shown_end} of {total}"
        if total is not None and start > total:
            header = f"{self._relative(path)}: start_line {start} is past the end ({total} lines)"
        if clamped:
            header += f" (at most {VIEW_MAX_LINES} lines per call)"
        return header + "\n" + result.stdout, 0, {"_captured_truncated": result.truncated}

    def _search(self, args: SearchArgs) -> tuple[str, Optional[int], dict[str, Any]]:
        path = self._path(args.path)
        pattern = shlex.quote(args.pattern)
        script = (
            self._guard(path)
            + "if command -v rg >/dev/null 2>&1; then\n"
            + f'  rg -nH --no-heading --color never -e {pattern} -- "$p"\n'
            + "else\n"
            + f'  grep -rnHE --exclude-dir=.git -e {pattern} -- "$p"\n'
            + "fi\n"
        )
        result = self._exec(script, activate=False)
        if result.exit_code == 1 and not result.stdout.strip():
            return "No matches.", 1, {}
        if not result.ok:
            self._fail(result, "search")
        lines = result.stdout.splitlines()
        prefix = self.root.rstrip("/") + "/"
        lines = [line[len(prefix) :] if line.startswith(prefix) else line for line in lines]
        shown = lines[:SEARCH_MAX_MATCHES]
        text = "\n".join(shown)
        if len(lines) > SEARCH_MAX_MATCHES or result.truncated:
            more = "at least " if result.truncated else ""
            text += (
                f"\n[{more}{len(lines)} matching lines; showing the first "
                f"{SEARCH_MAX_MATCHES}. Narrow the pattern or the path.]"
            )
        return text, 0, {"_captured_truncated": result.truncated}

    def _read_bytes(self, path: str) -> bytes:
        script = (
            self._guard(path) + f'[ -f "$p" ] || {{ echo "not a file: {self._relative(path)}" >&2; '
            f"exit {_NOT_FOUND_EXIT}; }}\n"
            + f'[ "$(stat -c %s -- "$p")" -le {EDIT_MAX_FILE_BYTES} ] || '
            + f"{{ echo 'file is larger than {EDIT_MAX_FILE_BYTES} bytes' >&2; "
            + f"exit {_TOO_LARGE_EXIT}; }}\n"
            + 'base64 -w0 -- "$p"\n'
        )
        result = self._exec(script, activate=False, max_output_bytes=4 * EDIT_MAX_FILE_BYTES)
        if not result.ok or result.truncated:
            self._fail(result, "edit")
        try:
            return base64.b64decode(result.stdout.strip(), validate=True)
        except (binascii.Error, ValueError):
            raise _ToolError("edit failed: could not read the file") from None

    def _write(self, path: str, data: bytes, *, new: bool) -> ExecResult:
        script = self._guard(path)
        if new:
            script += (
                f'[ -e "$p" ] && {{ echo "file already exists: {self._relative(path)}" >&2; '
                f"exit {_EXISTS_EXIT}; }}\n" + 'mkdir -p -- "$(dirname -- "$p")"\n'
            )
        script += 'cat > "$p"\n'
        return self._exec(script, activate=False, stdin=data)

    def _edit(self, args: EditArgs) -> tuple[str, Optional[int], dict[str, Any]]:
        path = self._path(args.path)
        raw = self._read_bytes(path)
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise _ToolError("edit failed: the file is not UTF-8 text") from None
        count = content.count(args.old)
        rel = self._relative(path)
        if count == 0:
            raise _ToolError(f"`old` was not found in {rel}; nothing was changed")
        if count > 1:
            raise _ToolError(
                f"`old` occurs {count} times in {rel}; include more surrounding text so it "
                "occurs exactly once. Nothing was changed."
            )
        updated = content.replace(args.old, args.new, 1)
        result = self._write(path, updated.encode("utf-8"), new=False)
        if not result.ok:
            self._fail(result, "edit")
        first = content[: content.index(args.old)].count("\n") + 1
        last = first + args.new.count("\n")
        return f"Edited {rel}: replaced 1 occurrence (now lines {first}-{last}).", 0, {}

    def _create(self, args: CreateArgs) -> tuple[str, Optional[int], dict[str, Any]]:
        path = self._path(args.path)
        result = self._write(path, args.content.encode("utf-8"), new=True)
        if not result.ok:
            self._fail(result, "create")
        lines = args.content.count("\n") + (0 if args.content.endswith("\n") else 1)
        return f"Created {self._relative(path)} ({lines} lines).", 0, {}

    def _run(self, args: RunArgs) -> tuple[str, Optional[int], dict[str, Any]]:
        result = self._exec(args.command, timeout=args.timeout_s, activate=True)
        parts = []
        if result.stdout:
            parts.append(result.stdout)
        if result.stderr:
            parts.append(("[stderr]\n" if result.stdout else "") + result.stderr)
        output = "\n".join(parts) if parts else "(no output)"
        if result.timed_out:
            output += f"\n[the command was stopped after {args.timeout_s} s]"
        if result.truncated:
            output += f"\n[each output stream was cut at {_CAPTURE_BYTES} bytes]"
        return (
            output,
            result.exit_code,
            {
                "exit_code": result.exit_code,
                "timed_out": result.timed_out,
                "_captured_truncated": result.truncated,
            },
        )
