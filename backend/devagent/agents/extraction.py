"""Deterministic extraction of code from a model completion.

The output contract is established by the prompt: an agent asks for exactly one
fenced code block and no prose. Models comply most of the time, not all of the
time, so extraction must be deterministic about the ways they deviate rather
than "best effort".

Two properties matter for the study:

* **Determinism.** The same completion always yields the same code and the same
  reported strategy. Nothing here samples, guesses, or repairs syntax.
* **Honesty.** Every result reports *how* it was obtained
  (:class:`ExtractionStrategy`). A completion that violated the output contract
  is recorded as such rather than being quietly cleaned up, because the rate at
  which a prompt is disobeyed is itself an experimental observation.

Extraction never invents code. When nothing usable is present the result is
empty and ``strategy`` is :attr:`ExtractionStrategy.NONE`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

__all__ = [
    "ExtractionStrategy",
    "CodeBlock",
    "ExtractedCode",
    "extract_code_blocks",
    "extract_code",
    "normalise_language",
    "LANGUAGE_ALIASES",
]


class ExtractionStrategy(str, Enum):
    """How the returned code was located. Recorded on every agent response."""

    #: One fenced block, and it was the entire completion. The contract was met.
    SINGLE_FENCE = "single_fence"
    #: A fenced block tagged with the requested language was selected.
    LANGUAGE_MATCH = "language_match"
    #: Several blocks, none tagged with the requested language; the largest won.
    LARGEST_FENCE = "largest_fence"
    #: A fence was opened and never closed -- the completion was cut short.
    UNTERMINATED_FENCE = "unterminated_fence"
    #: No fence at all; the whole completion was taken as code.
    UNFENCED = "unfenced"
    #: Nothing usable was found.
    NONE = "none"


#: Tags models use for the same language. Normalised so the language recorded on
#: a response is comparable across runs.
LANGUAGE_ALIASES: dict[str, str] = {
    "py": "python",
    "python3": "python",
    "js": "javascript",
    "node": "javascript",
    "ts": "typescript",
    "sh": "bash",
    "shell": "bash",
    "zsh": "bash",
    "yml": "yaml",
    "c++": "cpp",
    "cxx": "cpp",
    "c#": "csharp",
    "cs": "csharp",
    "rs": "rust",
    "rb": "ruby",
    "kt": "kotlin",
    "golang": "go",
}

#: Fence tags that mark prose or output rather than a candidate solution.
_NON_CODE_TAGS = frozenset({"text", "txt", "output", "console", "plaintext", "markdown", "md"})

#: ``` or ~~~ opening a block, capturing the (optional) language tag.
_FENCE_OPEN = re.compile(r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})[ \t]*(?P<lang>[^\s`~]*)[ \t]*$")

#: Heuristic signals that an unfenced completion is actually code. Deliberately
#: conservative: a false positive here would record prose as a solution.
_CODE_SIGNALS = (
    re.compile(r"^\s*(?:def|class|import|from|async def)\s", re.MULTILINE),
    re.compile(r"^\s*(?:function|const|let|var|export|package|fn|public|private)\s", re.MULTILINE),
    re.compile(r"^\s*#include\s"),
    re.compile(r"[{};]\s*$", re.MULTILINE),
    re.compile(r"^\s{4,}\S", re.MULTILINE),
)


def normalise_language(tag: Optional[str]) -> Optional[str]:
    """Map a fence tag onto a canonical language name."""
    if not tag:
        return None
    cleaned = tag.strip().lower()
    if not cleaned:
        return None
    return LANGUAGE_ALIASES.get(cleaned, cleaned)


@dataclass(frozen=True)
class CodeBlock:
    """One fenced block found in a completion."""

    code: str
    language: Optional[str] = None
    terminated: bool = True

    @property
    def line_count(self) -> int:
        return len(self.code.splitlines())


@dataclass(frozen=True)
class ExtractedCode:
    """The outcome of extraction, including how it was reached."""

    code: Optional[str]
    language: Optional[str]
    strategy: ExtractionStrategy
    block_count: int = 0
    #: True when the completion did not match the requested output contract
    #: (exactly one fenced block and nothing else).
    contract_violation: bool = False
    notes: tuple[str, ...] = field(default=())

    @property
    def found(self) -> bool:
        return bool(self.code)


def _dedent_to(indent: str, line: str) -> str:
    """Strip the fence's own indentation from a body line, if present."""
    if indent and line.startswith(indent):
        return line[len(indent) :]
    return line


def extract_code_blocks(text: str) -> list[CodeBlock]:
    """Return every fenced block in ``text``, in order.

    Handles backtick and tilde fences, optional language tags, indented fences,
    and a final fence the model never closed. Fences longer than three
    characters are respected, so a block that itself contains a triple fence is
    not split at the inner one.
    """
    if not text:
        return []

    blocks: list[CodeBlock] = []
    lines = text.splitlines()
    index = 0
    total = len(lines)

    while index < total:
        opening = _FENCE_OPEN.match(lines[index])
        if opening is None:
            index += 1
            continue

        indent = opening.group("indent")
        marker = opening.group("fence")
        language = normalise_language(opening.group("lang"))
        body: list[str] = []
        index += 1
        terminated = False

        while index < total:
            candidate = lines[index].strip()
            # A closing fence is the same character, at least as long, bare.
            if (
                candidate.startswith(marker[0] * len(marker))
                and set(candidate) == {marker[0]}
            ):
                terminated = True
                index += 1
                break
            body.append(_dedent_to(indent, lines[index]))
            index += 1

        code = "\n".join(body).strip("\n")
        if code.strip():
            blocks.append(CodeBlock(code=code, language=language, terminated=terminated))

    return blocks


