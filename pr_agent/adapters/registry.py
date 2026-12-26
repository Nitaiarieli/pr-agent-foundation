"""Construct adapter sets. Only fake adapters are wired in this prototype."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pr_agent.adapters.fakes import (
    FakeModelAdapter,
    FakePullRequestAdapter,
    FakeRepositoryOps,
    FakeTicketSource,
    FakeWorld,
)
from pr_agent.errors import PermanentError
from pr_agent.policy import is_authorized_source


@dataclass
class AdapterSet:
    tickets: FakeTicketSource
    repository: FakeRepositoryOps
    model: FakeModelAdapter
    pull_requests: FakePullRequestAdapter
    world: FakeWorld


def build_fake_adapters(source: str, fake_root: Path) -> AdapterSet:
    if not is_authorized_source(source):
        raise PermanentError(f"ticket source is not authorized: {source}")
    world = FakeWorld(fake_root)
    return AdapterSet(
        tickets=FakeTicketSource(source),
        repository=FakeRepositoryOps(world),
        model=FakeModelAdapter(),
        pull_requests=FakePullRequestAdapter(world),
        world=world,
    )
