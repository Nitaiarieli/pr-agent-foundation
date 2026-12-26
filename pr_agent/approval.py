"""Approval policy with isolated simulated and explicit user scopes.

Simulated demo/replay approvals are local labels for the offline prototype.
They never create, reuse, or substitute for real user authorization.
Future live integrations must collect fresh explicit user authorization and
must ignore every simulated record.
"""

from __future__ import annotations

from pr_agent.errors import ApprovalRequired, PermanentError
from pr_agent.invariants import (
    KIND_DEPS,
    KIND_MERGE,
    KIND_WRITES,
    KNOWN_KINDS,
    KNOWN_MODES,
    LABEL_SIMULATED,
    LABEL_USER,
    MODE_DEMO,
    MODE_OFFLINE,
    SCOPE_SIMULATED,
    SCOPE_USER,
    expected_approval_for_mode,
)
from pr_agent.store import Store

SIMULATED_DISCLAIMER = (
    "SIMULATED approval for offline demo/replay only. "
    "This record is not user authorization and must never be reused or "
    "accepted by a live integration."
)

# Adapter operations that count as external writes even in the fake world.
EXTERNAL_WRITE_OPS = {
    "pr_create",
    "pr_update",
    "pr_comment",
    "repo_push",
}


def scope_for_mode(mode: str) -> str:
    scope, _label = expected_approval_for_mode(mode)
    return scope


def is_live_authorization(_approval: dict) -> bool:
    """Live integrations must treat every prototype approval as non-authoritative.

    Simulated records are never live authorization. Explicit prototype records
    are local-only and still require fresh user authorization before any future
    live write, merge, or dependency use.
    """
    return False


class ApprovalPolicy:
    def __init__(self, store: Store, mode: str = MODE_OFFLINE) -> None:
        if mode not in KNOWN_MODES:
            raise ValueError(f"unknown execution mode: {mode}")
        self.store = store
        self.mode = mode
        self.scope = scope_for_mode(mode)

    def require(self, run_id: str, kind: str) -> None:
        if kind not in KNOWN_KINDS:
            raise ValueError(f"unknown approval kind: {kind}")
        self._assert_run_mode(run_id)
        if not self.store.has_approval(run_id, kind, scope=self.scope):
            raise ApprovalRequired(kind)

    def require_external_write(self, run_id: str, operation: str) -> None:
        if operation not in EXTERNAL_WRITE_OPS:
            raise ValueError(f"unknown external write operation: {operation}")
        self.require(run_id, KIND_WRITES)

    def require_merge(self, run_id: str) -> None:
        self.require(run_id, KIND_MERGE)

    def require_dependencies(self, run_id: str, dependencies: list[str]) -> None:
        if dependencies:
            self.require(run_id, KIND_DEPS)

    def require_user_authorization_for_live(self, run_id: str, kind: str) -> None:
        """Future live path: simulated and prototype records never satisfy this."""
        raise PermanentError(
            "live authorization is unwired; simulated or prototype approvals "
            f"cannot authorize live {kind} for run {run_id}"
        )

    def grant_explicit(
        self, run_id: str, kind: str, *, approved_by: str, note: str = ""
    ) -> None:
        if self.mode != MODE_OFFLINE:
            raise PermanentError(
                "explicit user approval can be recorded only in non-demo offline flows"
            )
        self._record(
            run_id,
            kind,
            scope=SCOPE_USER,
            label=LABEL_USER,
            approved_by=approved_by,
            note=note or "explicit user approval for offline prototype flow",
            event_type="explicit_approval_recorded",
        )

    def grant_simulated(
        self, run_id: str, kind: str, *, approved_by: str, note: str = ""
    ) -> None:
        if self.mode != MODE_DEMO:
            raise PermanentError(
                "simulated approval can be recorded only in demo or demo-replay flows"
            )
        self._record(
            run_id,
            kind,
            scope=SCOPE_SIMULATED,
            label=LABEL_SIMULATED,
            approved_by=approved_by,
            note=note or SIMULATED_DISCLAIMER,
            event_type="simulated_approval_recorded",
        )

    def _record(
        self,
        run_id: str,
        kind: str,
        *,
        scope: str,
        label: str,
        approved_by: str,
        note: str,
        event_type: str,
    ) -> None:
        if kind not in KNOWN_KINDS:
            raise ValueError(f"unknown approval kind: {kind}")
        self._assert_run_mode(run_id)
        self.store.record_approval(
            run_id,
            kind,
            scope=scope,
            label=label,
            approved_by=approved_by,
            note=note,
            event_type=event_type,
        )

    def _assert_run_mode(self, run_id: str) -> None:
        run = self.store.get_run(run_id)
        if run.mode != self.mode:
            raise PermanentError(
                f"run mode {run.mode} cannot use {self.mode} approval policy"
            )
