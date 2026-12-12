"""T2: the patch-extraction rule, against a real git repository."""

from __future__ import annotations

import subprocess

import pytest
from swe_local import LocalShellSandbox, git, make_repo

from devagent.swe.patch import (
    PATCH_RULE_VERSION,
    PatchExtractionError,
    extract_patch,
    is_test_path,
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
