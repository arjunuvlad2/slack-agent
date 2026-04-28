"""Structured audit logging.

Every triggered build (and every refusal) is one JSON line in audit.log.
Format is machine-readable so you can ship it to your existing log pipeline
(Splunk / Datadog / ELK / CloudWatch).
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
_lock = threading.Lock()  # one writer at a time, even under load


class AuditLogger:
    """Append-only JSON-line logger. Thread-safe."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log_event(self, event: str, **kwargs: Any) -> None:
        """Write one event as a JSON line. Always succeeds (errors are logged
        but don't propagate — audit logging must never crash the agent)."""
        record = {
            "ts": datetime.utcnow().isoformat() + "Z",
            "event": event,
            "pid": os.getpid(),
            **kwargs,
        }
        try:
            line = json.dumps(record, default=str) + "\n"
            with _lock:
                with self.path.open("a") as f:
                    f.write(line)
        except OSError as e:
            log.error("Audit log write failed: %s", e)
        log.info("AUDIT %s %s", event, kwargs)

    def log_trigger(self, *, channel: str, user: str, tag: str, job: str, ok: bool, queue_url: str = "") -> None:
        self.log_event(
            "build_triggered",
            channel=channel,
            user=user,
            tag=tag,
            job=job,
            ok=ok,
            queue_url=queue_url,
        )

    def log_refusal(self, *, channel: str, user: str, reason: str, original_text: str = "") -> None:
        self.log_event(
            "build_refused",
            channel=channel,
            user=user,
            reason=reason,
            text=original_text[:200],  # truncate; never log unbounded
        )
