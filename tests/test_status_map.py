import tempfile
import unittest
from pathlib import Path

from pr_agent.status_example import ILLUSTRATIVE_NOTICE, illustrative_example_snapshot
from pr_agent.status_map import (
    ACTIVITY_UNKNOWN,
    OUTLINE_FAILED,
    OUTLINE_PARTIAL,
    PIPELINE,
    STORE_VIEW_NOTICE,
    VIEW_FAILED,
    VIEW_PARTIAL,
    activity_label,
    box_overlaps_node,
    build_status_map,
    canvas_link_labels,
    compact_status_chips,
    fit_window_geometry,
    header_notice_lines,
    label_box,
    layout_has_overlap,
    layout_status_map,
    map_detail_lines,
    map_view_kind,
    fitted_node_height,
    node_face_lines,
    node_face_offsets,
    node_outline_role,
    process_id_for_state,
    selected_link_labels,
    visible_link_labels,
    visible_node_text,
    wheel_scroll_units,
)
from pr_agent.status_reader import (
    LIVE_INTEGRATIONS_NOTICE,
    LIVENESS_NOTICE,
    LIVENESS_UNKNOWN,
    READ_ONLY_NOTICE,
    WAL_CONCURRENCY_NOTICE,
    WAL_REFUSAL,
    RunStatus,
    StoreSnapshot,
    read_status,
)
from pr_agent.states import State


FORBIDDEN_ACTIVITY_WORDS = (
    "live agent",
    "currently working",
    "is working",
    "agent is live",
    "running now",
)


def _recorded_run(**overrides: object) -> RunStatus:
    values = {
        "store_path": "C:/stores/workflow.sqlite",
        "run_id": "run-1",
        "source": "linear",
        "ticket_id": "LIN-101",
        "mode": "offline",
        "mode_label": "offline",
        "state": "awaiting_write_approval",
        "pending_approval": "writes",
        "approval_status": "awaiting writes approval",
        "last_event": "approval_required",
        "last_event_at": "2026-01-01T00:00:01+00:00",
        "last_recorded_actor": "workflow",
        "liveness": LIVENESS_UNKNOWN,
        "updated_at": "2026-01-01T00:00:00+00:00",
        "recorded_approvals": [],
    }
    values.update(overrides)
    return RunStatus(**values)  # type: ignore[arg-type]


