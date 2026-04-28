"""
=============================================================================
agent.py  —  THE ORCHESTRATION CORE
=============================================================================

This file is the brain of the system. It does NOT know about Slack, HTTP,
Jenkins, or YAML. It knows about ONE thing: given a request, figure out
what to do.

Why so isolated? Because we want to swap Slack with email tomorrow, and
Jenkins with GitHub Actions next month. Keeping the brain channel-agnostic
makes that swap a 50-line change.

The flow this file implements (5 steps):
    1. Extract a build tag from the message text
    2. Look up which Jenkins job that tag should trigger
    3. Run safety checks (allow-list, rate limit, idempotency)
    4. Trigger Jenkins
    5. Audit-log the result

If any step fails, the agent returns a refusal — the user is told why,
and the audit log records what happened. The agent NEVER silently drops
a request.
"""
# `from __future__ import annotations` lets us use modern type-hint syntax
# (like `str | None` instead of `Optional[str]`) on Python 3.10+ without
# needing newer Python. Standard practice in modern Python projects.
from __future__ import annotations

# `dataclass` gives us value-object containers without writing __init__,
# __repr__, __eq__ manually. `frozen=True` makes them immutable — important
# because AgentRequest/Reply travel through threads.
from dataclasses import dataclass

# logging is Python's stdlib logger. We prefer it over `print()` because
# it gives us levels (DEBUG/INFO/WARNING/ERROR) and structured output.
import logging

# We import only the names we need from our own package. The leading dot
# makes these RELATIVE imports — they resolve within `slack_jenkins_agent/`.
from . import tag_extractor                  # functions to pull a tag from text
from .audit import AuditLogger                # writes JSON-line audit log entries
from .config import Config                    # the parsed YAML config
from .jenkins_client import JenkinsClient     # interface (mock or real)
from .safety import SafetyController          # rate-limit / allow-list / idempotency

# Module-level logger. Each module gets its own; allows fine-grained log control.
log = logging.getLogger(__name__)


# =============================================================================
# DATA CONTAINERS — what flows in and out of the agent
# =============================================================================

@dataclass(frozen=True)
class AgentRequest:
    """One inbound request. Built by an adapter (Slack, CLI, HTTP, email).

    The adapter's job is to translate its specific channel's message format
    into this. After this point, the agent doesn't care where the message
    came from.

    Fields:
        text:        the raw user message, e.g. "deploy v1.2.3 please"
        user_id:     a unique-per-channel user identifier (Slack U-ID, email,
                     IP+session — adapter's choice)
        channel_id:  where the request came from (Slack channel, email
                     mailbox, etc.). Used by safety.py for allow-listing.
        message_id:  unique per message. Slack uses the timestamp ('ts').
                     Used by safety.py for idempotency — the same message
                     should never trigger two builds.
    """
    text: str
    user_id: str
    channel_id: str
    message_id: str


@dataclass(frozen=True)
class AgentReply:
    """The agent's response. The adapter renders this for its channel.

    Fields:
        ok:        True if a build was queued, False otherwise.
        text:      Human-readable reply (Slack-flavored markdown OK; plain
                   text adapters will render as plain text).
        tag:       The tag we extracted (or None if nothing matched).
        job:       The Jenkins job we triggered (or None if no match / refused).
        queue_url: Link to the build in Jenkins (or None if we didn't trigger).
    """
    ok: bool
    text: str
    tag: str | None = None
    job: str | None = None
    queue_url: str | None = None


# =============================================================================
# THE AGENT CLASS
# =============================================================================

