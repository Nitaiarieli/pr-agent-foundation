"""Shared domain types. All values are JSON-serializable via to_dict()."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


def _as_dict(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if isinstance(value, list):
        return [_as_dict(item) for item in value]
    if isinstance(value, dict):
        return {key: _as_dict(item) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class Ticket:
    source: str
    ticket_id: str
    title: str
    body: str
    repo_id: str
    url: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Ticket:
        return cls(
            source=data["source"],
            ticket_id=data["ticket_id"],
            title=data["title"],
            body=data["body"],
            repo_id=data["repo_id"],
            url=data.get("url", ""),
            raw=dict(data.get("raw") or {}),
        )


@dataclass(frozen=True)
class Understanding:
    summary: str
    goal: str
    constraints: list[str]
    acceptance: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Understanding:
        return cls(
            summary=data["summary"],
            goal=data["goal"],
            constraints=list(data.get("constraints") or []),
            acceptance=list(data.get("acceptance") or []),
        )


@dataclass(frozen=True)
class FileSnapshot:
    path: str
    content: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FileSnapshot:
        return cls(path=data["path"], content=data["content"])


@dataclass(frozen=True)
class RepoSnapshot:
    repo_id: str
    files: list[FileSnapshot]
    authorized: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_id": self.repo_id,
            "files": [item.to_dict() for item in self.files],
            "authorized": self.authorized,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RepoSnapshot:
        return cls(
            repo_id=data["repo_id"],
            files=[FileSnapshot.from_dict(item) for item in data.get("files") or []],
            authorized=bool(data.get("authorized")),
        )

    def file_map(self) -> dict[str, str]:
        return {item.path: item.content for item in self.files}


@dataclass(frozen=True)
class FileChange:
    path: str
    new_content: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FileChange:
        return cls(path=data["path"], new_content=data["new_content"])


@dataclass(frozen=True)
class Plan:
    summary: str
    steps: list[str]
    changes: list[FileChange]
    dependencies: list[str]
    test_command: str
    risks: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "steps": list(self.steps),
            "changes": [item.to_dict() for item in self.changes],
            "dependencies": list(self.dependencies),
            "test_command": self.test_command,
            "risks": list(self.risks),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        return cls(
            summary=data["summary"],
            steps=list(data.get("steps") or []),
            changes=[FileChange.from_dict(item) for item in data.get("changes") or []],
            dependencies=list(data.get("dependencies") or []),
            test_command=data.get("test_command", ""),
            risks=list(data.get("risks") or []),
        )


@dataclass(frozen=True)
class ApplyResult:
    repo_id: str
    changed_paths: list[str]
    already_applied: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ApplyResult:
        return cls(
            repo_id=data["repo_id"],
            changed_paths=list(data.get("changed_paths") or []),
            already_applied=bool(data.get("already_applied")),
        )


@dataclass(frozen=True)
class TestResult:
    passed: bool
    command: str
    output: str
    failures: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TestResult:
        return cls(
            passed=bool(data.get("passed")),
            command=data.get("command", ""),
            output=data.get("output", ""),
            failures=list(data.get("failures") or []),
        )


@dataclass(frozen=True)
class GateResult:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GateResult:
        return cls(name=data["name"], passed=bool(data["passed"]), detail=data["detail"])


@dataclass(frozen=True)
class PullRequest:
    pr_id: str
    repo_id: str
    title: str
    body: str
    branch: str
    status: str
    url: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PullRequest:
        return cls(
            pr_id=data["pr_id"],
            repo_id=data["repo_id"],
            title=data["title"],
            body=data["body"],
            branch=data["branch"],
            status=data["status"],
            url=data["url"],
        )


@dataclass(frozen=True)
class ReviewComment:
    comment_id: str
    author: str
    body: str
    resolved: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReviewComment:
        return cls(
            comment_id=data["comment_id"],
            author=data["author"],
            body=data["body"],
            resolved=bool(data.get("resolved")),
        )


@dataclass
class RunRecord:
    run_id: str
    idempotency_key: str
    source: str
    ticket_id: str
    state: str
    context: dict[str, Any]
    created_at: str
    updated_at: str
    last_error: str | None = None
    failed_step: str | None = None
    resume_state: str | None = None
    mode: str = "offline"

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "idempotency_key": self.idempotency_key,
            "source": self.source,
            "ticket_id": self.ticket_id,
            "mode": self.mode,
            "state": self.state,
            "context": _as_dict(self.context),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_error": self.last_error,
            "failed_step": self.failed_step,
            "resume_state": self.resume_state,
        }
