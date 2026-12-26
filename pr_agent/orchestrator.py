"""Advance a durable run through the simulated engineering flow."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pr_agent.adapters.registry import AdapterSet, build_fake_adapters
from pr_agent.approval import (
    KIND_DEPS,
    KIND_MERGE,
    KIND_WRITES,
    MODE_DEMO,
    MODE_OFFLINE,
    SIMULATED_DISCLAIMER,
    ApprovalPolicy,
)
from pr_agent.clock import Clock, SystemClock
from pr_agent.errors import (
    AgentError,
    ApprovalRequired,
    GateFailed,
    PermanentError,
    TransientError,
)
from pr_agent.gates import all_passed, evaluate_pre_merge_gates, evaluate_pre_pr_gates
from pr_agent.policy import AUTHORIZED_REPOS, is_authorized_source
from pr_agent.redact import redact_text
from pr_agent.states import IN_PROGRESS_TO_STEP, State, parse_state
from pr_agent.store import Store
from pr_agent.types import (
    FileChange,
    Plan,
    PullRequest,
    RepoSnapshot,
    ReviewComment,
    RunRecord,
    TestResult,
    Ticket,
    Understanding,
)
from pr_agent.workflow import decide, plan_from_run, recover_resting_state


class Orchestrator:
    def __init__(
        self, data_dir: Path, clock: Clock | None = None, mode: str = MODE_OFFLINE
    ) -> None:
        if mode not in {MODE_OFFLINE, MODE_DEMO}:
            raise ValueError(f"unknown execution mode: {mode}")
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.clock = clock or SystemClock()
        self.mode = mode
        self.store = Store(self.data_dir / "workflow.sqlite", clock=self.clock)
        self.approvals = ApprovalPolicy(self.store, mode=mode)

    def close(self) -> None:
        self.store.close()

    def start(
        self,
        *,
        source: str,
        ticket_id: str,
        actor: str = "cli",
        grant: list[str] | None = None,
    ) -> RunRecord:
        if not is_authorized_source(source):
            raise PermanentError(f"ticket source is not authorized: {source}")
        adapters = self._adapters(source)
        ticket = adapters.tickets.fetch(ticket_id)
        idempotency_key = f"{self.mode}:{source}:{ticket_id}"
        run, created = self.store.create_or_get_run(
            source=source,
            ticket_id=ticket_id,
            idempotency_key=idempotency_key,
            mode=self.mode,
        )
        self._assert_run_mode(run)
        if created:
            run.context["ticket"] = ticket.to_dict()
            self.store.save_run(run)
            self.store.append_audit(
                run.run_id,
                event_type="ticket_loaded",
                actor=actor,
                state=run.state,
                detail={"ticket_id": ticket.ticket_id, "repo_id": ticket.repo_id, "source": source},
            )
        elif "ticket" not in run.context:
            run.context["ticket"] = ticket.to_dict()
            self.store.save_run(run)
        else:
            self.store.append_audit(
                run.run_id,
                event_type="idempotent_replay",
                actor=actor,
                state=run.state,
                detail={"idempotency_key": idempotency_key},
            )
        self._grant_explicit_many(run.run_id, grant or [], actor=actor)
        return self.advance(run.run_id, actor=actor)

    def resume(self, run_id: str, *, actor: str = "cli", grant: list[str] | None = None) -> RunRecord:
        run = self.store.get_run(run_id)
        self._assert_run_mode(run)
        self._grant_explicit_many(run_id, grant or [], actor=actor)
        run = self.store.get_run(run_id)
        if parse_state(run.state) == State.FAILED:
            self._prepare_retry(run, actor=actor)
        return self.advance(run_id, actor=actor)

    def approve(self, run_id: str, kind: str, *, actor: str, note: str = "") -> RunRecord:
        run = self.store.get_run(run_id)
        self._assert_run_mode(run)
        if self.mode != MODE_OFFLINE:
            raise PermanentError("explicit approve is available only for non-demo flows")
        self.approvals.grant_explicit(run_id, kind, approved_by=actor, note=note)
        return self.store.get_run(run_id)

    def approve_simulated(
        self, run_id: str, kind: str, *, actor: str, note: str = ""
    ) -> RunRecord:
        run = self.store.get_run(run_id)
        self._assert_run_mode(run)
        if self.mode != MODE_DEMO:
            raise PermanentError("simulated approval is available only for demo flows")
        self.approvals.grant_simulated(
            run_id,
            kind,
            approved_by=actor,
            note=note or SIMULATED_DISCLAIMER,
        )
        return self.store.get_run(run_id)

    def advance(self, run_id: str, *, actor: str = "cli") -> RunRecord:
        while True:
            run = self.store.get_run(run_id)
            self._assert_run_mode(run)
            action, target = decide(run, self.store)
            if action == "done":
                return run
            if action == "halt":
                return run
            if action == "wait":
                self.store.append_audit(
                    run.run_id,
                    event_type="waiting",
                    actor="workflow",
                    state=run.state,
                    detail={"reason": run.state},
                )
                return run
            if action == "await_writes":
                run.state = State.AWAITING_WRITE_APPROVAL.value
                self.store.save_run(run)
                self.store.append_audit(
                    run.run_id,
                    event_type="approval_required",
                    actor="workflow",
                    state=run.state,
                    detail={"kind": KIND_WRITES},
                )
                return run
            if action == "block_deps":
                run.state = State.BLOCKED.value
                run.context["block_reason"] = "dependency approval required"
                self.store.save_run(run)
                self.store.append_audit(
                    run.run_id,
                    event_type="approval_required",
                    actor="workflow",
                    state=run.state,
                    detail={"kind": KIND_DEPS},
                )
                return run
            if action == "recover":
                assert target is not None
                resting = recover_resting_state(target)
                self.store.append_audit(
                    run.run_id,
                    event_type="crash_recovery",
                    actor="workflow",
                    state=run.state,
                    detail={"from": run.state, "resume_state": resting.value},
                )
                run.state = resting.value
                self.store.save_run(run)
                continue
            if action == "execute":
                assert target is not None
                self._execute_step(run, target, actor=actor)
                continue
            raise ValueError(f"unknown action {action}")

    def _execute_step(self, run: RunRecord, in_progress: State, *, actor: str) -> None:
        step_name = IN_PROGRESS_TO_STEP[in_progress]
        run.state = in_progress.value
        run.failed_step = None
        run.last_error = None
        run.resume_state = recover_resting_state(in_progress).value
        self.store.save_run(run)
        self.store.append_audit(
            run.run_id,
            event_type="step_started",
            actor=actor,
            state=run.state,
            detail={"step": step_name},
        )
        cached = self.store.get_step_result(run.run_id, step_name)
        try:
            if cached is None:
                adapters = self._adapters(run.source)
                adapters.world.consume_failure(step_name)
                result = self._run_step(run, step_name, adapters)
                self.store.save_step_result(run.run_id, step_name, result)
            else:
                result = cached
                self.store.append_audit(
                    run.run_id,
                    event_type="step_replayed",
                    actor="workflow",
                    state=run.state,
                    detail={"step": step_name},
                )
            self._apply_step_result(run, result)
            self.store.append_audit(
                run.run_id,
                event_type="step_succeeded",
                actor=actor,
                state=run.state,
                detail={"step": step_name, "next_state": run.state},
            )
        except ApprovalRequired as exc:
            run.state = (
                State.AWAITING_MERGE_APPROVAL.value
                if exc.kind == KIND_MERGE
                else State.BLOCKED.value
                if exc.kind == KIND_DEPS
                else State.AWAITING_WRITE_APPROVAL.value
            )
            run.last_error = redact_text(str(exc))
            self.store.save_run(run)
            self.store.append_audit(
                run.run_id,
                event_type="approval_required",
                actor="workflow",
                state=run.state,
                detail={"kind": exc.kind, "step": step_name},
            )
        except (TransientError, PermanentError, GateFailed, AgentError) as exc:
            run.state = State.FAILED.value
            run.failed_step = step_name
            run.last_error = redact_text(str(exc))
            self.store.save_run(run)
            self.store.append_audit(
                run.run_id,
                event_type="step_failed",
                actor=actor,
                state=run.state,
                detail={
                    "step": step_name,
                    "error": redact_text(str(exc)),
                    "retryable": isinstance(exc, TransientError),
                },
            )

    def _run_step(self, run: RunRecord, step_name: str, adapters: AdapterSet) -> dict[str, Any]:
        ticket = Ticket.from_dict(run.context["ticket"])
        if step_name == "understand":
            understanding = adapters.model.understand(ticket)
            return {
                "next_state": State.UNDERSTOOD.value,
                "context_updates": {"understanding": understanding.to_dict()},
            }
        if step_name == "inspect":
            snapshot = adapters.repository.inspect(ticket.repo_id)
            return {
                "next_state": State.INSPECTED.value,
                "context_updates": {"snapshot": snapshot.to_dict()},
            }
        if step_name == "plan":
            understanding = Understanding.from_dict(run.context["understanding"])
            snapshot = RepoSnapshot.from_dict(run.context["snapshot"])
            plan = adapters.model.plan(ticket, understanding, snapshot)
            if plan.dependencies:
                dep_body = "".join(f"{name}\n" for name in plan.dependencies)
                plan = Plan(
                    summary=plan.summary,
                    steps=plan.steps,
                    changes=list(plan.changes)
                    + [FileChange(path="requirements.txt", new_content=dep_body)],
                    dependencies=plan.dependencies,
                    test_command=plan.test_command,
                    risks=plan.risks + ["dependency use requires explicit approval"],
                )
            return {
                "next_state": State.PLANNED.value,
                "context_updates": {"plan": plan.to_dict()},
            }
        if step_name == "implement":
            plan = plan_from_run(run)
            self.approvals.require_dependencies(run.run_id, plan.dependencies)
            snapshot = RepoSnapshot.from_dict(run.context["snapshot"])
            changes = adapters.model.implement(plan, snapshot)
            # Keep dependency file writes in the same local change set.
            planned_paths = {item.path for item in changes}
            for change in plan.changes:
                if change.path not in planned_paths:
                    changes.append(change)
            applied = adapters.repository.apply_changes(ticket.repo_id, changes)
            return {
                "next_state": State.IMPLEMENTED.value,
                "context_updates": {
                    "implementation": [item.to_dict() for item in changes],
                    "apply_result": applied.to_dict(),
                },
            }
        if step_name == "test":
            plan = plan_from_run(run)
            result = adapters.repository.run_tests(ticket.repo_id, plan.test_command)
            if not result.passed:
                raise GateFailed(result.output)
            return {
                "next_state": State.TESTED.value,
                "context_updates": {"test_result": result.to_dict()},
            }
        if step_name == "gate":
            plan = plan_from_run(run)
            snapshot = RepoSnapshot.from_dict(run.context["snapshot"])
            test_result = TestResult.from_dict(run.context["test_result"])
            current = adapters.repository.current_files(ticket.repo_id)
            gates = evaluate_pre_pr_gates(
                ticket=ticket,
                snapshot=snapshot,
                plan=plan,
                test_result=test_result,
                current_files=current,
                authorized_repos=AUTHORIZED_REPOS,
            )
            if not all_passed(gates):
                failed = "; ".join(item.detail for item in gates if not item.passed)
                raise GateFailed(failed)
            return {
                "next_state": State.GATES_PASSED.value,
                "context_updates": {"gate_results": [item.to_dict() for item in gates]},
            }
        if step_name == "pr_create":
            self.approvals.require_external_write(run.run_id, "repo_push")
            self.approvals.require_external_write(run.run_id, "pr_create")
            plan = plan_from_run(run)
            branch = f"agent/{ticket.ticket_id.lower()}"
            adapters.repository.push_branch(ticket.repo_id, branch)
            pr = adapters.pull_requests.create(
                repo_id=ticket.repo_id,
                title=ticket.title,
                body=self._pr_body(ticket, plan),
                branch=branch,
                run_id=run.run_id,
            )
            return {
                "next_state": State.PR_OPEN.value,
                "context_updates": {"pr": pr.to_dict(), "branch": branch},
            }
        if step_name == "collect_review":
            pr = PullRequest.from_dict(run.context["pr"])
            comments = adapters.pull_requests.list_reviews(pr.pr_id)
            unresolved = [item for item in comments if not item.resolved]
            next_state = (
                State.AWAITING_REVIEW.value
                if unresolved
                else State.AWAITING_MERGE_APPROVAL.value
            )
            return {
                "next_state": next_state,
                "context_updates": {"reviews": [item.to_dict() for item in comments]},
            }
        if step_name == "handle_review":
            comments = [ReviewComment.from_dict(item) for item in run.context.get("reviews") or []]
            current = adapters.repository.current_files(ticket.repo_id)
            changes = adapters.model.address_review(ticket, comments, current)
            applied = adapters.repository.apply_changes(ticket.repo_id, changes)
            return {
                "next_state": State.REVIEW_ADDRESSED.value,
                "context_updates": {
                    "review_changes": [item.to_dict() for item in changes],
                    "review_apply_result": applied.to_dict(),
                },
            }
        if step_name == "retest":
            plan = plan_from_run(run)
            result = adapters.repository.run_tests(ticket.repo_id, plan.test_command + " --retest")
            if not result.passed:
                raise GateFailed(result.output)
            pr = PullRequest.from_dict(run.context["pr"])
            adapters.pull_requests.resolve_reviews(pr.pr_id)
            comments = adapters.pull_requests.list_reviews(pr.pr_id)
            return {
                "next_state": State.RETESTED.value,
                "context_updates": {
                    "retest_result": result.to_dict(),
                    "reviews": [item.to_dict() for item in comments],
                },
            }
        if step_name == "regate":
            pr = PullRequest.from_dict(run.context["pr"])
            comments = [ReviewComment.from_dict(item) for item in run.context.get("reviews") or []]
            unresolved = sum(1 for item in comments if not item.resolved)
            test_result = TestResult.from_dict(run.context["retest_result"])
            gates = evaluate_pre_merge_gates(
                test_result=test_result,
                unresolved_comments=unresolved,
                pr_status=pr.status,
            )
            if not all_passed(gates):
                failed = "; ".join(item.detail for item in gates if not item.passed)
                raise GateFailed(failed)
            return {
                "next_state": State.MERGE_GATES_PASSED.value,
                "context_updates": {"merge_gate_results": [item.to_dict() for item in gates]},
            }
        if step_name == "pr_update":
            self.approvals.require_external_write(run.run_id, "pr_update")
            pr = PullRequest.from_dict(run.context["pr"])
            updated = adapters.pull_requests.update(
                pr.pr_id,
                body=pr.body + "\n\nReview comments addressed in the simulated flow.\n",
            )
            return {
                "next_state": State.AWAITING_MERGE_APPROVAL.value,
                "context_updates": {"pr": updated.to_dict()},
            }
        if step_name == "merge":
            self.approvals.require_merge(run.run_id)
            pr = PullRequest.from_dict(run.context["pr"])
            merged = adapters.pull_requests.merge(pr.pr_id)
            return {
                "next_state": State.COMPLETED.value,
                "context_updates": {"pr": merged.to_dict()},
            }
        raise PermanentError(f"unknown step {step_name}")

    def _apply_step_result(self, run: RunRecord, result: dict[str, Any]) -> None:
        run.context.update(result.get("context_updates") or {})
        run.state = result["next_state"]
        run.failed_step = None
        run.last_error = None
        self.store.save_run(run)

    def _prepare_retry(self, run: RunRecord, *, actor: str) -> None:
        resume_state = run.resume_state or State.RECEIVED.value
        self.store.append_audit(
            run.run_id,
            event_type="retry_requested",
            actor=actor,
            state=run.state,
            detail={"failed_step": run.failed_step, "resume_state": resume_state},
        )
        run.state = resume_state
        run.last_error = None
        self.store.save_run(run)

    def _grant_explicit_many(self, run_id: str, kinds: list[str], *, actor: str) -> None:
        if not kinds:
            return
        if self.mode != MODE_OFFLINE:
            raise PermanentError(
                "demo and replay simulations cannot record explicit user approval"
            )
        for kind in kinds:
            self.approvals.grant_explicit(
                run_id,
                kind,
                approved_by=actor,
                note="explicit CLI approval for offline prototype flow",
            )

    def _assert_run_mode(self, run: RunRecord) -> None:
        if run.mode != self.mode:
            raise PermanentError(
                f"run {run.run_id} is mode {run.mode} and cannot be used in {self.mode} mode"
            )

    def _adapters(self, source: str) -> AdapterSet:
        return build_fake_adapters(source, self.data_dir / "fakes")

    def _pr_body(self, ticket: Ticket, plan: Plan) -> str:
        lines = [
            f"Simulated pull request for {ticket.source}:{ticket.ticket_id}",
            "",
            plan.summary,
            "",
            "This body was produced by the offline prototype. No remote git host was contacted.",
        ]
        return "\n".join(lines)
