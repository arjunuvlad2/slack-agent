"""
=============================================================================
safety.py  —  THE SECURITY GATEKEEPER
=============================================================================

Every request the agent receives is gated by THREE checks in this file,
in order:

    1. CHANNEL ALLOW-LIST   — is this Slack channel allowed to trigger builds?
    2. IDEMPOTENCY          — have we already seen this message_id?
    3. RATE LIMIT           — has this user triggered too many builds recently?

If ANY check fails, we refuse. The agent never bypasses these checks.

Why is this its own file? Because security logic should be in ONE place,
not scattered. Anyone reading the codebase to understand "what's our
security posture?" can read this single file and know the whole story.

THREAD SAFETY:
    The agent may be called from multiple threads (Slack-bolt creates
    threads for event handlers). All shared state in this class is
    protected by `self._lock`. Read every method assuming it might be
    called concurrently.
"""
from __future__ import annotations

# `defaultdict` lets us write `self._user_history[user_id].append(...)`
# without first checking if the user is in the dict. `deque` is a
# fast double-ended queue — perfect for sliding-window rate limits.
from collections import defaultdict, deque

# `dataclass` for the SafetyDecision return type. `frozen=True` because
# decisions shouldn't be mutated after creation.
from dataclasses import dataclass

# `threading.Lock` — the simplest way to serialize access to shared state.
# We use it sparingly (around critical sections), not for every operation.
import threading

# `time.time()` returns Unix timestamp as float seconds. Used for sliding-
# window rate limits. `time.monotonic()` would be safer against clock
# jumps, but unix-time is more debuggable in audit logs.
import time

from .config import Config


# =============================================================================
# THE DECISION TYPE — what `check()` returns
# =============================================================================

@dataclass(frozen=True)
class SafetyDecision:
    """Outcome of running all safety checks.

    Why a dataclass instead of just returning bool? Because the caller
    needs to know WHY they were refused (to put in the audit log and
    in the user-facing error message). A bool tells you yes/no; this
    tells you yes/no AND the reason.
    """
    allow: bool      # True = pass all checks, False = refuse
    reason: str = ""  # populated only when allow=False


# =============================================================================
# THE CONTROLLER
# =============================================================================

