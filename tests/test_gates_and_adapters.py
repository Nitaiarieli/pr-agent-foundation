import tempfile
import unittest
from pathlib import Path

from pr_agent.adapters.fakes import FakeModelAdapter, FakeRepositoryOps, FakeTicketSource, FakeWorld
from pr_agent.errors import PermanentError
from pr_agent.fixtures import FIXED_GREET
from pr_agent.gates import all_passed, evaluate_pre_pr_gates
from pr_agent.types import FileChange, Plan, TestResult, Ticket


class GateAndAdapterTests(unittest.TestCase):
    def test_fake_ticket_sources_are_deterministic(self) -> None:
        linear = FakeTicketSource("linear").fetch("LIN-101")
        slack = FakeTicketSource("slack").fetch("SLACK-42")
        self.assertEqual(linear.repo_id, "demo/hello")
        self.assertEqual(slack.source, "slack")

    def test_unauthorized_inspect_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = FakeRepositoryOps(FakeWorld(Path(tmp)))
            with self.assertRaises(PermanentError):
                repo.inspect("secret/ops")

    def test_apply_changes_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = FakeRepositoryOps(FakeWorld(Path(tmp)))
            change = FileChange(path="src/greet.py", new_content=FIXED_GREET)
            first = repo.apply_changes("demo/hello", [change])
            second = repo.apply_changes("demo/hello", [change])
            self.assertFalse(first.already_applied)
            self.assertTrue(second.already_applied)

    def test_pre_pr_gates_fail_when_tests_fail(self) -> None:
        ticket = Ticket(
            source="linear",
            ticket_id="LIN-101",
            title="Fix greet",
            body="Fix greet",
            repo_id="demo/hello",
        )
        model = FakeModelAdapter()
        understanding = model.understand(ticket)
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = FakeRepositoryOps(FakeWorld(Path(tmp))).inspect("demo/hello")
        plan = model.plan(ticket, understanding, snapshot)
        results = evaluate_pre_pr_gates(
            ticket=ticket,
            snapshot=snapshot,
            plan=plan,
            test_result=TestResult(passed=False, command="fake-test", output="failed", failures=["failed"]),
            current_files=snapshot.file_map(),
        )
        self.assertFalse(all_passed(results))


if __name__ == "__main__":
    unittest.main()
