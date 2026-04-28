"""
=============================================================================
tag_extractor.py  —  PULL A BUILD TAG OUT OF A MESSAGE
=============================================================================

Goal: given a free-form message like "deploy v1.2.3 please", return "v1.2.3".

Strategy: TWO-LAYER extraction.
    Layer 1 — REGEX: pure pattern matching. Microseconds. Deterministic.
                     Catches the obvious cases (probably 95% of messages).
    Layer 2 — LLM:   if regex misses, ask Claude. Slower (~500ms), costs
                     money (~$0.0001/call with Haiku). Catches messy phrasings.

We NEVER trust the LLM blindly. Anything it returns must still pass our
regex shape check. So the worst case is: LLM returns garbage, we throw
it out, fall back to regex, return None.

Why two layers? Pure regex misses messages like "could you push the
2026-04-15 nightly?" (no 'release-' prefix). Pure LLM is slow and costs
money on every message. Combining them gets the best of both.
"""
from __future__ import annotations

import logging
import os
import re

# Module logger. Use log.info / log.warning / log.error throughout.
log = logging.getLogger(__name__)

# =============================================================================
# THE REGEX — single source of truth for what "a tag" looks like
# =============================================================================
#
# This pattern is the contract. The LLM's output must match this regex too.
# If the LLM returns something that doesn't match, we discard it.
#
# `\b` = word boundary (so "v1.2.3" doesn't match inside "averagev1.2.30")
# `(?:...)` = non-capturing group (alternatives, but we don't want a sub-match)
#
# Each alternative inside the group is a tag shape:
#
#   v?\d+\.\d+\.\d+(?:[-+][a-zA-Z0-9.]+)?
#   ^^                                 ^^
#   |                                  optional pre-release suffix
#   optional 'v' prefix
#   matches: 1.2.3, v1.2.3, v1.2.3-rc1, 1.2.3+build.5
#
#   release-\d{4}-\d{2}-\d{2}
#   matches: release-2026-04-15
#
#   build-[a-f0-9]{7,40}
#   matches: build-a4f2c9e (git SHA, 7-40 hex chars)
#
#   hotfix-[a-z0-9-]+
#   matches: hotfix-counselor-flag
#
# When you add a new tag shape, add an alternative HERE. Don't sprinkle
# regex matching elsewhere in the codebase.
TAG_REGEX = re.compile(
    r"\b(?:"
    r"v?\d+\.\d+\.\d+(?:[-+][a-zA-Z0-9.]+)?"   # semver: v1.2.3, 1.2.3-rc1
    r"|release-\d{4}-\d{2}-\d{2}"               # date-stamp: release-2026-04-15
    r"|build-[a-f0-9]{7,40}"                    # SHA: build-a4f2c9e
    r"|hotfix-[a-z0-9-]+"                       # named hotfix: hotfix-x
    r")\b"
)


# =============================================================================
# LAYER 1 — REGEX EXTRACTION (fast path)
# =============================================================================

def extract_with_regex(text: str) -> str | None:
    """Pure regex match. No I/O, no LLM call.

    Returns:
        The first matching tag substring, or None.

    This is the fast path — the entire function runs in microseconds.
    For the vast majority of normal messages, this is the only function
    that gets called.
    """
    # `re.search` finds the first match anywhere in the string (vs
    # `re.match` which only matches at the start). We want first-anywhere
    # because tags appear mid-sentence: "deploy v1.2.3 to staging".
    m = TAG_REGEX.search(text)

    # If `search` found a match, `m` is a Match object. `.group(0)` is the
    # entire matched substring. If no match, `m` is None.
    return m.group(0) if m else None


# =============================================================================
# LAYER 2 — LLM EXTRACTION (slow path, fallback)
# =============================================================================

