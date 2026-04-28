
# Slack → Jenkins Agent

**An AI-driven agent that turns Slack messages into Jenkins builds.**
Production-ready architecture. Pluggable triggers. Pluggable actions.

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Tests](https://img.shields.io/badge/tests-37%20passing-brightgreen.svg)](#tests)
[![Slack-bolt](https://img.shields.io/badge/slack--bolt-1.21-purple.svg)](https://slack.dev/bolt-python/)
[![Anthropic](https://img.shields.io/badge/anthropic-Claude%204.5-orange.svg)](https://www.anthropic.com/)
[![License](https://img.shields.io/badge/license-Internal-lightgrey.svg)](#)

*Built and maintained by **Arjun** · Last updated 2026-04-28*

</div>

---

## What this is

A Python service that listens to Slack, extracts a build tag from a message
or slash command, and triggers the right Jenkins job — with audit logging,
rate limiting, channel allow-lists, and idempotency.

It's the **trigger → agent → action** pattern, made concrete:

```
   ┌─────────────┐         ┌──────────────────┐         ┌─────────────┐
   │   SLACK     │ ──────▶ │  AGENT           │ ──────▶ │  JENKINS    │
   │   message   │         │  • Parse intent  │         │  Job +      │
   │   or /cmd   │ ◀────── │  • Pick a tool   │ ◀────── │  TAG param  │
   │             │         │  • Audit-log     │         │             │
   └─────────────┘         └──────────────────┘         └─────────────┘
                                    ▲
                                    │
                            ┌───────┴────────┐
                            │  Safety + LLM  │
                            │  + Routing     │
                            └────────────────┘
```

**The agent doesn't care about Slack or Jenkins.** Swap either side without
rewriting the middle. Slack → GitHub Actions, GitHub webhook → Jenkins,
email → Jira ticket — same code, different I/O.

---

## Table of contents

1. [Quick start (3 minutes, no Slack required)](#quick-start)
2. [Quick start with real Slack (15 minutes)](#real-slack)
3. [Architecture](#architecture)
4. [Configuration](#configuration)
5. [Customization — swap the I/O](#customization)
6. [Testing](#testing)
7. [Deployment](#deployment)
8. [Security](#security)
9. [FAQ](#faq)
10. [Project layout](#project-layout)

---

## Quick start

Three minutes. No Slack. No Jenkins. Pure CLI loop:

```bash
git clone <this-repo>
cd slack_jenkins_agent

# Setup
make install-dev          # or: pip install -e . && pip install -r requirements-dev.txt
cp config/config.example.yaml config/config.yaml
cp .env.example .env

# Run in CLI mode
make cli                  # or: python -m slack_jenkins_agent --cli
```

Type messages at the prompt:

```
[1] > New build for v1.2.3 ready for QA
:hammer_and_wrench:  Build queued.
  • Tag:  `v1.2.3`
  • Job:  `release-pipeline`  (release)
  • Requested by:  <@U_CLI>
  • <https://jenkins.example.com/job/release-pipeline/queue?tag=v1.2.3|Watch in Jenkins>

[2] > hotfix-counselor-flag please trigger
:hammer_and_wrench:  Build queued.
  • Tag:  `hotfix-counselor-flag`
  • Job:  `hotfix-deploy`  (hotfix)

[3] > what time is standup?
No build tag found in that message.
```

That's it. The agent works end-to-end against a mock Jenkins. You can
configure routes, run tests, then connect real Slack + real Jenkins when
you're ready.

---

## <a id="real-slack"></a>Quick start — with real Slack

15 minutes. Walk through once; you won't have to do it again.

### 1. Create a Slack App
- Go to [api.slack.com/apps](https://api.slack.com/apps) → **Create New App** → From scratch.
- Name: `slack-jenkins-agent`. Pick your workspace.

### 2. Enable Socket Mode
- **Basic Information** → **App-Level Tokens** → **Generate Token and Scopes**.
- Add scope: `connections:write`. Generate. Save token (`xapp-...`) as `SLACK_APP_TOKEN`.

### 3. OAuth & Permissions
- **OAuth & Permissions** → **Scopes** → **Bot Token Scopes**. Add:
  - `chat:write` (post replies)
  - `channels:history` (read channel messages)
  - `commands` (slash commands)
- **Install to Workspace**. Copy Bot Token (`xoxb-...`) as `SLACK_BOT_TOKEN`.

### 4. Slash Commands
- **Slash Commands** → **Create New Command**.
- Command: `/run-build`. Hint: `<tag>`. Description: "Trigger a build by tag."

### 5. Event Subscriptions
- **Event Subscriptions** → enable. Subscribe to `message.channels`.

### 6. Install in your channel
- In Slack: invite the bot to a test channel: `/invite @slack-jenkins-agent`.

### 7. Run the agent
```bash
# Edit .env — paste SLACK_BOT_TOKEN, SLACK_APP_TOKEN, ANTHROPIC_API_KEY
make run
```

You should see:
```
INFO  Loaded 4 routes from config
INFO  Slack listener up (socket mode). Press Ctrl+C to stop.
```

Post in your test channel:
```
v1.2.3 ready for QA
```

The agent replies with the queued build. Done.

---

## Architecture

### Three layers

```
┌──────────────────────────────────────────────────────────┐
│  ADAPTERS (one per channel — swappable)                  │
│  slack_adapter.py  ·  cli.py  ·  http_adapter.py (TODO) │
└────────────────────────┬─────────────────────────────────┘
                         │ AgentRequest (text, user, channel, message_id)
                         ▼
┌──────────────────────────────────────────────────────────┐
│  AGENT CORE (channel-agnostic)                           │
│  agent.py — orchestrates extract → route → safety → call │
└────────────────────────┬─────────────────────────────────┘
                         │
        ┌────────────────┼────────────────┬────────────────┐
        ▼                ▼                ▼                ▼
┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐
│tag_extractor │ │   config     │ │   safety     │ │ jenkins_     │
│regex + LLM   │ │ tag→job map  │ │allow-list +  │ │ client       │
│              │ │              │ │ratelimit +   │ │ mock or real │
│              │ │              │ │idempotency   │ │              │
└──────────────┘ └──────────────┘ └──────────────┘ └──────────────┘
                                                        │
                                                        ▼
                                                 ┌──────────────┐
                                                 │   audit.py   │
                                                 │ JSON-line log│
                                                 └──────────────┘
```

### What the agent does on every message

```python
# agent.py — the actual flow, simplified
def handle(req):
    tag = tag_extractor.extract(req.text)             # 1. parse
    if not tag:
        return reply("No build tag found.")

    route = config.find_route(tag)                    # 2. route
    if not route:
        return reply(f"Tag {tag} matches no pipeline.")

    decision = safety.check(req)                      # 3. gate
    if not decision.allow:
        return reply(f"Refused: {decision.reason}")

    result = jenkins.trigger(route.job, tag, req.user) # 4. act
    safety.record_trigger(req.user)
    audit.log_trigger(...)                            # 5. log

    return reply(format_success(result))
```

Five steps. ~40 lines. The rest of the codebase is testing it.

---

## Configuration

All tag → Jenkins job routing lives in `config/config.yaml`. Reload requires
restart (so config drift can't sneak in mid-flight).

```yaml
routes:
  - name: hotfix
    pattern: "hotfix-[a-z0-9-]+"
    jenkins_job: "hotfix-deploy"
    description: "Emergency fixes — fast-track to staging."

  - name: release
    pattern: 'v\d+\.\d+\.\d+'
    jenkins_job: "release-pipeline"

allowed_channels:
  - C0123456789  # #releases

rate_limit_per_user_per_hour: 10
require_explicit_confirmation: false
audit_log_path: "audit.log"
```

**First match wins.** Order patterns from most-specific to most-general.

**`allowed_channels` is a hard wall** — empty means any channel works
(NOT recommended in production).

**`rate_limit_per_user_per_hour`** is per-user, per-rolling-hour. Failing
a rate limit produces an audit-logged refusal — visible to the user, not
silent.

---

## Customization

The architecture is deliberately modular. The agent middle stays constant
when you swap the I/O.

### Replace Slack with another trigger

| To use… | Replace this | With this |
|---|---|---|
| GitHub webhooks | `slack_adapter.py` | A FastAPI route handling `POST /github/webhook` with signature verify |
| Email | `slack_adapter.py` | An IMAP poll loop (use `imap_tools`) |
| Cron / schedule | `slack_adapter.py` | An APScheduler job that calls `agent.handle()` |
| HTTP REST API | `slack_adapter.py` | A FastAPI `POST /trigger` route |

The `Agent` class doesn't change. It takes `AgentRequest`; produces `AgentReply`.

### Replace Jenkins with another action

| To use… | Replace this | With this |
|---|---|---|
| GitHub Actions | `jenkins_client.py` | `gh workflow run` shell call OR REST API |
| GitLab CI | `jenkins_client.py` | `python-gitlab` |
| Argo Workflows | `jenkins_client.py` | k8s API client |
| Plain shell over SSH | `jenkins_client.py` | `paramiko` |

Implement the `JenkinsClient` Protocol (one method: `trigger`) and inject it
in `__main__.py`. That's the whole change.

---

## Testing

```bash
make test       # runs pytest
make lint       # runs ruff
make type-check # runs mypy
make check      # all of the above
```

37 tests, ~0.5s. Coverage by module:

| Module | Tests | What's covered |
|---|---|---|
| `tag_extractor` | 12 | All regex patterns, edge cases, no-match cases |
| `jenkins_client` | 3 | Mock client behavior |
| `safety` | 9 | Allow-list, rate limit, idempotency, isolation |
| `agent` | 13 | Happy path, refusals, rate limit, idempotency |

The LLM extraction path (`extract_with_llm`) is tested in integration tests
(marked `@pytest.mark.integration`). They're skipped by default unless you
run `pytest -m integration` with `ANTHROPIC_API_KEY` set.

---

## Deployment

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for the full guide.

Three deployment modes:

| Mode | When | How |
|---|---|---|
| **Docker (single host)** | Small team, internal use | `make docker-build && make docker-run` |
| **Kubernetes** | Multi-tenant or scaled | Helm chart in `docs/k8s/` (TODO) |
| **AWS Lambda** | Bursty traffic, no persistent process | `serverless.yml` template (TODO) |

For the **first deployment**, use Docker. Production checklist in
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

---

## Security

See [`docs/SECURITY.md`](docs/SECURITY.md) for the full threat model.

Five guardrails are enforced by default:

1. **Read+trigger Jenkins user only** — cannot configure jobs, cannot delete.
2. **Channel allow-list** — random DMs cannot trigger builds.
3. **Per-user rate limit** — abuse vector closed.
4. **Idempotency on `message_id`** — double-clicks don't double-trigger.
5. **Audit log** — every trigger AND every refusal is recorded.

The agent is designed to **fail closed**. Ambiguous cases refuse rather than
allow. This is by intent: an extra "please retry" is annoying; an unauthorized
deploy is a P0 incident.

---

## FAQ

**Q: Can the LLM be removed entirely?**
Yes. The regex path handles ~95% of messages. Set `ANTHROPIC_API_KEY=` (empty)
and the agent uses regex-only. Cheaper, simpler, slightly more rigid.

**Q: What happens if Anthropic API is down?**
Agent falls back to regex automatically. You'll see a warning in the log;
extractions still happen.

**Q: What happens if Jenkins is down?**
The agent returns a `:warning:` reply. Audit log captures the failure.
No retry — the user is expected to retry once Jenkins is back.

**Q: Can two pairs deploy the same tag at the same time?**
Yes — `record_trigger` updates per-user state, but Jenkins itself handles
job-level concurrency. If you need a single-flight lock per tag, add it to
`safety.py`.

**Q: How do I add a new tag pattern?**
Edit `config/config.yaml`, add a new entry under `routes`, restart the agent.
Five minutes.

**Q: Can I use this with multiple Slack workspaces?**
Yes — set up multiple bot installs, each with its own `.env`, run multiple
agent processes (or use Slack-bolt's multi-tenant mode and customize
`slack_adapter.py`).

**Q: What about Microsoft Teams / Discord?**
Write a new adapter (~80 lines, parallel to `slack_adapter.py`). Most of the
work is already done — the agent core and safety layers don't change.

**Q: Is the audit log enough for SOC 2 / FedRAMP?**
It's a starting point. For compliance audits you'll want to ship `audit.log`
to your existing SIEM (Splunk, Datadog, ELK) and add tamper-evident hashing.
See `docs/SECURITY.md` § "Audit log integrity."

---

## Project layout

```
slack_jenkins_agent/
├── README.md                       ← you are here
├── pyproject.toml                  ← packaging + tool config
├── requirements.txt                ← runtime deps
├── requirements-dev.txt            ← dev deps (test, lint, type-check)
├── Makefile                        ← one-line commands
├── Dockerfile                      ← production image
├── docker-compose.yml              ← local dev
├── .env.example                    ← env var template
├── .gitignore
│
├── src/slack_jenkins_agent/
│   ├── __init__.py
│   ├── __main__.py                 ← entry point
│   ├── agent.py                    ← orchestration core
│   ├── config.py                   ← YAML loader + dataclasses
│   ├── tag_extractor.py            ← regex + LLM extraction
│   ├── jenkins_client.py           ← mock + real implementations
│   ├── safety.py                   ← allow-list + rate-limit + idempotency
│   ├── audit.py                    ← structured JSON-line logging
│   ├── slack_adapter.py            ← Slack-bolt integration
│   └── cli.py                      ← stdin/stdout adapter
│
├── tests/
│   ├── conftest.py                 ← shared fixtures
│   ├── test_tag_extractor.py       ← regex extraction tests
│   ├── test_jenkins_client.py      ← mock client tests
│   ├── test_safety.py              ← safety controller tests
│   └── test_agent.py               ← end-to-end agent tests
│
├── config/
│   └── config.example.yaml         ← copy to config.yaml
│
├── scripts/
│   ├── setup_local_dev.sh          ← Mac / Linux setup
│   └── setup_local_dev.ps1         ← Windows PowerShell setup
│
├── docs/
│   ├── DEPLOYMENT.md               ← Docker / k8s / Lambda guide
│   └── SECURITY.md                 ← threat model + checklist
│
└── .github/workflows/
    └── ci.yml                      ← GitHub Actions
```

---

## License

Internal use only. Adapt freely within your organization.

---

<div align="center">

**Built by Arjun · for the Securly QA team · 2026**
*Trigger → Agent → Action. Build the middle once.*

</div>
