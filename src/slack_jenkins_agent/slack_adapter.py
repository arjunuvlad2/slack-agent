"""Slack adapter — turns Slack events / slash commands into AgentRequests.

Knows about Slack-Bolt. Adapts to the Agent. Doesn't know about Jenkins
or routing — that's the agent's job.
"""
from __future__ import annotations

import logging
import os

from .agent import Agent, AgentRequest

log = logging.getLogger(__name__)


def make_slack_app(agent: Agent):
    """Build a slack-bolt App wired to the agent.

    Returns the App; caller starts it (socket mode, http mode, etc.).
    """
    try:
        from slack_bolt import App
    except ImportError as e:
        raise RuntimeError(
            "slack-bolt not installed. Run: pip install -r requirements.txt"
        ) from e

    if "SLACK_BOT_TOKEN" not in os.environ:
        raise RuntimeError("SLACK_BOT_TOKEN env var not set.")

    app = App(token=os.environ["SLACK_BOT_TOKEN"])

    @app.event("message")
    def on_message(event, say):
        # Skip bot messages, edits, deletes, etc.
        if event.get("subtype"):
            return
        text = event.get("text", "")
        user_id = event.get("user", "?")
        channel_id = event.get("channel", "?")
        message_id = event.get("ts", "?")  # Slack timestamp = unique ID
        log.info("on_message channel=%s user=%s ts=%s", channel_id, user_id, message_id)

        reply = agent.handle(AgentRequest(
            text=text, user_id=user_id, channel_id=channel_id, message_id=message_id,
        ))
        # Only reply if the agent actually did something. Avoids "no tag" spam.
        if reply.tag is not None:
            say(reply.text)

    @app.command("/run-build")
    def on_run_build(ack, command, respond):
        ack()  # acknowledge within 3s — Slack requirement
        text = command.get("text", "").strip()
        user_id = command.get("user_id", "?")
        channel_id = command.get("channel_id", "?")
        message_id = f"slash-{command.get('trigger_id','?')}"
        log.info("on_run_build channel=%s user=%s text=%s", channel_id, user_id, text)

        if not text:
            respond("Usage: `/run-build <tag>`  e.g. `/run-build v1.2.3`")
            return

        reply = agent.handle(AgentRequest(
            text=text, user_id=user_id, channel_id=channel_id, message_id=message_id,
        ))
        respond(reply.text)

    return app


def run_socket_mode(app) -> None:
    """Run the app in Slack Socket Mode (no public webhook needed)."""
    try:
        from slack_bolt.adapter.socket_mode import SocketModeHandler
    except ImportError as e:
        raise RuntimeError("slack-bolt[socket] not installed.") from e
    if "SLACK_APP_TOKEN" not in os.environ:
        raise RuntimeError("SLACK_APP_TOKEN env var not set (socket mode requires it).")
    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    log.info("Slack listener up (socket mode). Press Ctrl+C to stop.")
    handler.start()
