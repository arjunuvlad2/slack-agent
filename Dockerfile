# Slack -> Jenkins Agent  ·  production image
# Build:  docker build -t slack-jenkins-agent:latest .
# Run:    docker run --rm --env-file .env -v $(pwd)/config:/app/config slack-jenkins-agent:latest

FROM python:3.12-slim

# Non-root user for the runtime
RUN groupadd -r agent && useradd -r -g agent -d /app -s /sbin/nologin agent

WORKDIR /app

# Install dependencies first (better layer caching)
COPY requirements.txt pyproject.toml ./
COPY src/ ./src/

RUN pip install --no-cache-dir -e .

# Default config and audit-log mount points (override in compose / k8s)
RUN mkdir -p /app/config /app/logs && \
    chown -R agent:agent /app

USER agent

# Healthcheck — Slack-bolt prints "Bolt app is running" on socket-mode start
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD test -f /app/audit.log || exit 1

# No EXPOSE — we use Slack socket mode by default; override CMD for HTTP mode
CMD ["python", "-m", "slack_jenkins_agent"]
