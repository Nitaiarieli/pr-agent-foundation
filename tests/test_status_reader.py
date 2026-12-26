import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pr_agent.approval import LABEL_SIMULATED, LABEL_USER, SCOPE_SIMULATED, SCOPE_USER
from pr_agent.clock import FrozenClock
from pr_agent.status_reader import (
    LIVENESS_UNKNOWN,
    LIVE_INTEGRATIONS_NOTICE,
    WAL_REFUSAL,
    discover_store_files,
    read_status,
    row_key,
    should_apply_read_result,
)
from pr_agent.store import Store

SCHEMA = """
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    ticket_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    state TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE audit_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    state TEXT
);
CREATE TABLE approvals (
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    scope TEXT NOT NULL,
    label TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    approved_at TEXT NOT NULL
);
"""


def _fingerprint(path: Path) -> tuple[object, ...]:
    if not path.exists():
        return ("missing",)
    stat = path.stat()
    payload = path.read_bytes() if path.is_file() else b""
    return (stat.st_size, stat.st_mtime_ns, payload)


def _store_fingerprints(db_path: Path) -> dict[str, tuple[object, ...]]:
    return {
        "db": _fingerprint(db_path),
        "wal": _fingerprint(Path(str(db_path) + "-wal")),
        "shm": _fingerprint(Path(str(db_path) + "-shm")),
        "journal": _fingerprint(Path(str(db_path) + "-journal")),
    }


