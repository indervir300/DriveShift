"""Shared application state: catalog, settings, scan results and the actions
that open operation dialogs. Pages read from it and listen to its signals."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from ..core import jobs, links, scanner
from ..core.appdata import Settings
from ..core.catalog import load_catalog
from ..core.fsutil import human_size
from ..core.scanner import ScanItem
from .dialogs import CleanConfirmDialog, OperationDialog
from .workers import ScanWorker


class AppState(QObject):
    scan_started = Signal()
    items_changed = Signal()
    scan_finished = Signal()
    operation_done = Signal(dict)
    theme_changed = Signal(str)
    navigate = Signal(str)

    def __init__(self, window: QWidget | None = None):
        super().__init__()
        self.window = window
        self.settings = Settings.load()
        self.catalog = load_catalog()
        self.items: dict[str, ScanItem] = {}
        self.measured: set[str] = set()
        self.scanning = False
        self._worker: ScanWorker | None = None
        self._dirty = False
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._flush)
        self._tick.start(250)

    # --------------------------------------------------------------- scan
    @property
    def custom_paths(self) -> list[str]:
        return list(self.settings.extra.get("custom_paths", []))

    def add_custom_path(self, path: str) -> None:
        paths = self.custom_paths
        if os.path.normcase(path) not in map(os.path.normcase, paths):
            paths.append(path)
            self.settings.extra["custom_paths"] = paths
            self.settings.save()

    def remove_custom_path(self, path: str) -> None:
        paths = [p for p in self.custom_paths if os.path.normcase(p) != os.path.normcase(path)]
        self.settings.extra["custom_paths"] = paths
        self.settings.save()
        self.items.pop(os.path.normcase(path), None)
        self.items_changed.emit()

    def start_scan(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        self.catalog = load_catalog()
        self.scanning = True
        self.measured.clear()
        self._worker = ScanWorker(self.catalog, self.custom_paths, self)
        self._worker.discovered.connect(self._on_discovered)
        self._worker.measured.connect(self._on_measured)
        self._worker.finished_scan.connect(self._on_finished)
        self.scan_started.emit()
        self._worker.start()

    def stop_scan(self) -> None:
        if self._worker:
            self._worker.stop()
            self._worker.wait(5000)

    def _on_discovered(self, items: list) -> None:
        old = self.items
        self.items = {}
        for it in items:
            prev = old.get(it.key)
            if prev and prev.status == it.status:
                it.size, it.files = prev.size, prev.files  # keep old size until re-measured
            self.items[it.key] = it
        self.items_changed.emit()

    def _on_measured(self, item: ScanItem) -> None:
        self.items[item.key] = item
        self.measured.add(item.key)
        self._dirty = True

    def _flush(self) -> None:
        if self._dirty:
            self._dirty = False
            self.items_changed.emit()

    def _on_finished(self) -> None:
        self.scanning = False
        self._flush()
        self.items_changed.emit()
        self.scan_finished.emit()

    def sorted_items(self) -> list[ScanItem]:
        return sorted(self.items.values(), key=lambda i: i.size, reverse=True)

    def totals(self) -> dict:
        on_sys = [i for i in self.items.values() if i.status == scanner.ON_SYSTEM]
        movable = [i for i in on_sys if not i.entry or i.entry.move]
        linked = [i for i in self.items.values() if i.status == scanner.LINKED]
        broken = [i for i in self.items.values() if i.status == scanner.BROKEN]
        cleanable = [i for i in self.items.values()
                     if i.entry and i.entry.clean_safe and i.status == scanner.ON_SYSTEM]
        return {
            "movable": sum(i.size for i in movable), "movable_count": len(movable),
            "moved": sum(i.size for i in linked), "moved_count": len(linked),
            "broken": len(broken),
            "cleanable": sum(i.size for i in cleanable),
        }

    # ------------------------------------------------------------ actions
    def _finish(self, result: dict) -> None:
        self.operation_done.emit(result)
        self.start_scan()

    def _dialog(self, kind: str, spec: dict, **kw) -> OperationDialog:
        dlg = OperationDialog(self.window, kind, spec, settings=self.settings, **kw)
        dlg.completed.connect(self._finish)
        dlg.exec()
        return dlg

    def move(self, item: ScanItem) -> None:
        if not self.settings.target_root:
            QMessageBox.warning(self.window, "DriveShift", "Choose a target folder on another drive in Settings first.")
            self.navigate.emit("settings")
            return
        spec = {"source": item.path, "target": jobs.default_target_for(item.path, self.settings.target_root),
                "processes": item.entry.processes if item.entry else [],
                "entry_id": item.entry.id if item.entry else ""}
        self._dialog("move", spec, size=item.size, title_suffix=item.name)

    def restore(self, source: str, target: str, name: str = "", processes: list[str] | None = None,
                entry_id: str = "", undo_of: str = "") -> None:
        spec = {"source": source, "target": target, "processes": processes or [], "entry_id": entry_id,
                "undo_of": undo_of}
        self._dialog("restore", spec, title_suffix=name or os.path.basename(source))

    def restore_item(self, item: ScanItem) -> None:
        self.restore(item.path, item.link_target or links.link_target(item.path) or "", item.name,
                     item.entry.processes if item.entry else [], item.entry.id if item.entry else "")

    def repair(self, source: str, target: str, action: str, explain: str = "", entry_id: str = "") -> None:
        entry = self.catalog.by_id(entry_id) if entry_id else None
        spec = {"kind": "repair", "action": action, "source": source, "target": target, "explain": explain,
                "entry_id": entry_id, "processes": entry.processes if entry else []}
        self._dialog("repair", spec, title_suffix=os.path.basename(source))

    def clean(self, items: list[ScanItem]) -> None:
        items = [i for i in items if i.entry and i.entry.clean_safe]
        if not items:
            return
        rows = [(i.name, i.link_target or i.path, i.size, i.entry.clean_note) for i in items]
        if CleanConfirmDialog(self.window, rows).exec() != CleanConfirmDialog.Accepted:
            return
        jobs_ = [{"kind": "clean", "source": i.path, "processes": i.entry.processes, "admin": i.entry.admin,
                  "entry_id": i.entry.id, "label": i.name} for i in items]
        spec = {"kind": "batch", "jobs": jobs_, "source": ", ".join(i.name for i in items)}
        total = sum(i.size for i in items)
        self._dialog("clean", spec, size=total, title_suffix=human_size(total), skip_review=True)
