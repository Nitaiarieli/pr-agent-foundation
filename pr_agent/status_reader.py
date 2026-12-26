"""Read-only snapshot of a prototype data store.

This module never creates, modifies, or deletes the selected store. It does
not measure operating-system processes, so liveness is always reported as
unknown.

SQLite WAL readers can update WAL/SHM sidecar lock state. This reader
refuses WAL-mode stores and stores with WAL/SHM sidecars rather than risk
mutating them. It does not use immutable mode, because that can hide
current WAL frames and present stale checkpointed data as current.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pr_agent.invariants import (
    KIND_DEPS,
    KIND_MERGE,
    KIND_WRITES,
    MODE_DEMO,
    MODE_OFFLINE,
    expected_approval_for_mode,
)
from pr_agent.redact import redact_obj, redact_text
from pr_agent.states import State

LIVE_INTEGRATIONS_NOTICE = (
    "Live Slack, Linear, model, Git, and pull-request integrations are NOT wired."
)
LIVENESS_UNKNOWN = "unknown"
LIVENESS_NOTICE = (
    "Liveness is unknown. A persisted workflow state is not evidence that a "
    "process is currently running. This view does not measure processes."
)
READ_ONLY_NOTICE = (
    "Read-only view. It does not start runs, record approvals, or merge."
)
WAL_REFUSAL = (
    "refusing to open store: SQLite WAL mode or WAL/SHM sidecar files are present. "
    "A read-only open cannot be guaranteed without mutating those sidecars. "
    "This view does not use immutable mode, because that can ignore current WAL "
    "data and present stale checkpointed content as current."
)
WAL_CONCURRENCY_NOTICE = (
    "WAL/sidecar precheck and the later SQLite open are not atomic. If another "
    "process changes the store between those steps, this reader cannot guarantee "
    "a non-mutating open or that the displayed rows are current."
)

SQLITE_HEADER_PREFIX = b"SQLite format 3\x00"
WAL_FORMAT_VERSION = 2

REQUIRED_TABLES = {
    "runs": {
        "run_id",
        "source",
        "ticket_id",
        "mode",
        "state",
        "updated_at",
    },
    "audit_events": {
        "event_id",
        "run_id",
        "ts",
        "event_type",
        "actor",
        "state",
    },
    "approvals": {
        "run_id",
        "kind",
        "scope",
        "label",
        "approved_by",
        "approved_at",
    },
}

PENDING_BY_STATE = {
    State.AWAITING_WRITE_APPROVAL.value: KIND_WRITES,
    State.AWAITING_MERGE_APPROVAL.value: KIND_MERGE,
    State.BLOCKED.value: KIND_DEPS,
}

BUSY_MARKERS = ("locked", "busy")


@dataclass
class RunStatus:
    store_path: str
    run_id: str
    source: str
    ticket_id: str
    mode: str
    mode_label: str
    state: str
    pending_approval: str
    approval_status: str
    last_event: str
    last_event_at: str
    last_recorded_actor: str
    liveness: str = LIVENESS_UNKNOWN
    updated_at: str = ""
    recorded_approvals: list[str] = field(default_factory=list)

    def row_key(self) -> str:
        return row_key(self.store_path, self.run_id)

    def to_dict(self) -> dict[str, Any]:
        return redact_obj(
            {
                "store_path": self.store_path,
                "run_id": self.run_id,
                "row_key": self.row_key(),
                "source": self.source,
                "ticket_id": self.ticket_id,
                "mode": self.mode,
                "mode_label": self.mode_label,
                "state": self.state,
                "pending_approval": self.pending_approval,
                "approval_status": self.approval_status,
                "last_event": self.last_event,
                "last_event_at": self.last_event_at,
                "last_recorded_actor": self.last_recorded_actor,
                "liveness": self.liveness,
                "updated_at": self.updated_at,
                "recorded_approvals": list(self.recorded_approvals),
            }
        )


@dataclass
class StoreSnapshot:
    selected_path: str
    ok: bool
    message: str
    stores_read: list[str] = field(default_factory=list)
    runs: list[RunStatus] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    partial: bool = False
    errors: list[str] = field(default_factory=list)
    illustrative: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "selected_path": self.selected_path,
            "ok": self.ok,
            "partial": self.partial,
            "illustrative": self.illustrative,
            "message": redact_text(self.message),
            "stores_read": list(self.stores_read),
            "runs": [run.to_dict() for run in self.runs],
            "notices": list(self.notices),
            "errors": [redact_text(item) for item in self.errors],
        }


def row_key(store_path: str, run_id: str) -> str:
    return f"{store_path}::{run_id}"


def should_apply_read_result(
    *,
    closed: bool,
    current_generation: int,
    result_generation: int,
    current_path: str,
    result_path: str,
) -> bool:
    if closed:
        return False
    if result_generation != current_generation:
        return False
    if result_path != current_path:
        return False
    return True


def read_status(selected_path: str | Path) -> StoreSnapshot:
    try:
        return _read_status(selected_path)
    except Exception as exc:
        path = Path(selected_path)
        return StoreSnapshot(
            selected_path=str(path),
            ok=False,
            message=f"unexpected reader error: {exc}",
            notices=_notices(),
        )


def _read_status(selected_path: str | Path) -> StoreSnapshot:
    path = Path(selected_path)
    notices = _notices()
    if not path.exists():
        return StoreSnapshot(
            selected_path=str(path),
            ok=False,
            message="selected path does not exist",
            notices=notices,
        )

    try:
        db_paths = discover_store_files(path)
    except OSError as exc:
        return StoreSnapshot(
            selected_path=str(path),
            ok=False,
            message=f"could not inspect selected path: {exc}",
            notices=notices,
        )

    if not db_paths:
        return StoreSnapshot(
            selected_path=str(path),
            ok=False,
            message="no existing workflow.sqlite store found at the selected path",
            notices=notices,
        )

    runs: list[RunStatus] = []
    stores_read: list[str] = []
    errors: list[str] = []
    for db_path in db_paths:
        try:
            store_runs = _read_one_store(db_path)
        except StoreReadError as exc:
            errors.append(f"{db_path}: {exc}")
            continue
        stores_read.append(str(db_path))
        runs.extend(store_runs)

    if errors and not stores_read:
        return StoreSnapshot(
            selected_path=str(path),
            ok=False,
            message="read failed: " + "; ".join(errors),
            notices=notices,
            errors=errors,
        )

    if errors:
        message = (
            f"partial read: {len(runs)} recorded run(s) from {len(stores_read)} "
            f"store(s); some stores could not be read: " + "; ".join(errors)
        )
        return StoreSnapshot(
            selected_path=str(path),
            ok=False,
            partial=True,
            message=message,
            stores_read=stores_read,
            runs=runs,
            notices=notices,
            errors=errors,
        )

    return StoreSnapshot(
        selected_path=str(path),
        ok=True,
        message=f"read {len(runs)} recorded run(s) from {len(stores_read)} store(s)",
        stores_read=stores_read,
        runs=runs,
        notices=notices,
    )


def discover_store_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    found: list[Path] = []
    direct = path / "workflow.sqlite"
    if direct.is_file():
        found.append(direct)
    for child in sorted(path.iterdir(), key=lambda item: item.name):
        candidate = child / "workflow.sqlite"
        if child.is_dir() and candidate.is_file():
            found.append(candidate)
    return found


def wal_refusal_reason(db_path: Path) -> str | None:
    wal_path = Path(str(db_path) + "-wal")
    shm_path = Path(str(db_path) + "-shm")
    if wal_path.exists() or shm_path.exists():
        return WAL_REFUSAL
    try:
        with db_path.open("rb") as handle:
            header = handle.read(20)
    except OSError as exc:
        raise StoreReadError(f"could not read store header: {exc}") from exc
    if len(header) >= 20 and header.startswith(SQLITE_HEADER_PREFIX):
        if header[18] == WAL_FORMAT_VERSION or header[19] == WAL_FORMAT_VERSION:
            return WAL_REFUSAL
    return None


class StoreReadError(Exception):
    """Raised when a store cannot be read safely."""


def _read_one_store(db_path: Path) -> list[RunStatus]:
    refusal = wal_refusal_reason(db_path)
    if refusal:
        raise StoreReadError(refusal)
    conn = _connect_readonly(db_path)
    try:
        _assert_compatible(conn)
        runs = conn.execute(
            """
            SELECT run_id, source, ticket_id, mode, state, updated_at
            FROM runs
            ORDER BY updated_at, run_id
            """
        ).fetchall()
        results: list[RunStatus] = []
        for row in runs:
            results.append(_run_status(conn, db_path, row))
        return results
    except sqlite3.Error as exc:
        raise StoreReadError(_sqlite_message(exc)) from exc
    finally:
        conn.close()


def _connect_readonly(db_path: Path) -> sqlite3.Connection:
    # Only non-WAL stores reach this point. mode=ro refuses to create a missing
    # database. query_only blocks writes on this connection. immutable is not
    # used, because it can hide current WAL data.
    uri = db_path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=0.5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        return conn
    except sqlite3.Error as exc:
        raise StoreReadError(_sqlite_message(exc)) from exc


def _assert_compatible(conn: sqlite3.Connection) -> None:
    tables = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    missing_tables = [name for name in REQUIRED_TABLES if name not in tables]
    if missing_tables:
        raise StoreReadError(
            "incompatible store: missing table(s) " + ", ".join(missing_tables)
        )
    for table, required in REQUIRED_TABLES.items():
        columns = {
            row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        missing_columns = sorted(required - columns)
        if missing_columns:
            raise StoreReadError(
                f"incompatible store: {table} missing column(s) "
                + ", ".join(missing_columns)
            )


def _run_status(conn: sqlite3.Connection, db_path: Path, row: sqlite3.Row) -> RunStatus:
    run_id = str(row["run_id"])
    mode = str(row["mode"] or "")
    state = str(row["state"] or "")
    approvals = _recorded_approvals(conn, run_id)
    last_event, last_event_at, last_actor = _last_event(conn, run_id)
    pending, approval_status = _approval_view(mode, state, approvals)
    return RunStatus(
        store_path=str(db_path),
        run_id=run_id,
        source=str(row["source"] or ""),
        ticket_id=str(row["ticket_id"] or ""),
        mode=mode,
        mode_label=_mode_label(mode),
        state=state,
        pending_approval=pending,
        approval_status=approval_status,
        last_event=last_event,
        last_event_at=last_event_at,
        last_recorded_actor=last_actor,
        liveness=LIVENESS_UNKNOWN,
        updated_at=str(row["updated_at"] or ""),
        recorded_approvals=approvals,
    )


def _recorded_approvals(conn: sqlite3.Connection, run_id: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT kind, scope, label
        FROM approvals
        WHERE run_id = ?
        ORDER BY kind, scope
        """,
        (run_id,),
    ).fetchall()
    return [f"{row['kind']}:{row['scope']}:{row['label']}" for row in rows]


