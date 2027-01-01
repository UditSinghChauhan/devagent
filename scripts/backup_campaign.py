"""Back up a campaign's files into one dated archive, and prove that the archive is whole.

It only reads from the checkout. It runs only while no attempt does: the campaign's status is
``waiting``, ``halted`` or ``done``, and stays so, and no file changes while it is copied.

In the archive: ``experiments/<week>/``'s files for this campaign, its directory in
``.cache/devagent/campaigns``, the answer cache (``.cache/devagent/llm``), its cron log, and
its files in ``state/``. ``.env`` is never added. Every file is searched for the values in
``.env`` and for the shapes of well-known keys; a real value refuses the archive.

It prints counts, sizes and hashes, never a file's content.

Usage::

    python scripts/backup_campaign.py --checkout ~/Projects/DevAgent --name w4-eval-a \\
        --records experiments/w4/eval_records.jsonl --out /mnt/c/Users/me/DevAgent-backups
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import tarfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional, Sequence

IST = timezone(timedelta(hours=5, minutes=30))
#: States in which no attempt is running.
AT_REST = ("waiting", "halted", "done")
#: Well-known key shapes. A task's own files may hold fake ones, so these are only counted.
SHAPES = {
    "google": re.compile(rb"AIza[0-9A-Za-z_\-]{35}"),
    "github": re.compile(rb"\b(?:gh[pousr]_[0-9A-Za-z]{36}|github_pat_[0-9A-Za-z_]{60,})"),
    "openai or anthropic": re.compile(rb"\bsk-(?:ant-|proj-)?[0-9A-Za-z_\-]{32,}"),
    "aws": re.compile(rb"\bAKIA[0-9A-Z]{16}\b"),
    "private key": re.compile(rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----\s+[0-9A-Za-z+/]{40}"),
}


class BackupError(RuntimeError):
    """There is no archive that could be trusted."""


def state_of(status: Path) -> Optional[str]:
    if not status.exists():
        return None
    found = re.search(r" state=(\S+)", status.read_text(encoding="utf-8"))
    return found[1] if found else None


def campaign_files(root: Path, name: str, records: Path) -> list[Path]:
    """Every file to save, in a fixed order."""
    cache, state = root / ".cache" / "devagent", root / "state" / "devagent"
    places = [
        *records.parent.glob("*"),
        cache / "campaigns" / name,
        cache / "llm",
        cache / "logs" / f"cron-{name}.log",
        *(state / "campaigns").glob(f"{name}.*"),
        *(state / "cron").glob(f"{name}.*"),
        state / "ratelimit",
        state / "datasets",
    ]
    files: set[Path] = set()
    for place in places:
        files.update(p for p in ([place] if place.is_file() else place.rglob("*")) if p.is_file())
    if not files:
        raise BackupError("there is nothing to back up")
    return sorted(p for p in files if not p.name.startswith(".env"))


def secrets(env: Path) -> list[bytes]:
    """The values in ``.env`` that look like secrets. They are compared and never printed."""
    if not env.exists():
        return []
    values = []
    for line in env.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        value = value.strip().strip("'\"")
        if re.search(r"KEY|TOKEN|SECRET|PASSWORD", name, re.IGNORECASE) and len(value) >= 12:
            values.append(value.encode())
    return values


def _stamp(files: Sequence[Path]) -> list[tuple[Path, int, int]]:
    return [(p, s.st_size, s.st_mtime_ns) for p in files for s in [p.stat()]]


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _members(archive: Path) -> Iterator[tuple[str, bytes]]:
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            handle = tar.extractfile(member)
            if handle is not None:
                yield member.name, handle.read()


def back_up(
    root: Path, name: str, records: Path, out: Path, *, now: Optional[datetime] = None
) -> dict[str, object]:
    """Write ``<out>/<name>-<IST date and time>.tar.gz`` and check it against the sources."""
    status = root / "state" / "devagent" / "campaigns" / f"{name}.status"
    state = state_of(status)
    if state not in AT_REST:
        raise BackupError(f"an attempt may be running: the status is {state}")
    if out.resolve().is_relative_to(root.resolve()):
        raise BackupError("the archive must be outside the checkout")
    files = campaign_files(root, name, records)
    before = _stamp(files)
    stamp = (now or datetime.now(IST)).astimezone(IST)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}-{stamp:%Y-%m-%d-%H%M}.tar.gz"
    if target.exists():
        raise BackupError(f"{target} exists")
    partial = target.with_name(target.name + ".partial")
    try:
        with tarfile.open(partial, "w:gz", compresslevel=6) as tar:
            for path in files:
                tar.add(path, arcname=str(path.relative_to(root)), recursive=False)
        if state_of(status) != state or _stamp(campaign_files(root, name, records)) != before:
            raise BackupError("the campaign's files changed while they were copied; try again")
        # Read it all back: it opens, holds every file, byte for byte, and no key.
        known, shapes, seen = secrets(root / ".env"), Counter[str](), {}
        for member, data in _members(partial):
            seen[member] = hashlib.sha256(data).hexdigest()
            if any(value in data for value in known):
                raise BackupError("a value from .env is in the files; no archive was kept")
            shapes.update({k: len(v.findall(data)) for k, v in SHAPES.items()})
        if seen != {str(p.relative_to(root)): _hash(p) for p in files}:
            raise BackupError("the archive differs from the files")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return {
        "archive": str(target), "bytes": target.stat().st_size, "sha256": _hash(target),
        "files": len(files), "source_bytes": sum(size for _, size, _ in before), "state": state,
        "env_values_checked": len(known), "key_shapes": {k: n for k, n in shapes.items() if n},
    }  # fmt: skip


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--name", required=True, help="the campaign's name")
    parser.add_argument("--records", required=True, type=Path, help="relative to the checkout")
    parser.add_argument("--out", required=True, type=Path, help="a directory outside the checkout")
    args = parser.parse_args(argv)
    root = args.checkout.expanduser().resolve()
    try:
        result = back_up(root, args.name, root / args.records, args.out.expanduser())
    except (BackupError, OSError, tarfile.TarError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
