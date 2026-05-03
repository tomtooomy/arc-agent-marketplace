"""Tests for the JSON extraction helpers used by Client + Reviewer agents.

These helpers are critical because LLM output formatting is unreliable: models
often wrap JSON in code fences or add a little prose. The parsers must recover.
"""
from __future__ import annotations

import pytest

from agents.client_agent import _parse_json as client_parse
from agents.reviewer_agent import _parse_json as reviewer_parse


@pytest.mark.parametrize("parser", [client_parse, reviewer_parse])
class TestJsonParsers:
    def test_plain_json(self, parser) -> None:
        assert parser('{"a": 1, "b": "x"}') == {"a": 1, "b": "x"}

    def test_json_with_code_fence(self, parser) -> None:
        raw = '```json\n{"a": 1}\n```'
        assert parser(raw) == {"a": 1}

    def test_json_with_unlabeled_fence(self, parser) -> None:
        raw = "```\n{\"a\": 1}\n```"
        assert parser(raw) == {"a": 1}

    def test_json_with_surrounding_prose(self, parser) -> None:
        raw = 'Sure, here you go:\n{"a": 1, "b": 2}\nHope that helps.'
        assert parser(raw) == {"a": 1, "b": 2}

    def test_invalid_json_raises(self, parser) -> None:
        with pytest.raises(Exception):
            parser("this is not json at all")
