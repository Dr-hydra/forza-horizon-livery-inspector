from __future__ import annotations

import queue
import sys
import threading
import time
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import messagebox, ttk
from PIL import ImageTk

from .exporter import DEFAULT_MAX_SHAPES_PER_FILE, export_layergroup, export_livery
from .gui_common import ResourceBrowserApp
from .gyvl import livery_to_surface_json
from .livery_preview import DEFAULT_PREVIEW_SIZE, PreviewCache, render_livery_surface, source_digest
from .parser import ParseError
from .resource_scanner import ResourceRecord


class VisualBrowserApp(ResourceBrowserApp):
    category = "Visual"
    resource_kinds = ("livery", "layergroup")

    def init_option_variables(self) -> None:
        self.preview_cache = PreviewCache()
        self.preview_cache.cleanup()
        self.preview_windows: set[LiveryPreviewWindow] = set()
        self.split_limit_var = tk.StringVar(value=str(DEFAULT_MAX_SHAPES_PER_FILE))

    def window_title(self) -> str:
        return "Forza Horizon 涂装检查器" if self.language == "zh" else "Forza Horizon Livery Inspector"

    def build_options(self, parent: ttk.LabelFrame) -> None:
        ttk.Label(
            parent,
            text=(
                "每个导出都会包含来源信息；涂装按投影面输出。"
                if self.language == "zh"
                else "Every export includes provenance; liveries are written by projection surface."
            ),
        ).pack(side=tk.LEFT)
        ttk.Label(
            parent,
            text="每个分面文件最大图层数" if self.language == "zh" else "Max shapes per surface file",
        ).pack(side=tk.LEFT, padx=(24, 4))
        ttk.Entry(parent, textvariable=self.split_limit_var, width=8).pack(side=tk.LEFT)

    def build_actions(self, parent: ttk.Frame) -> None:
        ttk.Button(
            parent,
            text="预览" if self.language == "zh" else "Preview",
            command=self.open_selected_preview,
        ).pack(side=tk.LEFT, padx=(12, 4))
        ttk.Button(
            parent,
            text="清理预览缓存" if self.language == "zh" else "Clear preview cache",
            command=self.clear_preview_cache,
        ).pack(side=tk.LEFT, padx=4)

    def open_selected_preview(self) -> None:
        record = self.selected_record()
        if record is None:
            messagebox.showwarning(
                self.window_title(),
                "请先在列表中选择一个涂装。" if self.language == "zh" else "Select a livery in the table first.",
            )
            return
        if record.kind != "livery":
            messagebox.showwarning(
                self.window_title(),
                "当前资源不是涂装。" if self.language == "zh" else "The selected resource is not a livery.",
            )
            return
        window = LiveryPreviewWindow(self, record)
        self.preview_windows.add(window)

    def clear_preview_cache(self) -> None:
        removed = self.preview_cache.clear()
        messagebox.showinfo(
            self.window_title(),
            (f"已清理 {removed} 个预览缓存文件。" if self.language == "zh" else f"Removed {removed} preview cache files."),
        )

    def capture_export_options(self) -> dict[str, Any]:
        try:
            split_limit = int(self.split_limit_var.get())
        except ValueError as exc:
            raise ParseError("max shapes per surface file must be an integer") from exc
        if split_limit <= 0:
            raise ParseError("max shapes per surface file must be greater than zero")
        return {"split_limit": split_limit}

    def export_record(
        self,
        record: ResourceRecord,
        destination: Path,
        options: dict[str, Any],
    ) -> None:
        destination.mkdir(parents=True, exist_ok=True)
        if record.kind == "livery":
            self.export_livery(record, destination, options)
        elif record.kind == "layergroup":
            self.export_layergroup(record, destination, options)
        else:
            raise ParseError(f"unsupported visual resource kind: {record.kind}")

    def export_livery(self, record: ResourceRecord, destination: Path, options: dict[str, Any]) -> None:
        export_livery(record.source, destination, max_shapes_per_file=int(options["split_limit"]))

    def export_layergroup(self, record: ResourceRecord, destination: Path, options: dict[str, Any]) -> None:
        export_layergroup(record.source, destination)


