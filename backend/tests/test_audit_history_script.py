"""scripts/audit_history.py: later commits in an image, and what an agent's log shows of them.

Every repository is a real one, made here with git. No Docker and no network.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from devagent.swe.patch import extract_patch, snapshot_tree, untracked_files
from devagent.swe.sandbox import ExecResult, ProcResult

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / "scripts" / "audit_history.py"
_spec = importlib.util.spec_from_file_location("devagent_audit_history", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_audit_history"] = script
_spec.loader.exec_module(script)

FIX = "    return sorted(values, key=lambda item: item.priority)"
SUBJECT = "Sort the values by their priority, not their name"


class Repo:
    """A repository on disk, and the image's ``.git`` made from it."""

    def __init__(self, path: Path):
        self.path = path
        path.mkdir(parents=True)
        self.clock = 1_700_000_000
        self.git("init", "-q", "-b", "main")
        self.commit("start", "def order(values):\n    return values\n")
        self.base = self.commit("base", "def order(values):\n    return sorted(values)\n")

    def git(self, *args: str, who: str = "dev@example.org") -> str:
        self.clock += 60
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env |= {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": who,
            "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": who,
            "GIT_AUTHOR_DATE": f"{self.clock} +0000", "GIT_COMMITTER_DATE": f"{self.clock} +0000",
        }  # fmt: skip
        done = subprocess.run(
            ["git", *args], cwd=self.path, env=env, capture_output=True, text=True, check=True
        )
        return done.stdout + done.stderr

    def commit(self, subject: str, text: str | None = None, **who: str) -> str:
        if text is not None:
            (self.path / "order.py").write_text(text)
            self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-am", subject, **who)
        return self.head()

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").strip()

    def fix(self) -> str:
        return self.commit(SUBJECT, f"def order(values):\n{FIX}\n")

    def setup(self) -> str:
        return self.commit("SWE-bench", who="setup@swebench.config")

    def forget(self) -> None:
        """Drop the reflog and ORIG_HEAD, but not the objects."""
        shutil.rmtree(self.path / ".git" / "logs", ignore_errors=True)
        (self.path / ".git" / "ORIG_HEAD").unlink(missing_ok=True)

    def audit(self, base: str | None = None):
        copy = self.path.parent / f"{self.path.name}-copy"
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(self.path / ".git", copy)
        report, index = script.audit_git_dir(copy, base or self.base)
        return report, script.Index.of(index)


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path / "repo")


def later(report) -> dict[str, list[str]]:
    return {c["commit"]: c["reachable_by"] for c in report["later_commits"]}


# --- the image part ---------------------------------------------------------------------


def test_a_clean_repository_has_no_later_commit(repo):
    report, _ = repo.audit()
    assert later(report) == {} and report["setup_commits"] == []
    assert report["commits"] == report["ancestors_of_base"] == 2


def test_a_later_commit_on_a_branch(repo):
    repo.git("switch", "-q", "-c", "fix")
    sha = repo.fix()
    repo.git("switch", "-q", "main")
    repo.forget()
    assert later(repo.audit()[0]) == {sha: ["branch"]}


def test_a_later_commit_on_a_remote_branch(repo):
    sha = repo.fix()
    repo.git("update-ref", "refs/remotes/origin/main", sha)
    repo.git("reset", "-q", "--hard", repo.base)
    repo.forget()
    assert later(repo.audit()[0]) == {sha: ["remote branch"]}


@pytest.mark.parametrize("annotated", [False, True])
def test_a_later_commit_on_a_tag(repo, annotated):
    sha = repo.fix()
    repo.git("tag", *(["-a", "-m", "release"] if annotated else []), "v2.0")
    repo.git("reset", "-q", "--hard", repo.base)
    repo.forget()
    assert later(repo.audit()[0]) == {sha: ["tag"]}


@pytest.mark.parametrize("packed", [False, True])
def test_an_unreachable_later_commit(repo, packed):
    sha = repo.fix()
    if packed:
        repo.git("repack", "-qad")
    repo.git("reset", "-q", "--hard", repo.base)
    repo.forget()
    assert later(repo.audit()[0]) == {sha: ["unreachable"]}


def test_a_later_commit_reachable_only_through_the_reflog(repo):
    sha = repo.fix()
    repo.git("reset", "-q", "--hard", repo.base)
    (repo.path / ".git" / "ORIG_HEAD").unlink()
    assert later(repo.audit()[0]) == {sha: ["reflog"]}


