"""Domain errors for the offline agent foundation."""

from __future__ import annotations


class AgentError(Exception):
    """Base error for workflow and adapter failures."""


class TransientError(AgentError):
    """Retryable failure, such as a simulated timeout."""


class PermanentError(AgentError):
    """Non-retryable failure, such as an unauthorized repository."""


class ApprovalRequired(AgentError):
    """Raised when a gated action is attempted without recorded approval."""

    def __init__(self, kind: str, message: str | None = None) -> None:
        self.kind = kind
        super().__init__(message or f"explicit approval required for {kind}")


class GateFailed(AgentError):
    """Raised when a quality gate blocks progress."""


class NotFoundError(AgentError):
    """Raised when a run, ticket, or repository cannot be found."""
