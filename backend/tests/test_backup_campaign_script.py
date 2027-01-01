"""scripts/backup_campaign.py: a whole archive, made only at rest, and never with a key."""

from __future__ import annotations

import importlib.util
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / "scripts" / "backup_campaign.py"
_spec = importlib.util.spec_from_file_location("devagent_backup_campaign", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["devagent_backup_campaign"] = script
_spec.loader.exec_module(script)

KEY = "not-a-real-key-0123456789"
FILES = {
    "experiments/w4/eval_records.jsonl": '{"secret verdict": 1}\n',
    "experiments/w4/eval_records_official_reports/a.json": "{}",
    ".cache/devagent/campaigns/w4-x/exec/a.jsonl": "{}\n",
    ".cache/devagent/llm/00.json": "{}",
    ".cache/devagent/logs/cron-w4-x.log": "cron: x\n",
    "state/devagent/campaigns/w4-x.status": "2027 campaign=w4-x state=waiting done=1/2\n",
    "state/devagent/ratelimit/ledger.json": "{}",
}
OTHERS = {
    ".env": f"PROVIDER_API_KEY={KEY}\nMODEL=something-long-enough\n",
    ".cache/devagent/campaigns/w3-other/exec/a.jsonl": "{}\n",
    ".cache/devagent/logs/w3.log": "x\n",
    "state/devagent/campaigns/w3-other.status": "x\n",
}


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    for name, text in {**FILES, **OTHERS}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def run(root: Path, out: Path) -> int:
    return script.main(
        ["--checkout", str(root), "--name", "w4-x", "--out", str(out),
         "--records", "experiments/w4/eval_records.jsonl"]
    )  # fmt: skip


def test_the_archive_holds_the_campaigns_files_and_nothing_else(checkout, tmp_path, capsys):
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in checkout.rglob("*") if p.is_file()}
    assert run(checkout, tmp_path / "out") == 0
    (archive,) = (tmp_path / "out").iterdir()
    with tarfile.open(archive) as tar:
        assert sorted(tar.getnames()) == sorted(FILES)
        for name, text in FILES.items():
            assert tar.extractfile(name).read().decode() == text
    text = capsys.readouterr().out
    assert str(archive) in text and f"files: {len(FILES)}" in text
    assert "verdict" not in text and KEY not in text
    after = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in checkout.rglob("*") if p.is_file()}
    assert after == before


def test_a_value_from_env_refuses_the_archive_and_is_not_printed(checkout, tmp_path, capsys):
    (checkout / ".cache/devagent/llm/01.json").write_text(f'{{"k": "{KEY}"}}')
    assert run(checkout, tmp_path / "out") == 1
    assert list((tmp_path / "out").iterdir()) == []
    printed = capsys.readouterr()
    assert "a value from .env" in printed.err and KEY not in printed.err + printed.out


def test_a_key_shape_is_counted(checkout, tmp_path, capsys):
    (checkout / ".cache/devagent/llm/01.json").write_text("AIza" + "x" * 35)
    assert run(checkout, tmp_path / "out") == 0
    assert "key_shapes: {'google': 1}" in capsys.readouterr().out


@pytest.mark.parametrize("state", ["running", None])
def test_it_refuses_while_an_attempt_may_run(checkout, tmp_path, state):
    status = checkout / "state/devagent/campaigns/w4-x.status"
    status.unlink()
    if state:
        status.write_text(f"2027 campaign=w4-x state={state} done=1/2\n")
    assert run(checkout, tmp_path / "out") == 1
    assert not (tmp_path / "out").exists()


def test_it_refuses_files_that_change_while_it_copies(checkout, tmp_path, monkeypatch):
    real = script.tarfile.TarFile.add

    def add(self, path, *args, **kwargs):
        (checkout / "experiments/w4/eval_records.jsonl").write_text("another line\n" * 9)
        return real(self, path, *args, **kwargs)

    monkeypatch.setattr(script.tarfile.TarFile, "add", add)
    assert run(checkout, tmp_path / "out") == 1
    assert list((tmp_path / "out").iterdir()) == []


def test_it_refuses_to_write_inside_the_checkout(checkout):
    assert run(checkout, checkout / "backups") == 1
    assert not (checkout / "backups").exists()
