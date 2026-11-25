"""Deterministic code extraction from model completions."""

from __future__ import annotations

import pytest

from devagent.agents.extraction import (
    ExtractionStrategy,
    extract_code,
    extract_code_blocks,
    normalise_language,
)

CLEAN = "```python\ndef f():\n    return 1\n```"


class TestFenceParsing:
    def test_single_backtick_fence(self):
        blocks = extract_code_blocks(CLEAN)

        assert len(blocks) == 1
        assert blocks[0].code == "def f():\n    return 1"
        assert blocks[0].language == "python"
        assert blocks[0].terminated is True

    def test_tilde_fence(self):
        blocks = extract_code_blocks("~~~python\nx = 1\n~~~")

        assert blocks[0].code == "x = 1"
        assert blocks[0].language == "python"

    def test_fence_without_a_language_tag(self):
        blocks = extract_code_blocks("```\nx = 1\n```")

        assert blocks[0].code == "x = 1"
        assert blocks[0].language is None

    def test_multiple_blocks_are_returned_in_order(self):
        text = "```python\nfirst = 1\n```\ntext\n```python\nsecond = 2\n```"

        blocks = extract_code_blocks(text)

        assert [b.code for b in blocks] == ["first = 1", "second = 2"]

    def test_indented_fence_is_dedented(self):
        text = "    ```python\n    x = 1\n    ```"

        assert extract_code_blocks(text)[0].code == "x = 1"

    def test_longer_fence_survives_an_inner_triple_fence(self):
        text = "````markdown\n```python\ninner = 1\n```\n````"

        blocks = extract_code_blocks(text)

        assert len(blocks) == 1
        assert "inner = 1" in blocks[0].code

    def test_unterminated_fence_is_reported(self):
        blocks = extract_code_blocks("```python\nx = 1")

        assert blocks[0].terminated is False
        assert blocks[0].code == "x = 1"

    def test_empty_block_is_dropped(self):
        assert extract_code_blocks("```python\n\n```") == []

    def test_no_fence_yields_no_blocks(self):
        assert extract_code_blocks("just prose") == []

    def test_empty_text_yields_no_blocks(self):
        assert extract_code_blocks("") == []


class TestLanguageNormalisation:
    @pytest.mark.parametrize(
        ("tag", "expected"),
        [
            ("py", "python"),
            ("Python3", "python"),
            ("JS", "javascript"),
            ("ts", "typescript"),
            ("c++", "cpp"),
            ("golang", "go"),
            ("python", "python"),
            ("", None),
            (None, None),
        ],
    )
    def test_aliases_are_canonicalised(self, tag, expected):
        assert normalise_language(tag) == expected

    def test_unknown_tag_passes_through_lowercased(self):
        assert normalise_language("Haskell") == "haskell"


class TestStrategySelection:
    def test_clean_single_block_meets_the_contract(self):
        result = extract_code(CLEAN, preferred_language="python")

        assert result.strategy is ExtractionStrategy.SINGLE_FENCE
        assert result.contract_violation is False
        assert result.code == "def f():\n    return 1"

    def test_prose_around_a_block_is_a_contract_violation(self):
        result = extract_code(f"Sure!\n\n{CLEAN}\n\nHope this helps.", preferred_language="python")

        assert result.code == "def f():\n    return 1"
        assert result.contract_violation is True

    def test_preferred_language_wins_over_position(self):
        text = "```javascript\nlet a = 1;\n```\n```python\nb = 2\n```"

        result = extract_code(text, preferred_language="python")

        assert result.strategy is ExtractionStrategy.LANGUAGE_MATCH
        assert result.code == "b = 2"

    def test_largest_block_wins_without_a_language_match(self):
        text = "```\nshort = 1\n```\n```\nlong = 1\nlong = 2\nlong = 3\n```"

        result = extract_code(text, preferred_language="python")

        assert result.strategy is ExtractionStrategy.LARGEST_FENCE
        assert "long = 3" in result.code

    def test_prose_tagged_blocks_are_not_treated_as_solutions(self):
        text = "```text\nTraceback...\n```\n```python\nfixed = True\n```"

        result = extract_code(text, preferred_language="python")

        assert result.code == "fixed = True"

    def test_only_prose_tagged_blocks_still_returns_something(self):
        result = extract_code("```text\nsome output\n```", preferred_language="python")

        assert result.code == "some output"
        assert "non-code fence tags" in " ".join(result.notes)

    def test_unterminated_fence_is_salvaged_and_flagged(self):
        result = extract_code("```python\ndef f():\n    return 1", preferred_language="python")

        assert result.strategy is ExtractionStrategy.UNTERMINATED_FENCE
        assert result.code == "def f():\n    return 1"
        assert result.contract_violation is True
        assert "truncated" in " ".join(result.notes)

    def test_unfenced_code_is_accepted_and_flagged(self):
        result = extract_code("def f():\n    return 1", preferred_language="python")

        assert result.strategy is ExtractionStrategy.UNFENCED
        assert result.contract_violation is True
        assert result.found is True

    @pytest.mark.parametrize(
        "prose",
        [
            "I am not sure how to solve this problem.",
            "That request is outside what I can help with.",
            "   ",
            "",
        ],
    )
    def test_prose_yields_nothing_rather_than_a_guess(self, prose):
        result = extract_code(prose, preferred_language="python")

        assert result.strategy is ExtractionStrategy.NONE
        assert result.code is None
        assert result.found is False

    def test_language_falls_back_to_the_preferred_one(self):
        result = extract_code("```\nx = 1\n```", preferred_language="python")

        assert result.language == "python"

    def test_block_language_wins_over_the_preferred_one(self):
        result = extract_code("```javascript\nlet a = 1;\n```", preferred_language="python")

        assert result.language == "javascript"


class TestDeterminism:
    @pytest.mark.parametrize(
        "text",
        [
            CLEAN,
            f"prose\n{CLEAN}\nmore prose",
            "```js\na\n```\n```python\nb\n```",
            "```python\nunterminated",
            "def f(): pass",
            "no code here at all",
        ],
    )
    def test_repeated_extraction_is_identical(self, text):
        first = extract_code(text, preferred_language="python")
        second = extract_code(text, preferred_language="python")

        assert first == second

    def test_block_count_is_reported(self):
        text = "```\na\n```\n```\nb\n```\n```\nc\n```"

        assert extract_code(text).block_count == 3

    def test_nothing_is_invented(self):
        """Extraction never synthesises code that was not in the completion."""
        result = extract_code("Here is the answer:", preferred_language="python")

        assert result.code is None
