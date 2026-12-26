"""Authorization policy for ticket sources and repositories."""

from __future__ import annotations

AUTHORIZED_SOURCES = ("slack", "linear")
AUTHORIZED_REPOS = ("demo/hello",)


def is_authorized_source(source: str) -> bool:
    return source in AUTHORIZED_SOURCES


def is_authorized_repo(repo_id: str) -> bool:
    return repo_id in AUTHORIZED_REPOS
