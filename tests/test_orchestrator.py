import tempfile
import unittest
from pathlib import Path

from pr_agent.approval import KIND_DEPS, KIND_MERGE, KIND_WRITES, MODE_DEMO, MODE_OFFLINE
from pr_agent.orchestrator import Orchestrator
from pr_agent.states import State


class OrchestratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_happy_path_with_explicit_approvals(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            run = orch.start(source="slack", ticket_id="SLACK-42")
            self.assertEqual(run.state, State.AWAITING_WRITE_APPROVAL.value)
            orch.approve(run.run_id, KIND_WRITES, actor="operator")
            run = orch.resume(run.run_id)
            self.assertEqual(run.state, State.AWAITING_MERGE_APPROVAL.value)
            orch.approve(run.run_id, KIND_MERGE, actor="operator")
            run = orch.resume(run.run_id)
            self.assertEqual(run.state, State.COMPLETED.value)
            self.assertEqual(run.context["pr"]["status"], "merged")
            greet = (self.data_dir / "fakes" / "repos.json").read_text(encoding="utf-8")
            self.assertIn("Hello, {name}", greet)
            self.assertIn("Return a greeting for the given name.", greet)
        finally:
            orch.close()

    def test_idempotent_replay_does_not_create_a_second_run(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            first = orch.start(source="linear", ticket_id="LIN-101")
            second = orch.start(source="linear", ticket_id="LIN-101")
            self.assertEqual(first.run_id, second.run_id)
            self.assertEqual(len(orch.store.list_runs()), 1)
            self.assertEqual(second.state, State.AWAITING_WRITE_APPROVAL.value)
        finally:
            orch.close()

    def test_transient_failure_then_retry(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            adapters_root = self.data_dir / "fakes"
            from pr_agent.adapters.fakes import FakeWorld

            FakeWorld(adapters_root).set_failures({"test": 1})
            run = orch.start(source="linear", ticket_id="LIN-303")
            self.assertEqual(run.state, State.FAILED.value)
            self.assertEqual(run.failed_step, "test")
            run = orch.resume(run.run_id)
            self.assertEqual(run.state, State.AWAITING_WRITE_APPROVAL.value)
        finally:
            orch.close()

    def test_dependency_ticket_blocks_without_explicit_approval(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            run = orch.start(source="linear", ticket_id="LIN-202")
            self.assertEqual(run.state, State.BLOCKED.value)
            orch.approve(run.run_id, KIND_DEPS, actor="operator")
            run = orch.resume(run.run_id)
            self.assertEqual(run.state, State.AWAITING_WRITE_APPROVAL.value)
        finally:
            orch.close()

    def test_unauthorized_repository_fails(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            run = orch.start(source="linear", ticket_id="LIN-404")
            self.assertEqual(run.state, State.FAILED.value)
            self.assertIn("not authorized", run.last_error or "")
        finally:
            orch.close()

    def test_crash_recovery_resumes_in_progress_step(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            run = orch.start(source="linear", ticket_id="LIN-101")
            self.assertEqual(run.state, State.AWAITING_WRITE_APPROVAL.value)
            run.state = State.INSPECTING.value
            orch.store.save_run(run)
            recovered = orch.advance(run.run_id, actor="recovery-test")
            self.assertEqual(recovered.state, State.AWAITING_WRITE_APPROVAL.value)
            events = [item["event_type"] for item in orch.store.list_audit(run.run_id)]
            self.assertIn("crash_recovery", events)
            self.assertIn("step_replayed", events)
        finally:
            orch.close()

    def test_demo_replay_keeps_simulated_approvals_only(self) -> None:
        demo = Orchestrator(self.data_dir / "demo", mode=MODE_DEMO)
        try:
            run = demo.start(source="linear", ticket_id="LIN-101")
            demo.approve_simulated(run.run_id, KIND_WRITES, actor="demo-simulator")
            run = demo.resume(run.run_id)
            demo.approve_simulated(run.run_id, KIND_MERGE, actor="demo-simulator")
            run = demo.resume(run.run_id)
            self.assertEqual(run.state, State.COMPLETED.value)
            replayed = demo.start(source="linear", ticket_id="LIN-101", actor="demo-replay")
            self.assertEqual(replayed.run_id, run.run_id)
            scopes = {item["scope"] for item in demo.store.list_approvals(replayed.run_id)}
            self.assertEqual(scopes, {"simulated"})
        finally:
            demo.close()


if __name__ == "__main__":
    unittest.main()