class Agent:
    """Pure orchestration. Dependencies injected via __init__ — easy to test.

    We don't construct dependencies inside this class. They're built once at
    application startup (in __main__.py) and passed in. This makes unit
    tests trivial: pass mocks instead of real Slack / Jenkins / etc.
    """

    def __init__(
        self,
        config: Config,           # the loaded YAML config (routes, allow-list, etc.)
        jenkins: JenkinsClient,    # mock for tests, real for production
        safety: SafetyController,  # rate limit + idempotency state lives here
        audit: AuditLogger,        # writes to audit.log
    ) -> None:
        # Store dependencies. We never mutate these — they're effectively read-only
        # once the agent is constructed. (SafetyController has internal state, but
        # we treat it as a service, not a data store.)
        self.config = config
        self.jenkins = jenkins
        self.safety = safety
        self.audit = audit

    # =========================================================================
    # THE MAIN ENTRY POINT — every adapter calls this
    # =========================================================================

    def handle(self, req: AgentRequest) -> AgentReply:
        """Process one request through the 5-step flow.

        This method is intentionally short. The interesting logic lives in
        the helper modules (tag_extractor, safety, jenkins_client). This
        method's job is to ORCHESTRATE — call them in order, branch on
        their results, audit the outcome.
        """

        # ------------------------------------------------------------------
        # STEP 1 — Extract the tag
        # ------------------------------------------------------------------
        # tag_extractor.extract() tries regex first (fast, deterministic),
        # then falls back to LLM if regex fails. It returns None if neither
        # found a tag — meaning the message wasn't a build request at all
        # (e.g. "what's for lunch?").
        tag = tag_extractor.extract(req.text)

        # If we couldn't find a tag, this isn't a build request. Don't reply
        # to chat noise. Just audit the no-op and return.
        if tag is None:
            self.audit.log_refusal(
                channel=req.channel_id,
                user=req.user_id,
                reason="no tag in message",
                original_text=req.text,
            )
            # The reply text will only be shown to the user if they invoked
            # us via slash command. Regular chat messages without tags get
            # ignored (see slack_adapter.py for the gating).
            return AgentReply(ok=False, text="No build tag found in that message.")

        # ------------------------------------------------------------------
        # STEP 2 — Route the tag to a Jenkins job
        # ------------------------------------------------------------------
        # Config has a list of routes (regex pattern → Jenkins job). First
        # match wins. If nothing matches, we found a tag but it doesn't fit
        # any of our pipelines — that's a config-vs-reality drift, audit it.
        route = self.config.find_route(tag)

        if route is None:
            self.audit.log_refusal(
                channel=req.channel_id,
                user=req.user_id,
                reason=f"tag '{tag}' matches no route",
                original_text=req.text,
            )
            return AgentReply(
                ok=False,
                text=(
                    f"Tag `{tag}` doesn't match any configured pipeline. "
                    f"Add a route in config.yaml or check the spelling."
                ),
                tag=tag,  # we found a tag but no route — surface it
            )

        # ------------------------------------------------------------------
        # STEP 3 — Safety checks (allow-list, rate limit, idempotency)
        # ------------------------------------------------------------------
        # SafetyController.check() returns a SafetyDecision with `.allow`
        # and `.reason`. We FAIL CLOSED — any negative decision is honored.
        decision = self.safety.check(
            user_id=req.user_id,
            channel_id=req.channel_id,
            message_id=req.message_id,
        )

        if not decision.allow:
            # Refused. Tell the user why, audit the refusal.
            self.audit.log_refusal(
                channel=req.channel_id,
                user=req.user_id,
                reason=decision.reason,
                original_text=req.text,
            )
            return AgentReply(
                ok=False,
                text=f":no_entry: Refused — {decision.reason}",
                tag=tag,
                job=route.jenkins_job,
            )

        # ------------------------------------------------------------------
        # STEP 4 — Trigger Jenkins
        # ------------------------------------------------------------------
        # The jenkins client's trigger() method returns a TriggerResult with
        # `.ok` (True/False), `.queue_url`, and a `.message`. The mock client
        # always returns ok=True; the real client returns False on network
        # errors or non-201 responses.
        result = self.jenkins.trigger(route.jenkins_job, tag, req.user_id)

        # Update safety state — even if the Jenkins call failed, we count
        # this as a trigger attempt for rate-limiting. (Otherwise a user
        # could hammer Jenkins for free if Jenkins is down.)
        self.safety.record_trigger(req.user_id)

        # Mark this message as processed. After this, the same message_id
        # will be rejected by safety.check() — protecting against double-
        # clicks and Slack message replays.
        self.safety.mark_processed(req.message_id)

        # Always audit-log the trigger attempt — successful OR failed.
        # Compliance audits care about both.
        self.audit.log_trigger(
            channel=req.channel_id,
            user=req.user_id,
            tag=tag,
            job=route.jenkins_job,
            ok=result.ok,
            queue_url=result.queue_url,
        )

        # ------------------------------------------------------------------
        # STEP 5 — Build the reply
        # ------------------------------------------------------------------
        # Two cases: Jenkins call failed (network, 5xx) or succeeded.

        if not result.ok:
            # Jenkins didn't accept the trigger. Tell the user; don't retry
            # automatically (retries would amplify the problem).
            return AgentReply(
                ok=False,
                text=f":warning: Jenkins call failed: {result.message}",
                tag=tag,
                job=route.jenkins_job,
            )

        # Success path. Build a Slack-flavored reply. The bullet/colon
        # syntax is Slack mrkdwn — plain-text adapters will see it as
        # text-with-bullets which is still readable.
        return AgentReply(
            ok=True,
            text=(
                f":hammer_and_wrench:  Build queued.\n"
                f"  • Tag:  `{tag}`\n"
                f"  • Job:  `{route.jenkins_job}`  ({route.name})\n"
                f"  • Requested by:  <@{req.user_id}>\n"
                f"  • <{result.queue_url}|Watch in Jenkins>"
            ),
            tag=tag,
            job=route.jenkins_job,
            queue_url=result.queue_url,
        )