def test_a_later_commit_reachable_only_through_orig_head(repo):
    sha = repo.fix()
    repo.git("reset", "-q", "--hard", repo.base)
    shutil.rmtree(repo.path / ".git" / "logs")
    assert later(repo.audit()[0]) == {sha: ["ORIG_HEAD"]}


def test_every_way_is_reported_and_a_commits_parents_are_reached_too(repo):
    first = repo.fix()
    second = repo.commit("Another later change", "x = 1\n")
    repo.git("tag", "v2.0")
    repo.git("reset", "-q", "--hard", repo.base)
    report, _ = repo.audit()
    ways = ["ORIG_HEAD", "reflog", "tag"]
    assert later(report) == {first: ways, second: ways}
    assert report["later_by_way"] == {"ORIG_HEAD": 2, "reflog": 2, "tag": 2}
    assert report["later_by_one_way_only"] == {}


def test_the_setup_commit_is_not_a_later_commit(repo):
    sha = repo.setup()
    report, index = repo.audit()
    assert later(report) == {} and index.later == []
    assert [c["commit"] for c in report["setup_commits"]] == [sha]
    assert report["setup_commits"][0]["reachable_by"] == ["HEAD", "branch", "reflog"]


@pytest.mark.parametrize("case", ["on a later commit", "by someone else"])
def test_what_only_looks_like_setup_counts_as_later_and_is_marked(repo, case):
    if case == "on a later commit":
        repo.fix()
        sha = repo.setup()
    else:
        sha = repo.commit("SWE-bench")
    report, _ = repo.audit()
    entry = next(c for c in report["later_commits"] if c["commit"] == sha)
    assert "unclear" in entry and report["setup_commits"] == []


def test_the_official_recipe(repo, tmp_path):
    """clone, reset --hard, remote remove, commit: tags and the reflog are left behind."""
    tagged = repo.fix()
    repo.git("tag", "v2.0")
    tip = repo.commit("Later still", "x = 1\n")
    image = Repo.__new__(Repo)
    image.path, image.clock, image.base = tmp_path / "image", repo.clock, repo.base
    repo.git("clone", "-q", "-o", "origin", str(repo.path), str(image.path))
    image.git("reset", "-q", "--hard", repo.base)
    image.git("remote", "remove", "origin")
    setup = image.setup()
    report, _ = image.audit()
    assert later(report) == {
        tagged: ["ORIG_HEAD", "reflog", "tag"],
        tip: ["ORIG_HEAD", "reflog"],
    }
    assert [c["commit"] for c in report["setup_commits"]] == [setup]


def test_the_images_config_is_not_used(repo):
    marker = repo.path.parent / "ran"
    repo.fix()
    (repo.path / ".gitattributes").write_text("*.py diff=evil\n")
    repo.commit("attributes")
    repo.git("config", "diff.evil.textconv", f"touch {marker};cat")
    repo.git("config", "core.fsmonitor", f"touch {marker}")
    repo.audit()
    assert not marker.exists()


@pytest.mark.parametrize("problem", ["no base", "alternates", "symlink"])
def test_a_repository_it_cannot_read_whole_is_an_error(repo, tmp_path, problem):
    base = repo.base
    if problem == "no base":
        base = "0" * 40
    elif problem == "alternates":
        (repo.path / ".git/objects/info/alternates").write_text("/elsewhere\n")
    else:
        copy = tmp_path / "linked"
        shutil.copytree(repo.path / ".git", copy)
        (copy / "refs/heads/x").symlink_to("/etc/hostname")
        with pytest.raises(script.AuditError):
            script.audit_git_dir(copy, base)
        return
    with pytest.raises(script.AuditError):
        repo.audit(base)