class StatusMapTests(unittest.TestCase):
    def test_illustrative_map_covers_pipeline_and_stays_offline(self) -> None:
        snapshot = illustrative_example_snapshot()
        status_map = layout_status_map(build_status_map(snapshot), 1200, 700)
        self.assertTrue(status_map.illustrative)
        self.assertTrue(status_map.ok)
        process_ids = [
            node.node_id for node in status_map.nodes if node.kind == "process"
        ]
        for stage in PIPELINE:
            self.assertIn(f"process:{stage}", process_ids)
        self.assertEqual(process_id_for_state(State.PR_OPEN.value), "pull_request")
        self.assertTrue(any(node.kind == "agent" for node in status_map.nodes))
        self.assertEqual(
            len([node for node in status_map.nodes if node.kind == "run"]),
            1,
        )
        self.assertTrue(any(node.kind == "integration" for node in status_map.nodes))
        self.assertTrue(all(node.x >= 0 and node.y >= 0 for node in status_map.nodes))

    def test_activity_is_always_unknown_not_connected(self) -> None:
        snapshot = illustrative_example_snapshot()
        status_map = build_status_map(snapshot)
        self.assertEqual(activity_label(), ACTIVITY_UNKNOWN)
        for node in status_map.nodes:
            self.assertEqual(node.activity, ACTIVITY_UNKNOWN)
            blob = " ".join(
                [node.title, node.subtitle, node.recorded_status, *node.detail_lines]
            ).lower()
            for word in FORBIDDEN_ACTIVITY_WORDS:
                self.assertNotIn(word, blob)
        details = " ".join(map_detail_lines(status_map, status_map.nodes[0])).lower()
        self.assertIn(ACTIVITY_UNKNOWN, details)
        self.assertIn("illustrative", details)
        self.assertIn("not a real active agent", details)

    def test_recorded_pending_and_approval_distinctions_are_kept(self) -> None:
        snapshot = StoreSnapshot(
            selected_path="C:/stores",
            ok=True,
            illustrative=False,
            message="read 2 recorded run(s) from 1 store(s)",
            runs=[
                _recorded_run(),
                _recorded_run(
                    run_id="run-2",
                    pending_approval="none",
                    approval_status="writes approval recorded; run not resumed",
                    recorded_approvals=["writes:user:EXPLICIT_USER_APPROVAL"],
                ),
            ],
        )
        status_map = build_status_map(snapshot)
        write_node = status_map.node_by_id("process:write_approval")
        self.assertIsNotNone(write_node)
        assert write_node is not None
        details = " ".join(write_node.detail_lines)
        self.assertIn("awaiting writes approval", details)
        self.assertIn("writes approval recorded; run not resumed", details)
        run_details = [
            " ".join(node.detail_lines)
            for node in status_map.nodes
            if node.kind == "run"
        ]
        self.assertTrue(any("Pending approval: writes" in item for item in run_details))
        self.assertTrue(
            any("writes approval recorded; run not resumed" in item for item in run_details)
        )
        self.assertTrue(all(node.activity == ACTIVITY_UNKNOWN for node in status_map.nodes))
        self.assertIn("recorded stage present", write_node.subtitle)
        self.assertIn("pending writes", write_node.subtitle)
        self.assertIn("writes approval recorded; run not resumed", write_node.subtitle)

    def test_failed_store_read_does_not_build_illustrative_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = read_status(Path(tmp) / "missing-store")
            status_map = build_status_map(snapshot)
            self.assertFalse(snapshot.ok)
            self.assertFalse(snapshot.illustrative)
            self.assertFalse(status_map.illustrative)
            self.assertFalse(status_map.ok)
            self.assertEqual(len(status_map.nodes), 1)
            self.assertEqual(status_map.nodes[0].kind, "failure")
            self.assertIn(
                "illustrative example was not substituted",
                " ".join(status_map.nodes[0].detail_lines).lower(),
            )
            self.assertFalse(any(node.kind == "run" for node in status_map.nodes))

    def test_partial_snapshot_keeps_honest_partial_label(self) -> None:
        snapshot = StoreSnapshot(
            selected_path="C:/stores",
            ok=False,
            partial=True,
            illustrative=False,
            message="partial read: 1 recorded run(s) from 1 store(s); some stores could not be read",
            runs=[_recorded_run()],
            notices=["partial"],
        )
        status_map = build_status_map(snapshot)
        self.assertTrue(status_map.partial)
        self.assertFalse(status_map.illustrative)
        details = " ".join(map_detail_lines(status_map, None))
        self.assertIn("PARTIAL FAILURE", details)
        self.assertTrue(any(node.kind == "run" for node in status_map.nodes))

    def test_selection_hit_test_returns_the_clicked_node(self) -> None:
        status_map = layout_status_map(
            build_status_map(illustrative_example_snapshot()),
            1200,
            700,
        )
        node = status_map.nodes[0]
        hit = status_map.hit_test(node.x + 4, node.y + 4)
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit.node_id, node.node_id)
        self.assertIsNone(status_map.hit_test(-10, -10))

    def test_partial_and_failed_maps_use_distinct_presentation(self) -> None:
        failed = build_status_map(
            StoreSnapshot(
                selected_path="C:/stores/missing",
                ok=False,
                illustrative=False,
                message="selected path does not exist",
            )
        )
        partial = build_status_map(
            StoreSnapshot(
                selected_path="C:/stores",
                ok=False,
                partial=True,
                illustrative=False,
                message="partial read: 1 recorded run(s) from 1 store(s)",
                runs=[_recorded_run()],
            )
        )
        self.assertEqual(map_view_kind(failed), VIEW_FAILED)
        self.assertEqual(map_view_kind(partial), VIEW_PARTIAL)
        self.assertEqual(node_outline_role(failed, failed.nodes[0]), OUTLINE_FAILED)
        self.assertTrue(partial.nodes)
        self.assertTrue(
            all(node_outline_role(partial, node) == OUTLINE_PARTIAL for node in partial.nodes)
        )
        self.assertNotEqual(
            node_outline_role(partial, partial.nodes[0]),
            node_outline_role(failed, failed.nodes[0]),
        )
        self.assertIn("STORE READ FAILED.", " ".join(map_detail_lines(failed, None)))
        self.assertIn("PARTIAL FAILURE", " ".join(map_detail_lines(partial, None)))
        self.assertNotIn("PARTIAL FAILURE", " ".join(map_detail_lines(failed, None)))

    def test_header_labels_distinguish_example_from_store_view(self) -> None:
        example = header_notice_lines(
            illustrative=True,
            live_integrations_notice=LIVE_INTEGRATIONS_NOTICE,
            liveness_notice=LIVENESS_NOTICE,
            read_only_notice=READ_ONLY_NOTICE,
            wal_refusal=WAL_REFUSAL,
            wal_concurrency_notice=WAL_CONCURRENCY_NOTICE,
            illustrative_notice=ILLUSTRATIVE_NOTICE,
        )
        store = header_notice_lines(
            illustrative=False,
            live_integrations_notice=LIVE_INTEGRATIONS_NOTICE,
            liveness_notice=LIVENESS_NOTICE,
            read_only_notice=READ_ONLY_NOTICE,
            wal_refusal=WAL_REFUSAL,
            wal_concurrency_notice=WAL_CONCURRENCY_NOTICE,
            illustrative_notice=ILLUSTRATIVE_NOTICE,
        )
        self.assertIn(ILLUSTRATIVE_NOTICE, example)
        self.assertNotIn(STORE_VIEW_NOTICE, example)
        self.assertIn(STORE_VIEW_NOTICE, store)
        self.assertNotIn(ILLUSTRATIVE_NOTICE, store)
        self.assertIn(WAL_CONCURRENCY_NOTICE, example)
        self.assertIn(WAL_CONCURRENCY_NOTICE, store)

    def test_short_canvas_layout_does_not_overlap_and_reports_overflow(self) -> None:
        status_map = layout_status_map(
            build_status_map(illustrative_example_snapshot()),
            720,
            420,
        )
        self.assertFalse(layout_has_overlap(status_map))
        self.assertGreaterEqual(status_map.content_width, 720)
        self.assertGreaterEqual(status_map.content_height, 420)
        self.assertTrue(
            all(
                node.x >= 0
                and node.y >= 0
                and node.x + node.width <= status_map.content_width
                and node.y + node.height <= status_map.content_height
                for node in status_map.nodes
            )
        )

    def test_node_face_keeps_full_illustrative_actor_text(self) -> None:
        status_map = build_status_map(illustrative_example_snapshot())
        agent = next(node for node in status_map.nodes if node.kind == "agent")
        face = visible_node_text(agent)
        wrapped_title, wrapped_subtitle = node_face_lines(agent)
        self.assertIn("illustrative-agent", face)
        self.assertIn("not a real active agent", face)
        self.assertIn("unknown/not connected", face)
        self.assertIn("illustrative-agent", wrapped_title.replace("\n", " "))
        self.assertIn("not a real active agent", wrapped_title.replace("\n", " "))
        self.assertIn("unknown/not connected", wrapped_subtitle.replace("\n", " "))

    def test_links_expose_meaningful_labels(self) -> None:
        illustrative = build_status_map(illustrative_example_snapshot())
        recorded = build_status_map(
            StoreSnapshot(
                selected_path="C:/stores",
                ok=True,
                illustrative=False,
                message="read 1 recorded run(s) from 1 store(s)",
                runs=[_recorded_run()],
            )
        )
        illustrative_labels = set(visible_link_labels(illustrative))
        recorded_labels = set(visible_link_labels(recorded))
        self.assertIn("workflow", illustrative_labels)
        self.assertIn("illustrative stage", illustrative_labels)
        self.assertIn("illustrative sample actor", illustrative_labels)
        self.assertIn("not connected", illustrative_labels)
        self.assertIn("recorded stage", recorded_labels)
        self.assertIn("last recorded actor", recorded_labels)
        self.assertIn("not connected", recorded_labels)
        self.assertTrue(all(label.strip() for label in illustrative_labels))
        self.assertTrue(all(label.strip() for label in recorded_labels))

    def test_startup_geometry_fits_common_windows_work_areas(self) -> None:
        for screen in ((1366, 768), (1280, 720), (1920, 1080), (1536, 864)):
            geometry = fit_window_geometry(*screen)
            size, _, offset = geometry.partition("+")
            width_text, height_text = size.split("x")
            width = int(width_text)
            height = int(height_text)
            x_text, y_text = offset.split("+")
            self.assertLessEqual(width, screen[0] - 16)
            self.assertLessEqual(height, screen[1] - 16)
            self.assertGreaterEqual(int(x_text), 0)
            self.assertGreaterEqual(int(y_text), 0)
            self.assertLessEqual(int(x_text) + width, screen[0])
            self.assertLessEqual(int(y_text) + height, screen[1])

    def test_compact_chips_keep_offline_unknown_and_limits_visible(self) -> None:
        example = " ".join(compact_status_chips(illustrative=True))
        store = " ".join(compact_status_chips(illustrative=False))
        self.assertIn("ILLUSTRATIVE", example)
        self.assertIn("OFFLINE", example)
        self.assertIn("not a real active agent", example)
        self.assertIn("RECORDED STORE VIEW", store)
        self.assertNotIn("ILLUSTRATIVE", store)
        for text in (example, store):
            self.assertIn("unknown/not connected", text)
            self.assertIn("not connected", text)
            self.assertIn("WAL/TOCTOU", text)
            self.assertIn("not safe live monitoring", text)

    def test_canvas_link_labels_do_not_overlap_nodes(self) -> None:
        status_map = layout_status_map(
            build_status_map(illustrative_example_snapshot()),
            980,
            560,
        )
        drawn = canvas_link_labels(status_map)
        self.assertTrue(drawn)
        for label, label_x, label_y in drawn:
            box = label_box(label_x, label_y, label)
            self.assertFalse(
                any(box_overlaps_node(box, node) for node in status_map.nodes)
            )
        run = next(node for node in status_map.nodes if node.kind == "run")
        selected = selected_link_labels(status_map, run.node_id)
        self.assertTrue(selected)
        details = " ".join(map_detail_lines(status_map, run))
        self.assertIn("Links:", details)

    def test_mouse_wheel_units_scroll_in_both_directions(self) -> None:
        self.assertEqual(wheel_scroll_units(120), -1)
        self.assertEqual(wheel_scroll_units(-120), 1)
        self.assertEqual(wheel_scroll_units(0), 0)

    def test_compact_overview_keeps_stages_agent_and_integrations(self) -> None:
        status_map = layout_status_map(
            build_status_map(illustrative_example_snapshot()),
            980,
            560,
        )
        self.assertFalse(layout_has_overlap(status_map))
        self.assertTrue(any(node.kind == "process" for node in status_map.nodes))
        self.assertTrue(any(node.kind == "agent" for node in status_map.nodes))
        self.assertTrue(any(node.kind == "integration" for node in status_map.nodes))
        self.assertTrue(
            all(node.subtitle == "not connected" for node in status_map.nodes if node.kind == "integration")
        )

    def test_node_faces_reserve_room_for_wrapped_honest_labels(self) -> None:
        status_map = layout_status_map(
            build_status_map(illustrative_example_snapshot()),
            980,
            560,
        )
        agent = next(node for node in status_map.nodes if node.kind == "agent")
        host = next(
            node
            for node in status_map.nodes
            if node.node_id == "integration:pull_request"
        )
        for node in (agent, host):
            title, subtitle = node_face_lines(node)
            title_y, subtitle_y = node_face_offsets(node)
            title_lines = title.count("\n") + 1
            subtitle_lines = subtitle.count("\n") + 1
            self.assertGreaterEqual(node.height, fitted_node_height(node))
            self.assertGreater(subtitle_y, title_y + (title_lines - 1) * 13)
            self.assertLessEqual(
                subtitle_y + subtitle_lines * 12,
                node.height,
            )
        self.assertIn("not a real active agent", agent.title)
        self.assertEqual(host.title, "Pull request host")
        self.assertEqual(host.subtitle, "not connected")


if __name__ == "__main__":
    unittest.main()
