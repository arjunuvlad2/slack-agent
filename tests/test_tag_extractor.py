"""Tag extraction tests — regex path only (no LLM calls)."""
from __future__ import annotations

import pytest

from slack_jenkins_agent.tag_extractor import extract_with_regex


class TestRegexExtraction:
    """The fast path — most messages should hit this."""

    @pytest.mark.parametrize("text,expected", [
        # Plain semver
        ("New build for v1.2.3", "v1.2.3"),
        ("releasing 1.2.3 today", "1.2.3"),
        ("v10.20.30 ready", "v10.20.30"),
        # Pre-release
        ("v1.2.3-rc1 is up", "v1.2.3-rc1"),
        ("1.0.0-alpha.5 ready", "1.0.0-alpha.5"),
        # Date-stamped
        ("release-2026-04-15 ready for QA", "release-2026-04-15"),
        # Build SHAs
        ("build-a4f2c9e tested", "build-a4f2c9e"),
        ("build-abc1234567890abcdef pushed", "build-abc1234567890abcdef"),
        # Hotfix
        ("hotfix-counselor-flag please trigger", "hotfix-counselor-flag"),
        # Tag at start, end, middle
        ("v1.2.3", "v1.2.3"),
        ("end with v1.2.3", "v1.2.3"),
    ])
    def test_extracts_valid_tags(self, text: str, expected: str) -> None:
        assert extract_with_regex(text) == expected

    @pytest.mark.parametrize("text", [
        "no tag here",
        "what's the deploy schedule?",
        "1.2",          # not full semver
        "build-abc",    # too short for SHA
        "release-something",  # not the date-stamp shape
        "",
    ])
    def test_returns_none_when_no_match(self, text: str) -> None:
        assert extract_with_regex(text) is None

    def test_first_tag_wins(self) -> None:
        """When two tags appear, take the first."""
        assert extract_with_regex("compare v1.2.3 with v2.0.0") == "v1.2.3"
