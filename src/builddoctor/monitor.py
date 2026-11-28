"""Live monitoring: status file + heartbeat log.

``traces/status.json`` always reflects the current run (written
atomically via temp-file + rename). ``traces/heartbeat.log`` gets one
line per step so a supervisor can tell at a glance whether the agent
is alive, stuck, or done. All content is redacted before it is
written.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .guardrails import redact


class Monitor:
    def __init__(self, traces_dir: str | Path, run_id: str,
                 extra_secrets: list[str] | None = None):
        self.traces_dir = Path(traces_dir)
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.extra_secrets = extra_secrets or []
        self.status_path = self.traces_dir / "status.json"
        self.heartbeat_path = self.traces_dir / "heartbeat.log"
        self._state = "starting"

    def _write_status(self, step: str, state: str) -> None:
        payload = {
            "run_id": self.run_id,
            "state": state,
            "step": redact(step, self.extra_secrets),
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        tmp = self.status_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.status_path)

    def _heartbeat(self, step: str, state: str) -> None:
        line = (
            f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} "
            f"{self.run_id} {state} {redact(step, self.extra_secrets)}\n"
        )
        with self.heartbeat_path.open("a", encoding="utf-8") as fh:
            fh.write(line)

    def update(self, step: str, state: str = "running") -> None:
        self._state = state
        self._write_status(step, state)
        self._heartbeat(step, state)

    def finish(self, state: str) -> None:
        self.update("done", state)
