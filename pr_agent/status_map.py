"""High-level node-and-link map built from a status snapshot.

This module does not open stores, measure processes, or contact integrations.
Actual activity is always reported as unknown/not connected.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pr_agent.states import State
from pr_agent.status_reader import (
    LIVE_INTEGRATIONS_NOTICE,
    LIVENESS_NOTICE,
    READ_ONLY_NOTICE,
    RunStatus,
    StoreSnapshot,
)

ACTIVITY_UNKNOWN = "unknown/not connected"
ILLUSTRATIVE_MAP_NOTICE = (
    "ILLUSTRATIVE EXAMPLE map. Nodes are in-memory sample data, not a real "
    "active agent and not measured activity."
)
STORE_VIEW_NOTICE = (
    "Recorded store view. This is not the illustrative example."
)
VIEW_ILLUSTRATIVE = "illustrative"
VIEW_PARTIAL = "partial"
VIEW_FAILED = "failed"
VIEW_RECORDED = "recorded"
OUTLINE_FAILED = "failed"
OUTLINE_PARTIAL = "partial"
OUTLINE_PENDING = "pending"
OUTLINE_INTEGRATION = "integration"
OUTLINE_AGENT = "agent"
OUTLINE_ILLUSTRATIVE = "illustrative"
OUTLINE_DEFAULT = "default"

PROCESS_GROUPS: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("intake", "Intake", frozenset({State.RECEIVED.value})),
    (
        "understand",
        "Understand",
        frozenset({State.UNDERSTANDING.value, State.UNDERSTOOD.value}),
    ),
    (
        "inspect",
        "Inspect",
        frozenset({State.INSPECTING.value, State.INSPECTED.value}),
    ),
    ("plan", "Plan", frozenset({State.PLANNING.value, State.PLANNED.value})),
    (
        "implement",
        "Implement",
        frozenset({State.IMPLEMENTING.value, State.IMPLEMENTED.value}),
    ),
    ("test", "Test", frozenset({State.TESTING.value, State.TESTED.value})),
    (
        "gate",
        "Gate",
        frozenset({State.GATING.value, State.GATES_PASSED.value}),
    ),
    (
        "write_approval",
        "Write approval",
        frozenset({State.AWAITING_WRITE_APPROVAL.value}),
    ),
    (
        "pull_request",
        "Pull request",
        frozenset({State.PREPARING_PR.value, State.PR_OPEN.value}),
    ),
    (
        "review",
        "Review",
        frozenset(
            {
                State.COLLECTING_REVIEW.value,
                State.AWAITING_REVIEW.value,
                State.HANDLING_REVIEW.value,
                State.REVIEW_ADDRESSED.value,
            }
        ),
    ),
    (
        "recheck",
        "Recheck",
        frozenset(
            {
                State.RETESTING.value,
                State.RETESTED.value,
                State.REGATING.value,
                State.MERGE_GATES_PASSED.value,
                State.UPDATING_PR.value,
            }
        ),
    ),
    (
        "merge",
        "Merge",
        frozenset({State.AWAITING_MERGE_APPROVAL.value, State.MERGING.value}),
    ),
    ("complete", "Complete", frozenset({State.COMPLETED.value})),
    ("blocked", "Blocked", frozenset({State.BLOCKED.value})),
    ("failed", "Failed", frozenset({State.FAILED.value})),
)

STATE_TO_PROCESS = {
    state: group_id
    for group_id, _title, states in PROCESS_GROUPS
    for state in states
}

INTEGRATIONS: tuple[tuple[str, str], ...] = (
    ("slack", "Slack"),
    ("linear", "Linear"),
    ("model", "Model"),
    ("git", "Git"),
    ("pull_request", "Pull request host"),
)

PIPELINE = (
    "intake",
    "understand",
    "inspect",
    "plan",
    "implement",
    "test",
    "gate",
    "write_approval",
    "pull_request",
    "review",
    "recheck",
    "merge",
    "complete",
)


@dataclass
class MapNode:
    node_id: str
    kind: str
    title: str
    subtitle: str
    activity: str
    recorded_status: str
    detail_lines: list[str] = field(default_factory=list)
    illustrative: bool = False
    x: float = 0.0
    y: float = 0.0
    width: float = 124.0
    height: float = 52.0

    def contains(self, x: float, y: float) -> bool:
        return (
            self.x <= x <= self.x + self.width and self.y <= y <= self.y + self.height
        )


@dataclass
class MapLink:
    source: str
    target: str
    label: str


@dataclass
class StatusMap:
    nodes: list[MapNode]
    links: list[MapLink]
    notices: list[str]
    message: str
    illustrative: bool = False
    partial: bool = False
    ok: bool = True
    content_width: float = 0.0
    content_height: float = 0.0

    def node_by_id(self, node_id: str) -> MapNode | None:
        return next((node for node in self.nodes if node.node_id == node_id), None)

    def hit_test(self, x: float, y: float) -> MapNode | None:
        for node in reversed(self.nodes):
            if node.contains(x, y):
                return node
        return None


def activity_label(_run: RunStatus | None = None) -> str:
    return ACTIVITY_UNKNOWN


def process_id_for_state(state: str) -> str:
    return STATE_TO_PROCESS.get(state, "unknown_stage")


def build_status_map(snapshot: StoreSnapshot) -> StatusMap:
    notices = list(snapshot.notices)
    if snapshot.illustrative:
        notices = [ILLUSTRATIVE_MAP_NOTICE, *notices]
    if not snapshot.ok and not snapshot.runs:
        return StatusMap(
            nodes=[
                MapNode(
                    node_id="read_failure",
                    kind="failure",
                    title="Store read failed",
                    subtitle=snapshot.message,
                    activity=ACTIVITY_UNKNOWN,
                    recorded_status="failed read",
                    detail_lines=[
                        snapshot.message,
                        "The illustrative example was not substituted.",
                        ACTIVITY_UNKNOWN,
                        *snapshot.errors,
                    ],
                    illustrative=False,
                )
            ],
            links=[],
            notices=notices,
            message=snapshot.message,
            illustrative=False,
            partial=False,
            ok=False,
        )

    nodes: list[MapNode] = []
    links: list[MapLink] = []
    nodes.extend(_integration_nodes(snapshot.illustrative))
    nodes.extend(_process_nodes(snapshot))
    for left, right in zip(PIPELINE, PIPELINE[1:]):
        links.append(MapLink(f"process:{left}", f"process:{right}", "workflow"))

    agents = _agent_nodes(snapshot)
    nodes.extend(agents)
    run_nodes = _run_nodes(snapshot)
    nodes.extend(run_nodes)

    if snapshot.illustrative and run_nodes:
        sample = run_nodes[0]
        for run in snapshot.runs:
            process_id = f"process:{process_id_for_state(run.state)}"
            if any(node.node_id == process_id for node in nodes):
                links.append(MapLink(sample.node_id, process_id, "illustrative stage"))
        actor_id = _agent_id(snapshot.runs[0].last_recorded_actor)
        if any(node.node_id == actor_id for node in agents):
            links.append(MapLink(actor_id, sample.node_id, "illustrative sample actor"))
        source_id = _integration_id_for_source(snapshot.runs[0].source)
        if source_id:
            links.append(MapLink(source_id, sample.node_id, "not connected"))
    else:
        for run_node, run in zip(run_nodes, snapshot.runs):
            process_id = f"process:{process_id_for_state(run.state)}"
            if any(node.node_id == process_id for node in nodes):
                links.append(MapLink(run_node.node_id, process_id, "recorded stage"))
            actor_id = _agent_id(run.last_recorded_actor)
            if any(node.node_id == actor_id for node in agents):
                links.append(
                    MapLink(actor_id, run_node.node_id, "last recorded actor")
                )
            source_id = _integration_id_for_source(run.source)
            if source_id:
                links.append(MapLink(source_id, run_node.node_id, "not connected"))

    for integration_id, _title in INTEGRATIONS:
        links.append(
            MapLink(f"integration:{integration_id}", "process:intake", "not connected")
        )

    return StatusMap(
        nodes=nodes,
        links=links,
        notices=notices,
        message=snapshot.message,
        illustrative=snapshot.illustrative,
        partial=snapshot.partial,
        ok=snapshot.ok,
    )


def layout_status_map(status_map: StatusMap, width: float, height: float) -> StatusMap:
    width = max(width, 320.0)
    height = max(height, 1.0)
    by_kind: dict[str, list[MapNode]] = {}
    for node in status_map.nodes:
        node.height = fitted_node_height(node)
        by_kind.setdefault(node.kind, []).append(node)

    y = 36.0
    usable = max(width - 32.0, 240.0)
    y = _place_section(
        by_kind.get("integration", []),
        16.0,
        y,
        usable,
        _columns_for(by_kind.get("integration", []), usable, 5),
    )
    process_nodes = [
        node
        for group_id, _title, _states in PROCESS_GROUPS
        for node in by_kind.get("process", [])
        if node.node_id == f"process:{group_id}"
    ]
    extra_process = [
        node
        for node in by_kind.get("process", [])
        if node not in process_nodes
    ]
    processes = process_nodes + extra_process
    y = _place_section(
        processes,
        16.0,
        y,
        usable,
        _columns_for(processes, usable, 7),
    )
    y = _place_section(
        by_kind.get("agent", []),
        16.0,
        y,
        usable,
        _columns_for(by_kind.get("agent", []), usable, 3),
    )
    y = _place_section(
        by_kind.get("run", []),
        16.0,
        y,
        usable,
        _columns_for(by_kind.get("run", []), usable, 4),
    )
    y = _place_section(by_kind.get("failure", []), 16.0, y, usable, 1)
    right = max((node.x + node.width for node in status_map.nodes), default=width)
    bottom = max((node.y + node.height for node in status_map.nodes), default=y)
    status_map.content_width = max(width, right + 16.0)
    status_map.content_height = max(height, bottom + 16.0)
    return status_map


def map_view_kind(status_map: StatusMap) -> str:
    if status_map.illustrative:
        return VIEW_ILLUSTRATIVE
    if status_map.partial:
        return VIEW_PARTIAL
    if not status_map.ok:
        return VIEW_FAILED
    return VIEW_RECORDED


def node_outline_role(status_map: StatusMap, node: MapNode) -> str:
    kind = map_view_kind(status_map)
    if node.kind == "failure" or kind == VIEW_FAILED:
        return OUTLINE_FAILED
    if kind == VIEW_PARTIAL:
        return OUTLINE_PARTIAL
    if node.kind == "integration":
        return OUTLINE_INTEGRATION
    if node.kind == "agent":
        return OUTLINE_AGENT
    if node.illustrative:
        return OUTLINE_ILLUSTRATIVE
    if "pending" in node.subtitle:
        return OUTLINE_PENDING
    return OUTLINE_DEFAULT


def header_notice_lines(
    *,
    illustrative: bool,
    live_integrations_notice: str,
    liveness_notice: str,
    read_only_notice: str,
    wal_refusal: str,
    wal_concurrency_notice: str,
    illustrative_notice: str,
) -> list[str]:
    lines = [
        live_integrations_notice,
        liveness_notice,
        read_only_notice,
        wal_refusal,
        wal_concurrency_notice,
    ]
    if illustrative:
        lines.append(illustrative_notice)
    else:
        lines.append(STORE_VIEW_NOTICE)
    return lines


def visible_node_text(node: MapNode) -> str:
    return f"{node.title}\n{node.subtitle}"


def wrap_node_text(text: str, width_chars: int) -> str:
    width_chars = max(width_chars, 8)
    words = text.split()
    if not words:
        return text
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if len(candidate) <= width_chars:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return "\n".join(lines)


def node_face_lines(node: MapNode) -> tuple[str, str]:
    chars = max(int(node.width // 7), 12)
    return wrap_node_text(node.title, chars), wrap_node_text(node.subtitle, chars)


def visible_link_labels(status_map: StatusMap) -> list[str]:
    return [link.label for link in status_map.links if link.label]


def link_label_position(source: MapNode, target: MapNode) -> tuple[float, float]:
    mid_x = (source.x + source.width / 2.0 + target.x + target.width / 2.0) / 2.0
    if source.y + source.height <= target.y:
        mid_y = (source.y + source.height + target.y) / 2.0
    elif target.y + target.height <= source.y:
        mid_y = (target.y + target.height + source.y) / 2.0
    else:
        mid_y = min(source.y, target.y) - 12.0
    return (mid_x, mid_y)


def label_box(x: float, y: float, text: str) -> tuple[float, float, float, float]:
    width = max(len(text) * 6.0 + 8.0, 24.0)
    height = 14.0
    return (x - width / 2.0, y - height / 2.0, x + width / 2.0, y + height / 2.0)


def box_overlaps_node(
    box: tuple[float, float, float, float],
    node: MapNode,
) -> bool:
    left, top, right, bottom = box
    return not (
        right <= node.x
        or node.x + node.width <= left
        or bottom <= node.y
        or node.y + node.height <= top
    )


def canvas_link_labels(status_map: StatusMap) -> list[tuple[str, float, float]]:
    nodes = {node.node_id: node for node in status_map.nodes}
    drawn: list[tuple[str, float, float]] = []
    seen: set[tuple[str, int, int]] = set()
    for link in status_map.links:
        source = nodes.get(link.source)
        target = nodes.get(link.target)
        if source is None or target is None or not link.label:
            continue
        label_x, label_y = link_label_position(source, target)
        box = label_box(label_x, label_y, link.label)
        if any(box_overlaps_node(box, node) for node in status_map.nodes):
            continue
        key = (link.label, int(label_x), int(label_y))
        if key in seen:
            continue
        seen.add(key)
        drawn.append((link.label, label_x, label_y))
    return drawn


def selected_link_labels(status_map: StatusMap, node_id: str) -> list[str]:
    labels = []
    for link in status_map.links:
        if link.source == node_id or link.target == node_id:
            labels.append(f"{link.label}: {link.source} → {link.target}")
    return labels


def fit_window_geometry(screen_width: int, screen_height: int) -> str:
    margin_w = 48
    margin_h = 80
    width = min(1120, max(screen_width - margin_w, 860))
    height = min(700, max(screen_height - margin_h, 540))
    width = min(width, max(screen_width - 16, 640))
    height = min(height, max(screen_height - 16, 480))
    x = max((screen_width - width) // 2, 0)
    y = max((screen_height - height) // 2, 0)
    return f"{width}x{height}+{x}+{y}"


def wheel_scroll_units(delta: int) -> int:
    if delta == 0:
        return 0
    return -1 if delta > 0 else 1


FACE_PAD_Y = 6.0
TITLE_LINE_PX = 13.0
SUBTITLE_LINE_PX = 12.0
FACE_GAP = 4.0


def node_face_line_counts(node: MapNode) -> tuple[int, int]:
    title, subtitle = node_face_lines(node)
    title_lines = title.count("\n") + 1 if title else 1
    subtitle_lines = subtitle.count("\n") + 1 if subtitle else 1
    return title_lines, subtitle_lines


def fitted_node_height(node: MapNode) -> float:
    title_lines, subtitle_lines = node_face_line_counts(node)
    needed = (
        FACE_PAD_Y
        + title_lines * TITLE_LINE_PX
        + FACE_GAP
        + subtitle_lines * SUBTITLE_LINE_PX
        + FACE_PAD_Y
    )
    return max(node.height, needed)


def node_face_offsets(node: MapNode) -> tuple[float, float]:
    title_lines, _subtitle_lines = node_face_line_counts(node)
    title_y = FACE_PAD_Y
    subtitle_y = FACE_PAD_Y + title_lines * TITLE_LINE_PX + FACE_GAP
    return title_y, subtitle_y


def compact_status_chips(*, illustrative: bool) -> list[str]:
    view = (
        "ILLUSTRATIVE · OFFLINE · not a real active agent"
        if illustrative
        else "RECORDED STORE VIEW · not the illustrative example"
    )
    return [
        view,
        "Liveness: unknown/not connected",
        "Integrations: not connected",
        "Limits: WAL/TOCTOU race — not safe live monitoring",
    ]


def nodes_overlap(left: MapNode, right: MapNode) -> bool:
    return not (
        left.x + left.width <= right.x
        or right.x + right.width <= left.x
        or left.y + left.height <= right.y
        or right.y + right.height <= left.y
    )


def layout_has_overlap(status_map: StatusMap) -> bool:
    nodes = status_map.nodes
    for index, left in enumerate(nodes):
        for right in nodes[index + 1 :]:
            if nodes_overlap(left, right):
                return True
    return False


def map_detail_lines(status_map: StatusMap, node: MapNode | None) -> list[str]:
    lines = list(status_map.notices)
    lines.append("")
    lines.append(status_map.message)
    if status_map.partial:
        lines.append("PARTIAL FAILURE: some stores could not be read.")
    if not status_map.ok and not status_map.partial:
        lines.append("STORE READ FAILED.")
    if status_map.illustrative:
        lines.append("ILLUSTRATIVE EXAMPLE. Not a real active agent.")
    lines.append(f"Actual activity: {ACTIVITY_UNKNOWN}")
    lines.append(LIVE_INTEGRATIONS_NOTICE)
    lines.append(LIVENESS_NOTICE)
    lines.append(READ_ONLY_NOTICE)
    if node is None:
        lines.append("Select a node to inspect recorded or illustrative details.")
        return lines
    lines.append("")
    lines.append(f"Selected: {node.title}")
    lines.append(f"Kind: {node.kind}")
    lines.append(f"Activity: {node.activity}")
    lines.append(f"Recorded status: {node.recorded_status}")
    lines.extend(node.detail_lines)
    link_lines = selected_link_labels(status_map, node.node_id)
    if link_lines:
        lines.append("Links:")
        lines.extend(link_lines)
    return lines


def _integration_nodes(illustrative: bool) -> list[MapNode]:
    nodes = []
    for integration_id, title in INTEGRATIONS:
        nodes.append(
            MapNode(
                node_id=f"integration:{integration_id}",
                kind="integration",
                title=title,
                subtitle="not connected",
                activity=ACTIVITY_UNKNOWN,
                recorded_status="unwired",
                detail_lines=[
                    f"{title} is not connected.",
                    "Live integrations are unwired.",
                    f"Activity: {ACTIVITY_UNKNOWN}",
                ],
                illustrative=illustrative,
                width=118.0,
                height=48.0,
            )
        )
    return nodes


def _process_nodes(snapshot: StoreSnapshot) -> list[MapNode]:
    present: dict[str, list[RunStatus]] = {}
    for run in snapshot.runs:
        present.setdefault(process_id_for_state(run.state), []).append(run)

    nodes: list[MapNode] = []
    known_ids = {group_id for group_id, _title, _states in PROCESS_GROUPS}
    groups = list(PROCESS_GROUPS)
    for group_id in present:
        if group_id not in known_ids:
            groups.append((group_id, "Unrecognized stage", frozenset()))

    for group_id, title, _states in groups:
        runs = present.get(group_id, [])
        if snapshot.illustrative:
            recorded = "illustrative sample stage" if runs else "illustrative stage"
        elif runs:
            recorded = "recorded stage present"
        else:
            recorded = "no recorded run at this stage"
        pending = sorted(
            {run.pending_approval for run in runs if run.pending_approval not in {"", "none"}}
        )
        approval = sorted({run.approval_status for run in runs})
        subtitle_parts = [recorded]
        if pending:
            subtitle_parts.append(f"pending {', '.join(pending)}")
        unresumed = [
            item for item in approval if "approval recorded; run not resumed" in item
        ]
        subtitle_parts.extend(unresumed)
        subtitle = "; ".join(subtitle_parts)
        nodes.append(
            MapNode(
                node_id=f"process:{group_id}",
                kind="process",
                title=title,
                subtitle=subtitle,
                activity=ACTIVITY_UNKNOWN,
                recorded_status=recorded,
                detail_lines=[
                    f"Process: {title}",
                    f"Recorded status: {recorded}",
                    f"Runs at this recorded stage: {len(runs)}",
                    *[
                        f"{run.run_id}: {run.state}; {run.approval_status}; "
                        f"pending {run.pending_approval}"
                        for run in runs
                    ],
                    *[f"Approval / resume: {item}" for item in approval],
                    f"Activity: {ACTIVITY_UNKNOWN}",
                    "A recorded stage is not evidence of current agent activity.",
                ],
                illustrative=snapshot.illustrative,
                width=124.0,
                height=56.0,
            )
        )
    return nodes


def _agent_nodes(snapshot: StoreSnapshot) -> list[MapNode]:
    actors: dict[str, list[RunStatus]] = {}
    for run in snapshot.runs:
        actors.setdefault(run.last_recorded_actor or "unavailable", []).append(run)
    if not actors:
        actors["no recorded actor"] = []
    nodes = []
    for actor, runs in actors.items():
        title = actor
        recorded = (
            "illustrative sample actor"
            if snapshot.illustrative
            else "last recorded actor"
        )
        nodes.append(
            MapNode(
                node_id=_agent_id(actor),
                kind="agent",
                title=title,
                subtitle=ACTIVITY_UNKNOWN,
                activity=ACTIVITY_UNKNOWN,
                recorded_status=recorded,
                detail_lines=[
                    f"Last recorded actor: {actor}",
                    recorded,
                    f"Activity: {ACTIVITY_UNKNOWN}",
                    "This node is not a measured active agent.",
                    *[
                        f"{run.run_id}: recorded stage {run.state}"
                        for run in runs
                    ],
                ],
                illustrative=snapshot.illustrative,
                width=240.0,
                height=56.0,
            )
        )
    return nodes


def _run_nodes(snapshot: StoreSnapshot) -> list[MapNode]:
    if snapshot.illustrative and snapshot.runs:
        first = snapshot.runs[0]
        return [
            MapNode(
                node_id="run:illustrative-sample",
                kind="run",
                title=first.ticket_id or first.run_id,
                subtitle="illustrative sample run",
                activity=ACTIVITY_UNKNOWN,
                recorded_status="illustrative sample run",
                detail_lines=[
                    "ILLUSTRATIVE EXAMPLE sample run.",
                    f"Sample ticket: {first.ticket_id}",
                    f"Last recorded actor: {first.last_recorded_actor}",
                    "This is not a real active agent.",
                    f"Activity: {ACTIVITY_UNKNOWN}",
                    "Stage snapshots:",
                    *[
                        f"{run.state}: {run.approval_status}; pending {run.pending_approval}"
                        for run in snapshot.runs
                    ],
                ],
                illustrative=True,
                width=180.0,
                height=52.0,
            )
        ]

    nodes = []
    for run in snapshot.runs:
        recorded = f"{run.mode_label} recorded run"
        nodes.append(
            MapNode(
                node_id=f"run:{run.row_key()}",
                kind="run",
                title=run.ticket_id or run.run_id,
                subtitle=f"{run.state}; {run.approval_status}",
                activity=ACTIVITY_UNKNOWN,
                recorded_status=recorded,
                detail_lines=[
                    f"Run: {run.run_id}",
                    f"Store: {run.store_path}",
                    f"Row key: {run.row_key()}",
                    f"Mode: {run.mode_label} ({run.mode})",
                    f"Source / ticket: {run.source} / {run.ticket_id}",
                    f"Stage / status: {run.state}",
                    f"Pending approval: {run.pending_approval}",
                    f"Approval / resume: {run.approval_status}",
                    "Recorded approvals: "
                    + (", ".join(run.recorded_approvals) or "none recorded"),
                    f"Last event: {run.last_event}",
                    f"Last event time: {run.last_event_at}",
                    f"Last recorded actor: {run.last_recorded_actor}",
                    f"Liveness: {run.liveness}",
                    f"Activity: {ACTIVITY_UNKNOWN}",
                ],
                illustrative=False,
                width=180.0,
                height=52.0,
            )
        )
    return nodes


def _agent_id(actor: str) -> str:
    return f"agent:{actor}"


def _integration_id_for_source(source: str) -> str | None:
    if source in {"slack", "linear"}:
        return f"integration:{source}"
    return None


def _place_section(
    nodes: list[MapNode],
    x: float,
    y: float,
    width: float,
    columns: int,
) -> float:
    if not nodes:
        return y
    _place_wrapped(nodes, x, y, width, columns)
    return max(node.y + node.height for node in nodes) + 22.0


def _place_wrapped(
    nodes: list[MapNode],
    x: float,
    y: float,
    width: float,
    columns: int,
) -> None:
    if not nodes:
        return
    columns = max(columns, 1)
    gap_x = 10.0
    gap_y = 24.0
    node_width = max(node.width for node in nodes)
    node_height = max(node.height for node in nodes)
    usable_columns = columns
    while usable_columns > 1:
        row_width = usable_columns * node_width + (usable_columns - 1) * gap_x
        if row_width <= width:
            break
        usable_columns -= 1
    row_width = usable_columns * node_width + (usable_columns - 1) * gap_x
    start_x = x + max((width - row_width) / 2.0, 0.0)
    for index, node in enumerate(nodes):
        column = index % usable_columns
        row = index // usable_columns
        node.x = start_x + column * (node_width + gap_x)
        node.y = y + row * (node_height + gap_y)


def _columns_for(nodes: list[MapNode], width: float, preferred: int) -> int:
    if not nodes:
        return 1
    node_width = max(node.width for node in nodes)
    gap_x = 10.0
    columns = max(preferred, 1)
    while columns > 1:
        row_width = columns * node_width + (columns - 1) * gap_x
        if row_width <= width:
            break
        columns -= 1
    return columns
