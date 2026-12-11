#!/usr/bin/env python3
"""Housekeeping for SWE-rebench sandbox containers.

python scripts/swe_sandbox.py cleanup     # remove leftover devagent=1 containers
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from devagent.swe.sandbox import (  # noqa: E402
    LABEL,
    SandboxError,
    cleanup_containers,
    run_process,
)


def main(argv: Optional[Sequence[str]] = None, *, runner=run_process) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("cleanup", help=f"remove containers labelled {LABEL[0]}={LABEL[1]}")
    parser.parse_args(argv)
    try:
        removed = cleanup_containers(runner=runner)
    except SandboxError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"removed {len(removed)} container(s)" + (f": {' '.join(removed)}" if removed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
