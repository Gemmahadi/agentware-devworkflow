"""Tests for the LLM client: exception redaction + mock fallback.

Key rule: an exception message may contain a request URL with an API
key in it (?key=...). Only the exception TYPE is ever stored; the
mock fallback reason is the type name, never the raw message.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import requests  # noqa: E402

from builddoctor.llm import GeminiClient, LLMError, mock_diagnose  # noqa: E402
from builddoctor.audit import AuditLog  # noqa: E402


class TestLLMRedaction(unittest.TestCase):
    def test_exception_message_with_key_never_stored(self):
        # Simulate a requests exception whose message carries a URL
        # with ?key=<secret> -- as the first build leaked it.
        # The value is a clearly fake placeholder, never a real key.
        fake_key = "FAKEKEY1234567890"
        client = GeminiClient(fake_key)
        boom = requests.exceptions.ConnectionError(
            "HTTPSConnectionPool(host='generativelanguage.googleapis.com', "
            f"port=443): url=/v1beta/models/gemini-3.5-flash:generateContent"
            f"?key={fake_key} [Errno -2]")
        with mock.patch("builddoctor.llm.requests.post", side_effect=boom):
            with mock.patch("builddoctor.llm.time.sleep"):
                with self.assertRaises(LLMError) as ctx:
                    client.generate("hello")
        # The raised error carries the TYPE only, not the message.
        self.assertEqual(ctx.exception.kind, "ConnectionError")
        self.assertNotIn(fake_key, str(ctx.exception))

    def test_audit_log_stores_type_only(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLog(tmp, "testllm", ["FAKEKEY1234567890"])
            audit.log_exception(
                "llm_call",
                ConnectionError("url ?key=FAKEKEY1234567890 boom"))
            text = (Path(tmp) / "run-testllm.jsonl").read_text()
            self.assertIn("ConnectionError", text)
            self.assertNotIn("FAKEKEY1234567890", text)

    def test_mock_diagnose_is_deterministic(self):
        a = mock_diagnose("TZ=Pacific/Auckland\nExpected: \"2026-11-30\"\n"
                          "Received: \"2026-12-01\"",
                          ["Timezone-dependent test: runner TZ=Pacific/Auckland"],
                          [])
        b = mock_diagnose("TZ=Pacific/Auckland\nExpected: \"2026-11-30\"\n"
                          "Received: \"2026-12-01\"",
                          ["Timezone-dependent test: runner TZ=Pacific/Auckland"],
                          [])
        self.assertEqual(a, b)
        self.assertIn("timezone", a.lower())


if __name__ == "__main__":
    unittest.main()
