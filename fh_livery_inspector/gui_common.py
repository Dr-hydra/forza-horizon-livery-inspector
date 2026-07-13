from __future__ import annotations

import locale
import os
import queue
import re
import threading
from pathlib import Path
from typing import Any, Iterable

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .resource_scanner import ResourceRecord, default_output_root, default_scan_roots, scan_save_root


TRANSLATIONS = {
    "en": {
        "auto_scan": "Auto scan",
        "browse": "Browse…",
        "clear": "Clear",
        "created": "Created / modified",
        "details": "Details",
        "error": "Error",
        "export_done": "Export complete: {ok} succeeded, {failed} failed.",
        "export_selected": "Export selected",
        "folder": "Save folder",
        "game": "Game version",
        "kind": "Type",
        "language": "Language",
        "manual_scan": "Scan folder",
        "name": "Name",
        "no_records": "No matching resources found.",
        "no_selection": "Select at least one resource.",
        "options": "Export options",
        "output": "Output folder",
        "path": "Path",
        "resource_count": "{count} resources",
        "scanning": "Scanning save folders…",
        "select_all": "Select all",
        "select_none": "Select none",
        "selected_count": "{count} selected",
        "status_ready": "Ready",
        "unknown": "Unknown",
        "author": "Author",
        "exporting": "Exporting {current}/{total}: {name}",
        "scan_failed": "Scan failed: {error}",
        "choose_save_root": "Choose save root",
        "choose_output_root": "Choose output folder",
        "livery": "Livery",
        "layergroup": "Vinyl group",
    },
    "zh": {
        "auto_scan": "自动扫描",
        "browse": "浏览…",
        "clear": "清空",
        "created": "创建/修改日期",
        "details": "详情",
        "error": "错误",
        "export_done": "导出完成：成功 {ok} 个，失败 {failed} 个。",
        "export_selected": "导出已勾选",
        "folder": "存档目录",
        "game": "游戏版本",
        "kind": "类型",
        "language": "语言",
        "manual_scan": "扫描目录",
        "name": "名称",
        "no_records": "没有找到匹配的资源。",
        "no_selection": "请至少勾选一个资源。",
        "options": "导出选项",
        "output": "输出目录",
        "path": "路径",
        "resource_count": "共 {count} 个资源",
        "scanning": "正在扫描存档目录…",
        "select_all": "全选",
        "select_none": "全不选",
        "selected_count": "已选 {count} 个",
        "status_ready": "就绪",
        "unknown": "未知",
        "author": "作者",
        "exporting": "正在导出 {current}/{total}：{name}",
        "scan_failed": "扫描失败：{error}",
        "choose_save_root": "选择存档根目录",
        "choose_output_root": "选择输出目录",
        "livery": "涂装",
        "layergroup": "贴花组",
    },
}


def system_language() -> str:
    candidates = [locale.getlocale()[0], os.environ.get("LANG"), os.environ.get("LC_ALL")]
    return "zh" if any(str(value or "").lower().startswith("zh") for value in candidates) else "en"


