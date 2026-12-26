import logging
import unittest

from pr_agent.logging_setup import RedactingFilter
from pr_agent.redact import REDACTED, contains_secret, redact_obj, redact_text


class RedactTests(unittest.TestCase):
    def test_redacts_token_values(self) -> None:
        text = "Authorization: Bearer abc.def-123 and token=super-secret"
        redacted = redact_text(text)
        self.assertNotIn("abc.def-123", redacted)
        self.assertNotIn("super-secret", redacted)
        self.assertIn(REDACTED, redacted)

    def test_redacts_secret_keys(self) -> None:
        payload = {"api_key": "abcd", "title": "safe"}
        redacted = redact_obj(payload)
        self.assertEqual(redacted["api_key"], REDACTED)
        self.assertEqual(redacted["title"], "safe")

    def test_detects_github_like_token(self) -> None:
        self.assertTrue(contains_secret("ghp_abcdefghijklmnopqrstuvwxyz1234"))
        self.assertFalse(contains_secret("plain greeting text"))

    def test_logging_filter_redacts_message_args_and_exception_text(self) -> None:
        record = logging.LogRecord(
            name="pr_agent",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="failed with token=super-secret",
            args=(),
            exc_info=None,
        )
        record.exc_text = "RuntimeError: Bearer abc.def-123"
        self.assertTrue(RedactingFilter().filter(record))
        self.assertNotIn("super-secret", record.msg)
        self.assertNotIn("abc.def-123", record.exc_text or "")


if __name__ == "__main__":
    unittest.main()
