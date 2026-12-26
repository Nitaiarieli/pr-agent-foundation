"""Deterministic fake adapters and a file-backed fake world.

These adapters never open network connections. They persist local JSON so a
CLI process can resume after exit, retry, or approval.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pr_agent.errors import NotFoundError, PermanentError, TransientError
from pr_agent.fixtures import (
    FIXED_GREET,
    FIXED_GREET_WITH_DOCSTRING,
    INITIAL_REPO_FILES,
    TICKETS,
    ticket_key,
)
from pr_agent.policy import is_authorized_repo
from pr_agent.types import (
    ApplyResult,
    FileChange,
    FileSnapshot,
    Plan,
    PullRequest,
    RepoSnapshot,
    ReviewComment,
    TestResult,
    Ticket,
    Understanding,
)


class FakeWorld:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.repos_path = self.root / "repos.json"
        self.prs_path = self.root / "prs.json"
        self.failures_path = self.root / "failures.json"
        self._ensure_defaults()

    def _ensure_defaults(self) -> None:
        if not self.repos_path.exists():
            self._write(
                self.repos_path,
                {"demo/hello": dict(INITIAL_REPO_FILES)},
            )
        if not self.prs_path.exists():
            self._write(self.prs_path, {"pull_requests": {}, "reviews": {}})
        if not self.failures_path.exists():
            self._write(self.failures_path, {})

    def reset(self) -> None:
        self._write(self.repos_path, {"demo/hello": dict(INITIAL_REPO_FILES)})
        self._write(self.prs_path, {"pull_requests": {}, "reviews": {}})
        self._write(self.failures_path, {})

    def set_failures(self, remaining: dict[str, int]) -> None:
        self._write(self.failures_path, {key: int(value) for key, value in remaining.items()})

    def consume_failure(self, step_name: str) -> None:
        failures = self._read(self.failures_path)
        left = int(failures.get(step_name, 0))
        if left > 0:
            failures[step_name] = left - 1
            self._write(self.failures_path, failures)
            raise TransientError(f"injected transient failure at step {step_name}")

    def repo_files(self, repo_id: str) -> dict[str, str]:
        repos = self._read(self.repos_path)
        if repo_id not in repos:
            raise NotFoundError(f"repository not found: {repo_id}")
        return dict(repos[repo_id])

    def save_repo_files(self, repo_id: str, files: dict[str, str]) -> None:
        repos = self._read(self.repos_path)
        repos[repo_id] = dict(files)
        self._write(self.repos_path, repos)

    def pr_store(self) -> dict[str, Any]:
        return self._read(self.prs_path)

    def save_pr_store(self, store: dict[str, Any]) -> None:
        self._write(self.prs_path, store)

    def _read(self, path: Path) -> dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write(self, path: Path, payload: dict[str, Any]) -> None:
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class FakeTicketSource:
    def __init__(self, source: str) -> None:
        self.source = source

    def fetch(self, ticket_id: str) -> Ticket:
        key = ticket_key(self.source, ticket_id)
        data = TICKETS.get(key)
        if data is None:
            raise NotFoundError(f"ticket not found: {key}")
        return Ticket.from_dict(data)

    def list_available(self) -> list[str]:
        prefix = f"{self.source}:"
        return sorted(
            item["ticket_id"] for key, item in TICKETS.items() if key.startswith(prefix)
        )


class FakeRepositoryOps:
    def __init__(self, world: FakeWorld) -> None:
        self.world = world

    def inspect(self, repo_id: str) -> RepoSnapshot:
        if not is_authorized_repo(repo_id):
            raise PermanentError(f"repository is not authorized: {repo_id}")
        files = self.world.repo_files(repo_id)
        return RepoSnapshot(
            repo_id=repo_id,
            files=[FileSnapshot(path=path, content=content) for path, content in sorted(files.items())],
            authorized=True,
        )

    def apply_changes(self, repo_id: str, changes: list[FileChange]) -> ApplyResult:
        if not is_authorized_repo(repo_id):
            raise PermanentError(f"repository is not authorized: {repo_id}")
        files = self.world.repo_files(repo_id)
        changed_paths: list[str] = []
        for change in changes:
            if files.get(change.path) != change.new_content:
                files[change.path] = change.new_content
                changed_paths.append(change.path)
        self.world.save_repo_files(repo_id, files)
        return ApplyResult(
            repo_id=repo_id,
            changed_paths=changed_paths,
            already_applied=not changed_paths,
        )

    def current_files(self, repo_id: str) -> dict[str, str]:
        return self.world.repo_files(repo_id)

    def run_tests(self, repo_id: str, command: str) -> TestResult:
        files = self.world.repo_files(repo_id)
        greet = files.get("src/greet.py", "")
        failures: list[str] = []
        if 'return f"Hello, {name}"' not in greet and "return f'Hello, {name}'" not in greet:
            failures.append("greet() does not return Hello, {name}")
        if command.endswith("--retest") and '"""Return a greeting for the given name."""' not in greet:
            failures.append("review requested a docstring on greet()")
        passed = not failures
        output = "ok" if passed else "; ".join(failures)
        return TestResult(passed=passed, command=command, output=output, failures=failures)

    def push_branch(self, repo_id: str, branch: str) -> None:
        if not is_authorized_repo(repo_id):
            raise PermanentError(f"repository is not authorized: {repo_id}")
        # Fake push records intent only. No network and no real remote.
        files = self.world.repo_files(repo_id)
        files[f".fake-push/{branch}"] = "pushed\n"
        self.world.save_repo_files(repo_id, files)


class FakeModelAdapter:
    def understand(self, ticket: Ticket) -> Understanding:
        return Understanding(
            summary=f"Ticket {ticket.ticket_id} asks to update the demo greeting.",
            goal=ticket.title,
            constraints=[
                f"edit only authorized repository {ticket.repo_id}",
                "keep the change local until write approval is recorded",
            ],
            acceptance=[
                'greet() returns "Hello, World" by default',
                "planned tests pass",
            ],
        )

    def plan(self, ticket: Ticket, understanding: Understanding, snapshot: RepoSnapshot) -> Plan:
        dependencies = ["requests"] if ticket.ticket_id == "LIN-202" else []
        steps = [
            "Inspect src/greet.py",
            "Change the greeting from Hi to Hello",
            "Run the demo tests",
        ]
        if dependencies:
            steps.append("Record the requested dependency without installing it")
        return Plan(
            summary=understanding.goal,
            steps=steps,
            changes=[FileChange(path="src/greet.py", new_content=FIXED_GREET)],
            dependencies=dependencies,
            test_command="fake-test greet",
            risks=["greeting text is user-visible"],
        )

    def implement(self, plan: Plan, snapshot: RepoSnapshot) -> list[FileChange]:
        return list(plan.changes)

    def address_review(
        self,
        ticket: Ticket,
        comments: list[ReviewComment],
        current_files: dict[str, str],
    ) -> list[FileChange]:
        needs_docstring = any("docstring" in comment.body.lower() for comment in comments)
        if needs_docstring:
            return [FileChange(path="src/greet.py", new_content=FIXED_GREET_WITH_DOCSTRING)]
        return []


class FakePullRequestAdapter:
    def __init__(self, world: FakeWorld) -> None:
        self.world = world

    def create(
        self,
        *,
        repo_id: str,
        title: str,
        body: str,
        branch: str,
        run_id: str,
    ) -> PullRequest:
        store = self.world.pr_store()
        for existing in store["pull_requests"].values():
            if existing.get("run_id") == run_id:
                return PullRequest.from_dict(existing)
        pr_id = f"PR-{run_id[:8]}"
        pr = {
            "pr_id": pr_id,
            "repo_id": repo_id,
            "title": title,
            "body": body,
            "branch": branch,
            "status": "open",
            "url": f"https://git.example/{repo_id}/pull/{pr_id}",
            "run_id": run_id,
        }
        store["pull_requests"][pr_id] = pr
        store["reviews"][pr_id] = [
            {
                "comment_id": f"{pr_id}-C1",
                "author": "reviewer",
                "body": "Please add a docstring to greet().",
                "resolved": False,
            }
        ]
        self.world.save_pr_store(store)
        return PullRequest.from_dict(pr)

    def get(self, pr_id: str) -> PullRequest:
        store = self.world.pr_store()
        data = store["pull_requests"].get(pr_id)
        if data is None:
            raise NotFoundError(f"pull request not found: {pr_id}")
        return PullRequest.from_dict(data)

    def list_reviews(self, pr_id: str) -> list[ReviewComment]:
        store = self.world.pr_store()
        if pr_id not in store["pull_requests"]:
            raise NotFoundError(f"pull request not found: {pr_id}")
        return [ReviewComment.from_dict(item) for item in store["reviews"].get(pr_id, [])]

    def update(self, pr_id: str, *, body: str) -> PullRequest:
        store = self.world.pr_store()
        data = store["pull_requests"].get(pr_id)
        if data is None:
            raise NotFoundError(f"pull request not found: {pr_id}")
        data["body"] = body
        data["status"] = "updated"
        store["pull_requests"][pr_id] = data
        self.world.save_pr_store(store)
        return PullRequest.from_dict(data)

    def resolve_reviews(self, pr_id: str) -> None:
        store = self.world.pr_store()
        comments = store["reviews"].get(pr_id, [])
        for comment in comments:
            comment["resolved"] = True
        store["reviews"][pr_id] = comments
        self.world.save_pr_store(store)

    def merge(self, pr_id: str) -> PullRequest:
        store = self.world.pr_store()
        data = store["pull_requests"].get(pr_id)
        if data is None:
            raise NotFoundError(f"pull request not found: {pr_id}")
        if data["status"] == "merged":
            return PullRequest.from_dict(data)
        data["status"] = "merged"
        store["pull_requests"][pr_id] = data
        self.world.save_pr_store(store)
        return PullRequest.from_dict(data)
