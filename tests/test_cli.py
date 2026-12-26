import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from pr_agent.cli import main, safe_error
from pr_agent.errors import PermanentError


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, argv: list[str]) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["--data-dir", str(self.data_dir), *argv])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_demo_completes_with_simulated_approvals(self) -> None:
        sentinel = self.data_dir / "operator-keep.txt"
        sentinel.write_text("keep\n", encoding="utf-8")
        code, stdout, _stderr = self._run(["demo"])
        self.assertEqual(code, 0)
        self.assertIn("SIMULATED", stdout)
        self.assertIn("not user authorization", stdout.lower())
        self.assertIn("completed", stdout)
        self.assertTrue(sentinel.exists())
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep\n")
        sessions = [path for path in self.data_dir.iterdir() if path.name.startswith("demo-")]
        self.assertEqual(len(sessions), 1)

    def test_demo_retry_recovers_from_injected_failure(self) -> None:
        code, stdout, _stderr = self._run(["demo-retry"])
        self.assertEqual(code, 0)
        self.assertIn("transient failure", stdout)
        self.assertIn("completed", stdout)

    def test_demo_replay_reuses_simulated_approvals_only(self) -> None:
        demo_code, _stdout, _stderr = self._run(["demo"])
        self.assertEqual(demo_code, 0)
        code, stdout, _stderr = self._run(["demo-replay"])
        self.assertEqual(code, 0)
        self.assertIn("simulated approvals", stdout.lower())
        self.assertIn("completed", stdout)
        self.assertNotIn("EXPLICIT_USER_APPROVAL", stdout)

    def test_non_demo_run_stops_without_explicit_approval(self) -> None:
        code, stdout, _stderr = self._run(
            ["run", "--source", "linear", "--ticket-id", "LIN-101"]
        )
        self.assertEqual(code, 2)
        self.assertIn("awaiting_write_approval", stdout)
        self.assertNotIn("SIMULATED_APPROVAL_NOT_USER_AUTHORIZATION", stdout)

    def test_tickets_lists_fixtures(self) -> None:
        code, stdout, _stderr = self._run(["tickets"])
        self.assertEqual(code, 0)
        self.assertIn("LIN-101", stdout)
        self.assertIn("SLACK-42", stdout)

    def test_cli_error_text_is_redacted(self) -> None:
        message = safe_error(PermanentError("token=super-secret"))
        self.assertNotIn("super-secret", message)
        code, _stdout, stderr = self._run(
            ["run", "--source", "linear", "--ticket-id", "MISSING"]
        )
        self.assertEqual(code, 3)
        self.assertIn("error:", stderr)


if __name__ == "__main__":
    unittest.main()