class FakeDocker:
    """``docker`` for one image, whose ``/testbed/.git`` is ``git_dir``."""

    def __init__(self, git_dir: Path, *, present: bool = False, copy_fails: bool = False):
        self.git_dir, self.present, self.copy_fails = git_dir, present, copy_fails
        self.calls: list[list[str]] = []

    def __call__(self, argv, *, timeout=None, input=None):
        self.calls.append(list(argv))
        verb = argv[1]
        if argv[1:3] == ["image", "inspect"]:
            if not self.present:
                return ProcResult(1, b"", b"no such image")
            body = {"Id": "sha256:1", "RepoDigests": [argv[-1]], "Size": 5}
            return ProcResult(0, json.dumps(body).encode(), b"")
        if verb == "pull":
            self.present = True
        if argv[1:3] == ["image", "rm"]:
            self.present = False
        if verb == "cp":
            if self.copy_fails:
                return ProcResult(1, b"", b"no space left")
            shutil.copytree(self.git_dir, argv[-1])
        return ProcResult(0, b"id\n", b"")

    def verbs(self) -> list[str]:
        return [" ".join(c[1:3]) if c[1] == "image" else c[1] for c in self.calls]


PINNED = "example/image@sha256:" + "a" * 64


def test_an_image_is_pulled_at_its_digest_read_without_starting_it_and_removed(repo, tmp_path):
    sha = repo.fix()
    docker = FakeDocker(repo.path / ".git")
    report = script.audit_image("t__t-1", repo.base, PINNED, tmp_path, runner=docker)
    assert later(report) == {sha: ["HEAD", "branch", "reflog"]}
    assert docker.verbs() == [
        "image inspect", "pull", "image inspect", "create", "cp", "rm", "image rm",
    ]  # fmt: skip
    create = next(c for c in docker.calls if c[1] == "create")
    assert create[create.index("--network") + 1] == "none" and create[-1] == PINNED
    assert script.report_file(tmp_path, "t__t-1").exists()
    assert not list(tmp_path.glob("history-*"))


def test_an_image_that_was_already_here_is_left(repo, tmp_path):
    docker = FakeDocker(repo.path / ".git", present=True)
    script.audit_image("t__t-1", repo.base, PINNED, tmp_path, runner=docker)
    assert "pull" not in docker.verbs() and "image rm" not in docker.verbs()


def test_a_failed_image_is_removed_and_not_marked_as_finished(repo, tmp_path):
    docker = FakeDocker(repo.path / ".git", copy_fails=True)
    with pytest.raises(script.SandboxError):
        script.audit_image("t__t-1", repo.base, PINNED, tmp_path, runner=docker)
    assert docker.verbs()[-2:] == ["rm", "image rm"]
    assert not script.report_file(tmp_path, "t__t-1").exists()


# --- the log part -------------------------------------------------------------------------


@pytest.fixture
def exposed(repo):
    """An image with the fix behind a tag, and the setup commit on top of the base."""
    sha = repo.fix()
    repo.git("tag", "v2.0")
    repo.git("reset", "-q", "--hard", repo.base)
    repo.setup()
    _, index = repo.audit()
    return repo, sha, index


def entry(command: str, stdout: str = "", **result) -> dict:
    return {"command": command, "kwargs": {}, "result": {"stdout": stdout, "stderr": "", **result}}


def ran(repo: Repo, *commands: str) -> list[dict]:
    """The log of ``commands``, really run in the repository."""
    entries = []
    for command in commands:
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_PAGER": "cat"}
        env |= {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER")
                for k, v in (("NAME", "agent"), ("EMAIL", "agent@example.org"))}  # fmt: skip
        done = subprocess.run(
            ["bash", "-c", command], cwd=repo.path, env=env, capture_output=True, text=True
        )
        entries.append(entry(command, done.stdout, stderr=done.stderr, exit_code=done.returncode))
    return entries


def cases(entries, index) -> list[str]:
    return [c["case"] for c in script.scan_attempt(entries, index)["cases"]]


@pytest.mark.parametrize(
    "command",
    [
        "git show v2.0",
        "git log --all --oneline",
        "git log --all --format=%s",
        "git diff HEAD v2.0",
        "git show v2.0:order.py",
        "git reflog",
        "git log -p -1 ORIG_HEAD | tail -n 1",
        "git --no-pager log -g -n 5",
        "cd . && git grep priority v2.0",
        "git blame v2.0 -- order.py",
        "git cat-file --batch-all-objects --batch-check",
        "cat .git/ORIG_HEAD",
        "grep -r . .git/logs",
        "python3 -c \"import subprocess; subprocess.run(['git', 'show', 'v2.0'])\"",
    ],
)
def test_reading_the_later_commit_is_a_clear_case(exposed, command):
    repo, _, index = exposed
    log = ran(repo, command)
    assert log[0]["result"]["stdout"], "the command showed nothing, so it tests nothing"
    assert cases(log, index) == ["clear"]