class LiveryPreviewWindow:
    def __init__(self, app: VisualBrowserApp, record: ResourceRecord) -> None:
        self.app = app
        self.record = record
        self.language = app.language
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.closed = False
        self.design: dict[str, Any] | None = None
        self.digest = ""
        self.frames: dict[int, ttk.Frame] = {}
        self.image_labels: dict[int, ttk.Label] = {}
        self.status_labels: dict[int, ttk.Label] = {}
        self.photos: dict[int, ImageTk.PhotoImage] = {}
        self.rendering: set[int] = set()
        self.rendered: set[int] = set()

        self.window = tk.Toplevel(app.root)
        self.window.title(
            f"涂装预览 - {record.name}" if self.language == "zh" else f"Livery preview - {record.name}"
        )
        self.window.geometry("1060x700")
        self.window.minsize(820, 560)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        header = ttk.Frame(self.window, padding=(10, 10, 10, 6))
        header.pack(fill=tk.X)
        ttk.Label(header, text=record.name, font=("Segoe UI", 12, "bold")).pack(side=tk.LEFT)
        ttk.Button(
            header,
            text="清理缓存" if self.language == "zh" else "Clear cache",
            command=self.clear_cache,
        ).pack(side=tk.RIGHT)

        self.notebook = ttk.Notebook(self.window)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        self.notebook.bind("<<NotebookTabChanged>>", self.on_tab_changed)
        self.loading = ttk.Label(
            self.notebook,
            text="正在读取涂装…" if self.language == "zh" else "Loading livery…",
            anchor=tk.CENTER,
        )
        self.notebook.add(self.loading, text="…")

        threading.Thread(target=self.load_design_worker, daemon=True).start()
        self.window.after(100, self.poll_events)

    def load_design_worker(self) -> None:
        try:
            digest = source_digest(self.record.core)
            design = livery_to_surface_json(self.record.source)
            self.events.put(("design", (design, digest)))
        except (OSError, ValueError) as exc:
            self.events.put(("error", str(exc)))

    def build_surface_tabs(self) -> None:
        assert self.design is not None
        self.notebook.forget(self.loading)
        for surface in self.design["surfaces"]:
            index = int(surface["index"])
            frame = ttk.Frame(self.notebook, padding=8)
            image_label = ttk.Label(frame, anchor=tk.CENTER)
            image_label.pack(fill=tk.BOTH, expand=True)
            status_label = ttk.Label(frame, anchor=tk.W)
            status_label.pack(fill=tk.X, pady=(6, 0))
            count = int(surface.get("shape_count") or 0)
            self.notebook.add(frame, text=f"{surface['name']} ({count})")
            self.frames[index] = frame
            self.image_labels[index] = image_label
            self.status_labels[index] = status_label
            if count == 0:
                image_label.configure(text="此面没有图层" if self.language == "zh" else "No layers on this surface")
        preferred = next(
            (
                int(surface["index"])
                for preferred_name in ("left", "right", "top", "front", "back")
                for surface in self.design["surfaces"]
                if surface["name"] == preferred_name and surface.get("shape_count")
            ),
            0,
        )
        if preferred in self.frames:
            self.notebook.select(self.frames[preferred])
            self.ensure_surface(preferred)

    def on_tab_changed(self, _event: tk.Event) -> None:
        selected = self.notebook.select()
        for index, frame in self.frames.items():
            if str(frame) == selected:
                self.ensure_surface(index)
                return

    def ensure_surface(self, index: int) -> None:
        if self.design is None or index in self.rendered or index in self.rendering:
            return
        surface = self.design["surfaces"][index]
        if not surface.get("shape_count"):
            self.rendered.add(index)
            return
        cache_path = self.app.preview_cache.path_for(self.digest, index, DEFAULT_PREVIEW_SIZE)
        cached = self.app.preview_cache.load(cache_path)
        if cached is not None:
            self.show_surface(index, cached, {"shape_count": surface["shape_count"]}, 0.0, True)
            return
        self.rendering.add(index)
        self.status_labels[index].configure(
            text="正在后台渲染…" if self.language == "zh" else "Rendering in the background…"
        )
        threading.Thread(
            target=self.render_surface_worker,
            args=(index, surface, cache_path),
            daemon=True,
        ).start()

    def render_surface_worker(self, index: int, surface: dict[str, Any], cache_path: Path | None) -> None:
        started = time.perf_counter()
        try:
            image, stats = render_livery_surface(surface, DEFAULT_PREVIEW_SIZE)
            self.app.preview_cache.store(cache_path, image)
            self.app.preview_cache.cleanup()
            self.events.put(("surface", (index, image, stats, time.perf_counter() - started, False)))
        except (OSError, ValueError) as exc:
            self.events.put(("surface_error", (index, str(exc))))

    def show_surface(
        self,
        index: int,
        image: Any,
        stats: dict[str, Any],
        elapsed: float,
        cached: bool,
    ) -> None:
        photo = ImageTk.PhotoImage(image)
        self.photos[index] = photo
        self.image_labels[index].configure(image=photo, text="")
        self.rendering.discard(index)
        self.rendered.add(index)
        source = "缓存" if self.language == "zh" else "cache"
        if not cached:
            source = f"{elapsed:.1f} 秒" if self.language == "zh" else f"{elapsed:.1f} s"
        shape_count = stats.get("shape_count", 0)
        fallback = stats.get("fallback_shape_count", 0)
        self.status_labels[index].configure(
            text=(
                f"{shape_count} 层 · {source} · fallback {fallback}"
                if self.language == "zh"
                else f"{shape_count} layers · {source} · {fallback} fallback"
            )
        )

    def clear_cache(self) -> None:
        removed = self.app.preview_cache.clear()
        messagebox.showinfo(
            self.window.title(),
            f"已清理 {removed} 个预览缓存文件。" if self.language == "zh" else f"Removed {removed} preview cache files.",
            parent=self.window,
        )

    def poll_events(self) -> None:
        if self.closed:
            return
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "design":
                    self.design, self.digest = payload
                    self.build_surface_tabs()
                elif kind == "surface":
                    self.show_surface(*payload)
                elif kind == "surface_error":
                    index, error = payload
                    self.rendering.discard(index)
                    self.status_labels[index].configure(text=error)
                elif kind == "error":
                    self.loading.configure(text=str(payload))
        except queue.Empty:
            pass
        if not self.closed:
            self.window.after(100, self.poll_events)

    def close(self) -> None:
        self.closed = True
        self.app.preview_windows.discard(self)
        self.window.destroy()


def main() -> int:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"error: cannot start Tk GUI: {exc}", file=sys.stderr)
        return 2
    app = VisualBrowserApp(root)
    root.after(250, app.scan_automatically)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
