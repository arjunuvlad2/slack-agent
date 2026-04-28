"""CLI adapter — for local dev and testing without Slack.

Run:  python -m slack_jenkins_agent --cli
Type messages at the prompt. Same agent, no Slack required.
"""
from __future__ import annotations

import logging
import sys

from .agent import Agent, AgentRequest

log = logging.getLogger(__name__)


def run_cli(agent: Agent) -> None:
    """Read messages from stdin, route to agent, print replies."""
    print("CLI mode — type a message and press Enter. Ctrl+C / Ctrl+D to exit.")
    print("Examples:")
    print("  > new build for v1.2.3")
    print("  > release-2026-04-15 ready for QA")
    print("  > hotfix-counselor-flag please trigger")
    print("")
    counter = 0
    try:
        while True:
            counter += 1
            try:
                text = input(f"[{counter}] > ").strip()
            except EOFError:
                print("\nBye.")
                return
            if not text:
                continue
            reply = agent.handle(AgentRequest(
                text=text,
                user_id="U_CLI",
                channel_id="cli",
                message_id=f"cli-{counter}",
            ))
            print(reply.text)
            print("")
    except KeyboardInterrupt:
        print("\nBye.")
