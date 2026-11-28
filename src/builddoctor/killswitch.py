"""Kill switch for BuildDoctor.

The agent must be stoppable at any moment, from outside, without
touching its code. Three triggers, checked before EVERY pipeline step:

  * ``--kill`` on the command line
  * a file named ``kill.switch`` in the working directory (or the path
    given by ``BUILDDOCTOR_KILL_FILE``)
  * the environment variable ``BUILDDOCTOR_KILL=1``

When triggered mid-run the agent halts immediately, logs
``halted_by_kill_switch`` to the audit trail, writes NO report, and the
process exits with code 130 (SIGINT convention).
"""

from __future__ import annotations

import os
from pathlib import Path

EXIT_KILL = 130


class KillSwitchTriggered(Exception):
    """Raised when a kill-switch check fires."""


class KillSwitch:
    def __init__(self, cli_flag: bool = False, workdir: str | Path = "."):
        self.cli_flag = cli_flag
        self.workdir = Path(workdir)

    def _file_present(self) -> bool:
        env_file = os.environ.get("BUILDDOCTOR_KILL_FILE")
        candidates = [self.workdir / "kill.switch"]
        if env_file:
            candidates.append(Path(env_file))
        return any(p.exists() for p in candidates)

    def _env_set(self) -> bool:
        return os.environ.get("BUILDDOCTOR_KILL", "").strip().lower() in (
            "1", "true", "yes", "on",
        )

    def is_triggered(self) -> bool:
        return self.cli_flag or self._file_present() or self._env_set()

    def check(self, step: str) -> None:
        """Raise KillSwitchTriggered if any trigger is active."""
        if self.is_triggered():
            raise KillSwitchTriggered(f"kill switch active at step {step}")
