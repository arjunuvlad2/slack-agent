"""Entry point: python -m slack_jenkins_agent [--cli]

Boots config, jenkins client, safety, audit. Then runs either Slack mode
(default) or CLI mode (--cli).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

from dotenv import load_dotenv

from .agent import Agent
from .audit import AuditLogger
from .config import load_config
from .jenkins_client import get_client
from .safety import SafetyController


def main() -> int:
    load_dotenv()  # pulls .env into os.environ if present
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s  %(levelname)-7s  %(name)s  %(message)s",
    )
    log = logging.getLogger("slack-jenkins-agent")

    parser = argparse.ArgumentParser(prog="slack-jenkins-agent")
    parser.add_argument("--cli", action="store_true",
                        help="Run in CLI mode (no Slack). For local dev.")
    parser.add_argument("--config", default=None,
                        help="Path to config.yaml. Defaults to SJA_CONFIG env or config/config.yaml.")
    args = parser.parse_args()

    # Boot
    try:
        config = load_config(args.config)
    except (FileNotFoundError, ValueError) as e:
        log.error("Config error: %s", e)
        return 2

    log.info("Loaded %d routes from config", len(config.routes))
    log.info("Channel allow-list: %s", config.allowed_channels or "DISABLED (any channel)")
    log.info("Rate limit: %d triggers/user/hour", config.rate_limit_per_user_per_hour)

    audit = AuditLogger(config.audit_log_path)
    jenkins = get_client()
    safety = SafetyController(config)
    agent = Agent(config=config, jenkins=jenkins, safety=safety, audit=audit)

    audit.log_event("agent_started",
                    routes=len(config.routes),
                    allow_list_size=len(config.allowed_channels))

    # Run
    if args.cli:
        from .cli import run_cli
        try:
            run_cli(agent)
        finally:
            audit.log_event("agent_stopped", mode="cli")
        return 0

    from .slack_adapter import make_slack_app, run_socket_mode
    try:
        app = make_slack_app(agent)
    except RuntimeError as e:
        log.error("Slack init failed: %s", e)
        log.info("Tip: run with --cli to test without Slack.")
        return 3

    try:
        run_socket_mode(app)
    finally:
        audit.log_event("agent_stopped", mode="slack")
    return 0


if __name__ == "__main__":
    sys.exit(main())
