"""Windows-friendly Tkinter status map. Read-only and manually refreshed."""

from __future__ import annotations

import argparse
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from pr_agent.redact import redact_text
from pr_agent.status_example import (
    ILLUSTRATIVE_NOTICE,
    ILLUSTRATIVE_STORE_PATH,
    illustrative_example_snapshot,
)
from pr_agent.status_map import (
    ACTIVITY_UNKNOWN,
    OUTLINE_AGENT,
    OUTLINE_DEFAULT,
    OUTLINE_FAILED,
    OUTLINE_ILLUSTRATIVE,
    OUTLINE_INTEGRATION,
    OUTLINE_PARTIAL,
    OUTLINE_PENDING,
    StatusMap,
    build_status_map,
    canvas_link_labels,
    compact_status_chips,
    fit_window_geometry,
    header_notice_lines,
    layout_status_map,
    map_detail_lines,
    node_face_lines,
    node_face_offsets,
    node_outline_role,
    wheel_scroll_units,
)
from pr_agent.status_reader import (
    LIVE_INTEGRATIONS_NOTICE,
    LIVENESS_NOTICE,
    READ_ONLY_NOTICE,
    WAL_CONCURRENCY_NOTICE,
    WAL_REFUSAL,
    StoreSnapshot,
    read_status,
    should_apply_read_result,
)

VIEW_STORE = "store"
VIEW_ILLUSTRATIVE = "illustrative"

BG = "#1c1c22"
PANEL = "#24242c"
NODE = "#2d2d38"
NODE_EDGE = "#5a5a68"
TEXT = "#ececf1"
MUTED = "#b4b4c0"
LINK = "#6a6a78"
SELECT = "#c4b5fd"
PENDING = "#e0b15a"
FAIL = "#e08a8a"
PARTIAL = "#d4a017"
ILLUSTRATIVE = "#8fbf9f"
INTEGRATION = "#8ea0b8"
AGENT = "#9bb7d4"
OUTLINE_COLORS = {
    OUTLINE_FAILED: FAIL,
    OUTLINE_PARTIAL: PARTIAL,
    OUTLINE_PENDING: PENDING,
    OUTLINE_INTEGRATION: INTEGRATION,
    OUTLINE_AGENT: AGENT,
    OUTLINE_ILLUSTRATIVE: ILLUSTRATIVE,
    OUTLINE_DEFAULT: NODE_EDGE,
}


