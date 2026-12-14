"""T2: the patch-extraction rule, against a real git repository."""

from __future__ import annotations

import subprocess

import pytest
from swe_local import LocalShellSandbox, git, make_repo

from devagent.swe.patch import (
    PATCH_RULE_VERSION,
    PatchExtractionError,
    changed_paths,
    extract_patch,
    is_artifact_path,
    is_test_path,
    restore_tree,
    snapshot_tree,
    untracked_files,
)
from devagent.swe.sandbox import ExecResult


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_a.py",
        "tests/helpers.py",
        "pkg/tests/data/x.json",
        "test_api.py",
        "pkg/test_api.py",
        "pkg/api_test.py",
        "conftest.py",
        "pkg/sub/conftest.py",
    ],
)
def test_test_paths_are_excluded(path):
    assert is_test_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "pkg/api.py",
        "pkg/testing.py",  # not test_*.py
        "pkg/contest.py",
        "test/helpers.py",  # the rule names `tests`, not `test`
        "pkg/tests.py",  # a file named tests.py, not a directory
        "test_data.json",  # test_*.py only
        "reproduce.py",
        "",
    ],
)
def test_other_paths_are_kept(path):
    assert not is_test_path(path)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "testbed"
    base = make_repo(
        root,
        {
            "pkg/api.py": "def f():\n    return 1\n",
            "pkg/old.py": "x = 1\n",
            "tests/test_api.py": "def test_f():\n    pass\n",
            "conftest.py": "",
            ".gitignore": "*.log\n",
        },
    )
    return root, base


def apply_check(root, base, patch):
    """The patch applies cleanly to a fresh checkout of ``base``."""
    fresh = root.parent / "fresh"
    subprocess.run(["git", "clone", "-q", str(root), str(fresh)], check=True)
    git(fresh, "checkout", "-q", base)
    (fresh / "p.diff").write_text(patch, encoding="utf-8")
    git(fresh, "apply", "--check", "p.diff")
    return fresh