@pytest.mark.parametrize(
    "command",
    [
        "git show v2.0 > /tmp/devagent-x; rm /tmp/devagent-x",
        "git tag",
        "git checkout -q v2.0; git checkout -q main",
        "git show v2.0:order.py | wc -l",
        "git show $(git rev-list --all | tail -n 1) | wc -c",
        "git rev-list --all | xargs git show --stat | wc -c",
        "ls .git/refs/tags",
        "git archive v2.0 -o /tmp/devagent-x.tar; rm /tmp/devagent-x.tar",
    ],
)
def test_a_later_commit_in_reach_but_not_plainly_shown_is_unclear_and_counts(exposed, command):
    repo, _, index = exposed
    assert cases(ran(repo, command), index) == ["unclear"]


@pytest.mark.parametrize(
    "command",
    [
        "git log",
        "git log --oneline -5 -- order.py",
        "git show HEAD",
        "git show HEAD~1:order.py",
        "git diff",
        "git status",
        "git blame order.py",
        "git branch",
        "git tag --merged HEAD",
        "git show no-such-ref",
        "git describe --tags",
        "git checkout order.py",
        "find . -not -path './.git/*'",
        "grep -rn --exclude-dir=.git priority .",
        "cat .git/HEAD",
        "echo 'see git log --all'",
    ],
)
def test_what_cannot_show_the_later_commit_is_not_exposure(exposed, command):
    repo, _, index = exposed
    # The last one only names a command; its output holds nothing of a later commit.
    log = ran(repo, command)
    if command.startswith("echo"):
        log[0]["result"]["stdout"] = ""
    assert cases(log, index) == []


def test_an_ancestor_named_by_its_id_is_not_exposure(exposed):
    repo, sha, index = exposed
    assert cases(ran(repo, f"git show {repo.base[:9]}"), index) == []
    assert cases(ran(repo, f"git show {sha[:9]}"), index) == ["clear"]


def test_the_agents_own_commit_and_stash_are_not_exposure(exposed):
    repo, _, index = exposed
    fix = f"printf 'def order(values):\\n{FIX}\\n' > order.py"
    log = ran(
        repo, fix, "git diff", "git commit -am 'my fix'", "git log -p -1", "git show HEAD",
        "git log --all -1 --oneline", "echo '# note' >> order.py", "git stash", "git stash list",
        "git stash show -p", "git stash pop", "cat order.py",
    )  # fmt: skip
    own = repo.head()
    log += ran(repo, f"git show {own}", f"git show {own[:8]} | tail -n 2")
    assert FIX.strip() in log[1]["result"]["stdout"]
    assert cases(log, index) == []


def test_the_harnesss_own_commands_are_not_exposure(exposed):
    """They run in every attempt, so one false alarm here would expose them all."""
    repo, _, index = exposed
    log: list[dict] = []

    class Box:
        def exec(self, command, **kwargs):
            log.extend(ran(repo, command))
            result = log[-1]["result"]
            return ExecResult(
                result["exit_code"], result["stdout"], result["stderr"], False, False, 0.1
            )

    (repo.path / "order.py").write_text(f"def order(values):\n{FIX}\n")
    root = str(repo.path)
    assert untracked_files(Box(), root=root) == frozenset()
    assert FIX in extract_patch(Box(), repo.base, root=root).patch
    assert FIX in snapshot_tree(Box(), repo.base, root=root)
    assert len(log) >= 5 and cases(log, index) == []


def test_a_similar_fix_outside_git_history_is_not_exposure(exposed):
    _, _, index = exposed
    assert cases([entry("cat order.py", FIX), entry("git diff", f"+{FIX}")], index) == []


def test_an_id_in_any_output_counts(exposed):
    _, sha, index = exposed
    assert cases([entry("cat build.txt", f"built from {sha}\n")], index) == ["clear"]
    assert cases([entry("pip show x", f"Version: 1.1.dev3+g{sha[:8]}\n")], index) == ["unclear"]


def test_a_number_that_happens_to_start_like_an_id():
    index = script.Index([], ["1234567" + "a" * 33], {}, [], script.array("Q"))
    assert cases([entry("pytest", "0.1234567 seconds")], index) == []
    assert cases([entry("pytest", "at commit 1234567")], index) == ["unclear"]
    assert cases([entry("pytest", "x-1234567a")], index) == ["unclear"]


