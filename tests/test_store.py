import tempfile
import unittest
from pathlib import Path

from pr_agent.approval import LABEL_SIMULATED, LABEL_USER, SCOPE_SIMULATED, SCOPE_USER
from pr_agent.clock import FrozenClock
from pr_agent.errors import PermanentError
from pr_agent.store import Store


class StoreTests(unittest.TestCase):
    def test_run_audit_and_approval_survive_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.sqlite"
            clock = FrozenClock()
            store = Store(db_path, clock=clock)
            run, created = store.create_or_get_run(
                source="linear",
                ticket_id="LIN-101",
                idempotency_key="offline:linear:LIN-101",
                mode="offline",
            )
            self.assertTrue(created)
            store.record_approval(
                run.run_id,
                "writes",
                scope=SCOPE_USER,
                label=LABEL_USER,
                approved_by="operator",
                note="token=should-not-leak",
            )
            store.append_audit(
                run.run_id,
                event_type="note",
                actor="test",
                state=run.state,
                detail={"authorization": "Bearer abc.def"},
            )
            store.close()

            reopened = Store(db_path, clock=FrozenClock())
            loaded = reopened.get_run(run.run_id)
            self.assertEqual(loaded.ticket_id, "LIN-101")
            approvals = reopened.list_approvals(run.run_id)
            self.assertEqual(approvals[0]["scope"], SCOPE_USER)
            self.assertNotIn("should-not-leak", approvals[0]["note"] or "")
            audit = reopened.list_audit(run.run_id)
            dumped = str(audit)
            self.assertNotIn("abc.def", dumped)
            self.assertNotIn("should-not-leak", dumped)
            with self.assertRaises(PermanentError):
                reopened.record_approval(
                    run.run_id,
                    "writes",
                    scope=SCOPE_SIMULATED,
                    label=LABEL_SIMULATED,
                    approved_by="demo-simulator",
                    note="token=still-secret",
                )
            self.assertFalse(
                reopened.has_approval(run.run_id, "writes", scope=SCOPE_SIMULATED)
            )
            again, created_again = reopened.create_or_get_run(
                source="linear",
                ticket_id="LIN-101",
                idempotency_key="offline:linear:LIN-101",
                mode="offline",
            )
            self.assertFalse(created_again)
            self.assertEqual(again.run_id, run.run_id)
            reopened.close()


if __name__ == "__main__":
    unittest.main()