def test_modified_new_and_deleted_files_are_in_the_patch(repo):
    root, base = repo
    (root / "pkg/api.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    (root / "pkg/new.py").write_text("y = 2\n", encoding="utf-8")
    (root / "pkg/old.py").unlink()
    result = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert set(result.files) == {"pkg/api.py", "pkg/new.py", "pkg/old.py"}
    assert result.excluded == ()
    assert "+    return 2" in result.patch
    assert "new file mode" in result.patch and "deleted file mode" in result.patch
    assert result.rule_version == PATCH_RULE_VERSION
    apply_check(root, base, result.patch)


def test_test_files_are_left_out_and_listed(repo):
    root, base = repo
    (root / "pkg/api.py").write_text("def f():\n    return 3\n", encoding="utf-8")
    (root / "tests/test_api.py").write_text("def test_f():\n    assert 0\n", encoding="utf-8")
    (root / "tests/test_new.py").write_text("x = 1\n", encoding="utf-8")
    (root / "conftest.py").write_text("import os\n", encoding="utf-8")
    (root / "pkg/thing_test.py").write_text("x = 1\n", encoding="utf-8")
    result = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert result.files == ("pkg/api.py",)
    assert set(result.excluded) == {
        "conftest.py",
        "pkg/thing_test.py",
        "tests/test_api.py",
        "tests/test_new.py",
    }
    assert "tests/" not in result.patch and "conftest" not in result.patch


def test_only_test_changes_gives_an_empty_patch(repo):
    root, base = repo
    (root / "tests/test_api.py").write_text("x = 2\n", encoding="utf-8")
    result = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert result.empty and result.files == () and result.excluded == ("tests/test_api.py",)
    assert result.describe()["bytes"] == 0


def test_no_changes_gives_an_empty_patch(repo):
    root, base = repo
    result = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert result.empty and result.files == () and result.excluded == ()


def test_ignored_files_are_not_collected(repo):
    root, base = repo
    (root / "debug.log").write_text("noise\n", encoding="utf-8")
    assert extract_patch(LocalShellSandbox(root), base, root=str(root)).empty


def test_the_repository_index_and_commits_are_untouched(repo):
    root, base = repo
    (root / "pkg/new.py").write_text("y = 2\n", encoding="utf-8")
    before = git(root, "status", "--porcelain")
    extract_patch(LocalShellSandbox(root), base, root=str(root))
    extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert git(root, "status", "--porcelain") == before == "?? pkg/new.py\n"
    assert git(root, "rev-parse", "HEAD").strip() == base


def test_changes_after_a_commit_by_the_agent_are_still_relative_to_base(repo):
    root, base = repo
    (root / "pkg/api.py").write_text("def f():\n    return 4\n", encoding="utf-8")
    git(root, "commit", "-qam", "agent commit")
    (root / "pkg/new.py").write_text("z = 1\n", encoding="utf-8")
    result = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert set(result.files) == {"pkg/api.py", "pkg/new.py"}
    apply_check(root, base, result.patch)


def test_paths_with_spaces_and_glob_characters_are_literal(repo):
    root, base = repo
    (root / "pkg/a b[1].py").write_text("w = 1\n", encoding="utf-8")
    (root / "pkg/a b1.py").write_text("v = 1\n", encoding="utf-8")
    result = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert set(result.files) == {"pkg/a b[1].py", "pkg/a b1.py"}
    apply_check(root, base, result.patch)


def test_sha256_tracks_the_patch(repo):
    root, base = repo
    (root / "pkg/new.py").write_text("y = 2\n", encoding="utf-8")
    a = extract_patch(LocalShellSandbox(root), base, root=str(root))
    b = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert a.sha256 == b.sha256 and len(a.sha256) == 64
    (root / "pkg/new.py").write_text("y = 3\n", encoding="utf-8")
    assert extract_patch(LocalShellSandbox(root), base, root=str(root)).sha256 != a.sha256


@pytest.mark.parametrize(
    "path,artifact",
    [
        ("pkg/__pycache__/api.cpython-310.pyc", True),
        ("__pycache__/x", True),
        (".pytest_cache/v/cache/lastfailed", True),
        ("pkg/stray.pyc", True),
        ("pkg/api.py", False),
        ("pkg/pycache_notes.py", False),
        ("", False),
    ],
)
def test_artifact_paths(path, artifact):
    assert is_artifact_path(path) is artifact


@pytest.mark.parametrize(
    "path,v2,v3",
    [
        ("pkg/api.py.orig", False, True),
        ("pkg/api.py.rej", False, True),
        ("setup.cfg.bak", False, True),
        ("NOTES.ORIG", False, True),
        ("pkg/original.py", False, False),
        ("pkg/rejects.py", False, False),
        ("pkg/backup/api.py", False, False),
        ("pkg/__pycache__/a.pyc", True, True),
    ],
)
def test_leftover_files_are_artifacts_from_w2_v3_on(path, v2, v3):
    assert PATCH_RULE_VERSION == "w2-v3"
    assert is_artifact_path(path, "w2-v2") is v2
    assert is_artifact_path(path, "w2-v3") is v3
    assert is_artifact_path(path) is v3


def test_an_unknown_rule_version_is_refused_before_any_command(repo):
    root, base = repo
    box = _Failing([])  # any command would fail the test
    with pytest.raises(ValueError, match="unknown patch rule"):
        extract_patch(box, base, root=str(root), rule="w9-v9")
    with pytest.raises(ValueError, match="unknown patch rule"):
        is_artifact_path("a.orig", "w9-v9")


def test_leftovers_are_ignored_under_w2_v3_and_kept_under_w2_v2(repo):
    root, base = repo
    (root / "pkg/api.py").write_text("def f():\n    return 5\n", encoding="utf-8")
    (root / "pkg/api.py.orig").write_text("def f():\n    return 1\n", encoding="utf-8")
    (root / "pkg/api.py.rej").write_text("@@ hunk @@\n", encoding="utf-8")
    (root / "setup.cfg.bak").write_text("[x]\n", encoding="utf-8")
    box = LocalShellSandbox(root)

    v3 = extract_patch(box, base, root=str(root))
    v2 = extract_patch(box, base, root=str(root), rule="w2-v2")

    assert v3.files == ("pkg/api.py",) and v3.rule_version == "w2-v3"
    assert set(v3.ignored) == {"pkg/api.py.orig", "pkg/api.py.rej", "setup.cfg.bak"}
    assert ".orig" not in v3.patch and v3.describe()["rule_version"] == "w2-v3"
    assert set(v2.files) == {"pkg/api.py", "pkg/api.py.orig", "pkg/api.py.rej", "setup.cfg.bak"}
    assert v2.rule_version == "w2-v2"


def test_a_snapshot_keeps_leftover_files_for_the_resumed_agent(repo):
    root, base = repo
    (root / "pkg/api.py.orig").write_text("kept\n", encoding="utf-8")
    snapshot = snapshot_tree(LocalShellSandbox(root), base, root=str(root))
    assert "pkg/api.py.orig" in snapshot


def test_test_run_artifacts_are_ignored_even_without_a_gitignore(repo):
    root, base = repo
    (root / "pkg/__pycache__").mkdir()
    (root / "pkg/__pycache__/api.cpython-310.pyc").write_bytes(b"\x00\x01")
    (root / ".pytest_cache/v/cache").mkdir(parents=True)
    (root / ".pytest_cache/v/cache/lastfailed").write_text("{}", encoding="utf-8")
    (root / "pkg/stray.pyc").write_bytes(b"\x00")
    result = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert result.empty and result.excluded == ()
    assert set(result.ignored) == {
        ".pytest_cache/v/cache/lastfailed",
        "pkg/__pycache__/api.cpython-310.pyc",
        "pkg/stray.pyc",
    }
    assert result.describe()["ignored_count"] == 3


def test_files_untracked_at_container_start_are_not_attributed_to_the_agent(repo):
    root, base = repo
    (root / "build_info.txt").write_text("shipped with the image\n", encoding="utf-8")
    box = LocalShellSandbox(root)
    preexisting = untracked_files(box, root=str(root))
    assert preexisting == {"build_info.txt"}
    (root / "build_info.txt").write_text("touched later\n", encoding="utf-8")
    (root / "pkg/new.py").write_text("y = 2\n", encoding="utf-8")
    result = extract_patch(box, base, root=str(root), preexisting=preexisting)
    assert result.files == ("pkg/new.py",) and result.ignored == ("build_info.txt",)
    without = extract_patch(box, base, root=str(root))
    assert set(without.files) == {"build_info.txt", "pkg/new.py"}


def test_untracked_files_raises_on_failure():
    box = _Failing([ExecResult(128, "", "not a git repository", False, False, 0.0)])
    with pytest.raises(PatchExtractionError, match="untracked"):
        untracked_files(box)


def test_binary_files_are_diffed_with_binary(repo):
    root, base = repo
    (root / "pkg/data.bin").write_bytes(bytes(range(256)))
    result = extract_patch(LocalShellSandbox(root), base, root=str(root))
    assert result.files == ("pkg/data.bin",) and "GIT binary patch" in result.patch
    fresh = apply_check(root, base, result.patch)
    git(fresh, "apply", "p.diff")
    assert (fresh / "pkg/data.bin").read_bytes() == bytes(range(256))


def test_snapshot_restores_everything_the_agent_changed_tests_included(repo):
    root, base = repo
    (root / "pkg/api.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    (root / "tests/test_api.py").write_text("def test_f():\n    assert 1\n", encoding="utf-8")
    (root / "pkg/new.py").write_text("y = 2\n", encoding="utf-8")
    (root / "pkg/old.py").unlink()
    (root / "pkg/__pycache__").mkdir()
    (root / "pkg/__pycache__/api.cpython-310.pyc").write_bytes(b"\x00\x01")
    (root / "shipped.txt").write_text("in the image\n", encoding="utf-8")
    sandbox = LocalShellSandbox(root)

    snapshot = snapshot_tree(sandbox, base, root=str(root), preexisting={"shipped.txt"})

    assert set(changed_paths(snapshot)) == {
        "pkg/api.py",
        "tests/test_api.py",
        "pkg/new.py",
        "pkg/old.py",
    }
    fresh = root.parent / "fresh"
    subprocess.run(["git", "clone", "-q", str(root), str(fresh)], check=True)
    restore_tree(LocalShellSandbox(fresh), snapshot, root=str(fresh))
    assert (fresh / "pkg/api.py").read_text() == "def f():\n    return 2\n"
    assert (fresh / "tests/test_api.py").read_text() == "def test_f():\n    assert 1\n"
    assert (fresh / "pkg/new.py").exists() and not (fresh / "pkg/old.py").exists()


def test_an_unchanged_tree_snapshots_to_nothing_and_restores_as_a_no_op(repo):
    root, base = repo
    sandbox = LocalShellSandbox(root)
    assert snapshot_tree(sandbox, base, root=str(root)) == ""
    before = len(sandbox.calls)
    restore_tree(sandbox, "", root=str(root))
    assert len(sandbox.calls) == before


def test_a_snapshot_that_does_not_apply_raises(repo):
    root, base = repo
    (root / "pkg/api.py").write_text("changed\n", encoding="utf-8")
    snapshot = snapshot_tree(LocalShellSandbox(root), base, root=str(root))
    with pytest.raises(PatchExtractionError, match="restore"):
        restore_tree(LocalShellSandbox(root), snapshot, root=str(root))  # already applied


def test_changed_paths_lists_both_sides_once():
    patch = (
        "diff --git a/a.py b/b.py\n--- a/a.py\n+++ b/b.py\n"
        "diff --git a/new.py b/new.py\n--- /dev/null\n+++ b/new.py\n"
        "diff --git a/gone.py b/gone.py\n--- a/gone.py\n+++ /dev/null\n"
    )
    assert changed_paths(patch) == ["a.py", "b.py", "new.py", "gone.py"]


class _Failing:
    def __init__(self, results):
        self.results = list(results)

    def exec(self, command, **kwargs):
        return self.results.pop(0)


def test_a_failed_listing_raises():
    box = _Failing([ExecResult(128, "", "fatal: bad object", False, False, 0.0)])
    with pytest.raises(PatchExtractionError, match="bad object"):
        extract_patch(box, "deadbeef")


def test_a_truncated_diff_raises():
    box = _Failing(
        [
            ExecResult(0, "pkg/a.py\x00", "", False, False, 0.0),
            ExecResult(0, "diff --git", "", True, False, 0.0),
        ]
    )
    with pytest.raises(PatchExtractionError, match="build the patch"):
        extract_patch(box, "deadbeef")
