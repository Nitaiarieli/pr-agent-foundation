"""Decide the next workflow action from a durable run record."""

from __future__ import annotations

from pr_agent.approval import (
    KIND_DEPS,
    KIND_MERGE,
    KIND_WRITES,
    MODE_DEMO,
    SCOPE_SIMULATED,
    SCOPE_USER,
)
from pr_agent.states import (
    IN_PROGRESS_TO_STEP,
    RESUME_FROM_IN_PROGRESS,
    State,
    TERMINAL_STATES,
    WAITING_STATES,
    parse_state,
)
from pr_agent.store import Store
from pr_agent.types import Plan, RunRecord


def approval_scope_for_run(run: RunRecord) -> str:
    return SCOPE_SIMULATED if run.mode == MODE_DEMO else SCOPE_USER


def decide(run: RunRecord, store: Store) -> tuple[str, State | None]:
    """Return (action, state).

    Actions:
    - execute: move into the given in-progress state and run that step
    - wait: stop because approval or a block is required
    - done: terminal success
    - halt: failed and waiting for an explicit retry
    - recover: crash left the run in an in-progress state
    """
    state = parse_state(run.state)
    scope = approval_scope_for_run(run)

    if state in TERMINAL_STATES:
        return "done", None
    if state == State.FAILED:
        return "halt", None
    if state in IN_PROGRESS_TO_STEP:
        return "recover", state
    if state in WAITING_STATES:
        if state == State.AWAITING_WRITE_APPROVAL and store.has_approval(
            run.run_id, KIND_WRITES, scope=scope
        ):
            return "execute", State.PREPARING_PR
        if state == State.AWAITING_MERGE_APPROVAL and store.has_approval(
            run.run_id, KIND_MERGE, scope=scope
        ):
            return "execute", State.MERGING
        if state == State.BLOCKED and _deps_unblocked(run, store, scope):
            return "execute", State.IMPLEMENTING
        return "wait", None

    if state == State.RECEIVED:
        return "execute", State.UNDERSTANDING
    if state == State.UNDERSTOOD:
        return "execute", State.INSPECTING
    if state == State.INSPECTED:
        return "execute", State.PLANNING
    if state == State.PLANNED:
        if _needs_deps_approval(run, store, scope):
            return "block_deps", None
        return "execute", State.IMPLEMENTING
    if state == State.IMPLEMENTED:
        return "execute", State.TESTING
    if state == State.TESTED:
        return "execute", State.GATING
    if state == State.GATES_PASSED:
        if store.has_approval(run.run_id, KIND_WRITES, scope=scope):
            return "execute", State.PREPARING_PR
        return "await_writes", None
    if state == State.PR_OPEN:
        return "execute", State.COLLECTING_REVIEW
    if state == State.AWAITING_REVIEW:
        return "execute", State.HANDLING_REVIEW
    if state == State.REVIEW_ADDRESSED:
        return "execute", State.RETESTING
    if state == State.RETESTED:
        return "execute", State.REGATING
    if state == State.MERGE_GATES_PASSED:
        return "execute", State.UPDATING_PR
    if state == State.AWAITING_MERGE_APPROVAL:
        if store.has_approval(run.run_id, KIND_MERGE, scope=scope):
            return "execute", State.MERGING
        return "wait", None

    raise ValueError(f"no decision rule for state {state.value}")


def recover_resting_state(in_progress: State) -> State:
    return RESUME_FROM_IN_PROGRESS[in_progress]


def _needs_deps_approval(run: RunRecord, store: Store, scope: str) -> bool:
    plan_data = run.context.get("plan") or {}
    dependencies = list(plan_data.get("dependencies") or [])
    return bool(dependencies) and not store.has_approval(run.run_id, KIND_DEPS, scope=scope)


def _deps_unblocked(run: RunRecord, store: Store, scope: str) -> bool:
    return not _needs_deps_approval(run, store, scope)


def plan_from_run(run: RunRecord) -> Plan:
    return Plan.from_dict(run.context["plan"])
