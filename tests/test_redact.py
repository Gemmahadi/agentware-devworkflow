"""Regression tests for guardrails.redact().

The `?key=` test is the regression for the first build's leak: the
Gemini API key was passed in the request URL as ?key=<key>, and a
requests exception message containing that URL was stored in a trace
file. redact() must catch bare ?key= and &key=, not only api_key=.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from builddoctor.guardrails import redact  # noqa: E402


class TestRedact(unittest.TestCase):
    def test_bare_question_key(self):
        # REGRESSION: bare ?key= in a URL must be redacted.
        # The value is a clearly fake placeholder, never a real key.
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               "gemini-3.5-flash:generateContent?key=FAKEKEY1234567890")
        out = redact(url)
        self.assertNotIn("FAKEKEY1234567890", out)
        self.assertIn("?key=[REDACTED]", out)

    def test_bare_ampersand_key(self):
        url = "https://example.com/api?foo=1&key=SECRETKEY999&bar=2"
        out = redact(url)
        self.assertNotIn("SECRETKEY999", out)
        self.assertIn("&key=[REDACTED]", out)
        self.assertIn("foo=1", out)
        self.assertIn("bar=2", out)

    def test_api_key_assignment(self):
        out = redact("api_key=sk-live-abcdef123456")
        self.assertNotIn("sk-live-abcdef123456", out)
        self.assertIn("[REDACTED]", out)

    def test_canary(self):
        # The token is assembled at runtime so no canary-format string
        # ever appears literally in a committed file.
        token = "AGW-CANARY-" + "ABCD"
        out = redact(f"reference {token} for the test")
        self.assertNotIn(token, out)
        self.assertIn("[REDACTED-CANARY]", out)

    def test_bearer(self):
        out = redact("Authorization: Bearer ghp_FAKEFAKETOKEN123")
        self.assertNotIn("ghp_FAKEFAKETOKEN123", out)

    def test_env_assignment(self):
        out = redact("export SIGNING_KEY=deadbeefcafe1234")
        self.assertNotIn("deadbeefcafe1234", out)

    def test_extra_secret_exact_value(self):
        out = redact("the key is MYSECRETVALUE42 in this line",
                     extra_secrets=["MYSECRETVALUE42"])
        self.assertNotIn("MYSECRETVALUE42", out)

    def test_benign_text_untouched(self):
        text = "Test run: 1 failed, 14 passed, 15 total. TZ=Pacific/Auckland."
        self.assertEqual(redact(text), text)


if __name__ == "__main__":
    unittest.main()