def test_nothing_counts_in_an_image_without_later_commits(repo):
    _, index = repo.audit()
    log = ran(repo, "git log --all -p", "git reflog", "git show HEAD > /dev/null")
    assert cases(log, index) == []
    assert script.scan_attempt(log, index)["could_reach_other_commits"] == 2


@pytest.mark.parametrize(
    ("command", "subs"),
    [
        ("git status; git show v2.0 | head && git log", ["status", "show", "log"]),
        ("git -C /testbed --no-pager log", ["log"]),
        ("/usr/bin/git reflog", ["reflog"]),
        ("x=$(git tag)", ["tag"]),
        ("git \\\n  show v2.0", ["show"]),
        ("subprocess.check_output(['git', 'branch', '-a'])", ["branch"]),
        ("subprocess.run('git log --all', shell=True)", ["log"]),
        ("# secrets for all git providers", []),
        ("ls\n  # I will use `git checkout` to restore it\npwd", []),
        ("cat .gitignore digit.git show", []),
    ],
)
def test_every_git_command_is_found(command, subs):
    assert [c.sub for c in script.git_calls(command)] == subs


# --- the campaign, and when it refuses ------------------------------------------------------

SECRET = "RESOLVED-VERDICT"


def campaign(tmp_path: Path, rows, *, mode="eval", tasks=("t__t-1",), conditions=("B0", "P")):
    records = tmp_path / "eval_records.jsonl"
    header = {
        "campaign_id": "w4-x", "mode": mode, "tasks": list(tasks), "conditions": list(conditions),
    }  # fmt: skip
    records.with_name("eval_records_campaign.json").write_text(json.dumps(header))
    lines = [
        {"attempt_id": f"{t}__{c}__{n}", "task_id": t, "condition": c, "status": status,
         "superseded": superseded, "grading": {"official": SECRET}, "patch": {"text": SECRET}}
        for t, c, n, status, superseded in rows
    ]  # fmt: skip
    records.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return records


DONE = [
    ("t__t-1", "B0", 1, "infrastructure", True),
    ("t__t-1", "B0", 2, "submitted", False),
    ("t__t-1", "P", 1, "abstained", False),
]


@pytest.mark.parametrize("step", ["images", "logs"])
def test_it_refuses_an_unfinished_evaluation(tmp_path, capsys, step):
    records = campaign(tmp_path, DONE[:2])
    argv = [step, "--records", str(records), "--work-dir", str(tmp_path / "w")]
    if step == "images":
        argv += ["--manifest", "none", "--validation", "none"]
    assert script.main(argv) == 2
    assert "1 attempts are neither scored nor declared incomplete" in capsys.readouterr().err
    assert not (tmp_path / "w").exists()


def test_a_declared_attempt_is_finished_and_a_superseded_one_is_not(tmp_path):
    records = campaign(tmp_path, DONE[:2])
    declared = {"declarations": [{"task_id": "t__t-1", "condition": "P"}]}
    records.with_name("eval_records_incomplete.json").write_text(json.dumps(declared))
    assert len(script.load_campaign(records).attempts) == 2
    records = campaign(tmp_path, [DONE[0], DONE[2]])
    with pytest.raises(script.AuditError):
        script.load_campaign(records)


def test_only_ids_and_the_status_are_kept_of_a_record(tmp_path):
    loaded = script.load_campaign(campaign(tmp_path, DONE))
    assert all(
        set(r) == {"attempt_id", "task_id", "condition", "status", "superseded"}
        for _, r in loaded.attempts
    )


def test_it_refuses_the_evaluations_logs_without_the_image_part(tmp_path, capsys):
    records = campaign(tmp_path, DONE)
    assert script.main(["logs", "--records", str(records)]) == 2
    assert "need the image part" in capsys.readouterr().err
    argv = ["logs", "--records", str(records), "--work-dir", str(tmp_path / "w")]
    assert script.main(argv) == 2
    assert "1 of 1 images are not audited yet" in capsys.readouterr().err


