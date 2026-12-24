"""Splitting JSON-lines text."""

from __future__ import annotations

__all__ = ["json_lines"]


def json_lines(text: str) -> list[str]:
    """The non-blank lines of JSON-lines text, split on ``\\n`` only.

    ``str.splitlines`` also breaks on U+0085, U+2028 and U+2029, which JSON
    leaves unescaped inside a string, so one record would be cut in two.
    """
    return [line for line in text.split("\n") if line.strip()]
