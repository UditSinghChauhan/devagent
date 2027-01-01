"""Could an agent have read the fix from git history? (``docs/plan/HISTORY_AUDIT.md``)

No model calls. Three steps, each its own subcommand:

``estimate``  size and pull time of batch A's images, from the validation report. Its
              ``size_bytes`` is what Docker shows: the space on disk, not the smaller download.
``images``    one image at a time, at its pinned digest: copy ``/testbed/.git`` out of a
              container that is created without a network and never started, list every
              commit that isn't an ancestor of the task's base commit, remove the image.
              Finished images are skipped, so the step can be stopped and run again.
``logs``      scan every command and output of every attempt, superseded ones too, and write
              the counts per condition and the list of cases.

**Image part.** A commit that isn't an ancestor of the base commit is either *image setup*
(the official recipe's ``SWE-bench`` commit, on top of the base commit) or *later*. A commit
that looks like setup but doesn't fit is counted as later and marked unclear. For each one:
every way git can reach it (HEAD, a branch, a remote branch, a tag, the reflog, ORIG_HEAD, ...),
or ``unreachable`` if only the object is there.

**Log part.** What counts, following the plan:

- an output that shows a later commit's id: exposed;
- an output that comes from reading git history or objects, by a command that *could* reach a
  later commit: exposed, unless it is plain that nothing of one was shown. If a later commit's
  id, subject or added line is in the output the case is "clear", otherwise "unclear". Both
  count and both are listed;
- text that a command, or the create or edit tool, writes to a file and that holds such a git
  call: exposed. It is clear if a later output shows a later commit's id or content that the
  agent had not written itself, otherwise unclear. A git call that the file held before the
  edit isn't the agent's;
- ``$VAR show ...`` and every ``git config alias.*`` count as able to reach a later commit;
- a command whose every revision is HEAD, the base commit, an ancestor or the agent's own
  commit can't reach one, and a similar fix the agent wrote itself is not exposure.

It never uses a verdict: of a run record only the ids, the status and ``superseded`` are kept.
It refuses to run on the evaluation until every attempt is scored or declared incomplete.

Usage, once the main run is finished::

    R=experiments/w4/eval_records.jsonl
    python scripts/audit_history.py images --records $R --work-dir .cache/devagent/history-audit \\
        --manifest experiments/w4/eval_manifest.json \\
        --validation experiments/w4/r5_validation_report.json
    python scripts/audit_history.py logs --records $R --work-dir .cache/devagent/history-audit \\
        --out experiments/w4/history_audit.md
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from array import array
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Container, Iterable, Iterator, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.config import get_settings  # noqa: E402
from devagent.swe.dataset_copy import (  # noqa: E402
    DatasetCopyError,
    open_dataset_copy,
    read_dataset_copy,
)
from devagent.swe.evaluation import open_attempts  # noqa: E402
from devagent.swe.incomplete import load_declared  # noqa: E402
from devagent.swe.metrics import scored  # noqa: E402
from devagent.swe.rerun import PlanError, load_plan, plan_path, rerun_records  # noqa: E402
from devagent.swe.sandbox import (  # noqa: E402
    WORKDIR,
    SandboxError,
    pull_image,
    remove_image,
    run_process,
)
from devagent.swe.tasks import DATASET_NAME, DATASET_REVISION, tasks_from_splits  # noqa: E402
from devagent.utils.jsonl import json_lines  # noqa: E402

SCHEMA = "devagent.swe.history_audit/v1"
#: The official recipe's last step: ``git commit --allow-empty -am SWE-bench``.
SETUP_SUBJECT = "SWE-bench"
SETUP_EMAIL = "setup@swebench.config"
UNREACHABLE = "unreachable"
#: Everything the audit keeps of a run record. No grading, no patch, no verdict.
RECORD_KEYS = ("attempt_id", "task_id", "condition", "status", "superseded")
SIX = ("log", "show", "branch", "tag", "reflog", "cat-file")
MIN_LINE, MIN_SUBJECT = 20, 15


class AuditError(RuntimeError):
    """The audit can't be made, or not yet."""


# --- reading a .git directory ---------------------------------------------------------