def _looks_like_code(text: str) -> bool:
    """Conservative test for whether unfenced text is a candidate solution."""
    stripped = text.strip()
    if not stripped:
        return False
    return any(pattern.search(stripped) for pattern in _CODE_SIGNALS)


def extract_code(
    text: str, *, preferred_language: Optional[str] = None
) -> ExtractedCode:
    """Extract the candidate solution from a completion.

    Selection order, applied deterministically:

    1. Exactly one fenced block that is the whole completion -- the contract.
    2. A block tagged with ``preferred_language``; the first such block wins.
    3. The largest remaining block by line count; ties break toward the first.
    4. An unterminated trailing fence, when it is all that is present.
    5. The whole completion, when it is unfenced but looks like code.
    6. Nothing.

    Args:
        text: The raw model completion.
        preferred_language: Language the task asked for, used at step 2.
    """
    if not text or not text.strip():
        return ExtractedCode(
            code=None,
            language=None,
            strategy=ExtractionStrategy.NONE,
            contract_violation=True,
            notes=("empty completion",),
        )

    blocks = extract_code_blocks(text)
    wanted = normalise_language(preferred_language)
    notes: list[str] = []

    if not blocks:
        if _looks_like_code(text):
            return ExtractedCode(
                code=text.strip(),
                language=wanted,
                strategy=ExtractionStrategy.UNFENCED,
                block_count=0,
                contract_violation=True,
                notes=("no fenced block; whole completion taken as code",),
            )
        return ExtractedCode(
            code=None,
            language=None,
            strategy=ExtractionStrategy.NONE,
            block_count=0,
            contract_violation=True,
            notes=("no fenced block and the completion does not look like code",),
        )

    # Prose/output blocks are not candidate solutions, but if they are all we
    # have we would rather return one than claim nothing was produced.
    solution_blocks = [b for b in blocks if (b.language or "") not in _NON_CODE_TAGS]
    if not solution_blocks:
        solution_blocks = blocks
        notes.append("only non-code fence tags were present")

    # 1. The contract: one block, nothing else around it.
    if len(blocks) == 1 and len(solution_blocks) == 1:
        only = solution_blocks[0]
        if only.terminated and _is_whole_completion(text, only):
            return ExtractedCode(
                code=only.code,
                language=only.language or wanted,
                strategy=ExtractionStrategy.SINGLE_FENCE,
                block_count=1,
                contract_violation=False,
                notes=tuple(notes),
            )

    # 4. A single unterminated fence: the completion was cut short.
    if len(solution_blocks) == 1 and not solution_blocks[0].terminated:
        only = solution_blocks[0]
        return ExtractedCode(
            code=only.code,
            language=only.language or wanted,
            strategy=ExtractionStrategy.UNTERMINATED_FENCE,
            block_count=len(blocks),
            contract_violation=True,
            notes=tuple(notes + ["fence was never closed; output was likely truncated"]),
        )

    # 2. Prefer a block tagged with the requested language.
    if wanted is not None:
        for block in solution_blocks:
            if block.language == wanted:
                return ExtractedCode(
                    code=block.code,
                    language=block.language,
                    strategy=ExtractionStrategy.LANGUAGE_MATCH,
                    block_count=len(blocks),
                    contract_violation=len(blocks) > 1
                    or not _is_whole_completion(text, block),
                    notes=tuple(notes),
                )

    # 3. Largest block wins; ties break toward the first.
    best = max(solution_blocks, key=lambda b: (b.line_count, -solution_blocks.index(b)))
    return ExtractedCode(
        code=best.code,
        language=best.language or wanted,
        strategy=ExtractionStrategy.LARGEST_FENCE
        if len(solution_blocks) > 1
        else ExtractionStrategy.SINGLE_FENCE,
        block_count=len(blocks),
        contract_violation=True,
        notes=tuple(
            notes
            + (
                [f"{len(solution_blocks)} candidate blocks; largest selected"]
                if len(solution_blocks) > 1
                else ["fenced block was surrounded by prose"]
            )
        ),
    )


def _is_whole_completion(text: str, block: CodeBlock) -> bool:
    """True when the completion is the fence and nothing else.

    Used to decide whether the output contract ("one block, no prose") was
    honoured, so that disobedience is measurable rather than invisible.
    """
    stripped = text.strip()
    body_lines = block.code.splitlines()
    if not body_lines:
        return False
    first, last = body_lines[0].strip(), body_lines[-1].strip()
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    if len(lines) < 2:
        return False
    opens = _FENCE_OPEN.match(stripped.splitlines()[0]) is not None
    closes = set(lines[-1]) in ({"`"}, {"~"})
    return opens and closes and first in stripped and last in stripped
