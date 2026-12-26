import tempfile
import unittest
from pathlib import Path

from pr_agent.approval import (
    KIND_WRITES,
    LABEL_SIMULATED,
    LABEL_USER,
    MODE_DEMO,
    MODE_OFFLINE,
    SCOPE_SIMULATED,
    SCOPE_USER,
    ApprovalPolicy,
    is_live_authorization,
)
from pr_agent.errors import ApprovalRequired, PermanentError
from pr_agent.orchestrator import Orchestrator
from pr_agent.states import State


class ApprovalIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_non_demo_flow_requires_explicit_approval(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            run = orch.start(source="linear", ticket_id="LIN-101")
            self.assertEqual(run.state, State.AWAITING_WRITE_APPROVAL.value)
            self.assertEqual(orch.store.list_approvals(run.run_id), [])
            orch.approve(run.run_id, KIND_WRITES, actor="operator")
            approvals = orch.store.list_approvals(run.run_id)
            self.assertEqual(approvals[0]["scope"], SCOPE_USER)
            self.assertEqual(approvals[0]["label"], LABEL_USER)
            self.assertFalse(approvals[0]["live_authorization"])
        finally:
            orch.close()

    def test_simulated_approval_cannot_satisfy_offline_policy(self) -> None:
        demo = Orchestrator(self.data_dir / "demo", mode=MODE_DEMO)
        try:
            run = demo.start(source="linear", ticket_id="LIN-101")
            demo.approve_simulated(run.run_id, KIND_WRITES, actor="demo-simulator")
            approvals = demo.store.list_approvals(run.run_id)
            self.assertEqual(approvals[0]["scope"], SCOPE_SIMULATED)
            self.assertEqual(approvals[0]["label"], LABEL_SIMULATED)
            policy = ApprovalPolicy(demo.store, mode=MODE_OFFLINE)
            with self.assertRaises(PermanentError):
                policy.require(run.run_id, KIND_WRITES)
            self.assertFalse(is_live_authorization(approvals[0]))
        finally:
            demo.close()

    def test_demo_mode_cannot_record_explicit_user_approval(self) -> None:
        demo = Orchestrator(self.data_dir / "demo", mode=MODE_DEMO)
        try:
            run = demo.start(source="linear", ticket_id="LIN-101")
            with self.assertRaises(PermanentError):
                demo.approve(run.run_id, KIND_WRITES, actor="operator")
        finally:
            demo.close()

    def test_offline_mode_cannot_record_simulated_approval(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            run = orch.start(source="linear", ticket_id="LIN-101")
            with self.assertRaises(PermanentError):
                orch.approve_simulated(run.run_id, KIND_WRITES, actor="demo-simulator")
        finally:
            orch.close()

    def test_store_rejects_simulated_scope_on_offline_run(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            run = orch.start(source="linear", ticket_id="LIN-101")
            with self.assertRaises(PermanentError):
                orch.store.record_approval(
                    run.run_id,
                    KIND_WRITES,
                    scope=SCOPE_SIMULATED,
                    label=LABEL_SIMULATED,
                    approved_by="demo-simulator",
                    note="injected simulated record",
                    event_type="simulated_approval_recorded",
                )
            policy = ApprovalPolicy(orch.store, mode=MODE_OFFLINE)
            with self.assertRaises(ApprovalRequired):
                policy.require(run.run_id, KIND_WRITES)
            self.assertFalse(
                orch.store.has_approval(run.run_id, KIND_WRITES, scope=SCOPE_SIMULATED)
            )
        finally:
            orch.close()

    def test_live_authorization_is_always_unwired(self) -> None:
        orch = Orchestrator(self.data_dir, mode=MODE_OFFLINE)
        try:
            run = orch.start(source="linear", ticket_id="LIN-101")
            orch.approve(run.run_id, KIND_WRITES, actor="operator")
            policy = ApprovalPolicy(orch.store, mode=MODE_OFFLINE)
            with self.assertRaises(PermanentError):
                policy.require_user_authorization_for_live(run.run_id, KIND_WRITES)
        finally:
            orch.close()


if __name__ == "__main__":
    unittest.main()
