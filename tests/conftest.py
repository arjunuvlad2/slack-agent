"""Shared pytest fixtures for the slack_jenkins_agent tests."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from slack_jenkins_agent.audit import AuditLogger
from slack_jenkins_agent.config import Config, JobRoute
from slack_jenkins_agent.jenkins_client import MockJenkinsClient
from slack_jenkins_agent.safety import SafetyController


@pytest.fixture
def sample_config(tmp_path: Path) -> Config:
    """A minimal config with three routes — covers the common cases."""
    return Config(
        routes=[
            JobRoute(
                name="release",
                pattern=re.compile(r"v\d+\.\d+\.\d+"),
                jenkins_job="release-pipeline",
                description="Semver releases",
            ),
            JobRoute(
                name="hotfix",
                pattern=re.compile(r"hotfix-[a-z0-9-]+"),
                jenkins_job="hotfix-deploy",
                description="Emergency fixes",
            ),
            JobRoute(
                name="dev",
                pattern=re.compile(r"build-[a-f0-9]{7,40}"),
                jenkins_job="dev-build",
                description="Per-commit builds",
            ),
        ],
        allowed_channels={"C_TEST"},
        rate_limit_per_user_per_hour=5,
        require_explicit_confirmation=False,
        audit_log_path=tmp_path / "audit.log",
    )


@pytest.fixture
def mock_jenkins() -> MockJenkinsClient:
    return MockJenkinsClient()


@pytest.fixture
def safety(sample_config: Config) -> SafetyController:
    return SafetyController(sample_config)


@pytest.fixture
def audit(tmp_path: Path) -> AuditLogger:
    return AuditLogger(tmp_path / "audit.log")