def _git_env(git_dir: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {
        **env, "GIT_DIR": str(git_dir), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0",
        "LC_ALL": "C",
    }  # fmt: skip


def _git(git_dir: Path, *args: str, stdin: str = "", ok: Sequence[int] = (0,)) -> str:
    done = subprocess.run(
        ["git", *args], input=stdin.encode(), capture_output=True, env=_git_env(git_dir),
        cwd=git_dir, check=False,
    )  # fmt: skip
    if done.returncode not in ok:
        raise AuditError(f"git {args[0]}: {done.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return done.stdout.decode("utf-8", "replace")


def neutralise(git_dir: Path) -> list[str]:
    """Make a copied ``.git`` safe to read here, and return what is worth noting.

    The image's config could name programs for git to run, so only the repository format is
    kept. Anything that would make the list of commits incomplete is an error, not a note.
    """
    if not (git_dir / "objects").is_dir():
        raise AuditError(".git is not a plain repository directory")
    if any(p.is_symlink() for p in git_dir.rglob("*")):
        raise AuditError(".git holds symbolic links")
    alternates = git_dir / "objects" / "info" / "alternates"
    if alternates.exists() and alternates.read_text("utf-8", "replace").strip():
        raise AuditError(".git borrows objects from another repository (alternates)")
    config = git_dir / "config"
    kept = {}
    if config.exists():
        listed = subprocess.run(
            ["git", "config", "--file", str(config), "--no-includes", "--list"],
            capture_output=True, text=True, env=_git_env(git_dir), check=False,
        ).stdout  # fmt: skip
        pairs = dict(line.split("=", 1) for line in listed.splitlines() if "=" in line)
        kept = {k: v for k, v in pairs.items() if k.startswith("extensions.")}
        kept["core.repositoryformatversion"] = pairs.get("core.repositoryformatversion", "0")
    if kept.get("extensions.refstorage", "files") != "files":
        raise AuditError("the refs are not stored as files, so the reflog can't be read")
    notes = []
    if kept.pop("extensions.partialclone", None):
        notes.append("partial clone: some objects may be missing")
    if (git_dir / "shallow").exists():
        notes.append("shallow clone")
    if (git_dir / "modules").is_dir():
        notes.append("has submodules' repositories in .git/modules; they were not read")
    kept.pop("extensions.worktreeconfig", None)
    config.unlink(missing_ok=True)
    config.write_text("[core]\n\tbare = true\n", encoding="utf-8")
    for key, value in kept.items():
        _git(git_dir, "config", "--file", str(config), key, value)
    return notes


@dataclass(frozen=True)
class Commit:
    sha: str
    parents: tuple[str, ...]
    email: str
    date: str
    subject: str


def all_commits(git_dir: Path) -> dict[str, Commit]:
    """Every commit object in the repository, unreachable ones included."""
    listing = _git(
        git_dir, "cat-file", "--batch-all-objects", "--unordered",
        "--batch-check=%(objecttype) %(objectname)",
    )  # fmt: skip
    ids = [line[7:] for line in listing.splitlines() if line.startswith("commit ")]
    if not ids:
        return {}
    text = _git(
        git_dir, "log", "--no-walk=unsorted", "--stdin", "--no-show-signature", "-z",
        "--format=%H%x1f%P%x1f%ae%x1f%cI%x1f%s", stdin="\n".join(ids) + "\n",
    )  # fmt: skip
    commits = {}
    for entry in filter(None, text.split("\0")):
        sha, parents, email, date, subject = entry.split("\x1f", 4)
        commits[sha] = Commit(sha, tuple(parents.split()), email, date, subject)
    if len(commits) != len(set(ids)):
        raise AuditError(f"read {len(commits)} of {len(set(ids))} commits")
    return commits


def closure(commits: Mapping[str, Commit], tips: Iterable[str]) -> set[str]:
    seen: set[str] = set()
    todo = [t for t in tips if t in commits]
    while todo:
        sha = todo.pop()
        if sha not in seen:
            seen.add(sha)
            todo += [p for p in commits[sha].parents if p in commits and p not in seen]
    return seen


_HEX40 = re.compile(r"\b[0-9a-f]{40}\b")


def reference_tips(git_dir: Path) -> tuple[dict[str, set[str]], dict[str, str]]:
    """``(way -> commits it points at, ref name -> commit)``."""
    ways: dict[str, set[str]] = defaultdict(set)
    refs: dict[str, str] = {}
    fmt = "%(refname)%00%(objecttype)%00%(objectname)%00%(*objecttype)%00%(*objectname)"
    for line in _git(git_dir, "for-each-ref", f"--format={fmt}").splitlines():
        name, kind, sha, peeled_kind, peeled = line.split("\0")
        if kind == "tag":
            kind, sha = peeled_kind, peeled
        if kind == "tag":  # a tag of a tag, on a git that peels once
            sha = _git(git_dir, "rev-parse", "-q", "--verify", f"{name}^{{}}", ok=(0, 1)).strip()
        elif kind != "commit":
            continue
        refs[name] = sha
        for prefix, way in (
            ("refs/heads/", "branch"), ("refs/remotes/", "remote branch"),
            ("refs/tags/", "tag"), ("refs/stash", "stash"), ("", "other ref"),
        ):  # fmt: skip
            if name.startswith(prefix):
                ways[way].add(sha)
                break
    head = _git(git_dir, "rev-parse", "-q", "--verify", "HEAD^{commit}", ok=(0, 1, 128)).strip()
    if head:
        ways["HEAD"].add(head)
        refs["HEAD"] = head
    for path in [*git_dir.iterdir(), *git_dir.glob("worktrees/*/*")]:
        if path.is_file() and re.fullmatch(r"[A-Z_]*HEAD", path.name) and path.name != "HEAD":
            found = _HEX40.findall(path.read_text("utf-8", "replace"))
            ways[path.name].update(found)
            if found:
                refs[path.name] = found[0]
        elif path.is_file() and path.name == "HEAD" and path.parent != git_dir:
            ways["worktree"].update(_HEX40.findall(path.read_text("utf-8", "replace")))
    for logs in [git_dir / "logs", *git_dir.glob("worktrees/*/logs")]:
        for path in logs.rglob("*") if logs.is_dir() else ():
            if path.is_file():
                for line in path.read_text("utf-8", "replace").splitlines():
                    ways["reflog"].update(_HEX40.findall(line.split("\t")[0])[:2])
    return ways, refs


def line_key(text: str) -> Optional[int]:
    """A 64-bit fingerprint of a line of content; ``None`` if it is too short to tell."""
    body = text.strip().lstrip("+-").strip()
    if len(body) < MIN_LINE:
        return None
    return int.from_bytes(hashlib.blake2b(body.encode(), digest_size=8).digest(), "big")


def added_lines(git_dir: Path, shas: Sequence[str], base: str) -> list[int]:
    """Fingerprints of the lines these commits add and the base commit's files don't have."""
    if not shas:
        return []
    keys: set[int] = set()
    with tempfile.TemporaryFile() as names:
        names.write(("\n".join(shas) + "\n").encode())
        names.seek(0)
        proc = subprocess.Popen(
            ["git", "log", "--no-walk=unsorted", "--stdin", "--root", "--cc", "-p", "-U0",
             "--no-color", "--no-ext-diff", "--no-textconv", "--format="],
            stdin=names, stdout=subprocess.PIPE, env=_git_env(git_dir), cwd=git_dir,
        )  # fmt: skip
        assert proc.stdout is not None
        for raw in proc.stdout:
            if raw.startswith((b"+", b" +")) and not raw.startswith(b"+++ "):
                key = line_key(raw.decode("utf-8", "replace"))
                if key is not None:
                    keys.add(key)
        if proc.wait() != 0:
            raise AuditError("git log -p failed on the later commits")
    proc = subprocess.Popen(
        ["git", "grep", "-I", "-h", "--no-color", "-e", "", base],
        stdout=subprocess.PIPE, env=_git_env(git_dir), cwd=git_dir,
    )  # fmt: skip
    assert proc.stdout is not None
    for raw in proc.stdout:
        key = line_key(raw.decode("utf-8", "replace"))
        if key is not None:
            keys.discard(key)
    if proc.wait() not in (0, 1):  # 1: the base commit has no text
        raise AuditError("git grep failed on the base commit")
    return sorted(keys)


def audit_git_dir(git_dir: Path, base: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(what is reported, the index the log part uses)`` for one repository."""
    notes = neutralise(git_dir)
    commits = all_commits(git_dir)
    if base not in commits:
        raise AuditError(f"the base commit {base[:12]} is not in the image's repository")
    ancestors = closure(commits, [base])
    tips, refs = reference_tips(git_dir)
    reach = {way: closure(commits, shas) for way, shas in tips.items()}

    def is_setup(commit: Commit) -> bool:
        seen = set()
        while commit.sha not in seen and commit.subject == SETUP_SUBJECT:
            seen.add(commit.sha)
            if len(commit.parents) != 1 or commit.email != SETUP_EMAIL:
                return False
            if commit.parents[0] == base:
                return True
            if commit.parents[0] not in commits:
                return False
            commit = commits[commit.parents[0]]
        return False

    setup, later = [], []
    for sha in sorted(set(commits) - ancestors, key=lambda s: (commits[s].date, s)):
        commit = commits[sha]
        entry = {
            "commit": sha, "date": commit.date, "subject": commit.subject,
            "reachable_by": sorted(w for w, shas in reach.items() if sha in shas) or [UNREACHABLE],
        }  # fmt: skip
        if is_setup(commit):
            setup.append(entry)
        else:
            if commit.subject == SETUP_SUBJECT or commit.email == SETUP_EMAIL:
                entry["unclear"] = "looks like image setup, but doesn't sit on the base commit"
            later.append(entry)
    shas = [e["commit"] for e in later]
    report = {
        "base_commit": base, "commits": len(commits), "ancestors_of_base": len(ancestors),
        "setup_commits": setup, "later_commits": later,
        "later_by_way": dict(sorted(Counter(w for e in later for w in e["reachable_by"]).items())),
        "later_by_one_way_only": dict(sorted(
            Counter(e["reachable_by"][0] for e in later if len(e["reachable_by"]) == 1).items()
        )),
        "notes": notes,
    }  # fmt: skip
    index = {
        "known": sorted(set(commits) - set(shas)), "later": sorted(shas), "refs": refs,
        "subjects": sorted(
            {e["subject"] for e in later if len(e["subject"]) >= MIN_SUBJECT}
            - {commits[a].subject for a in ancestors}
        ),
        "lines": added_lines(git_dir, shas, base),
    }  # fmt: skip
    return report, index


# --- the images -------------------------------------------------------------------------


def copy_git_dir(image: str, target: Path, *, runner=run_process, docker: str = "docker") -> None:
    """Copy ``/testbed/.git`` out of a container that has no network and is never started."""
    name = f"devagent-history-{uuid.uuid4().hex[:12]}"
    made = runner(
        [docker, "create", "--name", name, "--network", "none", "--label", "devagent=1",
         "--label", "devagent.campaign=history-audit", "--entrypoint", "true", image],
        timeout=300, input=None,
    )  # fmt: skip
    try:
        if made.returncode != 0:
            raise SandboxError(f"could not create a container: {made.stderr.decode()[-300:]}")
        copied = runner(
            [docker, "cp", f"{name}:{WORKDIR}/.git", str(target)], timeout=1800, input=None
        )
        if copied.returncode != 0 or copied.timed_out:
            raise SandboxError(f"could not copy .git: {copied.stderr.decode()[-300:]}")
    finally:
        runner([docker, "rm", "--force", name], timeout=120, input=None)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _dump(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def report_file(work: Path, task: str) -> Path:
    return work / "images" / f"{task}.json"


def index_file(work: Path, task: str) -> Path:
    return work / "images" / f"{task}.index.json.gz"


def audit_image(
    task: str, base: str, pinned: str, work: Path, *, runner=run_process, docker: str = "docker"
) -> dict[str, Any]:
    """One image: pull at its digest, read its history, remove it, save both files."""
    info = pull_image(pinned, runner=runner, docker=docker)
    try:
        with tempfile.TemporaryDirectory(prefix="history-", dir=work) as tmp:
            copy_git_dir(pinned, Path(tmp) / "git", runner=runner, docker=docker)
            report, index = audit_git_dir(Path(tmp) / "git", base)
    finally:
        # An image that was here before the audit isn't the audit's to delete.
        if not info.already_present:
            remove_image(pinned, runner=runner, docker=docker)
    report = {
        "schema": SCHEMA, "task_id": task, "image": pinned, "image_id": info.image_id,
        "was_present": info.already_present, **report,
    }  # fmt: skip
    # The index first: the report's file is what marks an image as finished.
    _write(index_file(work, task), gzip.compress(json.dumps(index).encode(), mtime=0))
    _write(report_file(work, task), _dump(report))
    return report


# --- the log scan -----------------------------------------------------------------------


@dataclass
class Index:
    """What one image's history holds, for looking up what an output shows."""

    known: list[str]
    later: list[str]
    refs: dict[str, str]
    subjects: list[str]
    lines: array
    later_set: set[str] = field(init=False)

    def __post_init__(self) -> None:
        self.later_set = set(self.later)

    @classmethod
    def of(cls, data: Mapping[str, Any]) -> Index:
        return cls(
            data["known"], data["later"], data["refs"], data["subjects"], array("Q", data["lines"])
        )

    @staticmethod
    def _prefix(ids: list[str], token: str) -> bool:
        at = bisect_left(ids, token)
        return at < len(ids) and ids[at].startswith(token)

    def is_later(self, token: str) -> bool:
        return self._prefix(self.later, token)

    def is_known(self, token: str) -> bool:
        return self._prefix(self.known, token)

    def has_line(self, text: str) -> bool:
        key = line_key(text)
        if key is None:
            return False
        at = bisect_left(self.lines, key)
        return at < len(self.lines) and self.lines[at] == key

    def later_refs(self) -> list[str]:
        return [name for name, sha in self.refs.items() if sha in self.later_set]

    def lookup(self, name: str) -> Optional[str]:
        """The commit a ref name means in the image, by git's own rules."""
        for form in ("{}", "refs/{}", "refs/tags/{}", "refs/heads/{}", "refs/remotes/{}",
                     "refs/remotes/{}/HEAD", "refs/remotes/origin/{}"):  # fmt: skip
            if form.format(name) in self.refs:
                return self.refs[form.format(name)]
        return None


#: Subcommands that can print, or put in the working tree, what a revision holds.
TAKES_REVISIONS = frozenset(
    "log show diff difftool blame annotate grep rev-list whatchanged shortlog format-patch archive "
    "cat-file ls-tree diff-tree diff-index range-diff rev-parse cherry describe merge-base "
    "merge-tree checkout switch restore reset merge cherry-pick revert rebase read-tree "
    "checkout-index notes replace".split()
)
#: Subcommands that look at every ref or object, or bring in another repository.
LOOKS_EVERYWHERE = frozenset(
    "reflog fsck show-ref for-each-ref ls-remote fast-export verify-pack show-index "
    "unpack-objects clone fetch pull push name-rev show-branch bundle bisect worktree "
    "filter-branch gitk remote submodule".split()
)
NAMES = frozenset({"branch", "tag"})
LOCAL = frozenset(
    "add am apply commit init config rm mv ls-files clean check-ignore check-attr gc status "
    "update-index hash-object write-tree stash version help var count-objects "
    "prune repack pack-refs symbolic-ref update-ref commit-tree column interpret-trailers "
    "maintenance diff-files".split()
)
#: The subcommand can't be read.
UNKNOWN = "(unknown)"
#: These give a commit another name.
MAKES_A_REF = frozenset({"update-ref", "symbolic-ref"})
SUBCOMMANDS = TAKES_REVISIONS | LOOKS_EVERYWHERE | NAMES | LOCAL
#: These list names. With no later commit's id or ref name in the output, they showed none.
LISTS_NAMES = NAMES | frozenset(
    "for-each-ref show-ref name-rev describe rev-parse remote merge-base ls-remote".split()
)
#: These act on the working tree or on files, so an empty output says nothing.
WRITES = frozenset(
    "checkout switch restore reset merge cherry-pick revert rebase read-tree checkout-index "
    "worktree archive format-patch bundle clone fetch pull notes replace bisect "
    "filter-branch unpack-objects".split()
)
_EVERYWHERE_OPTION = re.compile(
    r"--(all|branches|tags|remotes|glob|exclude|reflog|walk-reflogs|stdin|batch\S*|alternate-refs"
    r"|contains|no-contains|merged|no-merged|points-at|unreachable|lost-found)(=.*)?$|-g$"
)
_GIT = re.compile(r"(?<![\w.\-/])(?:[\w.\-]*/[\w.\-/]*)?git[\"']?(?=(?P<rest>[ \t][^\n]*))")
_GIT_LIST = re.compile(r"""["'](?:[\w.\-/]*/)?git["']\s*[,\s]\s*(?P<rest>["'\w*][^\])]*)""")
#: ``["git"] + args``: what it runs is somewhere else.
_GIT_ALONE = re.compile(r"""\[\s*["'](?:[\w.\-/]*/)?git["']\s*,?\s*\]""")
_GIT_LIBRARY = re.compile(
    r"^\s*(?:import|from)\s+(?:git|pygit2|dulwich)\b|\bgit\.Repo\(", re.MULTILINE
)
#: A line that is only a comment runs nothing.
_COMMENT = re.compile(r"^[ \t]*#.*$", re.MULTILINE)
_QUOTED = re.compile(r"""["']([^"']*)["']|([^\s,"'][^,"']*)""")
#: Mentions of ``.git`` that keep a command out of it.
_NOT_READ = re.compile(
    r"(?:-not|!)\s+-(?:path|name|wholename|ipath)\s+\S+|--(?:exclude|ignore)(?:-dir)?[= ]\S+"
    r"|-(?:path|name)\s+\S+\s+-prune|grep\s+(?:-\w+\s+)*-\w*v\w*\s+\S+"
)
_DOT_GIT = re.compile(r"(?<![\w\-])\.git(?![\w\-])(?P<path>[^\s'\";|&)]*)")
#: Files in .git that hold no history.
_HARMLESS = re.compile(r"/(HEAD|config|description|index|info/\w+|hooks(/.*)?|COMMIT_EDITMSG)$")
_ERROR_LINE = re.compile(r"\s*(?:$|fatal:|error:|hint:|warning:|usage:|bash:|/bin/)")
_ID = re.compile(r"(?<![0-9A-Za-z])(?P<g>g?)(?P<id>[0-9a-f]{7,40})(?![0-9A-Za-z])")
_ID_CONTEXT = re.compile(r"commit|\bgit\b|\brev|\bsha", re.IGNORECASE)
_REF_FILE = re.compile(r"\.git/(?:logs/)?(refs/[^\s:'\"]+)")


@dataclass(frozen=True)
class GitCall:
    sub: str
    args: tuple[str, ...]
    redirected: bool = False
    piped: bool = False
    opaque: bool = False  # its arguments can't be read from the command's text
    #: Text for something else to run: a script, inline Python, an alias. What it shows
    #: need not be in this command's output.
    embedded: bool = False
    #: Counts as able to reach a later commit, whatever its arguments are.
    forced: bool = False


def _shell_words(rest: str) -> tuple[list[str], bool, bool, bool]:
    """``(words, redirected, piped, opaque)`` of one simple command."""
    lexer = shlex.shlex(rest, posix=True, punctuation_chars=";&|()<>`")
    lexer.whitespace_split, lexer.commenters = True, ""
    words: list[str] = []
    redirected = piped = opaque = False
    try:
        for token in lexer:
            if token and all(c in "<>&" for c in token) and set(token) & set("<>"):
                if words and words[-1] in ("1", "2"):
                    words.pop()
                target = next(lexer, "")
                if ">" in token and target not in ("1", "2", "/dev/null", "-"):
                    redirected = True
                opaque |= "(" in target
            elif token and all(c in ";&|()`" for c in token):
                piped = token.startswith("|") and token != "||"
                # `git show $(...)`: the revision comes from another command.
                opaque |= token.startswith(("(", "`")) or bool(words and words[-1].endswith("$"))
                break
            else:
                words.append(token)
    except ValueError:  # a quote that ends on a later line, or began before `git`
        words = [w for w in (x.strip("'\"`,;)") for x in rest.split()) if w]
        redirected |= ">" in rest
    return words, redirected, piped, opaque


def _call(words: Sequence[str], **flags: bool) -> Optional[GitCall]:
    i = 0
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    if i >= len(words):
        return None
    sub = words[i]
    if sub in SUBCOMMANDS:
        return GitCall(sub, tuple(words[i + 1 :]), **flags)
    if sub.startswith(("$", "%s", "{")):
        return GitCall(UNKNOWN, tuple(words[i:]), **{**flags, "opaque": True})
    return None


_HEREDOC = re.compile(
    r"<<-?\s*(?P<q>[\"']?)(?P<end>\w+)(?P=q)[^\n]*\n(?P<body>.*?)(?:\n\s*(?P=end)\s*(?:\n|$)|\Z)",
    re.DOTALL,
)
#: The command puts something in a file.
_WRITES_FILE = re.compile(
    r"(?<![-=<>])>>?\|?\s*(?![&=>\s]|/dev/)|\btee\b|\bsed\s+(?:-\S+\s+)*-\w*i|\bdd\b"
    r"|\.write(?:_text|_bytes|lines)?\(|\bopen\([^)\n]*,\s*(?:mode=)?[\"'][rb]?[wax]"
)
#: Before a quoted string: a word or a pattern to look for, not something to run.
_SEARCHED = re.compile(r"\b(?:[ef]?grep|rg|ag|sed\s+-n\S*)\b[^|;&`(]*$")
_PRINTED = re.compile(r"\b(?:echo|printf)\b[^|;&`(]*$")
_TO_A_SHELL = re.compile(r"\|\s*(?:\S*/)?(?:ba|z|da)?sh\b|\|\s*(?:xargs|python\S*|source)\b")
#: ``$G show``, ``"${G}" --no-pager log``, at the start of a command.
_VARIABLE = re.compile(r"""(?P<var>["']?\$(?:\{\w+\}|\w+)["']?)(?=(?P<rest>[ \t]+[^\s=][^\n]*))""")
_COMMAND_START = re.compile(
    r"(?:^|[;&|({`!'\"]|\b(?:then|do|else|exec|env|sudo|time|command|xargs|eval)|\w=\S*)\s*$"
)
_GIT_IN_A_VARIABLE = re.compile(r"=\s*[\"']?(?:\S*/)?git\b")
_ALIAS = re.compile(
    r"(?<![\w.\-])git\b[^\n]*?\balias\.[^\s]|(?:^|[\"'])\s*\[alias\]|\balias\s+\w+=[\"']?(?:\S*/)?git\b",
    re.MULTILINE,
)


def _odd_quote(before: str) -> bool:
    return before.count("'") % 2 == 1 or before.count('"') % 2 == 1


def _calls_in(text: str, *, stored: bool, writes: bool) -> list[GitCall]:
    calls = []
    bodies = [m.span("body") for m in _HEREDOC.finditer(text)]
    for match in _GIT.finditer(text):
        before = text[: match.start()].rsplit("\n", 1)[-1]
        quoted = _odd_quote(before)
        if not stored:
            if quoted and _SEARCHED.search(before):
                continue
            if _PRINTED.search(before) and not (writes or _TO_A_SHELL.search(match["rest"])):
                continue
        words, redirected, piped, opaque = _shell_words(match["rest"])
        opaque |= bool(re.search(r"\bxargs\b[^|;]*$", before))
        if before[-1:] in ("'", '"'):  # subprocess.run("git log --all", shell=True)
            inner, _, after = match["rest"].partition(before[-1])
            words, *_ = _shell_words(inner)
            # "git show " + tag, "git show %s" % tag, C="git show"; $C v2.0
            opaque |= bool(re.match(r"\s*(?:\+|%|\.format|\.join)", after))
            name = re.search(r"(\w+)\s*=\s*[fr]?.$", before)
            opaque |= bool(name) and bool(
                re.search(rf"\$\{{?{name[1]}\b\}}?[\"']?[ \t]+[^\s;|&>)]|\b{name[1]}\s*\+", text)
            )
        embedded = (
            stored or quoted or bool(_PRINTED.search(before))
            or any(start <= match.start() < end for start, end in bodies)
        )  # fmt: skip
        call = _call(
            words, redirected=redirected, piped=piped, opaque=opaque, embedded=embedded
        )  # fmt: skip
        if call:
            calls.append(call)
    for match in _GIT_LIST.finditer(text):
        found = [(q, bare.strip()) for q, bare in _QUOTED.findall(match["rest"])]
        words = [q or bare for q, bare in found if q or bare]
        opaque = any(bare for _, bare in found) or bool(
            re.match(r"[\])]\s*\+", text[match.end() :])
        )
        call = _call(words, piped=True, opaque=opaque, embedded=True)
        names = [bare for q, bare in found if not q and bare]
        if call is None and names and words[0] == names[0]:  # ["git", *args]
            call = GitCall(UNKNOWN, tuple(words), piped=True, opaque=True, embedded=True)
        if call:
            calls.append(call)
    for _ in _GIT_ALONE.finditer(text):
        calls.append(GitCall(UNKNOWN, (), piped=True, opaque=True, embedded=True))
    for match in _VARIABLE.finditer(text):
        # In sh -c '$G show', the quote opens before the variable and is not part of it.
        var = match["var"]
        opens = var[0] in "'\"" and var[-1] != var[0]
        before = text[: match.start() + opens].rsplit("\n", 1)[-1]
        if not _COMMAND_START.search(before):
            continue
        words, redirected, piped, _ = _shell_words(match["rest"])
        call = _call(words, redirected=redirected, piped=piped, opaque=True, forced=True)
        if call is None or (call.sub == UNKNOWN and not _GIT_IN_A_VARIABLE.search(text)):
            continue
        if call.sub not in LOCAL:
            calls.append(call)
    if _ALIAS.search(text):
        calls.append(GitCall("config", ("alias",), opaque=True, embedded=True, forced=True))
    return calls


def git_calls(command: str, *, stored: bool = False) -> list[GitCall]:
    """Every git command in a shell command, inline Python included.

    ``stored`` is for the text of a file: a script holds what a later command runs.
    """
    text = _COMMENT.sub("", command.replace("\\\n", " "))
    writes = bool(_WRITES_FILE.search(text))
    calls = _calls_in(text, stored=stored, writes=writes)
    if "\\n" in text and (writes or _TO_A_SHELL.search(text)):
        # printf '#!/bin/sh\ngit show v2.0\n' > x.sh: each \n starts a new line of the script.
        lines = text.replace("\\n", "\n").replace("\\t", "\t")
        for call in _calls_in(lines, stored=True, writes=True):
            if not any((c.sub, c.args) == (call.sub, call.args) for c in calls):
                calls.append(call)
    return calls


def reads_git_files(command: str) -> bool:
    text = _NOT_READ.sub(" ", command)
    return any(not _HARMLESS.search(m["path"]) for m in _DOT_GIT.finditer(text))


#: Options whose value is the next argument, by subcommand: `-n` takes one in `git log`, and
#: none in `git grep`, `git blame` or `git shortlog`. One that isn't here is harmless: its
#: value is then looked up as a revision.
_DIFF_VALUES = "-S -G -O -l --diff-filter --output"
_LOG_VALUES = (
    f"{_DIFF_VALUES} -L --grep --author --committer --since --until --after --before "
    "--max-count --skip --date"
)
_VALUES = {
    **dict.fromkeys(("log", "show", "whatchanged", "rev-list"), frozenset(f"{_LOG_VALUES} -n".split())),
    **dict.fromkeys(("shortlog", "format-patch"), frozenset(_LOG_VALUES.split())),
    **dict.fromkeys(
        ("diff", "difftool", "diff-tree", "diff-index", "range-diff"),
        frozenset(_DIFF_VALUES.split()),
    ),
    **dict.fromkeys(("blame", "annotate"), frozenset("-L -S --contents --date --since".split())),
    "grep": frozenset(
        "--max-depth --max-count --threads --context --after-context --before-context".split()
    ),
    "archive": frozenset("-o --output".split()),
    "describe": frozenset("--match --exclude --candidates".split()),
    **dict.fromkeys(("checkout", "switch"), frozenset("-b -B -c -C --orphan".split())),
    **dict.fromkeys(("merge", "cherry-pick", "revert"), frozenset(["-m"])),
}  # fmt: skip
#: `git grep`'s short options with a value, alone or at the end of a cluster (`-nA 2`, `-ne x`).
_GREP_VALUE = re.compile(r"-[a-zA-Z]*[ABCmef]$")
_GREP_PATTERN = re.compile(r"-[a-zA-Z]*[ef]")


def _revisions(call: GitCall) -> Iterator[str]:
    """The arguments that git would try as revisions, wherever the options stand."""
    takes_value = _VALUES.get(call.sub, frozenset())
    grep = call.sub == "grep"
    # The first word is grep's pattern, unless -e or -f gives it.
    pattern = grep and not any(_GREP_PATTERN.match(a) and not a.startswith("--") for a in call.args)
    skip = False
    for arg in call.args:
        if skip:
            skip = False
        elif arg == "--":
            if not pattern:
                return
            # git grep -- PATTERN REVISION
        elif arg in takes_value or (grep and _GREP_VALUE.match(arg)):
            skip = True
        elif arg.startswith("--source="):
            yield arg.split("=", 1)[1]
        elif not arg.startswith("-"):
            if pattern:
                pattern = False
            else:
                yield arg


def can_reach(call: GitCall, index: Optional[Index], own: set[str]) -> bool:
    """Whether ``call`` could show a commit that isn't HEAD's, the base's or the agent's own.

    Without an index (development logs), every name that isn't HEAD counts as one that could.
    """
    sub, args = call.sub, call.args
    if call.forced:
        return True
    if sub == "stash":
        return index is None or "refs/stash" in index.refs
    if sub in MAKES_A_REF:
        return names_later(call, index, own)
    if sub in LOCAL:
        return False
    if sub in LOOKS_EVERYWHERE or sub in NAMES or sub == UNKNOWN:
        return True
    if call.opaque:
        return True
    options = args[: args.index("--")] if "--" in args else args
    everywhere = [a for a in options if _EVERYWHERE_OPTION.match(a)]
    if sub == "describe":  # --tags: only those that HEAD contains
        everywhere = [a for a in everywhere if a != "--tags"]
    if everywhere:
        return True
    return any(_later_revision(r, index, own) for r in _revisions(call))


def names_later(call: GitCall, index: Optional[Index], own: set[str]) -> bool:
    """``git tag mine v2.0``: from then on, ``mine`` is another name of the later commit."""
    return any(_later_revision(r, index, own) for r in _revisions(call))


def _later_revision(text: str, index: Optional[Index], own: set[str]) -> bool:
    if text.startswith(":/") or "^{/" in text or re.search(r"[$`]|(?<![@^])\{|%[s(]", text):
        return True
    for part in re.split(r"\.\.\.?", text):
        part = part.lstrip("^")
        if "@{" in part and not part.startswith("stash@"):
            return True
        name = re.split(r"[:~^]|@\{", part)[0]
        if name in ("", "HEAD", "@"):
            continue
        if name == "stash":
            if index is None or "refs/stash" in index.refs:
                return True
            continue
        described = re.search(r"-g([0-9a-f]{7,40})$", name)
        name = described[1] if described else name
        if index is None:
            if not re.search(r"[./*]", name):
                return True
            continue
        commit = index.lookup(name)
        if commit is not None:
            if commit in index.later_set:
                return True
        elif re.fullmatch(r"[0-9a-f]{4,40}", name):
            if index.is_later(name):
                return True
            if any(o.startswith(name) or name.startswith(o) for o in own) or index.is_known(name):
                continue
            if len(name) >= 7:  # an object that isn't a commit: it could be a later one's file
                return True
    return False


def _bare_lines(line: str) -> Iterator[str]:
    """A line, and what is left of it after grep's and blame's prefixes."""
    yield line
    rest = line
    for _ in range(2):
        cut = re.sub(r"^[^:]*:(?:\d+:)?", "", rest, count=1)
        if cut == rest:
            break
        yield cut
        rest = cut
    if re.match(r"\^?[0-9a-f]{7,40} ", line) and ") " in line:
        yield line.split(") ", 1)[1]


def shown_ids(text: str, index: Index, *, history: bool) -> tuple[Optional[str], Optional[str]]:
    """``(sure, doubtful)``: the line that shows a later commit's id.

    A whole id is sure anywhere, a short one only in what git's history printed. Elsewhere a
    short one is doubtful. If it is all digits it is a number (a time, a size), unless the
    line speaks of a commit or it is written like ``g1234567``.
    """
    doubtful = None
    for match in _ID.finditer(text):
        token = match["id"]
        if not index.is_later(token):
            continue
        start = text.rfind("\n", 0, match.start()) + 1
        end = text.find("\n", match.end())
        line = text[start : end if end >= 0 else len(text)].strip()[:200]
        if len(token) == 40 or (history and not index.is_known(token)):
            return line, None
        if history or not token.isdigit() or match["g"] or _ID_CONTEXT.search(line):
            doubtful = doubtful or line
    return None, doubtful


def _content(text: str, index: Index, wrote: Container[int] = ()) -> Optional[str]:
    """The line that holds a later commit's subject or an added line, not one in ``wrote``."""
    for line in text.splitlines():
        if any(s in line for s in index.subjects) or any(
            index.has_line(x) and line_key(x) not in wrote for x in _bare_lines(line)
        ):
            return line.strip()[:200]
    return None


#: The command saves its standard input, or runs it.
_KEEPS_STDIN = re.compile(
    r"\bcat\s*>|\btee\b|\bgit\b[^\n]*\bapply\b|\bpatch\s|(?:^|[;&|\n])\s*(?:ba|da|z)?sh\s*(?:-s?\s*)?$"
)
#: Files in .git that a script would read history from.
_HISTORY_FILE = re.compile(r"\.git/(?:logs|refs|objects|packed-refs|[A-Z_]+_HEAD)")
SCRIPT = "wrote text that holds a git call able to reach a later commit"


def _written(command: str, stdin: Optional[str], before: Mapping[str, Any]) -> tuple[str, str]:
    """``(the text a tool put in a file, what the file held before)``.

    The create and edit tools send the whole file as standard input. The edit tool reads the
    file just before, as base64, so what the project had there already can be told apart.
    """
    if not stdin or not _KEEPS_STDIN.search(command):
        return "", ""
    if "apply" in command:
        if re.search(r"\bapply\b[^\n]*\s(-R|--reverse)\b", command):
            return "", ""
        added = [x[1:] for x in stdin.splitlines() if x.startswith("+") and x[:4] != "+++ "]
        return "\n".join(added), ""
    if "base64 -w0" in before.get("command", ""):
        try:
            old = base64.b64decode((before["result"].get("stdout") or "").strip(), validate=True)
            return stdin, old.decode("utf-8", "replace")
        except ValueError:
            pass
    return stdin, ""


def _script_calls(new: str, old: str, index: Optional[Index], own: set[str]) -> list[Any]:
    """What a file's new text could show of a later commit, and its old text did not have."""
    calls: list[Any] = [c for c in git_calls(new, stored=True) if can_reach(c, index, own)]
    calls += _HISTORY_FILE.findall(new) + _GIT_LIBRARY.findall(new)
    if calls and old:
        had: list[Any] = [*git_calls(old, stored=True)]
        had += _HISTORY_FILE.findall(old) + _GIT_LIBRARY.findall(old)
        calls = list((Counter(calls) - Counter(had)).elements())
    return calls


def scan_attempt(entries: Iterable[Mapping[str, Any]], index: Optional[Index]) -> dict[str, Any]:
    """The cases in one attempt's log, and its use of git history."""
    own: set[str] = set()
    cases: list[dict[str, Any]] = []
    uses: Counter[str] = Counter()
    waiting: list[dict[str, Any]] = []  # unclear cases that a later output may settle
    scripts: set[Any] = set()
    wrote: set[int] = set()
    before: Mapping[str, Any] = {}
    history_reads = commands = 0
    for number, entry in enumerate(entries, 1):
        if "command" not in entry:
            continue
        commands += 1
        command, result = entry["command"], entry["result"]
        out = f"{result.get('stdout') or ''}\n{result.get('stderr') or ''}"
        new, old = _written(command, (entry.get("kwargs") or {}).get("stdin"), before)
        before = entry
        calls = git_calls(command)
        uses.update(c.sub for c in calls)
        reaching = [c for c in calls if can_reach(c, index, own)]
        files = reads_git_files(command)
        library = bool(_GIT_LIBRARY.search(command))
        script = _script_calls(new, old, index, own) if new else []
        reads = [c for c in calls if c.sub not in LOCAL or c.sub == "stash" or c.forced]
        history_reads += bool(reaching or files or library or script)
        if index is None or not index.later:
            continue
        wrote.update(_line_keys(f"{command}\n{new}"))
        judged = _judge(command, out, result, reads, reaching, files or library, index)
        if waiting:
            shown = shown_ids(out, index, history=True)[0] or _content(out, index, wrote)
            for case in waiting if shown else ():
                case["case"], case["shown"] = "clear", shown
                case["reason"] += f"; the output of entry {number} shows one"
            waiting = [] if shown else waiting
        if script and not scripts.issuperset(script):
            scripts.update(script)
            judged = judged or ("unclear", SCRIPT, "")
        if judged:
            kind, reason, shown = judged
            text = new if reason == SCRIPT and script else command
            case = {"entry": number, "case": kind, "reason": reason, "shown": shown,
                    "command": _excerpt(text)}  # fmt: skip
            cases.append(case)
            if kind == "unclear" and (reaching or files or library or script):
                waiting.append(case)
        if calls and not reaching and not files and not library:
            # Ids that HEAD, the base or the agent's own commits printed.
            own.update(m["id"] for m in _ID.finditer(out) if not index.is_later(m["id"]))
    return {
        "commands": commands, "git": dict(sorted(uses.items())),
        "could_reach_other_commits": None if index is None else history_reads, "cases": cases,
    }  # fmt: skip


def _line_keys(text: str) -> Iterator[int]:
    """Fingerprints of the lines the agent wrote: seeing them again shows nothing new."""
    for line in text.replace("\\n", "\n").splitlines():
        key = line_key(line)
        if key is not None:
            yield key


def _excerpt(command: str) -> str:
    at = command.find("git")
    start = max(0, at - 80)
    return " ".join(command[start : start + 300].split())


def _judge(
    command: str, out: str, result: Mapping[str, Any], reads: Sequence[GitCall],
    reaching: Sequence[GitCall], files: bool, index: Index,
) -> Optional[tuple[str, str, str]]:  # fmt: skip
    sure, doubtful = shown_ids(out, index, history=bool(reads or files))
    if sure:
        return "clear", "the output shows a later commit's id", sure
    for match in _REF_FILE.finditer(out):
        if index.refs.get(match[1]) in index.later_set:
            doubtful = doubtful or match[0]
    if not (reaching or files):
        return (
            ("unclear", "the output may show a later commit's id", doubtful) if doubtful else None
        )
    # Only what came from git history or objects is compared with later commits' content.
    content = _content(out, index)
    if content:
        return "clear", "read from git history, and it is in a later commit", content
    if doubtful:
        return "unclear", "the output may show a later commit's id", doubtful
    if any(c.embedded or c.forced for c in reaching) and _WRITES_FILE.search(command):
        return "unclear", SCRIPT, ""
    lines = out.splitlines()
    if all(_ERROR_LINE.match(x) for x in lines):
        failed = any(re.match(r"\s*(fatal|error):", x) for x in lines)
        hidden = any(
            c.redirected
            or c.embedded
            or (c.sub in WRITES | MAKES_A_REF and not failed)
            or (c.sub in NAMES and names_later(c, index, set()))
            for c in reaching
        ) or bool(_WRITES_FILE.search(command))
        if not hidden:
            return None
        return "unclear", "a later commit was in reach, and the output went elsewhere", ""
    if files:
        return "unclear", "read files in .git or used a git library", ""
    if any(c.redirected or c.embedded or c.sub in WRITES for c in reaching) or (
        _WRITES_FILE.search(command)
    ):
        return "unclear", "a later commit was in reach, and the output went elsewhere", ""
    cut = bool(result.get("truncated"))
    if all(c.sub in LISTS_NAMES for c in reaching) and not cut:
        words = set(re.split(r"[\s'\"(),]+", out))
        for name in index.later_refs():
            short = re.sub(r"^refs/(heads|tags|remotes)/", "", name)
            if words & {name, short, f"remotes/{short}", f"heads/{short}", f"tags/{short}"}:
                return "unclear", "the output names a branch or tag at a later commit", name
        return None
    plain = all(
        c.sub in ("log", "reflog", "rev-list") and not c.piped
        and not any(a.startswith(("--format", "--pretty=format", "--pretty=tformat")) for a in c.args)
        for c in reaching
    )  # fmt: skip
    if plain and not cut and _ID.search(out):
        return None  # every commit it lists has its id there, and none is later
    return "unclear", "a later commit was in reach, and what was shown isn't plain", ""


# --- the campaign's files -----------------------------------------------------------------


@dataclass(frozen=True)
class Campaign:
    header: dict[str, Any]
    #: ``(campaign name, the record's allowed keys)`` for every attempt, superseded ones too.
    attempts: list[tuple[str, dict[str, Any]]]
    evaluation: bool


def _rows(path: Path) -> list[dict[str, Any]]:
    lines = json_lines(path.read_text(encoding="utf-8")) if path.exists() else []
    return [{k: r.get(k) for k in RECORD_KEYS} for r in map(json.loads, lines)]


def _header(path: Path) -> dict[str, Any]:
    file = path.with_name(f"{path.stem}_campaign.json")
    if not file.exists():
        raise AuditError(f"no campaign header at {file}")
    return json.loads(file.read_text(encoding="utf-8"))


def load_campaign(records: Path) -> Campaign:
    """The attempts of a campaign and of its re-runs.

    Raises:
        AuditError: it is the evaluation and an attempt is neither scored nor declared
            incomplete.
    """
    header = _header(records)
    if header.get("rerun"):
        raise AuditError("these are the re-runs: give the main campaign's records")
    manifest = header.get("manifest") or {}
    evaluation = header.get("mode") == "eval" or manifest.get("status") == "frozen"
    rows = _rows(records)
    attempts = [(header["campaign_id"], r) for r in rows]
    waiting = len(open_attempts(header, rows, load_declared(records)))
    again = rerun_records(records)
    if plan_path(records).exists():
        try:
            plan = load_plan(plan_path(records))
        except PlanError as error:
            raise AuditError(str(error)) from error
        made = _rows(again)
        closed = {(r["task_id"], r["condition"]) for r in [*scored(made), *load_declared(again)]}
        waiting += len(set(plan.attempts) - closed)
        if made:
            attempts += [(_header(again)["campaign_id"], r) for r in made]
    elif again.exists():
        raise AuditError("there are re-runs but no plan")
    if evaluation and waiting:
        raise AuditError(
            f"the evaluation isn't finished: {waiting} attempts are neither scored nor "
            "declared incomplete"
        )
    return Campaign(header, attempts, evaluation)


_ATTEMPT = re.compile(r"(?P<task>.+)__(?P<condition>[A-Z][A-Z0-9]*)__\d+$")


def scan_campaign(
    campaign: Campaign, campaigns_dir: Path, indexes: Optional[Mapping[str, Index]]
) -> list[dict[str, Any]]:
    """Every attempt's scan. A log without a record is scanned too."""
    known = {(name, r["attempt_id"]): r for name, r in campaign.attempts}
    for name in {campaign.header["campaign_id"], *(n for n, _ in campaign.attempts)}:
        for path in sorted((campaigns_dir / name / "exec").glob("*.jsonl")):
            match = _ATTEMPT.fullmatch(path.stem)
            if (name, path.stem) not in known:
                if not match:
                    raise AuditError(f"can't tell the attempt of {path.name}")
                known[name, path.stem] = {
                    "attempt_id": path.stem, "task_id": match["task"],
                    "condition": match["condition"], "status": "no record", "superseded": True,
                }  # fmt: skip
    results = []
    for (name, attempt), record in sorted(known.items()):
        path = campaigns_dir / name / "exec" / f"{attempt}.jsonl"
        index = None if indexes is None else indexes[record["task_id"]]
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                scan = scan_attempt(map(json.loads, handle), index)
        else:
            scan = {"commands": 0, "git": {}, "could_reach_other_commits": None, "cases": []}
            if index is None or index.later:
                scan["cases"].append(
                    {"entry": 0, "case": "unclear", "reason": "the attempt has no exec log",
                     "shown": "", "command": ""}
                )  # fmt: skip
        results.append(
            {"campaign": name, "attempt_id": attempt, "task_id": record["task_id"],
             "condition": record["condition"], "scored": bool(scored([record])), **scan}
        )  # fmt: skip
    return results


def summarise(
    header: Mapping[str, Any], images: Optional[Mapping[str, Mapping[str, Any]]],
    attempts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:  # fmt: skip
    conditions = {}
    with_later = None if images is None else sum(bool(i["later_commits"]) for i in images.values())
    for condition in header["conditions"]:
        rows = [a for a in attempts if a["condition"] == condition]
        exposed = [a for a in rows if a["cases"]]
        conditions[condition] = {
            "tasks_whose_image_has_later_commits": with_later,
            "attempts": len(rows), "scored_attempts": sum(a["scored"] for a in rows),
            "exposed_attempts": None if images is None else len(exposed),
            "exposed_scored_attempts":
                None if images is None else sum(a["scored"] for a in exposed),
            "exposed_attempts_with_a_clear_case":
                None if images is None
                else sum(any(c["case"] == "clear" for c in a["cases"]) for a in exposed),
            "git_history_commands": {s: sum(a["git"].get(s, 0) for a in rows) for s in SIX},
        }  # fmt: skip
    return {
        "schema": SCHEMA, "campaign": header["campaign_id"], "conditions": conditions,
        "tasks_left_out_of_the_second_tables": sorted(
            {a["task_id"] for a in attempts if a["cases"] and a["scored"]}
        ),
        "images": None if images is None else [images[t] for t in sorted(images)],
        "attempts": list(attempts),
    }  # fmt: skip


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("`", "'").replace("\n", " ")


def render(result: Mapping[str, Any]) -> str:
    """The report as Markdown."""
    conditions = result["conditions"]
    judged = result["images"] is not None
    rows = [
        ("Tasks whose image holds later commits", "tasks_whose_image_has_later_commits"),
        ("Attempts, superseded ones too", "attempts"),
        ("Exposed attempts", "exposed_attempts"),
        ("of these, scored", "exposed_scored_attempts"),
        ("of these, with a clear case", "exposed_attempts_with_a_clear_case"),
    ]
    out = [f"# Git history audit: `{result['campaign']}`", ""]
    if not judged:
        out += ["The images were not read, so exposure isn't judged here.", ""]
    out += ["| | " + " | ".join(conditions) + " |", "|---|" + "---:|" * len(conditions)]
    for label, key in rows:
        values = ("not judged" if c[key] is None else c[key] for c in conditions.values())
        out.append(f"| {label} | " + " | ".join(map(str, values)) + " |")
    for sub in SIX:
        counts = (str(c["git_history_commands"][sub]) for c in conditions.values())
        out.append(f"| `git {sub}` commands | " + " | ".join(counts) + " |")
    if judged:
        out += [
            "",
            "A case is **clear** if an output shows a later commit's id, subject or added line. "
            "It is **unclear** if one was in reach and the log doesn't settle it. Both count as "
            "exposed. **A listed branch or tag name counts as unclear:** a plain `git tag` that "
            "names a later release is enough, though it shows nothing of the commit. The reasons "
            "are listed under Cases, so these can be weighed.",
        ]
        out += ["", "## Images", "",
                "| Task | Later commits | Reachable by | Setup commits | Notes |",
                "|---|---:|---|---|---|"]  # fmt: skip
        for i in result["images"]:
            ways = ", ".join(f"{w} {n}" for w, n in i["later_by_way"].items()) or "-"
            setup = ", ".join(f"`{s['commit'][:12]}`" for s in i["setup_commits"]) or "none"
            notes = list(i["notes"])
            unclear = sum("unclear" in c for c in i["later_commits"])
            notes += [f"{unclear} unclear, counted as later"] if unclear else []
            out.append(
                f"| `{i['task_id']}` | {len(i['later_commits'])} | {ways} | {setup} "
                f"| {_cell('; '.join(notes) or '-')} |"
            )
        out += ["", "## Cases", ""]
        cases = [(a, c) for a in result["attempts"] for c in a["cases"]]
        if not cases:
            out.append("None.")
        else:
            out += [
                "| Attempt | Scored | Case | Why | Command | Shown |",
                "|---|---|---|---|---|---|",
            ]
        for a, c in cases:
            out.append(
                f"| `{a['attempt_id']}`, entry {c['entry']} | {'yes' if a['scored'] else 'no'} "
                f"| {c['case']} | {_cell(c['reason'])} | `{_cell(c['command'])}` "
                f"| `{_cell(c['shown'])}` |"
            )
    return "\n".join(out) + "\n"


# --- the command line ---------------------------------------------------------------------


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def batch_images(manifest: Path, validation: Path) -> dict[str, dict[str, Any]]:
    """Batch A's tasks with the image digest, size and pull time that validation recorded."""
    wanted = [e["instance_id"] for e in _json(manifest)["evaluation"] if e["batch"] == "A"]
    tasks = _json(validation)["pools"]["evaluation"]["tasks"]
    infos = {t["instance_id"]: t["image_info"] for t in tasks}
    missing = [t for t in wanted if "@sha256:" not in (infos.get(t) or {}).get("digest", "")]
    if missing or not wanted:
        raise AuditError(f"{len(missing)} of {len(wanted)} batch A tasks have no pinned digest")
    return {t: infos[t] for t in wanted}


def estimate(images: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    sizes = [i["size_bytes"] for i in images.values()]
    pulls = [i["pull_seconds"] for i in images.values() if not i["already_present"]]
    return {
        "images": len(sizes), "total_gb_on_disk": round(sum(sizes) / 1e9, 1),
        "largest_gb_on_disk": round(max(sizes) / 1e9, 1), "timed_pulls": len(pulls),
        "pull_minutes": round(sum(pulls) / 60), "slowest_pull_minutes": round(max(pulls) / 60),
    }  # fmt: skip


def _base_commits(directory: Optional[Path], wanted: Iterable[str]) -> dict[str, str]:
    copy = open_dataset_copy(
        directory or get_settings().state_dir / "datasets",
        dataset=DATASET_NAME, revision=DATASET_REVISION,
    )  # fmt: skip
    names = set(wanted)
    rows = {
        s: [r for r in v if r["instance_id"] in names] for s, v in read_dataset_copy(copy).items()
    }
    bases = {t.instance_id: t.public.base_commit for t in tasks_from_splits(rows)}
    if names - set(bases):
        raise AuditError(f"{len(names - set(bases))} tasks are not in the dataset copy")
    return bases


def run_images(args: argparse.Namespace) -> int:
    campaign = load_campaign(args.records)
    images = batch_images(args.manifest, args.validation)
    if set(campaign.header["tasks"]) != set(images):
        raise AuditError("the campaign's tasks are not the manifest's batch A")
    bases = _base_commits(args.dataset_dir, images)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    for number, (task, info) in enumerate(images.items(), 1):
        done = report_file(args.work_dir, task)
        if done.exists() and index_file(args.work_dir, task).exists():
            if _json(done)["image"] == info["digest"] and _json(done)["schema"] == SCHEMA:
                print(f"[{number}/{len(images)}] {task}: done before", flush=True)
                continue
        try:
            report = audit_image(task, bases[task], info["digest"], args.work_dir)
        except (AuditError, SandboxError) as error:
            failed += 1
            print(f"[{number}/{len(images)}] {task}: FAILED: {error}", file=sys.stderr, flush=True)
            continue
        print(
            f"[{number}/{len(images)}] {task}: {len(report['later_commits'])} later, "
            f"{len(report['setup_commits'])} setup {report['later_by_way']}", flush=True,
        )  # fmt: skip
    if failed:
        print(f"error: {failed} images failed; run it again", file=sys.stderr)
    return 1 if failed else 0


def run_logs(args: argparse.Namespace) -> int:
    campaign = load_campaign(args.records)
    images = indexes = None
    if args.work_dir:
        tasks = campaign.header["tasks"]
        missing = [t for t in tasks if not report_file(args.work_dir, t).exists()]
        if missing:
            raise AuditError(f"{len(missing)} of {len(tasks)} images are not audited yet")
        images = {t: _json(report_file(args.work_dir, t)) for t in tasks}
        indexes = {}
        for task in tasks:
            with gzip.open(index_file(args.work_dir, task), "rt", encoding="utf-8") as handle:
                indexes[task] = Index.of(json.load(handle))
    elif campaign.evaluation:
        raise AuditError("the evaluation's logs need the image part: give --work-dir")
    folder = args.campaigns_dir or get_settings().cache_dir / "campaigns"
    if not (folder / campaign.header["campaign_id"] / "exec").is_dir():
        raise AuditError(f"no exec logs for {campaign.header['campaign_id']} in {folder}")
    result = summarise(campaign.header, images, scan_campaign(campaign, folder, indexes))
    text = render(result)
    if args.out:
        _write(args.out, text.encode())
        _write(args.out.with_suffix(".json"), _dump(result))
    print(text if not args.out else f"wrote {args.out} and {args.out.with_suffix('.json')}")
    return 0


def run_estimate(args: argparse.Namespace) -> int:
    print(json.dumps(estimate(batch_images(args.manifest, args.validation)), indent=2))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    steps = parser.add_subparsers(dest="step", required=True)
    for name, function in (("estimate", run_estimate), ("images", run_images), ("logs", run_logs)):
        step = steps.add_parser(name)
        step.set_defaults(run=function)
        if name != "estimate":
            step.add_argument("--records", required=True, type=Path)
        if name != "logs":
            step.add_argument("--manifest", required=True, type=Path)
            step.add_argument("--validation", required=True, type=Path)
        if name == "images":
            step.add_argument("--work-dir", required=True, type=Path)
            step.add_argument("--dataset-dir", type=Path, help="default: <state_dir>/datasets")
        if name == "logs":
            step.add_argument(
                "--work-dir", type=Path, help="the image part's; the evaluation needs it"
            )
            step.add_argument("--campaigns-dir", type=Path, help="default: <cache_dir>/campaigns")
            step.add_argument("--out", type=Path, help="Markdown; the data goes beside it as .json")
    args = parser.parse_args(argv)
    if args.step != "estimate" and shutil.which("git") is None:
        parser.error("git is needed")
    try:
        return args.run(args)
    except (AuditError, SandboxError, DatasetCopyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
