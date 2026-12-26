"""Adapter protocols. Real Slack, Linear, git, model, and PR clients are not included."""

from __future__ import annotations

from typing import Protocol

from pr_agent.types import (
    ApplyResult,
    FileChange,
    Plan,
    PullRequest,
    RepoSnapshot,
    ReviewComment,
    TestResult,
    Ticket,
    Understanding,
)


class TicketSource(Protocol):
    def fetch(self, ticket_id: str) -> Ticket:
        """Load one user-selected ticket or message."""

    def list_available(self) -> list[str]:
        """Return ticket identifiers this source can serve offline."""


class RepositoryOps(Protocol):
    def inspect(self, repo_id: str) -> RepoSnapshot:
        """Read an authorized repository snapshot. Must not push."""

    def apply_changes(self, repo_id: str, changes: list[FileChange]) -> ApplyResult:
        """Apply local working-tree changes. Must be idempotent."""

    def current_files(self, repo_id: str) -> dict[str, str]:
        """Return the current working-tree contents."""

    def run_tests(self, repo_id: str, command: str) -> TestResult:
        """Run the planned tests in the local working tree."""

    def push_branch(self, repo_id: str, branch: str) -> None:
        """External write. Callers must obtain approval first."""


class ModelAdapter(Protocol):
    def understand(self, ticket: Ticket) -> Understanding:
        ...

    def plan(self, ticket: Ticket, understanding: Understanding, snapshot: RepoSnapshot) -> Plan:
        ...

    def implement(self, plan: Plan, snapshot: RepoSnapshot) -> list[FileChange]:
        ...

    def address_review(
        self,
        ticket: Ticket,
        comments: list[ReviewComment],
        current_files: dict[str, str],
    ) -> list[FileChange]:
        ...


class PullRequestAdapter(Protocol):
    def create(
        self,
        *,
        repo_id: str,
        title: str,
        body: str,
        branch: str,
        run_id: str,
    ) -> PullRequest:
        """External write. Callers must obtain approval first."""

    def get(self, pr_id: str) -> PullRequest:
        ...

    def list_reviews(self, pr_id: str) -> list[ReviewComment]:
        ...

    def update(self, pr_id: str, *, body: str) -> PullRequest:
        """External write. Callers must obtain approval first."""

    def resolve_reviews(self, pr_id: str) -> None:
        ...

    def merge(self, pr_id: str) -> PullRequest:
        """Merge. Callers must obtain merge approval first."""