def write_delete_mode_store(
    db_path: Path,
    *,
    run_id: str = "run-1",
    source: str = "linear",
    ticket_id: str = "LIN-101",
    mode: str = "offline",
    state: str = "awaiting_write_approval",
    event_type: str = "approval_required",
    actor: str = "workflow",
    approval: tuple[str, str, str] | None = None,
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode = DELETE")
    conn.executescript(SCHEMA)
    conn.execute(
        """
        INSERT INTO runs (run_id, source, ticket_id, mode, state, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (run_id, source, ticket_id, mode, state, "2026-01-01T00:00:00+00:00"),
    )
    conn.execute(
        """
        INSERT INTO audit_events (run_id, ts, event_type, actor, state)
        VALUES (?, ?, ?, ?, ?)
        """,
        (run_id, "2026-01-01T00:00:01+00:00", event_type, actor, state),
    )
    if approval is not None:
        kind, scope, label = approval
        conn.execute(
            """
            INSERT INTO approvals (
                run_id, kind, scope, label, approved_by, approved_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                kind,
                scope,
                label,
                "operator",
                "2026-01-01T00:00:02+00:00",
            ),
        )
    conn.commit()
    conn.close()


class StatusReaderTests(unittest.TestCase):
    def test_missing_path_is_reported_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "no-such-store"
            snapshot = read_status(missing)
            self.assertFalse(snapshot.ok)
            self.assertFalse(snapshot.illustrative)
            self.assertIn("does not exist", snapshot.message)
            self.assertEqual(snapshot.runs, [])
            self.assertFalse(missing.exists())

    def test_empty_directory_is_not_created_or_modified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            before = sorted(path.name for path in root.iterdir())
            snapshot = read_status(root)
            after = sorted(path.name for path in root.iterdir())
            self.assertFalse(snapshot.ok)
            self.assertIn("no existing workflow.sqlite", snapshot.message)
            self.assertEqual(before, after)

    def test_reads_offline_run_pending_approval_and_last_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.sqlite"
            write_delete_mode_store(db_path)
            before = _store_fingerprints(db_path)

            snapshot = read_status(db_path)
            self.assertTrue(snapshot.ok)
            self.assertFalse(snapshot.partial)
            self.assertEqual(len(snapshot.runs), 1)
            recorded = snapshot.runs[0]
            self.assertEqual(recorded.source, "linear")
            self.assertEqual(recorded.ticket_id, "LIN-101")
            self.assertEqual(recorded.mode_label, "offline")
            self.assertEqual(recorded.state, "awaiting_write_approval")
            self.assertEqual(recorded.pending_approval, "writes")
            self.assertEqual(recorded.approval_status, "awaiting writes approval")
            self.assertEqual(recorded.last_event, "approval_required")
            self.assertTrue(recorded.last_event_at)
            self.assertEqual(recorded.last_recorded_actor, "workflow")
            self.assertEqual(recorded.liveness, LIVENESS_UNKNOWN)
            self.assertEqual(recorded.row_key(), row_key(str(db_path), "run-1"))
            self.assertIn(LIVE_INTEGRATIONS_NOTICE, snapshot.notices)
            self.assertEqual(_store_fingerprints(db_path), before)
            self.assertFalse(Path(str(db_path) + "-wal").exists())
            self.assertFalse(Path(str(db_path) + "-shm").exists())

    def test_recorded_approval_is_not_treated_as_a_resumed_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.sqlite"
            write_delete_mode_store(
                db_path,
                source="slack",
                ticket_id="SLACK-42",
                approval=("writes", SCOPE_USER, LABEL_USER),
            )

            recorded = read_status(db_path).runs[0]
            self.assertEqual(recorded.state, "awaiting_write_approval")
            self.assertEqual(recorded.pending_approval, "none")
            self.assertEqual(
                recorded.approval_status,
                "writes approval recorded; run not resumed",
            )
            self.assertEqual(recorded.liveness, LIVENESS_UNKNOWN)

    def test_resumed_run_is_not_labeled_as_waiting_or_unresumed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.sqlite"
            write_delete_mode_store(
                db_path,
                state="planning",
                event_type="state_changed",
                approval=("writes", SCOPE_USER, LABEL_USER),
            )
            recorded = read_status(db_path).runs[0]
            self.assertEqual(recorded.state, "planning")
            self.assertEqual(recorded.pending_approval, "none")
            self.assertEqual(recorded.approval_status, "not waiting for approval")

    def test_demo_mode_is_labeled_simulated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "demo-session"
            db_path = session / "workflow.sqlite"
            write_delete_mode_store(
                db_path,
                mode="demo",
                approval=("writes", SCOPE_SIMULATED, LABEL_SIMULATED),
            )

            snapshot = read_status(Path(tmp))
            self.assertTrue(snapshot.ok)
            self.assertEqual(snapshot.runs[0].mode_label, "simulated demo")
            self.assertEqual(
                snapshot.runs[0].approval_status,
                "writes approval recorded; run not resumed",
            )
            self.assertEqual(discover_store_files(Path(tmp)), [db_path])

    def test_incompatible_store_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.sqlite"
            conn = sqlite3.connect(db_path)
            conn.execute("PRAGMA journal_mode = DELETE")
            conn.execute("CREATE TABLE unrelated (id INTEGER)")
            conn.commit()
            conn.close()
            snapshot = read_status(db_path)
            self.assertFalse(snapshot.ok)
            self.assertFalse(snapshot.illustrative)
            self.assertIn("incompatible store", snapshot.message)
            self.assertEqual(snapshot.runs, [])

    def test_busy_store_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.sqlite"
            write_delete_mode_store(db_path, state="received", event_type="received")

            locker = sqlite3.connect(db_path, timeout=0.1)
            locker.execute("PRAGMA journal_mode = DELETE")
            locker.execute("BEGIN EXCLUSIVE")
            try:
                snapshot = read_status(db_path)
            finally:
                locker.rollback()
                locker.close()
            self.assertFalse(snapshot.ok)
            self.assertIn("busy or locked", snapshot.message)

    def test_wal_store_is_refused_without_mutating_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.sqlite"
            store = Store(db_path, clock=FrozenClock())
            run, _created = store.create_or_get_run(
                source="linear",
                ticket_id="LIN-101",
                idempotency_key="offline:linear:LIN-101",
                mode="offline",
            )
            run.state = "awaiting_write_approval"
            store.save_run(run)
            store.close()
            before = _store_fingerprints(db_path)
            listing_before = sorted(path.name for path in Path(tmp).iterdir())

            snapshot = read_status(db_path)
            self.assertFalse(snapshot.ok)
            self.assertFalse(snapshot.illustrative)
            self.assertIn(WAL_REFUSAL, snapshot.message)
            self.assertEqual(snapshot.runs, [])
            self.assertEqual(_store_fingerprints(db_path), before)
            self.assertEqual(
                sorted(path.name for path in Path(tmp).iterdir()),
                listing_before,
            )

    def test_wal_header_without_sidecars_is_refused_and_does_not_create_sidecars(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.sqlite"
            write_delete_mode_store(db_path)
            header = bytearray(db_path.read_bytes())
            header[18] = 2
            header[19] = 2
            db_path.write_bytes(header)
            before = _store_fingerprints(db_path)

            snapshot = read_status(db_path)
            self.assertFalse(snapshot.ok)
            self.assertIn(WAL_REFUSAL, snapshot.message)
            self.assertEqual(_store_fingerprints(db_path), before)
            self.assertFalse(Path(str(db_path) + "-wal").exists())
            self.assertFalse(Path(str(db_path) + "-shm").exists())

    def test_partial_read_is_labeled_and_keeps_successful_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / "offline-session" / "workflow.sqlite"
            bad = root / "broken-session" / "workflow.sqlite"
            write_delete_mode_store(good, run_id="good-run")
            bad.parent.mkdir()
            conn = sqlite3.connect(bad)
            conn.execute("PRAGMA journal_mode = DELETE")
            conn.execute("CREATE TABLE unrelated (id INTEGER)")
            conn.commit()
            conn.close()

            snapshot = read_status(root)
            self.assertFalse(snapshot.ok)
            self.assertTrue(snapshot.partial)
            self.assertIn("partial read", snapshot.message)
            self.assertEqual(len(snapshot.runs), 1)
            self.assertEqual(snapshot.runs[0].run_id, "good-run")
            self.assertTrue(snapshot.errors)

    def test_row_keys_include_store_path_and_run_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "one" / "workflow.sqlite"
            second = root / "two" / "workflow.sqlite"
            write_delete_mode_store(first, run_id="shared-run")
            write_delete_mode_store(second, run_id="shared-run")

            snapshot = read_status(root)
            self.assertTrue(snapshot.ok)
            keys = {run.row_key() for run in snapshot.runs}
            self.assertEqual(
                keys,
                {
                    row_key(str(first), "shared-run"),
                    row_key(str(second), "shared-run"),
                },
            )
            self.assertEqual(len(keys), 2)

    def test_unexpected_reader_error_is_returned_as_a_failed_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_delete_mode_store(root / "workflow.sqlite")
            with patch(
                "pr_agent.status_reader.discover_store_files",
                side_effect=RuntimeError("boom"),
            ):
                snapshot = read_status(root)
            self.assertFalse(snapshot.ok)
            self.assertIn("unexpected reader error", snapshot.message)
            self.assertIn("boom", snapshot.message)
            self.assertEqual(snapshot.runs, [])
            self.assertIn(LIVENESS_UNKNOWN, " ".join(snapshot.notices).lower())

    def test_stale_or_closed_reads_are_not_applied(self) -> None:
        self.assertTrue(
            should_apply_read_result(
                closed=False,
                current_generation=2,
                result_generation=2,
                current_path="C:/stores/a",
                result_path="C:/stores/a",
            )
        )
        self.assertFalse(
            should_apply_read_result(
                closed=True,
                current_generation=2,
                result_generation=2,
                current_path="C:/stores/a",
                result_path="C:/stores/a",
            )
        )
        self.assertFalse(
            should_apply_read_result(
                closed=False,
                current_generation=3,
                result_generation=2,
                current_path="C:/stores/a",
                result_path="C:/stores/a",
            )
        )
        self.assertFalse(
            should_apply_read_result(
                closed=False,
                current_generation=2,
                result_generation=2,
                current_path="C:/stores/b",
                result_path="C:/stores/a",
            )
        )


if __name__ == "__main__":
    unittest.main()
