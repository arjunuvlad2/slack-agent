"""Jenkins client — real and mock implementations.

Production deployments pass JENKINS_BASE_URL + credentials and get the real
client. Local dev / tests get the mock. Same interface; swap via env.
"""
from __future__ import annotations

import logging
import os
import urllib.parse
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import httpx

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TriggerResult:
    """Result of a Jenkins job trigger."""
    ok: bool
    job: str
    tag: str
    queued_at: str           # ISO timestamp
    queue_url: str           # for the requester to follow
    requested_by: str
    message: str = ""


class JenkinsClient(Protocol):
    """Anything callable that triggers a build is a JenkinsClient."""
    def trigger(self, job: str, tag: str, requested_by: str) -> TriggerResult: ...


class MockJenkinsClient:
    """In-memory fake. Used for local dev and tests.

    Records every call so tests can assert against it. Never makes a network
    call — safe to instantiate anywhere.
    """
    def __init__(self) -> None:
        self.calls: list[TriggerResult] = []

    def trigger(self, job: str, tag: str, requested_by: str) -> TriggerResult:
        result = TriggerResult(
            ok=True,
            job=job,
            tag=tag,
            queued_at=datetime.utcnow().isoformat() + "Z",
            queue_url=f"https://jenkins.example.com/job/{job}/queue?tag={tag}",
            requested_by=requested_by,
            message="(MOCK) Build queued.",
        )
        self.calls.append(result)
        log.info("[MOCK] Triggered job=%s tag=%s by=%s", job, tag, requested_by)
        return result


class RealJenkinsClient:
    """Live Jenkins client. Triggers via the buildWithParameters endpoint.

    Required env vars:
        JENKINS_BASE_URL   e.g. https://jenkins.your-company.internal
        JENKINS_USER       service account username
        JENKINS_TOKEN      API token (NOT a password)

    The Jenkins user must have job-level Build permission ONLY — not Configure,
    not Delete. Set up the role in Jenkins's RBAC plugin before deploying.
    """
    def __init__(self, base_url: str, user: str, token: str, *, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth = (user, token)
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "RealJenkinsClient":
        return cls(
            base_url=os.environ["JENKINS_BASE_URL"],
            user=os.environ["JENKINS_USER"],
            token=os.environ["JENKINS_TOKEN"],
        )

    def trigger(self, job: str, tag: str, requested_by: str) -> TriggerResult:
        # buildWithParameters returns 201 on queue
        url = f"{self.base_url}/job/{urllib.parse.quote(job)}/buildWithParameters"
        params = {"TAG": tag, "REQUESTED_BY": requested_by}
        headers = {"User-Agent": "slack-jenkins-agent/0.1"}
        try:
            response = httpx.post(
                url, params=params, auth=self.auth, headers=headers, timeout=self.timeout
            )
        except httpx.RequestError as e:
            log.error("Jenkins request failed: %s", e)
            return TriggerResult(
                ok=False, job=job, tag=tag,
                queued_at=datetime.utcnow().isoformat() + "Z",
                queue_url="", requested_by=requested_by,
                message=f"Network error: {e}",
            )

        if response.status_code != 201:
            log.error("Jenkins returned %d: %s", response.status_code, response.text[:200])
            return TriggerResult(
                ok=False, job=job, tag=tag,
                queued_at=datetime.utcnow().isoformat() + "Z",
                queue_url="", requested_by=requested_by,
                message=f"Jenkins {response.status_code}: {response.text[:120]}",
            )

        # On success Jenkins returns Location: header to the queue item
        queue_url = response.headers.get("Location", "")
        return TriggerResult(
            ok=True, job=job, tag=tag,
            queued_at=datetime.utcnow().isoformat() + "Z",
            queue_url=queue_url, requested_by=requested_by,
            message="Build queued.",
        )


def get_client() -> JenkinsClient:
    """Factory: pick real or mock based on env."""
    if os.environ.get("JENKINS_BASE_URL"):
        log.info("Using REAL Jenkins client at %s", os.environ["JENKINS_BASE_URL"])
        return RealJenkinsClient.from_env()
    log.info("Using MOCK Jenkins client (no JENKINS_BASE_URL set)")
    return MockJenkinsClient()
