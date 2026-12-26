"""Quality gates evaluated before pull-request creation and merge."""

from __future__ import annotations

from pr_agent.redact import contains_secret
from pr_agent.types import GateResult, Plan, RepoSnapshot, TestResult, Ticket


AUTHORIZED_REPOS_DEFAULT = ("demo/hello",)


def evaluate_pre_pr_gates(
    *,
    ticket: Ticket,
    snapshot: RepoSnapshot,
    plan: Plan,
    test_result: TestResult,
    current_files: dict[str, str],
    authorized_repos: tuple[str, ...] = AUTHORIZED_REPOS_DEFAULT,
) -> list[GateResult]:
    results = [
        _gate_authorized_repo(ticket, snapshot, authorized_repos),
        _gate_plan_present(plan),
        _gate_changes_present(plan, current_files, snapshot),
        _gate_tests_passed(test_result),
        _gate_no_secrets(plan, current_files),
        _gate_acceptance_mentioned(plan),
    ]
    return results


def evaluate_pre_merge_gates(
    *,
    test_result: TestResult,
    unresolved_comments: int,
    pr_status: str,
) -> list[GateResult]:
    return [
        _gate_tests_passed(test_result),
        GateResult(
            name="review_comments_resolved",
            passed=unresolved_comments == 0,
            detail=(
                "all review comments are resolved"
                if unresolved_comments == 0
                else f"{unresolved_comments} review comment(s) remain unresolved"
            ),
        ),
        GateResult(
            name="pr_open",
            passed=pr_status in {"open", "updated"},
            detail=f"pull request status is {pr_status}",
        ),
    ]


def all_passed(results: list[GateResult]) -> bool:
    return all(item.passed for item in results)


def _gate_authorized_repo(
    ticket: Ticket, snapshot: RepoSnapshot, authorized_repos: tuple[str, ...]
) -> GateResult:
    allowed = ticket.repo_id in authorized_repos and snapshot.repo_id in authorized_repos
    matched = ticket.repo_id == snapshot.repo_id
    passed = allowed and matched and snapshot.authorized
    if passed:
        detail = f"repository {ticket.repo_id} is authorized"
    else:
        detail = (
            f"repository authorization failed for ticket={ticket.repo_id} "
            f"snapshot={snapshot.repo_id}"
        )
    return GateResult(name="authorized_repository", passed=passed, detail=detail)


def _gate_plan_present(plan: Plan) -> GateResult:
    passed = bool(plan.summary.strip()) and bool(plan.steps) and bool(plan.changes)
    return GateResult(
        name="plan_present",
        passed=passed,
        detail="plan includes summary, steps, and file changes"
        if passed
        else "plan is missing summary, steps, or file changes",
    )


def _gate_changes_present(
    plan: Plan, current_files: dict[str, str], snapshot: RepoSnapshot
) -> GateResult:
    implemented = all(
        current_files.get(change.path) == change.new_content for change in plan.changes
    )
    if implemented:
        detail = "planned file changes are present in the working tree"
    else:
        missing = [
            change.path
            for change in plan.changes
            if current_files.get(change.path) != change.new_content
        ]
        detail = "planned file changes are missing from the working tree: " + ", ".join(
            missing
        )
    return GateResult(name="changes_applied", passed=implemented, detail=detail)


def _gate_tests_passed(test_result: TestResult) -> GateResult:
    return GateResult(
        name="tests_passed",
        passed=test_result.passed,
        detail=test_result.output if test_result.passed else "; ".join(test_result.failures)
        or test_result.output
        or "tests failed",
    )


def _gate_no_secrets(plan: Plan, current_files: dict[str, str]) -> GateResult:
    payloads = [change.new_content for change in plan.changes]
    payloads.extend(current_files.values())
    found = any(contains_secret(item) for item in payloads)
    return GateResult(
        name="no_secrets_in_changes",
        passed=not found,
        detail="no secret-like values detected in planned or current files"
        if not found
        else "secret-like values detected in planned or current files",
    )


def _gate_acceptance_mentioned(plan: Plan) -> GateResult:
    passed = bool(plan.test_command.strip())
    return GateResult(
        name="test_command_present",
        passed=passed,
        detail="plan names a test command" if passed else "plan is missing a test command",
    )
