"""Durable SQLite store for runs, audit events, step results, and approvals."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from pr_agent.clock import Clock, SystemClock, isoformat
from pr_agent.errors import NotFoundError, PermanentError
from pr_agent.invariants import (
    KNOWN_KINDS,
    KNOWN_MODES,
    KNOWN_SCOPES,
    expected_approval_for_mode,
)
from pr_agent.redact import redact_obj, redact_text
from pr_agent.types import RunRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    ticket_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    state TEXT NOT NULL,
    context_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_error TEXT,
    failed_step TEXT,
    resume_state TEXT
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    state TEXT,
    detail_json TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE TABLE IF NOT EXISTS step_results (
    run_id TEXT NOT NULL,
    step_name TEXT NOT NULL,
    result_json TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    PRIMARY KEY (run_id, step_name),
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE TABLE IF NOT EXISTS approvals (
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    scope TEXT NOT NULL,
    label TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    note TEXT,
    PRIMARY KEY (run_id, kind, scope),
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);
"""


class Store:
    def __init__(self, db_path: Path, clock: Clock | None = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock or SystemClock()
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def create_or_get_run(
        self, *, source: str, ticket_id: str, idempotency_key: str, mode: str
    ) -> tuple[RunRecord, bool]:
        if mode not in KNOWN_MODES:
            raise PermanentError(f"unknown execution mode: {mode}")
        existing = self.get_run_by_idempotency_key(idempotency_key)
        if existing is not None:
            if existing.mode != mode:
                raise PermanentError(
                    f"idempotency key {idempotency_key} belongs to mode {existing.mode}"
                )
            return existing, False
        now = isoformat(self.clock.now())
        run = RunRecord(
            run_id=str(uuid4()),
            idempotency_key=idempotency_key,
            source=source,
            ticket_id=ticket_id,
            mode=mode,
            state="received",
            context={},
            created_at=now,
            updated_at=now,
        )
        self._conn.execute(
            """
            INSERT INTO runs (
                run_id, idempotency_key, source, ticket_id, mode, state, context_json,
                created_at, updated_at, last_error, failed_step, resume_state
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run.run_id,
                run.idempotency_key,
                run.source,
                run.ticket_id,
                run.mode,
                run.state,
                json.dumps(run.context),
                run.created_at,
                run.updated_at,
                None,
                None,
                None,
            ),
        )
        self._conn.commit()
        self.append_audit(
            run.run_id,
            event_type="run_created",
            actor="workflow",
            state=run.state,
            detail={
                "source": source,
                "ticket_id": ticket_id,
                "mode": mode,
                "idempotency_key": idempotency_key,
            },
        )
        return run, True

    def get_run(self, run_id: str) -> RunRecord:
        row = self._conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"run not found: {run_id}")
        return self._row_to_run(row)

    def get_run_by_idempotency_key(self, idempotency_key: str) -> RunRecord | None:
        row = self._conn.execute(
            "SELECT * FROM runs WHERE idempotency_key = ?", (idempotency_key,)
        ).fetchone()
        if row is None:
            return None
        return self._row_to_run(row)

    def list_runs(self) -> list[RunRecord]:
        rows = self._conn.execute("SELECT * FROM runs ORDER BY created_at, run_id").fetchall()
        return [self._row_to_run(row) for row in rows]

    def save_run(self, run: RunRecord) -> None:
        run.updated_at = isoformat(self.clock.now())
        self._conn.execute(
            """
            UPDATE runs SET
                state = ?,
                context_json = ?,
                updated_at = ?,
                last_error = ?,
                failed_step = ?,
                resume_state = ?
            WHERE run_id = ?
            """,
            (
                run.state,
                json.dumps(redact_obj(run.context)),
                run.updated_at,
                redact_text(run.last_error) if run.last_error else None,
                run.failed_step,
                run.resume_state,
                run.run_id,
            ),
        )
        self._conn.commit()

    def append_audit(
        self,
        run_id: str,
        *,
        event_type: str,
        actor: str,
        state: str | None,
        detail: dict[str, Any],
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO audit_events (run_id, ts, event_type, actor, state, detail_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                isoformat(self.clock.now()),
                event_type,
                actor,
                state,
                json.dumps(redact_obj(detail)),
            ),
        )
        self._conn.commit()

    def list_audit(self, run_id: str) -> list[dict[str, Any]]:
        self.get_run(run_id)
        rows = self._conn.execute(
            "SELECT * FROM audit_events WHERE run_id = ? ORDER BY event_id",
            (run_id,),
        ).fetchall()
        events = []
        for row in rows:
            events.append(
                {
                    "event_id": row["event_id"],
                    "run_id": row["run_id"],
                    "ts": row["ts"],
                    "event_type": row["event_type"],
                    "actor": row["actor"],
                    "state": row["state"],
                    "detail": json.loads(row["detail_json"]),
                }
            )
        return events

    def get_step_result(self, run_id: str, step_name: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT result_json FROM step_results WHERE run_id = ? AND step_name = ?",
            (run_id, step_name),
        ).fetchone()
        if row is None:
            return None
        return json.loads(row["result_json"])

    def save_step_result(self, run_id: str, step_name: str, result: dict[str, Any]) -> None:
        self._conn.execute(
            """
            INSERT INTO step_results (run_id, step_name, result_json, completed_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(run_id, step_name) DO UPDATE SET
                result_json = excluded.result_json,
                completed_at = excluded.completed_at
            """,
            (run_id, step_name, json.dumps(redact_obj(result)), isoformat(self.clock.now())),
        )
        self._conn.commit()

    def record_approval(
        self,
        run_id: str,
        kind: str,
        *,
        scope: str,
        label: str,
        approved_by: str,
        note: str = "",
        event_type: str = "approval_recorded",
    ) -> None:
        run = self.get_run(run_id)
        self._assert_approval_invariants(run.mode, kind=kind, scope=scope, label=label)
        safe_note = redact_text(note)
        self._conn.execute(
            """
            INSERT INTO approvals (
                run_id, kind, scope, label, approved_by, approved_at, note
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id, kind, scope) DO UPDATE SET
                label = excluded.label,
                approved_by = excluded.approved_by,
                approved_at = excluded.approved_at,
                note = excluded.note
            """,
            (
                run_id,
                kind,
                scope,
                label,
                approved_by,
                isoformat(self.clock.now()),
                safe_note,
            ),
        )
        self._conn.commit()
        self.append_audit(
            run_id,
            event_type=event_type,
            actor=approved_by,
            state=self.get_run(run_id).state,
            detail={
                "kind": kind,
                "scope": scope,
                "label": label,
                "note": safe_note,
                "live_authorization": False,
            },
        )

    def has_approval(self, run_id: str, kind: str, *, scope: str) -> bool:
        run = self.get_run(run_id)
        expected_scope, expected_label = expected_approval_for_mode(run.mode)
        if kind not in KNOWN_KINDS or scope != expected_scope:
            return False
        row = self._conn.execute(
            """
            SELECT label FROM approvals
            WHERE run_id = ? AND kind = ? AND scope = ?
            """,
            (run_id, kind, scope),
        ).fetchone()
        if row is None:
            return False
        return row["label"] == expected_label

    def _assert_approval_invariants(
        self, mode: str, *, kind: str, scope: str, label: str
    ) -> None:
        if kind not in KNOWN_KINDS:
            raise PermanentError(f"unknown approval kind: {kind}")
        if scope not in KNOWN_SCOPES:
            raise PermanentError(f"unknown approval scope: {scope}")
        expected_scope, expected_label = expected_approval_for_mode(mode)
        if scope != expected_scope or label != expected_label:
            raise PermanentError(
                "approval scope/label does not match run mode; "
                "simulated and user approvals cannot be mixed"
            )

    def list_approvals(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM approvals WHERE run_id = ? ORDER BY kind, scope",
            (run_id,),
        ).fetchall()
        return [
            {
                "kind": row["kind"],
                "scope": row["scope"],
                "label": row["label"],
                "approved_by": row["approved_by"],
                "approved_at": row["approved_at"],
                "note": row["note"],
                "live_authorization": False,
            }
            for row in rows
        ]

    def _row_to_run(self, row: sqlite3.Row) -> RunRecord:
        return RunRecord(
            run_id=row["run_id"],
            idempotency_key=row["idempotency_key"],
            source=row["source"],
            ticket_id=row["ticket_id"],
            mode=row["mode"],
            state=row["state"],
            context=json.loads(row["context_json"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_error=row["last_error"],
            failed_step=row["failed_step"],
            resume_state=row["resume_state"],
        )