def extract_with_llm(text: str, fallback_regex: bool = True) -> str | None:
    """Use Claude to parse messy phrasings.

    Args:
        text: the raw message
        fallback_regex: if True (default), fall back to regex extraction
            when the LLM returns something not matching our regex shape.
            Set False for tests that specifically want to test the LLM path.

    Returns:
        A tag string, or None if no tag found.

    This is called only when extract_with_regex returned None. The LLM is
    asked to return EITHER the tag itself OR the literal string "NONE".
    Any other output is treated as a sanity check failure.
    """
    # Try to import the Anthropic SDK. If it's not installed, we can't
    # use the LLM — degrade gracefully to regex-only.
    try:
        import anthropic
    except ImportError:
        log.warning("anthropic SDK not installed — using regex only")
        return extract_with_regex(text)

    # Check that we have an API key. If not, same fallback.
    # (The SDK reads ANTHROPIC_API_KEY from env automatically.)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log.warning("ANTHROPIC_API_KEY not set — using regex only")
        return extract_with_regex(text)

    # Construct the client. Anthropic() with no args reads ANTHROPIC_API_KEY
    # from env automatically.
    client = anthropic.Anthropic()

    # Make the API call. Three things to notice:
    #
    # 1. We use claude-haiku-4-5 — the smallest, cheapest, fastest Claude
    #    model. Tag extraction is a parsing task; we don't need a big model.
    #
    # 2. max_tokens=64 caps the response length. Even if the model misbehaves,
    #    we won't get a 1000-token essay back.
    #
    # 3. The system prompt is RIGOROUSLY restrictive. "Return ONLY the tag,
    #    nothing else." This is intentional — we want to discourage prose
    #    and make sanity-checking the response trivial.
    response = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=64,
        system=(
            "You extract a single build tag from chat messages. "
            "Tags look like: v1.2.3, 1.2.3-rc1, release-2026-04-15, "
            "build-a4f2c9e, or hotfix-<slug>. "
            "Return ONLY the tag, nothing else. "
            "If the message contains no recognizable tag, return NONE. "
            "Never explain. Never apologize. One token."
        ),
        messages=[{"role": "user", "content": text}],
    )

    # `response.content` is a list of content blocks. For text responses
    # with no tool use, it's just one block of type 'text'. We grab the
    # text and strip whitespace (the model sometimes adds trailing newlines).
    raw = response.content[0].text.strip()

    # The model might return "NONE" (the literal string we asked for) or
    # an empty string. Either means: no tag found.
    if raw.upper() in ("NONE", ""):
        return None

    # SANITY CHECK. The model said it found a tag — but does the result
    # actually LOOK like a tag? `fullmatch` requires the ENTIRE string to
    # match the regex (not just a substring).
    #
    # If the model returned, say, "the tag is v1.2.3", `fullmatch` returns
    # None because the whole string isn't a tag (it has "the tag is " in front).
    # We treat this as a failed extraction.
    if not TAG_REGEX.fullmatch(raw):
        log.warning("LLM returned non-tag-shaped output: %r", raw)
        # Optional: try the regex once more in case the input had a tag
        # the model missed (unlikely, but cheap to try).
        return extract_with_regex(text) if fallback_regex else None

    # Sanity check passed. The LLM's output is a real tag.
    return raw


# =============================================================================
# THE PUBLIC ENTRY POINT
# =============================================================================

def extract(text: str, *, prefer_llm: bool = False) -> str | None:
    """Extract a tag from `text`. The default fast-path-with-fallback strategy.

    Args:
        text: the message to parse
        prefer_llm: if True, skip the regex layer and go straight to LLM.
            Useful for tests; rarely useful in production. Defaults to False
            because regex is ~10000x cheaper.

    Returns:
        A tag string, or None if no tag found by any layer.

    Most callers should just call extract(text). prefer_llm=True is for
    when you specifically want to test the LLM path.
    """
    # If we're forcing LLM mode (test scenario), skip the regex.
    if prefer_llm:
        return extract_with_llm(text)

    # Normal path: try regex first.
    tag = extract_with_regex(text)

    # If regex got it, we're done — fast path completed in microseconds.
    if tag is not None:
        return tag

    # Regex missed. Try the LLM. Log it so we can see in production logs
    # which messages are taking the slow path (useful for tuning the regex).
    log.info("Regex missed; trying LLM extraction for: %r", text[:80])
    return extract_with_llm(text)
