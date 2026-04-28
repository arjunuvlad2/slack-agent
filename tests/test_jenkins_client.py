"""Jenkins client tests — mock client only. Real client tested in integration."""
from __future__ import annotations

from slack_jenkins_agent.jenkins_client import MockJenkinsClient


class TestMockJenkinsClient:
    def test_returns_ok_on_trigger(self) -> None:
        client = MockJenkinsClient()
        result = client.trigger("release-pipeline", "v1.2.3", "U_ARJUN")
        assert result.ok
        assert result.job == "release-pipeline"
        assert result.tag == "v1.2.3"
        assert result.requested_by == "U_ARJUN"
        assert "MOCK" in result.message

    def test_records_calls(self) -> None:
        client = MockJenkinsClient()
        client.trigger("release-pipeline", "v1.2.3", "U_A")
        client.trigger("hotfix-deploy", "hotfix-x", "U_B")
        assert len(client.calls) == 2
        assert client.calls[0].tag == "v1.2.3"
        assert client.calls[1].tag == "hotfix-x"

    def test_queue_url_is_returned(self) -> None:
        client = MockJenkinsClient()
        result = client.trigger("release-pipeline", "v1.2.3", "U_A")
        assert "v1.2.3" in result.queue_url