class ResourceBrowserApp:
    title_key = ""
    category = "Exports"
    resource_kinds: tuple[str, ...] = ()

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.language_mode = "system"
        self.language = system_language()
        self.save_root_var = tk.StringVar()
        self.output_root_var = tk.StringVar(value=str(default_output_root(self.category)))
        self.status_var = tk.StringVar()
        self.records: list[ResourceRecord] = []
        self.records_by_item: dict[str, ResourceRecord] = {}
        self.checked: set[str] = set()
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._busy = False
        self.init_option_variables()
        self.build_ui()
        self.root.after(100, self.poll_events)

    def init_option_variables(self) -> None:
        pass

    def tr(self, key: str, **values: Any) -> str:
        text = TRANSLATIONS[self.language].get(key, key)
        return text.format(**values) if values else text

    def build_ui(self) -> None:
        for child in self.root.winfo_children():
            child.destroy()
        self.root.title(self.window_title())
        self.root.geometry("1280x760")
        self.root.minsize(960, 600)
        outer = ttk.Frame(self.root, padding=10)
        outer.pack(fill=tk.BOTH, expand=True)

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(toolbar, text=self.tr("folder")).pack(side=tk.LEFT)
        ttk.Entry(toolbar, textvariable=self.save_root_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        ttk.Button(toolbar, text=self.tr("browse"), command=self.choose_save_root).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text=self.tr("manual_scan"), command=self.scan_manual_root).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text=self.tr("auto_scan"), command=self.scan_automatically).pack(side=tk.LEFT, padx=2)

        language_bar = ttk.Frame(outer)
        language_bar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(language_bar, text=self.tr("language")).pack(side=tk.LEFT)
        language_box = ttk.Combobox(
            language_bar,
            state="readonly",
            width=12,
            values=("System", "中文", "English"),
        )
        language_box.set({"system": "System", "zh": "中文", "en": "English"}[self.language_mode])
        language_box.pack(side=tk.LEFT, padx=6)
        language_box.bind("<<ComboboxSelected>>", lambda _event: self.change_language(language_box.get()))
        ttk.Label(language_bar, text=self.tr("output")).pack(side=tk.LEFT, padx=(20, 0))
        ttk.Entry(language_bar, textvariable=self.output_root_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        ttk.Button(language_bar, text=self.tr("browse"), command=self.choose_output_root).pack(side=tk.LEFT)

        actions = ttk.Frame(outer)
        actions.pack(fill=tk.X, pady=(0, 6))
        ttk.Button(actions, text=self.tr("select_all"), command=lambda: self.set_all_checked(True)).pack(side=tk.LEFT)
        ttk.Button(actions, text=self.tr("select_none"), command=lambda: self.set_all_checked(False)).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text=self.tr("clear"), command=self.clear_records).pack(side=tk.LEFT, padx=4)
        self.build_actions(actions)
        self.selection_label = ttk.Label(actions, text=self.tr("selected_count", count=len(self.checked)))
        self.selection_label.pack(side=tk.RIGHT)

        tree_frame = ttk.Frame(outer)
        tree_frame.pack(fill=tk.BOTH, expand=True)
        columns = ("checked", "name", "kind", "author", "created", "game", "details", "path")
        self.tree = ttk.Treeview(tree_frame, columns=columns, show="headings", selectmode="browse")
        headings = {
            "checked": "✓",
            "name": self.tr("name"),
            "kind": self.tr("kind"),
            "author": self.tr("author"),
            "created": self.tr("created"),
            "game": self.tr("game"),
            "details": self.tr("details"),
            "path": self.tr("path"),
        }
        widths = {"checked": 45, "name": 190, "kind": 90, "author": 130, "created": 145, "game": 120, "details": 170, "path": 360}
        for column in columns:
            self.tree.heading(column, text=headings[column])
            self.tree.column(column, width=widths[column], minwidth=40, stretch=column in {"name", "details", "path"})
        y_scroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        x_scroll = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        self.tree.bind("<Button-1>", self.on_tree_click)
        self.tree.bind("<Double-1>", self.on_tree_double_click)

        options = ttk.LabelFrame(outer, text=self.tr("options"), padding=8)
        options.pack(fill=tk.X, pady=(8, 6))
        self.build_options(options)

        bottom = ttk.Frame(outer)
        bottom.pack(fill=tk.X)
        self.status_var.set(self.tr("status_ready"))
        ttk.Label(bottom, textvariable=self.status_var).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.export_button = ttk.Button(bottom, text=self.tr("export_selected"), command=self.start_export)
        self.export_button.pack(side=tk.RIGHT)
        self.populate_tree()

    def window_title(self) -> str:
        return self.title_key

    def build_options(self, parent: ttk.LabelFrame) -> None:
        pass

    def build_actions(self, parent: ttk.Frame) -> None:
        pass

    def change_language(self, displayed: str) -> None:
        self.language_mode = {"中文": "zh", "English": "en"}.get(displayed, "system")
        self.language = system_language() if self.language_mode == "system" else self.language_mode
        self.build_ui()

    def choose_save_root(self) -> None:
        selected = filedialog.askdirectory(title=self.tr("choose_save_root"), initialdir=self.save_root_var.get() or None)
        if selected:
            self.save_root_var.set(selected)

    def choose_output_root(self) -> None:
        selected = filedialog.askdirectory(title=self.tr("choose_output_root"), initialdir=self.output_root_var.get() or None)
        if selected:
            self.output_root_var.set(selected)

    def scan_manual_root(self) -> None:
        text = self.save_root_var.get().strip()
        if not text:
            self.choose_save_root()
            text = self.save_root_var.get().strip()
        if text:
            self.start_scan([Path(text)])

    def scan_automatically(self) -> None:
        self.start_scan(default_scan_roots())

    def start_scan(self, roots: Iterable[Path]) -> None:
        if self._busy:
            return
        roots = list(roots)
        self._busy = True
        self.status_var.set(self.tr("scanning"))
        threading.Thread(target=self.scan_worker, args=(roots,), daemon=True).start()

    def scan_worker(self, roots: list[Path]) -> None:
        records: dict[str, ResourceRecord] = {}
        errors: list[str] = []
        for root in roots:
            try:
                for record in scan_save_root(root, self.resource_kinds):
                    records[record.stable_id] = record
            except (OSError, ValueError) as exc:
                errors.append(str(exc))
        self.events.put(("scan_done", (list(records.values()), errors)))

    def populate_tree(self) -> None:
        if not hasattr(self, "tree"):
            return
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.records_by_item.clear()
        for index, record in enumerate(self.records):
            item = f"resource-{index}"
            self.records_by_item[item] = record
            self.tree.insert("", tk.END, iid=item, values=self.tree_values(record))
        if hasattr(self, "selection_label"):
            self.selection_label.configure(text=self.tr("selected_count", count=len(self.checked)))

    def tree_values(self, record: ResourceRecord) -> tuple[str, ...]:
        return (
            "☑" if record.stable_id in self.checked else "☐",
            record.name,
            self.tr(record.kind),
            record.author or "—",
            record.created_at or "—",
            record.game_version or self.tr("unknown"),
            record.details or "—",
            str(record.source),
        )

    def on_tree_click(self, event: tk.Event) -> None:
        item = self.tree.identify_row(event.y)
        column = self.tree.identify_column(event.x)
        if item and column == "#1":
            self.toggle_item(item)

    def on_tree_double_click(self, event: tk.Event) -> None:
        item = self.tree.identify_row(event.y)
        if item and self.tree.identify_column(event.x) != "#1":
            self.toggle_item(item)

    def toggle_item(self, item: str) -> None:
        record = self.records_by_item.get(item)
        if record is None:
            return
        if record.stable_id in self.checked:
            self.checked.remove(record.stable_id)
        else:
            self.checked.add(record.stable_id)
        self.tree.item(item, values=self.tree_values(record))
        self.selection_label.configure(text=self.tr("selected_count", count=len(self.checked)))

    def selected_record(self) -> ResourceRecord | None:
        selection = self.tree.selection()
        return self.records_by_item.get(selection[0]) if selection else None

    def set_all_checked(self, checked: bool) -> None:
        self.checked = {record.stable_id for record in self.records} if checked else set()
        self.populate_tree()

    def clear_records(self) -> None:
        self.records = []
        self.checked.clear()
        self.populate_tree()
        self.status_var.set(self.tr("status_ready"))

    def start_export(self) -> None:
        if self._busy:
            return
        selected = [record for record in self.records if record.stable_id in self.checked]
        if not selected:
            messagebox.showwarning(self.window_title(), self.tr("no_selection"))
            return
        output = Path(self.output_root_var.get().strip() or default_output_root(self.category))
        try:
            options = self.capture_export_options()
        except (OSError, ValueError) as exc:
            messagebox.showerror(self.window_title(), str(exc))
            return
        self._busy = True
        self.export_button.configure(state=tk.DISABLED)
        threading.Thread(target=self.export_worker, args=(selected, output, options), daemon=True).start()

    def capture_export_options(self) -> dict[str, Any]:
        return {}

    def export_worker(
        self,
        records: list[ResourceRecord],
        output_root: Path,
        options: dict[str, Any],
    ) -> None:
        failures: list[str] = []
        for index, record in enumerate(records, 1):
            self.events.put(("export_progress", (index, len(records), record.name)))
            try:
                destination = output_root / safe_folder_name(record.bundle_name)
                self.export_record(record, destination, options)
            except (OSError, ValueError) as exc:
                failures.append(f"{record.source}: {exc}")
        self.events.put(("export_done", (len(records) - len(failures), failures)))

    def export_record(
        self,
        record: ResourceRecord,
        destination: Path,
        options: dict[str, Any],
    ) -> None:
        raise NotImplementedError

    def poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "scan_done":
                    records, errors = payload
                    self.records = sorted(records, key=lambda item: (item.kind, item.created_at or "", item.name))
                    self.checked.intersection_update(record.stable_id for record in self.records)
                    self.populate_tree()
                    self._busy = False
                    if errors and not records:
                        self.status_var.set(self.tr("scan_failed", error=errors[0]))
                    elif records:
                        self.status_var.set(self.tr("resource_count", count=len(records)))
                    else:
                        self.status_var.set(self.tr("no_records"))
                elif kind == "export_progress":
                    current, total, name = payload
                    self.status_var.set(self.tr("exporting", current=current, total=total, name=name))
                elif kind == "export_done":
                    ok, failures = payload
                    self._busy = False
                    self.export_button.configure(state=tk.NORMAL)
                    text = self.tr("export_done", ok=ok, failed=len(failures))
                    self.status_var.set(text)
                    if failures:
                        messagebox.showerror(self.window_title(), text + "\n\n" + "\n".join(failures[:10]))
                    else:
                        messagebox.showinfo(self.window_title(), text)
        except queue.Empty:
            pass
        self.root.after(100, self.poll_events)

def safe_folder_name(value: str) -> str:
    cleaned = re.sub(r"[<>:\"/\\|?*\x00-\x1F]+", "_", value).strip(" .")
    return cleaned or "resource"
