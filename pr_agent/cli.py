"""Command-line interface for the offline prototype."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from pr_agent.adapters.fakes import FakeWorld
from pr_agent.approval import (
    KIND_DEPS,
    KIND_MERGE,
    KIND_WRITES,
    MODE_DEMO,
    MODE_OFFLINE,
    SIMULATED_DISCLAIMER,
)
from pr_agent.errors import AgentError, NotFoundError
from pr_agent.logging_setup import configure_logging
from pr_agent.orchestrator import Orchestrator
from pr_agent.redact import redact_obj, redact_text
from pr_agent.states import State
from pr_agent.types import RunRecord

DEFAULT_DATA_DIR = Path("var") / "pr-agent"
DEMO_PREFIX = "demo-"
DEMO_RETRY_PREFIX = "demo-retry-"


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    configure_logging()
    try:
        return args.handler(args)
    except NotFoundError as exc:
        print(f"error: {safe_error(exc)}", file=sys.stderr)
        return 3
    except AgentError as exc:
        print(f"error: {safe_error(exc)}", file=sys.stderr)
        return 1


def safe_error(exc: BaseException) -> str:
    return redact_text(str(exc))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pr-agent",
        description="Offline local-first software engineering agent prototype.",
    )
    parser.add_argument(
        "--data-dir",
        default=str(DEFAULT_DATA_DIR),
        help="Directory for durable local state (default: var/pr-agent)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo", help="Run the scripted happy-path simulation")
    demo.set_defaults(handler=_cmd_demo)

    demo_retry = sub.add_parser(
        "demo-retry", help="Run the scripted transient-failure and retry simulation"
    )
    demo_retry.set_defaults(handler=_cmd_demo_retry)

    demo_replay = sub.add_parser(
        "demo-replay",
        help="Replay a completed demo run using only isolated simulated approvals",
    )
    demo_replay.add_argument(
        "--demo-dir",
        default="",
        help="Existing demo session directory. Defaults to the newest demo session.",
    )
    demo_replay.set_defaults(handler=_cmd_demo_replay)

    run = sub.add_parser("run", help="Start or replay a non-demo ticket workflow")
    run.add_argument("--source", required=True, choices=["slack", "linear"])
    run.add_argument("--ticket-id", required=True)
    run.add_argument(
        "--approve-writes",
        action="store_true",
        help="Record explicit user approval for simulated external writes",
    )
    run.add_argument(
        "--approve-merge",
        action="store_true",
        help="Record explicit user approval for simulated merge",
    )
    run.add_argument(
        "--approve-deps",
        action="store_true",
        help="Record explicit user approval for dependency use",
    )
    run.add_argument("--actor", default="cli")
    run.set_defaults(handler=_cmd_run)

    resume = sub.add_parser("resume", help="Resume a waiting or failed non-demo run")
    resume.add_argument("--run-id", required=True)
    resume.add_argument("--approve-writes", action="store_true")
    resume.add_argument("--approve-merge", action="store_true")
    resume.add_argument("--approve-deps", action="store_true")
    resume.add_argument("--actor", default="cli")
    resume.set_defaults(handler=_cmd_resume)

    approve = sub.add_parser(
        "approve", help="Record explicit user approval for a non-demo run"
    )
    approve.add_argument("--run-id", required=True)
    approve.add_argument("--kind", required=True, choices=[KIND_WRITES, KIND_MERGE, KIND_DEPS])
    approve.add_argument("--actor", default="cli")
    approve.add_argument("--note", default="")
    approve.set_defaults(handler=_cmd_approve)

    status = sub.add_parser("status", help="Show one run")
    status.add_argument("--run-id", required=True)
    status.set_defaults(handler=_cmd_status)

    audit = sub.add_parser("audit", help="Print the audit trail for one run")
    audit.add_argument("--run-id", required=True)
    audit.set_defaults(handler=_cmd_audit)

    listing = sub.add_parser("list", help="List durable runs")
    listing.set_defaults(handler=_cmd_list)

    tickets = sub.add_parser("tickets", help="List offline fixture tickets")
    tickets.set_defaults(handler=_cmd_tickets)

    return parser


def _cmd_demo(args: argparse.Namespace) -> int:
    data_dir = _fresh_demo_dir(Path(args.data_dir), DEMO_PREFIX)
    orch = Orchestrator(data_dir, mode=MODE_DEMO)
    try:
        _print_simulated_banner("demo", data_dir)
        print("Demo: Linear ticket LIN-101, no approvals yet.")
        run = orch.start(source="linear", ticket_id="LIN-101", actor="demo")
        _print_run(run, orch)
        if run.state != State.AWAITING_WRITE_APPROVAL.value:
            print("demo expected to pause for write approval", file=sys.stderr)
            return 1

        print("\nDemo: recording SIMULATED write approval. This is not user authorization.")
        orch.approve_simulated(
            run.run_id,
            KIND_WRITES,
            actor="demo-simulator",
            note=SIMULATED_DISCLAIMER,
        )
        run = orch.resume(run.run_id, actor="demo")
        _print_run(run, orch)
        if run.state != State.AWAITING_MERGE_APPROVAL.value:
            print("demo expected to pause for merge approval", file=sys.stderr)
            return 1

        print("\nDemo: recording SIMULATED merge approval. This is not user authorization.")
        orch.approve_simulated(
            run.run_id,
            KIND_MERGE,
            actor="demo-simulator",
            note=SIMULATED_DISCLAIMER,
        )
        run = orch.resume(run.run_id, actor="demo")
        _print_run(run, orch)
        print("\nAudit trail:")
        _print_audit(orch.store.list_audit(run.run_id))
        return 0 if run.state == State.COMPLETED.value else 1
    finally:
        orch.close()


def _cmd_demo_retry(args: argparse.Namespace) -> int:
    data_dir = _fresh_demo_dir(Path(args.data_dir), DEMO_RETRY_PREFIX)
    world = FakeWorld(data_dir / "fakes")
    world.set_failures({"test": 1})
    orch = Orchestrator(data_dir, mode=MODE_DEMO)
    try:
        _print_simulated_banner("demo-retry", data_dir)
        print("Demo-retry: injecting one transient failure at the test step.")
        run = orch.start(source="linear", ticket_id="LIN-303", actor="demo")
        _print_run(run, orch)
        if run.state != State.FAILED.value:
            print("demo-retry expected the first test step to fail", file=sys.stderr)
            return 1

        print("\nDemo-retry: retrying from the durable resume state.")
        run = orch.resume(run.run_id, actor="demo")
        _print_run(run, orch)
        if run.state != State.AWAITING_WRITE_APPROVAL.value:
            print("demo-retry expected to pause for simulated write approval", file=sys.stderr)
            return 1

        print("\nDemo-retry: recording SIMULATED write approval. This is not user authorization.")
        orch.approve_simulated(run.run_id, KIND_WRITES, actor="demo-simulator")
        run = orch.resume(run.run_id, actor="demo")
        _print_run(run, orch)
        if run.state != State.AWAITING_MERGE_APPROVAL.value:
            print("demo-retry expected to pause for simulated merge approval", file=sys.stderr)
            return 1

        print("\nDemo-retry: recording SIMULATED merge approval. This is not user authorization.")
        orch.approve_simulated(run.run_id, KIND_MERGE, actor="demo-simulator")
        run = orch.resume(run.run_id, actor="demo")
        _print_run(run, orch)
        print("\nAudit trail:")
        _print_audit(orch.store.list_audit(run.run_id))
        return 0 if run.state == State.COMPLETED.value else 1
    finally:
        orch.close()


def _cmd_demo_replay(args: argparse.Namespace) -> int:
    parent = Path(args.data_dir)
    if args.demo_dir:
        data_dir = Path(args.demo_dir)
    else:
        found = _latest_demo_session(parent, ticket_id="LIN-101")
        if found is None:
            print(
                "demo-replay requires a completed demo run; execute demo first",
                file=sys.stderr,
            )
            return 1
        data_dir = found
    if not (data_dir / "workflow.sqlite").exists():
        print("demo-replay demo directory has no workflow database", file=sys.stderr)
        return 1
    orch = Orchestrator(data_dir, mode=MODE_DEMO)
    try:
        _print_simulated_banner("demo-replay", data_dir)
        runs = [run for run in orch.store.list_runs() if run.ticket_id == "LIN-101"]
        if not runs:
            print("demo-replay requires a completed demo run; execute demo first", file=sys.stderr)
            return 1
        run = runs[0]
        print(
            "Demo-replay: reusing only this demo run's simulated approvals. "
            "User authorization is neither read nor written."
        )
        replayed = orch.start(source="linear", ticket_id="LIN-101", actor="demo-replay")
        _print_run(replayed, orch)
        approvals = orch.store.list_approvals(replayed.run_id)
        if any(item["scope"] != "simulated" for item in approvals):
            print("demo-replay found a non-simulated approval record", file=sys.stderr)
            return 1
        if replayed.run_id != run.run_id:
            print("demo-replay expected the original demo run id", file=sys.stderr)
            return 1
        return 0 if replayed.state == State.COMPLETED.value else 1
    finally:
        orch.close()


def _cmd_run(args: argparse.Namespace) -> int:
    orch = Orchestrator(Path(args.data_dir), mode=MODE_OFFLINE)
    try:
        run = orch.start(
            source=args.source,
            ticket_id=args.ticket_id,
            actor=args.actor,
            grant=_grant_flags(args),
        )
        _print_run(run, orch)
        return _exit_for(run)
    finally:
        orch.close()


def _cmd_resume(args: argparse.Namespace) -> int:
    orch = Orchestrator(Path(args.data_dir), mode=MODE_OFFLINE)
    try:
        run = orch.resume(args.run_id, actor=args.actor, grant=_grant_flags(args))
        _print_run(run, orch)
        return _exit_for(run)
    finally:
        orch.close()


def _cmd_approve(args: argparse.Namespace) -> int:
    orch = Orchestrator(Path(args.data_dir), mode=MODE_OFFLINE)
    try:
        run = orch.approve(args.run_id, args.kind, actor=args.actor, note=args.note)
        _print_run(run, orch)
        return 0
    finally:
        orch.close()


def _cmd_status(args: argparse.Namespace) -> int:
    orch = _open_existing(Path(args.data_dir), args.run_id)
    try:
        _print_run(orch.store.get_run(args.run_id), orch)
        return 0
    finally:
        orch.close()


def _cmd_audit(args: argparse.Namespace) -> int:
    orch = _open_existing(Path(args.data_dir), args.run_id)
    try:
        _print_audit(orch.store.list_audit(args.run_id))
        return 0
    finally:
        orch.close()


def _cmd_list(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    rows: list[dict[str, Any]] = []
    for candidate, mode in _iter_state_dirs(data_dir):
        db_path = candidate / "workflow.sqlite"
        if not db_path.exists():
            continue
        orch = Orchestrator(candidate, mode=mode)
        try:
            for run in orch.store.list_runs():
                rows.append(
                    {
                        "run_id": run.run_id,
                        "mode": run.mode,
                        "source": run.source,
                        "ticket_id": run.ticket_id,
                        "state": run.state,
                        "updated_at": run.updated_at,
                        "data_dir": str(candidate),
                    }
                )
        finally:
            orch.close()
    print(json.dumps(redact_obj(rows), indent=2))
    return 0


def _cmd_tickets(args: argparse.Namespace) -> int:
    from pr_agent.fixtures import TICKETS

    rows = [
        {
            "source": item["source"],
            "ticket_id": item["ticket_id"],
            "title": item["title"],
            "repo_id": item["repo_id"],
        }
        for item in TICKETS.values()
    ]
    print(json.dumps(rows, indent=2))
    return 0


def _open_existing(data_dir: Path, run_id: str) -> Orchestrator:
    for candidate, mode in _iter_state_dirs(data_dir):
        db_path = candidate / "workflow.sqlite"
        if not db_path.exists():
            continue
        orch = Orchestrator(candidate, mode=mode)
        try:
            orch.store.get_run(run_id)
            return orch
        except NotFoundError:
            orch.close()
    raise NotFoundError(f"run not found: {run_id}")


def _iter_state_dirs(data_dir: Path) -> list[tuple[Path, str]]:
    entries: list[tuple[Path, str]] = [(data_dir, MODE_OFFLINE)]
    for session in _demo_session_dirs(data_dir):
        entries.append((session, MODE_DEMO))
    return entries


def _demo_session_dirs(data_dir: Path) -> list[Path]:
    if not data_dir.exists():
        return []
    sessions = [
        child
        for child in data_dir.iterdir()
        if child.is_dir()
        and (
            child.name.startswith(DEMO_PREFIX) or child.name.startswith(DEMO_RETRY_PREFIX)
        )
    ]
    return sorted(sessions, key=lambda path: path.stat().st_mtime, reverse=True)


def _latest_demo_session(data_dir: Path, *, ticket_id: str) -> Path | None:
    for session in _demo_session_dirs(data_dir):
        if not session.name.startswith(DEMO_PREFIX) or session.name.startswith(
            DEMO_RETRY_PREFIX
        ):
            continue
        db_path = session / "workflow.sqlite"
        if not db_path.exists():
            continue
        orch = Orchestrator(session, mode=MODE_DEMO)
        try:
            if any(run.ticket_id == ticket_id for run in orch.store.list_runs()):
                return session
        finally:
            orch.close()
    return None


def _fresh_demo_dir(data_dir: Path, prefix: str) -> Path:
    """Create a new demo session directory. Never delete an operator-supplied path."""
    data_dir.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=str(data_dir)))


def _grant_flags(args: argparse.Namespace) -> list[str]:
    grant: list[str] = []
    if getattr(args, "approve_writes", False):
        grant.append(KIND_WRITES)
    if getattr(args, "approve_merge", False):
        grant.append(KIND_MERGE)
    if getattr(args, "approve_deps", False):
        grant.append(KIND_DEPS)
    return grant


def _print_simulated_banner(command: str, data_dir: Path) -> None:
    print(f"{command}: SIMULATED offline demonstration.")
    print(SIMULATED_DISCLAIMER)
    print(f"Demo state is isolated in a fresh directory: {data_dir}\n")


def _print_run(run: RunRecord, orch: Orchestrator | None = None) -> None:
    payload: dict[str, Any] = {
        "run_id": run.run_id,
        "mode": run.mode,
        "source": run.source,
        "ticket_id": run.ticket_id,
        "state": run.state,
        "last_error": run.last_error,
        "failed_step": run.failed_step,
        "pr": (run.context.get("pr") or {}).get("url"),
        "plan": (run.context.get("plan") or {}).get("summary"),
    }
    if orch is not None:
        payload["approvals"] = orch.store.list_approvals(run.run_id)
    print(json.dumps(redact_obj(payload), indent=2))


def _print_audit(events: list[dict[str, Any]]) -> None:
    print(json.dumps(redact_obj(events), indent=2))


def _exit_for(run: RunRecord) -> int:
    if run.state == State.COMPLETED.value:
        return 0
    if run.state in {
        State.AWAITING_WRITE_APPROVAL.value,
        State.AWAITING_MERGE_APPROVAL.value,
        State.BLOCKED.value,
    }:
        return 2
    if run.state == State.FAILED.value:
        return 1
    return 0
