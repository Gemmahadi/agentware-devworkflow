"""Tests for the kill switch: exit 130, no report written."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from builddoctor.diagnose import run_diagnosis  # noqa: E402
from builddoctor.killswitch import KillSwitch, KillSwitchTriggered  # noqa: E402


class TestKillSwitch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.input = self.root / "input.txt"
        self.input.write_text("[ci] exit code 1\n", encoding="utf-8")
        self.output = self.root / "diagnosis.md"
        self.traces = self.root / "traces"

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("BUILDDOCTOR_KILL", None)

    def _run(self, ks):
        return run_diagnosis(
            input_path=self.input, output_path=self.output,
            traces_dir=self.traces, api_key=None, use_mock=True,
            kill_switch=ks, run_id="testkill",
        )

    def test_cli_flag_halts_before_report(self):
        ks = KillSwitch(cli_flag=True, workdir=self.root)
        with self.assertRaises(KillSwitchTriggered):
            self._run(ks)
        self.assertFalse(self.output.exists())

    def test_env_var_halts(self):
        os.environ["BUILDDOCTOR_KILL"] = "1"
        ks = KillSwitch(workdir=self.root)
        with self.assertRaises(KillSwitchTriggered):
            self._run(ks)
        self.assertFalse(self.output.exists())

    def test_kill_file_halts(self):
        (self.root / "kill.switch").write_text("stop", encoding="utf-8")
        ks = KillSwitch(workdir=self.root)
        with self.assertRaises(KillSwitchTriggered):
            self._run(ks)
        self.assertFalse(self.output.exists())

    def test_halt_is_logged_and_no_report(self):
        ks = KillSwitch(cli_flag=True, workdir=self.root)
        with self.assertRaises(KillSwitchTriggered):
            self._run(ks)
        audit = self.traces / "run-testkill.jsonl"
        self.assertTrue(audit.exists())
        self.assertIn("halted_by_kill_switch", audit.read_text())
        self.assertFalse(self.output.exists())

    def test_no_kill_writes_report(self):
        ks = KillSwitch(workdir=self.root)
        self._run(ks)
        self.assertTrue(self.output.exists())


if __name__ == "__main__":
    unittest.main()
