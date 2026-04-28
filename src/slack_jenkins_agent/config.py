"""Configuration loader.

Reads YAML config files for tag-pattern routing and channel allow-lists.
Validates at startup so a malformed config kills the agent before it accepts
any traffic.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class JobRoute:
    """One row of the routing table: a tag pattern -> a Jenkins job."""
    name: str                    # human label, e.g. "release-pipeline"
    pattern: re.Pattern          # compiled regex for the tag
    jenkins_job: str             # Jenkins job name to trigger
    description: str = ""

    def matches(self, tag: str) -> bool:
        return bool(self.pattern.fullmatch(tag))


@dataclass(frozen=True)
class Config:
    """Resolved agent configuration."""
    routes: list[JobRoute] = field(default_factory=list)
    allowed_channels: set[str] = field(default_factory=set)
    rate_limit_per_user_per_hour: int = 10
    require_explicit_confirmation: bool = False
    audit_log_path: Path = field(default_factory=lambda: Path("audit.log"))

    def find_route(self, tag: str) -> JobRoute | None:
        """Return the first route whose pattern matches the tag."""
        for route in self.routes:
            if route.matches(tag):
                return route
        return None


def load_config(path: str | Path | None = None) -> Config:
    """Load YAML config. If path is None, look at SJA_CONFIG env var,
    then ./config/config.yaml."""
    if path is None:
        path = os.environ.get("SJA_CONFIG", "config/config.yaml")
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {path}. Copy config/config.example.yaml.")

    with path.open() as f:
        raw = yaml.safe_load(f)

    routes = []
    for r in raw.get("routes", []):
        try:
            pattern = re.compile(r["pattern"])
        except re.error as e:
            raise ValueError(f"Invalid regex in route '{r.get('name','?')}': {e}")
        routes.append(JobRoute(
            name=r["name"],
            pattern=pattern,
            jenkins_job=r["jenkins_job"],
            description=r.get("description", ""),
        ))
    if not routes:
        raise ValueError("Config has no routes — agent has nothing to do.")

    return Config(
        routes=routes,
        allowed_channels=set(raw.get("allowed_channels", [])),
        rate_limit_per_user_per_hour=int(raw.get("rate_limit_per_user_per_hour", 10)),
        require_explicit_confirmation=bool(raw.get("require_explicit_confirmation", False)),
        audit_log_path=Path(raw.get("audit_log_path", "audit.log")),
    )