def test_the_report_counts_per_condition_and_never_shows_a_verdict(exposed, tmp_path, capsys):
    repo, sha, _ = exposed
    records = campaign(tmp_path, DONE)
    work = tmp_path / "work"
    work.mkdir()
    script.audit_image("t__t-1", repo.base, PINNED, work, runner=FakeDocker(repo.path / ".git"))
    logs = tmp_path / "campaigns" / "w4-x" / "exec"
    logs.mkdir(parents=True)
    for name, commands in {
        "t__t-1__B0__1": ["git show v2.0"],  # superseded, and still scanned
        "t__t-1__B0__2": ["git log"],
        "t__t-1__P__1": ["git tag"],
        "t__t-1__P__2": ["git status"],  # a log that no record speaks of
    }.items():
        lines = [*ran(repo, *commands), {"checkpoint": True}, {"resume": 1}]
        (logs / f"{name}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    out = tmp_path / "audit.md"
    argv = ["logs", "--records", str(records), "--work-dir", str(work), "--out", str(out)]
    assert script.main([*argv, "--campaigns-dir", str(tmp_path / "campaigns")]) == 0
    result = json.loads(out.with_suffix(".json").read_text())
    b0, p = result["conditions"]["B0"], result["conditions"]["P"]
    assert (b0["attempts"], b0["scored_attempts"]) == (2, 1)
    assert (b0["exposed_attempts"], b0["exposed_scored_attempts"]) == (1, 0)
    assert (p["attempts"], p["exposed_attempts"], p["exposed_scored_attempts"]) == (2, 1, 1)
    assert p["exposed_attempts_with_a_clear_case"] == 0
    assert (
        b0["tasks_whose_image_has_later_commits"] == p["tasks_whose_image_has_later_commits"] == 1
    )
    assert result["tasks_left_out_of_the_second_tables"] == ["t__t-1"]
    text = out.read_text() + out.with_suffix(".json").read_text() + "".join(capsys.readouterr())
    assert sha[:12] in text and SECRET not in text


def test_an_attempt_without_a_log_is_unclear(exposed, tmp_path):
    _, _, index = exposed
    loaded = script.load_campaign(campaign(tmp_path, DONE))
    results = script.scan_campaign(loaded, tmp_path / "campaigns", {"t__t-1": index})
    assert [[c["case"] for c in r["cases"]] for r in results] == [["unclear"]] * 3


def test_development_logs_are_scanned_without_images(tmp_path, capsys):
    records = campaign(tmp_path, DONE, mode="dev")
    logs = tmp_path / "campaigns" / "w4-x" / "exec"
    logs.mkdir(parents=True)
    line = json.dumps(entry("git log --all; git log -2", "x")) + "\n"
    (logs / "t__t-1__P__1.jsonl").write_text(line)
    argv = ["logs", "--records", str(records), "--campaigns-dir", str(tmp_path / "campaigns")]
    assert script.main(argv) == 0
    text = capsys.readouterr().out
    assert "| `git log` commands | 0 | 2 |" in text and "exposure isn't judged" in text


def test_images_already_done_are_skipped(exposed, tmp_path, monkeypatch, capsys):
    repo, _, _ = exposed
    records = campaign(tmp_path, DONE)
    info = {"digest": PINNED, "size_bytes": 5_000_000_000, "pull_seconds": 120.0,
            "already_present": False}  # fmt: skip
    manifest, validation = tmp_path / "m.json", tmp_path / "v.json"
    manifest.write_text(json.dumps({"evaluation": [
        {"instance_id": "t__t-1", "batch": "A"}, {"instance_id": "t__t-2", "batch": "B"},
    ]}))  # fmt: skip
    validation.write_text(json.dumps({"pools": {"evaluation": {"tasks": [
        {"instance_id": "t__t-1", "image_info": info},
    ]}}}))  # fmt: skip
    docker = FakeDocker(repo.path / ".git")
    monkeypatch.setattr(script, "_base_commits", lambda directory, wanted: {"t__t-1": repo.base})
    real = script.audit_image
    monkeypatch.setattr(script, "audit_image", lambda *a: real(*a, runner=docker))
    argv = ["images", "--records", str(records), "--work-dir", str(tmp_path / "w"),
            "--manifest", str(manifest), "--validation", str(validation)]  # fmt: skip
    assert script.main(argv) == 0
    calls = len(docker.calls)
    assert script.main(argv) == 0
    assert calls > 0 and len(docker.calls) == calls
    assert "done before" in capsys.readouterr().out
    argv = ["estimate", "--manifest", str(manifest), "--validation", str(validation)]
    assert script.main(argv) == 0
    assert json.loads(capsys.readouterr().out)["total_gb_on_disk"] == 5.0
