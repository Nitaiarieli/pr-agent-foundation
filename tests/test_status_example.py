import inspect
import tempfile
import unittest
from pathlib import Path

from pr_agent import status_reader
from pr_agent.states import State
from pr_agent.status_example import (
    ILLUSTRATIVE_AGENT,
    ILLUSTRATIVE_MODE_LABEL,
    ILLUSTRATIVE_NOTICE,
    ILLUSTRATIVE_SAMPLE_RUN_ID,
    ILLUSTRATIVE_STAGES,
    ILLUSTRATIVE_STORE_PATH,
    illustrative_example_snapshot,
)
from pr_agent.status_reader import (
    LIVE_INTEGRATIONS_NOTICE,
    LIVENESS_UNKNOWN,
    WAL_CONCURRENCY_NOTICE,
    WAL_REFUSAL,
    read_status,
)


class StatusExampleTests(unittest.TestCase):
    def test_example_is_in_memory_and_covers_ticket_to_pr_stages(self) -> None:
        snapshot = illustrative_example_snapshot()
        self.assertTrue(snapshot.ok)
        self.assertTrue(snapshot.illustrative)
        self.assertEqual(snapshot.selected_path, ILLUSTRATIVE_STORE_PATH)
        self.assertEqual(snapshot.stores_read, [])
        states = [run.state for run in snapshot.runs]
        self.assertEqual(states, [stage[0] for stage in ILLUSTRATIVE_STAGES])
        self.assertIn(State.RECEIVED.value, states)
        self.assertIn(State.AWAITING_WRITE_APPROVAL.value, states)
        self.assertIn(State.PR_OPEN.value, states)
        self.assertIn(State.AWAITING_MERGE_APPROVAL.value, states)
        self.assertIn(State.COMPLETED.value, states)
        self.assertTrue(
            all(run.run_id.startswith(ILLUSTRATIVE_SAMPLE_RUN_ID) for run in snapshot.runs)
        )

    def test_every_example_row_is_labeled_illustrative_and_not_live(self) -> None:
        snapshot = illustrative_example_snapshot()
        self.assertIn(ILLUSTRATIVE_NOTICE, snapshot.notices)
        self.assertIn(LIVE_INTEGRATIONS_NOTICE, snapshot.notices)
        self.assertIn("not a real active agent", snapshot.message)
        for run in snapshot.runs:
            self.assertEqual(run.mode_label, ILLUSTRATIVE_MODE_LABEL)
            self.assertEqual(run.mode, "illustrative")
            self.assertEqual(run.liveness, LIVENESS_UNKNOWN)
            self.assertEqual(run.last_recorded_actor, ILLUSTRATIVE_AGENT)
            self.assertIn("not a real active agent", run.last_recorded_actor)
            self.assertEqual(run.store_path, ILLUSTRATIVE_STORE_PATH)
            self.assertEqual(run.ticket_id, "LIN-101")

    def test_failed_store_reads_do_not_substitute_example_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing-store"
            snapshot = read_status(missing)
            self.assertFalse(snapshot.ok)
            self.assertFalse(snapshot.illustrative)
            self.assertEqual(snapshot.runs, [])
            self.assertNotIn(ILLUSTRATIVE_STORE_PATH, snapshot.selected_path)
            self.assertNotIn("ILLUSTRATIVE EXAMPLE", snapshot.message)

            empty = Path(tmp) / "empty"
            empty.mkdir()
            empty_snapshot = read_status(empty)
            self.assertFalse(empty_snapshot.ok)
            self.assertFalse(empty_snapshot.illustrative)
            self.assertEqual(empty_snapshot.runs, [])

    def test_store_reader_does_not_build_or_import_the_example(self) -> None:
        source = inspect.getsource(status_reader)
        self.assertNotIn("status_example", source)
        self.assertNotIn("illustrative_example_snapshot", source)
        self.assertNotIn(ILLUSTRATIVE_STORE_PATH, source)

    def test_reader_notices_include_wal_concurrency_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = read_status(Path(tmp) / "no-such")
            self.assertIn(WAL_REFUSAL, snapshot.notices)
            self.assertIn(WAL_CONCURRENCY_NOTICE, snapshot.notices)
            self.assertIn("cannot guarantee", WAL_CONCURRENCY_NOTICE)


if __name__ == "__main__":
    unittest.main()