def _last_event(conn: sqlite3.Connection, run_id: str) -> tuple[str, str, str]:
    row = conn.execute(
        """
        SELECT event_type, actor, ts
        FROM audit_events
        WHERE run_id = ?
        ORDER BY event_id DESC
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if row is None:
        return ("unavailable", "unavailable", "unavailable")
    return (
        str(row["event_type"] or "unavailable"),
        str(row["ts"] or "unavailable"),
        str(row["actor"] or "unavailable"),
    )


def _approval_view(mode: str, state: str, recorded: list[str]) -> tuple[str, str]:
    kind = PENDING_BY_STATE.get(state)
    if kind is None:
        return "none", "not waiting for approval"
    try:
        scope, label = expected_approval_for_mode(mode)
    except ValueError:
        return "unknown", "approval status unknown for unrecognized mode"
    token = f"{kind}:{scope}:{label}"
    if token in recorded:
        return (
            "none",
            f"{kind} approval recorded; run not resumed",
        )
    return kind, f"awaiting {kind} approval"


def _mode_label(mode: str) -> str:
    if mode == MODE_DEMO:
        return "simulated demo"
    if mode == MODE_OFFLINE:
        return "offline"
    if not mode:
        return "unavailable"
    return f"unrecognized ({mode})"


def _sqlite_message(exc: sqlite3.Error) -> str:
    text = str(exc).lower()
    if any(marker in text for marker in BUSY_MARKERS):
        return "store is busy or locked"
    if "readonly" in text or "read-only" in text or "unable to open" in text:
        return f"could not open store read-only: {exc}"
    return f"could not read store: {exc}"


def _notices() -> list[str]:
    return [
        LIVE_INTEGRATIONS_NOTICE,
        LIVENESS_NOTICE,
        READ_ONLY_NOTICE,
        WAL_REFUSAL,
        WAL_CONCURRENCY_NOTICE,
    ]


def snapshot_json(snapshot: StoreSnapshot) -> str:
    return json.dumps(snapshot.to_dict(), indent=2)