class SafetyController:
    """Enforces the three checks. Thread-safe. In-memory state.

    For multi-process deployments (multiple agent containers behind a
    load balancer), swap `_user_history` for a Redis store. The interface
    stays the same. Keep this in mind if you scale out.
    """

    def __init__(self, config: Config) -> None:
        """Initialize with a Config instance.

        We don't read env vars here — config is already parsed and validated
        by the time we get it. Single source of truth.
        """
        # Store config for later checks (allow-list, rate limit threshold)
        self.config = config

        # Per-user history of trigger timestamps. defaultdict means
        # `self._user_history[new_user_id]` returns an empty deque
        # automatically — no need to check-then-create.
        self._user_history: dict[str, deque[float]] = defaultdict(deque)

        # Set of message_ids we've already processed. Used for idempotency.
        # Slack messages have a 'ts' field that's unique per message; we use
        # that as the message_id. Same ts arriving twice means the same
        # message is being delivered twice (Slack retries on timeout).
        self._seen_message_ids: set[str] = set()

        # The lock protects ALL three pieces of shared state above. We
        # acquire it briefly, do the minimal work, release it. Don't hold
        # the lock while making external calls (Jenkins, LLM) — that
        # serializes all requests behind one slow call.
        self._lock = threading.Lock()

    # =========================================================================
    # MAIN ENTRY POINT — called once per inbound request
    # =========================================================================

    def check(
        self, *, user_id: str, channel_id: str, message_id: str
    ) -> SafetyDecision:
        """Run all three checks. First failure wins.

        Args (all keyword-only — `*` enforces it):
            user_id:     who's making the request
            channel_id:  where it came from (Slack channel ID, etc.)
            message_id:  unique per message (for idempotency)

        Returns:
            SafetyDecision(allow=True) if all checks pass.
            SafetyDecision(allow=False, reason=...) if any check fails.

        Why keyword-only? Because the three string args are easy to mix up
        in positional form. `safety.check("U1", "C2", "m3")` is ambiguous;
        `safety.check(user_id="U1", channel_id="C2", message_id="m3")`
        is self-documenting at the call site.
        """

        # ---------------- CHECK 1: CHANNEL ALLOW-LIST ----------------
        #
        # If the config has an allow-list (set is non-empty), the channel
        # MUST be in it. If the allow-list is empty, we treat it as
        # "any channel allowed" — useful for local dev.
        #
        # We check this FIRST because it's the cheapest. No locks needed
        # (config is read-only after startup).
        if self.config.allowed_channels and channel_id not in self.config.allowed_channels:
            return SafetyDecision(
                allow=False,
                reason=f"channel {channel_id} not in allow-list",
            )

        # ---------------- CHECK 2: IDEMPOTENCY ----------------
        #
        # Has this exact message been processed before? We acquire the
        # lock briefly to check the set. Note: we DON'T add to the set
        # here — that happens in `mark_processed()`, called by the agent
        # AFTER a successful trigger. This intentional split means a
        # mid-flow failure (e.g. Jenkins down) doesn't permanently block
        # the user from retrying.
        with self._lock:
            if message_id in self._seen_message_ids:
                return SafetyDecision(
                    allow=False,
                    reason="duplicate message — already processed",
                )

        # ---------------- CHECK 3: RATE LIMIT ----------------
        #
        # Has this user triggered too many builds in the last hour?
        # We use a sliding window — old triggers expire automatically.
        # The actual logic is in `_exceeds_rate_limit` (extracted for
        # readability).
        if self._exceeds_rate_limit(user_id):
            return SafetyDecision(
                allow=False,
                reason=f"rate limit: {self.config.rate_limit_per_user_per_hour}/hour exceeded",
            )

        # All three checks passed.
        return SafetyDecision(allow=True, reason="")

    # =========================================================================
    # MUTATION HELPERS — called by the agent AFTER a successful trigger
    # =========================================================================

    def mark_processed(self, message_id: str) -> None:
        """Record that we successfully acted on this message_id.

        Called by the agent AFTER Jenkins accepted the trigger. Prevents
        double-processing on retry. (If we marked here in `check()`, a
        later failure would lock the user out of retrying.)
        """
        with self._lock:
            self._seen_message_ids.add(message_id)

    def record_trigger(self, user_id: str) -> None:
        """Record a trigger for rate-limiting.

        Called AFTER `check()` passed AND we attempted Jenkins. We count
        attempts (not successes) — a user can't hammer Jenkins for free
        just because Jenkins is down.
        """
        # Get the current time as a float (seconds since epoch).
        now = time.time()

        with self._lock:
            history = self._user_history[user_id]
            # Append the current trigger.
            history.append(now)
            # Evict triggers older than 1 hour. Important: do this on every
            # write, so the deque doesn't grow unbounded.
            self._evict_old(history, now)

    # =========================================================================
    # PRIVATE HELPERS
    # =========================================================================

    def _exceeds_rate_limit(self, user_id: str) -> bool:
        """Return True if the user has hit the per-hour limit.

        Sliding window: count triggers within the last hour. If we're at
        OR above the threshold, the next trigger should be refused.
        """
        now = time.time()

        with self._lock:
            history = self._user_history[user_id]
            # Evict before counting — without this, we'd count triggers
            # from days ago.
            self._evict_old(history, now)
            # `>=` because we're checking "would the next trigger put us
            # OVER the limit?" If the limit is 10 and we already have 10,
            # adding 1 more = 11 = over.
            return len(history) >= self.config.rate_limit_per_user_per_hour

    @staticmethod
    def _evict_old(
        history: deque[float], now: float, window_seconds: int = 3600
    ) -> None:
        """Remove timestamps older than `window_seconds` (default: 1 hour).

        Static method because it doesn't touch self — pure function on the
        deque. Keeping it static makes it easier to test in isolation.

        deque.popleft() is O(1) — much faster than list.pop(0). That's why
        we use deque, not list, for the history.
        """
        cutoff = now - window_seconds
        # Keep popping from the front while the oldest entry is too old.
        # Once we hit a recent one, stop — everything after it is more recent.
        while history and history[0] < cutoff:
            history.popleft()
