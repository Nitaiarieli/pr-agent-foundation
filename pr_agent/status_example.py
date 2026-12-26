"""In-memory illustrative status example.

This module does not open, create, or modify any store. The rows are built-in
sample data for demonstrating the high-level ticket-to-PR view. They are not
recorded prototype history and not a live agent.
"""

from __future__ import annotations

from pr_agent.invariants import MODE_OFFLINE
from pr_agent.states import State
from pr_agent.status_reader import (
    LIVE_INTEGRATIONS_NOTICE,
    LIVENESS_NOTICE,
    LIVENESS_UNKNOWN,
    READ_ONLY_NOTICE,
    RunStatus,
    StoreSnapshot,
    _approval_view,
)

ILLUSTRATIVE_STORE_PATH = "illustrative://offline-example"
ILLUSTRATIVE_SAMPLE_RUN_ID = "illustrative-run-lin-101"
ILLUSTRATIVE_AGENT = "illustrative-agent (not a real active agent)"
ILLUSTRATIVE_MODE_LABEL = "illustrative offline example"
ILLUSTRATIVE_NOTICE = (
    "ILLUSTRATIVE EXAMPLE. These rows are built-in in-memory sample data. "
    "They are not read from a store, not a real active agent, and not live "
    "operation. Liveness is unknown. Live integrations are unwired."
)
ILLUSTRATIVE_NOT_SUBSTITUTE_NOTICE = (
    "This example is never used as a substitute for a failed or refused store read."
)

# Ticket-to-PR stages shown as separate illustrative snapshots of one sample run.
ILLUSTRATIVE_STAGES: tuple[tuple[str, str, str], ...] = (
    (State.RECEIVED.value, "ticket_received", "illustrative ticket LIN-101 selected"),
    (State.UNDERSTANDING.value, "understand_started", "illustrative understand step"),
    (State.UNDERSTOOD.value, "understand_completed", "illustrative task understood"),
    (State.INSPECTING.value, "inspect_started", "illustrative authorized repo inspect"),
    (State.INSPECTED.value, "inspect_completed", "illustrative repo inspected"),
    (State.PLANNING.value, "plan_started", "illustrative plan step"),
    (State.PLANNED.value, "plan_completed", "illustrative plan recorded"),
    (State.IMPLEMENTING.value, "implement_started", "illustrative local edit step"),
    (State.IMPLEMENTED.value, "implement_completed", "illustrative greeting fix applied"),
    (State.TESTING.value, "test_started", "illustrative simulated tests"),
    (State.TESTED.value, "test_completed", "illustrative simulated tests passed"),
    (State.GATING.value, "gate_started", "illustrative quality gates"),
    (State.GATES_PASSED.value, "gates_passed", "illustrative gates passed"),
    (
        State.AWAITING_WRITE_APPROVAL.value,
        "approval_required",
        "illustrative write-approval wait",
    ),
    (State.PREPARING_PR.value, "pr_create_started", "illustrative fake PR create"),
    (State.PR_OPEN.value, "pr_opened", "illustrative fake PR open"),
    (State.COLLECTING_REVIEW.value, "review_collect_started", "illustrative review collect"),
    (State.AWAITING_REVIEW.value, "review_waiting", "illustrative review wait"),
    (State.HANDLING_REVIEW.value, "review_handle_started", "illustrative review handling"),
    (State.REVIEW_ADDRESSED.value, "review_addressed", "illustrative review addressed"),
    (State.RETESTING.value, "retest_started", "illustrative simulated retest"),
    (State.RETESTED.value, "retest_completed", "illustrative retest passed"),
    (State.REGATING.value, "regate_started", "illustrative merge gates"),
    (State.MERGE_GATES_PASSED.value, "merge_gates_passed", "illustrative merge gates passed"),
    (State.UPDATING_PR.value, "pr_update_started", "illustrative fake PR update"),
    (
        State.AWAITING_MERGE_APPROVAL.value,
        "approval_required",
        "illustrative merge-approval wait",
    ),
    (State.MERGING.value, "merge_started", "illustrative fake merge"),
    (State.COMPLETED.value, "run_completed", "illustrative sample run completed"),
)


def illustrative_example_snapshot() -> StoreSnapshot:
    runs = [_illustrative_run(index, state, event, detail) for index, (state, event, detail) in enumerate(ILLUSTRATIVE_STAGES, start=1)]
    return StoreSnapshot(
        selected_path=ILLUSTRATIVE_STORE_PATH,
        ok=True,
        illustrative=True,
        message=(
            "ILLUSTRATIVE EXAMPLE: in-memory ticket-to-PR stages for sample run "
            f"{ILLUSTRATIVE_SAMPLE_RUN_ID}. Not a store read and not a real active agent."
        ),
        stores_read=[],
        runs=runs,
        notices=illustrative_notices(),
    )


def illustrative_notices() -> list[str]:
    return [
        ILLUSTRATIVE_NOTICE,
        ILLUSTRATIVE_NOT_SUBSTITUTE_NOTICE,
        LIVE_INTEGRATIONS_NOTICE,
        LIVENESS_NOTICE,
        READ_ONLY_NOTICE,
    ]


def _illustrative_run(index: int, state: str, event: str, detail: str) -> RunStatus:
    recorded: list[str] = []
    if state in {
        State.PREPARING_PR.value,
        State.PR_OPEN.value,
        State.COLLECTING_REVIEW.value,
        State.AWAITING_REVIEW.value,
        State.HANDLING_REVIEW.value,
        State.REVIEW_ADDRESSED.value,
        State.RETESTING.value,
        State.RETESTED.value,
        State.REGATING.value,
        State.MERGE_GATES_PASSED.value,
        State.UPDATING_PR.value,
        State.AWAITING_MERGE_APPROVAL.value,
        State.MERGING.value,
        State.COMPLETED.value,
    }:
        recorded.append("writes:user:EXPLICIT_USER_APPROVAL")
    if state in {State.MERGING.value, State.COMPLETED.value}:
        recorded.append("merge:user:EXPLICIT_USER_APPROVAL")
    pending, approval_status = _approval_view(MODE_OFFLINE, state, recorded)
    stamp = f"2026-01-01T00:{index:02d}:00+00:00"
    return RunStatus(
        store_path=ILLUSTRATIVE_STORE_PATH,
        run_id=f"{ILLUSTRATIVE_SAMPLE_RUN_ID}:{state}",
        source="linear",
        ticket_id="LIN-101",
        mode="illustrative",
        mode_label=ILLUSTRATIVE_MODE_LABEL,
        state=state,
        pending_approval=pending,
        approval_status=approval_status,
        last_event=f"{event}: {detail}",
        last_event_at=stamp,
        last_recorded_actor=ILLUSTRATIVE_AGENT,
        liveness=LIVENESS_UNKNOWN,
        updated_at=stamp,
        recorded_approvals=recorded,
    )
