"""Audit trail: one JSON line per step, everything redacted.

``traces/run-<run_id>.jsonl`` records every tool call and decision the
agent makes, in order. Nothing that could carry a secret is ever
written here: every detail string passes through guardrails.redact()
first, and exception information is stored as the exception TYPE only,
never the raw message (an exception message can contain a request URL
with an API key in it).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .guardrails import redact


class AuditLog:
    def __init__(self, traces_dir: str | Path, run_id: str,
                 extra_secrets: list[str] | None = None):
        self.traces_dir = Path(traces_dir)
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.extra_secrets = extra_secrets or []
        self.path = self.traces_dir / f"run-{run_id}.jsonl"

    def log(self, step: str, detail: str = "", decision: str = "") -> None:
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "run_id": self.run_id,
            "step": redact(step, self.extra_secrets),
            "detail": redact(detail, self.extra_secrets),
            "decision": redact(decision, self.extra_secrets),
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    def log_exception(self, step: str, exc: BaseException) -> None:
        """Store an exception as its TYPE only -- never the raw message."""
        self.log(step, detail=f"exception type: {type(exc).__name__}",
                 decision="recorded-type-only")

    def log_kill_switch(self, step: str) -> None:
        self.log(step, detail="kill switch active",
                 decision="halted_by_kill_switch")
