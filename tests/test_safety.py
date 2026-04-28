"""Safety controller tests — channel allow-list, rate limit, idempotency."""
from __future__ import annotations

import pytest

from slack_jenkins_agent.config import Config
from slack_jenkins_agent.safety import SafetyController


class TestChannelAllowList:
    def test_allows_listed_channel(self, safety: SafetyController) -> None:
        decision = safety.check(user_id="U1", channel_id="C_TEST", message_id="m1")
        assert decision.allow

    def test_rejects_unlisted_channel(self, safety: SafetyController) -> None:
        decision = safety.check(user_id="U1", channel_id="C_RANDOM", message_id="m1")
        assert not decision.allow
        assert "allow-list" in decision.reason

    def test_no_allow_list_means_any_channel(self, sample_config: Config) -> None:
        cfg = Config(
            routes=sample_config.routes,
            allowed_channels=set(),  # disabled
            rate_limit_per_user_per_hour=10,
            audit_log_path=sample_config.audit_log_path,
        )
        sc = SafetyController(cfg)
        decision = sc.check(user_id="U1", channel_id="C_RANDOM", message_id="m1")
        assert decision.allow


class TestIdempotency:
    def test_first_message_is_allowed(self, safety: SafetyController) -> None:
        decision = safety.check(user_id="U1", channel_id="C_TEST", message_id="m1")
        assert decision.allow

    def test_duplicate_message_rejected_after_processing(self, safety: SafetyController) -> None:
        safety.check(user_id="U1", channel_id="C_TEST", message_id="m1")
        safety.mark_processed("m1")
        decision = safety.check(user_id="U1", channel_id="C_TEST", message_id="m1")
        assert not decision.allow
        assert "duplicate" in decision.reason

    def test_failed_processing_does_not_block_retry(self, safety: SafetyController) -> None:
        # Don't call mark_processed — simulate a failure mid-flow
        safety.check(user_id="U1", channel_id="C_TEST", message_id="m1")
        decision = safety.check(user_id="U1", channel_id="C_TEST", message_id="m1")
        assert decision.allow  # retry is OK


class TestRateLimit:
    def test_within_limit_is_allowed(self, safety: SafetyController) -> None:
        for i in range(4):  # config sets limit to 5
            decision = safety.check(user_id="U1", channel_id="C_TEST", message_id=f"m{i}")
            assert decision.allow
            safety.record_trigger("U1")
            safety.mark_processed(f"m{i}")

    def test_over_limit_is_rejected(self, safety: SafetyController) -> None:
        for i in range(5):
            safety.record_trigger("U1")
        decision = safety.check(user_id="U1", channel_id="C_TEST", message_id="m_over")
        assert not decision.allow
        assert "rate limit" in decision.reason

    def test_per_user_isolation(self, safety: SafetyController) -> None:
        for _ in range(5):
            safety.record_trigger("U1")
        # U2 should still be allowed
        decision = safety.check(user_id="U2", channel_id="C_TEST", message_id="m_other")
        assert decision.allow
