"""Shared approval, mode, and label invariants."""

from __future__ import annotations

KIND_WRITES = "writes"
KIND_MERGE = "merge"
KIND_DEPS = "deps"
KNOWN_KINDS = (KIND_WRITES, KIND_MERGE, KIND_DEPS)

MODE_OFFLINE = "offline"
MODE_DEMO = "demo"
KNOWN_MODES = (MODE_OFFLINE, MODE_DEMO)

SCOPE_USER = "user"
SCOPE_SIMULATED = "simulated"
KNOWN_SCOPES = (SCOPE_USER, SCOPE_SIMULATED)

LABEL_USER = "EXPLICIT_USER_APPROVAL"
LABEL_SIMULATED = "SIMULATED_APPROVAL_NOT_USER_AUTHORIZATION"

MODE_APPROVAL = {
    MODE_OFFLINE: (SCOPE_USER, LABEL_USER),
    MODE_DEMO: (SCOPE_SIMULATED, LABEL_SIMULATED),
}


def expected_approval_for_mode(mode: str) -> tuple[str, str]:
    try:
        return MODE_APPROVAL[mode]
    except KeyError as exc:
        raise ValueError(f"unknown execution mode: {mode}") from exc
