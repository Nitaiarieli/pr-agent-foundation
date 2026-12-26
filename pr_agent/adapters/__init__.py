"""Adapter interfaces and deterministic fakes."""

from pr_agent.adapters.base import ModelAdapter, PullRequestAdapter, RepositoryOps, TicketSource
from pr_agent.adapters.fakes import (
    FakeModelAdapter,
    FakePullRequestAdapter,
    FakeRepositoryOps,
    FakeTicketSource,
    FakeWorld,
)

__all__ = [
    "FakeModelAdapter",
    "FakePullRequestAdapter",
    "FakeRepositoryOps",
    "FakeTicketSource",
    "FakeWorld",
    "ModelAdapter",
    "PullRequestAdapter",
    "RepositoryOps",
    "TicketSource",
]