class StatusApp:
    def __init__(self, root: tk.Tk, initial_path: str = "") -> None:
        self.root = root
        self.selected_path = initial_path
        self._view_mode = VIEW_ILLUSTRATIVE if not initial_path else VIEW_STORE
        self._busy = False
        self._closed = False
        self._read_generation = 0
        self._snapshot: StoreSnapshot | None = None
        self._map: StatusMap | None = None
        self._selected_node_id = ""
        self._limits_open = False

        root.title("PR agent foundation — process and agent map")
        root.configure(bg=BG)
        root.minsize(640, 480)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.bind("<Configure>", self._on_root_resize)
        root.bind_all("<MouseWheel>", self._on_pointer_wheel)
        root.bind_all("<Shift-MouseWheel>", self._on_pointer_wheel_x)

        root.rowconfigure(2, weight=1)
        root.columnconfigure(0, weight=1)

        header = tk.Frame(root, bg=BG, padx=10, pady=6)
        header.grid(row=0, column=0, sticky="ew")
        title_row = tk.Frame(header, bg=BG)
        title_row.pack(fill=tk.X)
        tk.Label(
            title_row,
            text="Process and agent map",
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 13, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        self._button(title_row, "Limits", self._toggle_limits).pack(side=tk.RIGHT)
        self.chip_var = tk.StringVar()
        tk.Label(
            header,
            textvariable=self.chip_var,
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 9),
            anchor="w",
            justify=tk.LEFT,
            wraplength=1040,
        ).pack(fill=tk.X, pady=(4, 0))
        self.limits_var = tk.StringVar()
        self.limits_label = tk.Label(
            header,
            textvariable=self.limits_var,
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8),
            anchor="w",
            justify=tk.LEFT,
            wraplength=1040,
        )

        controls = tk.Frame(root, bg=BG, padx=10, pady=4)
        controls.grid(row=1, column=0, sticky="ew")
        self._button(controls, "Open store...", self.open_store).pack(side=tk.LEFT)
        self._button(controls, "Demo", self.show_example).pack(side=tk.LEFT, padx=6)
        self._button(controls, "Refresh", self.refresh).pack(side=tk.LEFT, padx=6)
        self.path_var = tk.StringVar(
            value=initial_path or "Illustrative offline example (in memory)"
        )
        tk.Label(
            controls,
            textvariable=self.path_var,
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=10)

        body = tk.PanedWindow(
            root,
            orient=tk.HORIZONTAL,
            bg=BG,
            sashwidth=6,
            sashrelief=tk.FLAT,
        )
        body.grid(row=2, column=0, sticky="nsew", padx=10, pady=4)

        self.map_frame = tk.Frame(body, bg=PANEL, highlightbackground=NODE_EDGE, highlightthickness=1)
        map_frame = self.map_frame
        self.canvas = tk.Canvas(
            map_frame,
            bg=PANEL,
            highlightthickness=0,
            cursor="hand2",
        )
        scroll_y = ttk.Scrollbar(map_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        scroll_x = ttk.Scrollbar(map_frame, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        scroll_y.grid(row=0, column=1, sticky="ns")
        scroll_x.grid(row=1, column=0, sticky="ew")
        map_frame.rowconfigure(0, weight=1)
        map_frame.columnconfigure(0, weight=1)
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.canvas.bind("<Enter>", lambda _event: self.canvas.focus_set())

        side = tk.Frame(body, bg=BG)
        side.rowconfigure(1, weight=1)
        side.rowconfigure(3, weight=2)
        side.columnconfigure(0, weight=1)
        tk.Label(
            side,
            text="Nodes",
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="ew")
        self.list_frame = tk.Frame(side, bg=PANEL)
        list_frame = self.list_frame
        list_frame.grid(row=1, column=0, sticky="nsew", pady=(4, 8))
        list_frame.rowconfigure(0, weight=1)
        list_frame.columnconfigure(0, weight=1)
        self.node_list = tk.Listbox(
            list_frame,
            bg=PANEL,
            fg=TEXT,
            selectbackground="#3b3358",
            selectforeground=TEXT,
            highlightthickness=0,
            relief=tk.FLAT,
            font=("Segoe UI", 9),
            activestyle="none",
            exportselection=False,
        )
        list_scroll = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.node_list.yview)
        self.node_list.configure(yscrollcommand=list_scroll.set)
        self.node_list.grid(row=0, column=0, sticky="nsew")
        list_scroll.grid(row=0, column=1, sticky="ns")
        self.node_list.bind("<<ListboxSelect>>", self._on_list_select)

        tk.Label(
            side,
            text="Details",
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).grid(row=2, column=0, sticky="ew")
        self.detail_frame = tk.Frame(side, bg=PANEL)
        self.detail_frame.grid(row=3, column=0, sticky="nsew", pady=(4, 0))
        self.detail = tk.Text(
            self.detail_frame,
            wrap=tk.WORD,
            bg=PANEL,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            font=("Segoe UI", 9),
            padx=8,
            pady=8,
        )
        detail_scroll = ttk.Scrollbar(
            self.detail_frame, orient=tk.VERTICAL, command=self.detail.yview
        )
        self.detail.configure(yscrollcommand=detail_scroll.set)
        self.detail.grid(row=0, column=0, sticky="nsew")
        detail_scroll.grid(row=0, column=1, sticky="ns")
        self.detail.configure(state=tk.DISABLED)
        self.detail_frame.rowconfigure(0, weight=1)
        self.detail_frame.columnconfigure(0, weight=1)

        body.add(map_frame, stretch="always", minsize=360)
        body.add(side, stretch="never", minsize=240)

        self.status_var = tk.StringVar(
            value="Open an existing prototype data directory or workflow.sqlite file, or use Demo."
        )
        tk.Label(
            root,
            textvariable=self.status_var,
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            padx=10,
            pady=4,
        ).grid(row=3, column=0, sticky="ew")

        self._set_header_notices(illustrative=not initial_path)
        if initial_path:
            self.refresh()
        else:
            self.show_example()

    def _button(self, parent: tk.Misc, text: str, command: object) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg="#34343f",
            fg=TEXT,
            activebackground="#444454",
            activeforeground=TEXT,
            relief=tk.FLAT,
            padx=10,
            pady=3,
            font=("Segoe UI", 9),
        )

    def _toggle_limits(self) -> None:
        self._limits_open = not self._limits_open
        if self._limits_open:
            self.limits_label.pack(fill=tk.X, pady=(4, 0))
        else:
            self.limits_label.pack_forget()

    def open_store(self) -> None:
        if self._closed:
            return
        chosen = filedialog.askdirectory(title="Select an existing prototype data directory")
        if not chosen:
            chosen = filedialog.askopenfilename(
                title="Or select an existing workflow.sqlite file",
                filetypes=[("SQLite store", "*.sqlite"), ("All files", "*.*")],
            )
        if not chosen:
            return
        self.selected_path = chosen
        self.path_var.set(chosen)
        self._view_mode = VIEW_STORE
        self.refresh()

    def show_example(self) -> None:
        if self._closed:
            return
        self._view_mode = VIEW_ILLUSTRATIVE
        self._read_generation += 1
        self._busy = False
        self.path_var.set("Illustrative offline example (in memory)")
        snapshot = illustrative_example_snapshot()
        self._apply_snapshot(
            snapshot,
            ILLUSTRATIVE_STORE_PATH,
            self._read_generation,
            expected_mode=VIEW_ILLUSTRATIVE,
        )

    def refresh(self) -> None:
        if self._closed:
            return
        if self._view_mode == VIEW_ILLUSTRATIVE and not self.selected_path:
            self.show_example()
            return
        if not self.selected_path:
            self.status_var.set("Select a store before refreshing, or use Demo.")
            return
        self._view_mode = VIEW_STORE
        self.path_var.set(self.selected_path)
        self._busy = True
        self._read_generation += 1
        generation = self._read_generation
        path = self.selected_path
        self.status_var.set("Reading store...")
        thread = threading.Thread(
            target=self._read_in_background,
            args=(path, generation),
            daemon=True,
        )
        thread.start()

    def _read_in_background(self, path: str, generation: int) -> None:
        try:
            snapshot = read_status(path)
        except Exception as exc:
            snapshot = StoreSnapshot(
                selected_path=path,
                ok=False,
                illustrative=False,
                message=f"unexpected reader error: {exc}",
                notices=[
                    LIVE_INTEGRATIONS_NOTICE,
                    LIVENESS_NOTICE,
                    READ_ONLY_NOTICE,
                    WAL_REFUSAL,
                    WAL_CONCURRENCY_NOTICE,
                ],
            )
        if snapshot.illustrative:
            snapshot = StoreSnapshot(
                selected_path=path,
                ok=False,
                illustrative=False,
                message="store read returned illustrative data; refusing to display it as a store result",
                notices=[
                    LIVE_INTEGRATIONS_NOTICE,
                    LIVENESS_NOTICE,
                    READ_ONLY_NOTICE,
                    WAL_REFUSAL,
                    WAL_CONCURRENCY_NOTICE,
                ],
            )
        if self._closed:
            return
        try:
            self.root.after(
                0,
                lambda: self._apply_snapshot(
                    snapshot, path, generation, expected_mode=VIEW_STORE
                ),
            )
        except tk.TclError:
            return

    def _apply_snapshot(
        self,
        snapshot: StoreSnapshot,
        path: str,
        generation: int,
        expected_mode: str,
    ) -> None:
        if self._view_mode != expected_mode:
            return
        current_path = (
            ILLUSTRATIVE_STORE_PATH
            if expected_mode == VIEW_ILLUSTRATIVE
            else self.selected_path
        )
        if not should_apply_read_result(
            closed=self._closed,
            current_generation=self._read_generation,
            result_generation=generation,
            current_path=current_path,
            result_path=path,
        ):
            return
        if expected_mode == VIEW_STORE and snapshot.illustrative:
            return
        self._busy = False
        self._snapshot = snapshot
        self._set_header_notices(illustrative=snapshot.illustrative)
        self._map = layout_status_map(
            build_status_map(snapshot),
            max(self.canvas.winfo_width(), 320),
            max(self.canvas.winfo_height(), 1),
        )
        self._selected_node_id = self._default_selection()
        self._fill_node_list()
        self._draw_map()
        prefix = ""
        if snapshot.illustrative:
            prefix = "ILLUSTRATIVE EXAMPLE: "
        elif snapshot.partial:
            prefix = "PARTIAL FAILURE: "
        elif not snapshot.ok:
            prefix = "STORE READ FAILED: "
        self.status_var.set(prefix + snapshot.message)
        self._show_selected_details()

    def _default_selection(self) -> str:
        if self._map is None or not self._map.nodes:
            return ""
        for kind in ("run", "agent", "failure", "process"):
            match = next((node for node in self._map.nodes if node.kind == kind), None)
            if match is not None:
                return match.node_id
        return self._map.nodes[0].node_id

    def _fill_node_list(self) -> None:
        self.node_list.delete(0, tk.END)
        if self._map is None:
            return
        selected_index = 0
        for index, node in enumerate(self._map.nodes):
            self.node_list.insert(
                tk.END,
                f"{node.kind}: {node.title} — {node.activity}",
            )
            if node.node_id == self._selected_node_id:
                selected_index = index
        if self._map.nodes:
            self.node_list.selection_clear(0, tk.END)
            self.node_list.selection_set(selected_index)
            self.node_list.see(selected_index)

    def _draw_map(self) -> None:
        self.canvas.delete("all")
        if self._map is None:
            return
        width = max(self.canvas.winfo_width(), 320)
        height = max(self.canvas.winfo_height(), 1)
        layout_status_map(self._map, width, height)
        self.canvas.configure(
            scrollregion=(
                0,
                0,
                self._map.content_width,
                self._map.content_height,
            )
        )
        self.canvas.create_text(
            12,
            8,
            anchor="nw",
            fill=MUTED,
            font=("Segoe UI", 8),
            text=(
                "Integrations stay not connected. Agent activity is "
                f"{ACTIVITY_UNKNOWN}."
            ),
        )
        nodes = {node.node_id: node for node in self._map.nodes}
        for link in self._map.links:
            source = nodes.get(link.source)
            target = nodes.get(link.target)
            if source is None or target is None:
                continue
            self.canvas.create_line(
                source.x + source.width / 2,
                source.y + source.height / 2,
                target.x + target.width / 2,
                target.y + target.height / 2,
                fill=LINK,
                width=1,
            )
        for label, label_x, label_y in canvas_link_labels(self._map):
            self.canvas.create_text(
                label_x,
                label_y,
                fill=MUTED,
                font=("Segoe UI", 8),
                text=label,
            )
        for node in self._map.nodes:
            self._draw_node(node)

    def _draw_node(self, node: object) -> None:
        selected = node.node_id == self._selected_node_id
        edge = SELECT if selected else self._node_edge(node)
        self.canvas.create_rectangle(
            node.x,
            node.y,
            node.x + node.width,
            node.y + node.height,
            fill=NODE,
            outline=edge,
            width=2 if selected else 1,
        )
        title, subtitle = node_face_lines(node)
        title_y, subtitle_y = node_face_offsets(node)
        self.canvas.create_text(
            node.x + 6,
            node.y + title_y,
            anchor="nw",
            fill=TEXT,
            font=("Segoe UI", 8, "bold"),
            text=redact_text(title),
            width=node.width - 12,
        )
        self.canvas.create_text(
            node.x + 6,
            node.y + subtitle_y,
            anchor="nw",
            fill=MUTED,
            font=("Segoe UI", 8),
            text=redact_text(subtitle),
            width=node.width - 12,
        )

    def _node_edge(self, node: object) -> str:
        if self._map is None:
            return NODE_EDGE
        return OUTLINE_COLORS.get(node_outline_role(self._map, node), NODE_EDGE)

    def _set_header_notices(self, *, illustrative: bool) -> None:
        chips = compact_status_chips(illustrative=illustrative)
        self.chip_var.set("   ·   ".join(chips))
        full = header_notice_lines(
            illustrative=illustrative,
            live_integrations_notice=LIVE_INTEGRATIONS_NOTICE,
            liveness_notice=LIVENESS_NOTICE,
            read_only_notice=READ_ONLY_NOTICE,
            wal_refusal=WAL_REFUSAL,
            wal_concurrency_notice=WAL_CONCURRENCY_NOTICE,
            illustrative_notice=ILLUSTRATIVE_NOTICE,
        )
        self.limits_var.set("\n".join(full))

    def _on_canvas_click(self, event: tk.Event) -> None:
        if self._closed or self._map is None:
            return
        node = self._map.hit_test(self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))
        if node is None:
            return
        self._selected_node_id = node.node_id
        self._fill_node_list()
        self._draw_map()
        self._show_selected_details()

    def _on_list_select(self, _event: object) -> None:
        if self._closed or self._map is None:
            return
        selection = self.node_list.curselection()
        if not selection:
            return
        index = int(selection[0])
        if index >= len(self._map.nodes):
            return
        self._selected_node_id = self._map.nodes[index].node_id
        self._draw_map()
        self._show_selected_details()

    def _on_canvas_resize(self, _event: object) -> None:
        if self._closed or self._map is None:
            return
        self._draw_map()

    def _on_root_resize(self, event: tk.Event) -> None:
        if event.widget is not self.root or self._closed:
            return
        wrap = max(event.width - 40, 320)
        for child in self.root.winfo_children():
            self._update_wrap(child, wrap)

    def _update_wrap(self, widget: tk.Misc, wrap: int) -> None:
        if isinstance(widget, tk.Label):
            try:
                widget.configure(wraplength=wrap)
            except tk.TclError:
                pass
        for child in widget.winfo_children():
            self._update_wrap(child, wrap)

    def _pointer_widget(self, event: tk.Event) -> tk.Misc | None:
        try:
            return self.root.winfo_containing(event.x_root, event.y_root)
        except tk.TclError:
            return None

    def _is_under(self, widget: tk.Misc | None, ancestor: tk.Misc) -> bool:
        current = widget
        while current is not None:
            if current == ancestor:
                return True
            current = getattr(current, "master", None)
        return False

    def _on_pointer_wheel(self, event: tk.Event) -> str | None:
        if self._closed:
            return None
        widget = self._pointer_widget(event)
        if self._is_under(widget, self.canvas) or self._is_under(widget, self.map_frame):
            return self._on_canvas_wheel(event)
        if self._is_under(widget, self.node_list) or self._is_under(widget, self.list_frame):
            return self._on_list_wheel(event)
        if self._is_under(widget, self.detail) or self._is_under(widget, self.detail_frame):
            return self._on_detail_wheel(event)
        return None

    def _on_pointer_wheel_x(self, event: tk.Event) -> str | None:
        if self._closed:
            return None
        widget = self._pointer_widget(event)
        if self._is_under(widget, self.canvas) or self._is_under(widget, self.map_frame):
            return self._on_canvas_wheel_x(event)
        return None

    def _on_canvas_wheel(self, event: tk.Event) -> str:
        self.canvas.yview_scroll(wheel_scroll_units(int(event.delta)), "units")
        return "break"

    def _on_canvas_wheel_x(self, event: tk.Event) -> str:
        self.canvas.xview_scroll(wheel_scroll_units(int(event.delta)), "units")
        return "break"

    def _on_list_wheel(self, event: tk.Event) -> str:
        self.node_list.yview_scroll(wheel_scroll_units(int(event.delta)), "units")
        return "break"

    def _on_detail_wheel(self, event: tk.Event) -> str:
        self.detail.yview_scroll(wheel_scroll_units(int(event.delta)), "units")
        return "break"

    def _show_selected_details(self) -> None:
        if self._map is None:
            return
        node = self._map.node_by_id(self._selected_node_id)
        lines = [redact_text(line) for line in map_detail_lines(self._map, node)]
        self._set_detail("\n".join(lines))

    def _set_detail(self, text: str) -> None:
        if self._closed:
            return
        self.detail.configure(state=tk.NORMAL)
        self.detail.delete("1.0", tk.END)
        self.detail.insert(tk.END, text)
        self.detail.configure(state=tk.DISABLED)

    def _on_close(self) -> None:
        self._closed = True
        self._read_generation += 1
        try:
            self.root.unbind_all("<MouseWheel>")
            self.root.unbind_all("<Shift-MouseWheel>")
            self.root.destroy()
        except tk.TclError:
            return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only process and agent map for a prototype data store."
    )
    parser.add_argument(
        "--data-dir",
        default="",
        help="Optional existing data directory or workflow.sqlite path to open.",
    )
    args = parser.parse_args(argv)
    initial = str(Path(args.data_dir)) if args.data_dir else ""
    root = tk.Tk()
    root.geometry(
        fit_window_geometry(root.winfo_screenwidth(), root.winfo_screenheight())
    )
    StatusApp(root, initial_path=initial)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
