"""Deterministic offline fixtures for tickets and the demo repository."""

from __future__ import annotations

from typing import Any

INITIAL_REPO_FILES = {
    "README.md": "# Hello demo\n\nA tiny repository used by the offline agent prototype.\n",
    "src/greet.py": (
        "def greet(name=\"World\"):\n"
        "    return f\"Hi, {name}\"\n"
    ),
    "tests/test_greet.py": (
        "from src.greet import greet\n\n"
        "def test_greet_default():\n"
        "    assert greet() == \"Hello, World\"\n"
    ),
}

FIXED_GREET = (
    "def greet(name=\"World\"):\n"
    "    return f\"Hello, {name}\"\n"
)

FIXED_GREET_WITH_DOCSTRING = (
    "def greet(name=\"World\"):\n"
    "    \"\"\"Return a greeting for the given name.\"\"\"\n"
    "    return f\"Hello, {name}\"\n"
)

TICKETS: dict[str, dict[str, Any]] = {
    "linear:LIN-101": {
        "source": "linear",
        "ticket_id": "LIN-101",
        "title": "Fix greet() so it returns Hello, World",
        "body": (
            "The greet() helper currently returns Hi. "
            "Update it so the default greeting is Hello, World. "
            "Keep the change inside demo/hello."
        ),
        "repo_id": "demo/hello",
        "url": "https://linear.example/issue/LIN-101",
        "raw": {
            "id": "LIN-101",
            "title": "Fix greet() so it returns Hello, World",
            "description": "Update greet() to return Hello, World.",
            "team": "ENG",
        },
    },
    "slack:SLACK-42": {
        "source": "slack",
        "ticket_id": "SLACK-42",
        "title": "Please fix the greeting in demo/hello",
        "body": (
            "Selected Slack message: greet() still says Hi. "
            "Please make it say Hello, World and open a PR."
        ),
        "repo_id": "demo/hello",
        "url": "https://slack.example/archives/CDEMO/p42",
        "raw": {
            "channel": "CDEMO",
            "ts": "42.0",
            "user": "UDEMO",
            "text": "greet() still says Hi. Please make it say Hello, World.",
        },
    },
    "linear:LIN-202": {
        "source": "linear",
        "ticket_id": "LIN-202",
        "title": "Add dependency requests and keep the greeting fix",
        "body": (
            "Apply the Hello, World greeting fix and add the requests dependency. "
            "Dependency use requires explicit approval."
        ),
        "repo_id": "demo/hello",
        "url": "https://linear.example/issue/LIN-202",
        "raw": {
            "id": "LIN-202",
            "title": "Add dependency requests and keep the greeting fix",
            "description": "Add requests and fix greet().",
        },
    },
    "linear:LIN-303": {
        "source": "linear",
        "ticket_id": "LIN-303",
        "title": "Fix greet() with a transient test failure",
        "body": (
            "Same greeting fix as LIN-101. The demo injects one transient test failure "
            "so retry can be observed."
        ),
        "repo_id": "demo/hello",
        "url": "https://linear.example/issue/LIN-303",
        "raw": {"id": "LIN-303", "title": "Fix greet() with a transient test failure"},
    },
    "linear:LIN-404": {
        "source": "linear",
        "ticket_id": "LIN-404",
        "title": "Change a repository that is not authorized",
        "body": "Please edit secret/ops. This must be rejected.",
        "repo_id": "secret/ops",
        "url": "https://linear.example/issue/LIN-404",
        "raw": {"id": "LIN-404", "title": "Change a repository that is not authorized"},
    },
}


def ticket_key(source: str, ticket_id: str) -> str:
    return f"{source}:{ticket_id}"
