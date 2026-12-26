"""Explicit workflow states and step names."""

from __future__ import annotations

from enum import Enum


class State(str, Enum):
    RECEIVED = "received"
    UNDERSTANDING = "understanding"
    UNDERSTOOD = "understood"
    INSPECTING = "inspecting"
    INSPECTED = "inspected"
    PLANNING = "planning"
    PLANNED = "planned"
    IMPLEMENTING = "implementing"
    IMPLEMENTED = "implemented"
    TESTING = "testing"
    TESTED = "tested"
    GATING = "gating"
    GATES_PASSED = "gates_passed"
    AWAITING_WRITE_APPROVAL = "awaiting_write_approval"
    PREPARING_PR = "preparing_pr"
    PR_OPEN = "pr_open"
    COLLECTING_REVIEW = "collecting_review"
    AWAITING_REVIEW = "awaiting_review"
    HANDLING_REVIEW = "handling_review"
    REVIEW_ADDRESSED = "review_addressed"
    RETESTING = "retesting"
    RETESTED = "retested"
    REGATING = "regating"
    MERGE_GATES_PASSED = "merge_gates_passed"
    UPDATING_PR = "updating_pr"
    AWAITING_MERGE_APPROVAL = "awaiting_merge_approval"
    MERGING = "merging"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"


TERMINAL_STATES = {State.COMPLETED}

WAITING_STATES = {
    State.AWAITING_WRITE_APPROVAL,
    State.AWAITING_MERGE_APPROVAL,
    State.BLOCKED,
}

IN_PROGRESS_TO_STEP = {
    State.UNDERSTANDING: "understand",
    State.INSPECTING: "inspect",
    State.PLANNING: "plan",
    State.IMPLEMENTING: "implement",
    State.TESTING: "test",
    State.GATING: "gate",
    State.PREPARING_PR: "pr_create",
    State.COLLECTING_REVIEW: "collect_review",
    State.HANDLING_REVIEW: "handle_review",
    State.RETESTING: "retest",
    State.REGATING: "regate",
    State.UPDATING_PR: "pr_update",
    State.MERGING: "merge",
}

# Resting state to restore when a crash or failure interrupts an in-progress step.
RESUME_FROM_IN_PROGRESS = {
    State.UNDERSTANDING: State.RECEIVED,
    State.INSPECTING: State.UNDERSTOOD,
    State.PLANNING: State.INSPECTED,
    State.IMPLEMENTING: State.PLANNED,
    State.TESTING: State.IMPLEMENTED,
    State.GATING: State.TESTED,
    State.PREPARING_PR: State.GATES_PASSED,
    State.COLLECTING_REVIEW: State.PR_OPEN,
    State.HANDLING_REVIEW: State.AWAITING_REVIEW,
    State.RETESTING: State.REVIEW_ADDRESSED,
    State.REGATING: State.RETESTED,
    State.UPDATING_PR: State.MERGE_GATES_PASSED,
    State.MERGING: State.AWAITING_MERGE_APPROVAL,
}


def parse_state(value: str) -> State:
    return State(value)
