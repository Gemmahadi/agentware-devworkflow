"""Tests for the local (model-independent) analysis + mock diagnosis."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from builddoctor.diagnose import local_analysis  # noqa: E402

TZ_LOG = """
[ci] env: CI=true TZ=Pacific/Auckland
 FAIL  src/dates.test.ts > formats a UTC deadline as a local date
   Expected: "2026-11-30"
   Received: "2026-12-01"
Tests: 1 failed, 14 passed, 15 total
"""

NODE_LOG = """
npm error engine Not compatible with your version of node/npm
npm error notsup Required: {"node":">=20"}
npm error notsup Actual:   {"npm":"10.2.3","node":"18.19.0"}
"""


class TestLocalAnalysis(unittest.TestCase):
    def test_timezone_failure_detected(self):
        out = local_analysis(TZ_LOG)
        joined = " ".join(out)
        self.assertIn("Pacific/Auckland", joined)
        self.assertIn("2026-11-30", joined)
        self.assertIn("2026-12-01", joined)
        self.assertIn("1 failed", joined)

    def test_node_engine_detected(self):
        out = local_analysis(NODE_LOG)
        self.assertTrue(any("18.19.0" in o for o in out))

    def test_clean_log_has_no_observations(self):
        self.assertEqual(local_analysis("all tests passed\n"), [])


if __name__ == "__main__":
    unittest.main()
