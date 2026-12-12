"""Shared application state: catalog, settings, scan results and the actions
that open operation dialogs. Pages read from it and listen to its signals."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from functools import partial

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from ..core import app_leftovers, duplicates, jobs, links, observations, scanner, snapshots, storage_tools
from ..core.winapi import list_drives
from ..core.appdata import Settings
from ..core.catalog import load_catalog
from ..core.fsutil import human_size
from ..core.scanner import ScanItem
from .dialogs import CleanConfirmDialog, OperationDialog
from .workers import AnalyzeWorker, DuplicateScanWorker, FuncWorker, GamesWorker, ScanWorker, move_file_to_bin


@dataclass
class AnalysisScan:
    root: str
    started_at: float = field(default_factory=time.monotonic)
    files: int = 0
    bytes_scanned: int = 0
    path: str = ""
    cancelling: bool = False


class AppState(QObject):
    scan_started = Signal()
    items_changed = Signal()
    scan_finished = Signal()
    operation_done = Signal(dict)
    theme_changed = Signal(str)
    navigate = Signal(str)
    folder_requested = Signal(str)
    tray_changed = Signal()
    games_found = Signal(object)
    games_measured = Signal(object)
    games_done = Signal(object)
    insights_done = Signal(object)
    hidden_done = Signal(object)
    analysis_started = Signal(str)
    analysis_progress = Signal("qint64", "qint64", str)
    analysis_done = Signal(object)
    analysis_failed = Signal(str)
    duplicates_changed = Signal()
    duplicates_progress = Signal(str)
    watchdog_step = Signal(str)
    watchdog_done = Signal(object)
    watchdog_failed = Signal(str)
    privacy_done = Signal(object)
    tool_changed = Signal(str)
    tools_requested = Signal(str)
    tray_notice = Signal(str, str)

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
        self.growth: dict[str, int] = {}          # folder key -> bytes grown since the baseline snapshot
        self.snaps: list[dict] = snapshots.load()
        self.baseline: dict | None = None
        # results of the other analyses, kept here so they survive a theme switch
        self.games = None
        self.analysis = None
        self.analysis_scan: AnalysisScan | None = None
        self.duplicate_roots: list[str] = []
        self.duplicate_report: duplicates.DuplicateReport | None = None
        self.duplicate_phase = ""
        self.duplicate_status = ""
        self.duplicate_failures: tuple[tuple[str, str], ...] = ()
        self.insights = None
        self.hidden = None
        self.watchdog = None
        self.watchdog_changes: observations.WatchdogChanges | None = None
        self.privacy = None
        self.tool_results: dict = {}
        self.inspect_inputs: dict = {}
        self.tool_errors: dict[str, str] = {}
        self._tool_workers: dict[str, FuncWorker] = {}
        self._tool_stops: dict[str, threading.Event] = {}
        self._over_budget: dict[str, int] = {}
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
        self._record_snapshot()
        self._flush()
        self.items_changed.emit()
        self.scan_finished.emit()

    def _record_snapshot(self) -> None:
        if self._worker and self._worker._stop.is_set():
            return
        sizes = {it.key: it.size for it in self.items.values() if it.size and it.status != scanner.BROKEN}
        try:
            free = {d.letter: d.free for d in list_drives()}
            snaps = snapshots.load()
            self.baseline = snapshots.baseline(snaps)
            self.growth = snapshots.growth(sizes, self.baseline)
            snapshots.record(sizes, free)
            self.snaps = snapshots.load()
        except OSError:
            pass

    # ------------------------------------------------- other analyses
    # The workers live here, not in the pages: pages are rebuilt on a theme switch and a
    # QThread must never be destroyed while it runs.
    def _alive(self, name: str) -> bool:
        w = getattr(self, name, None)
        return bool(w and w.isRunning())

    def start_games(self) -> None:
        if self._alive("_games_w"):
            return
        self._games_w = GamesWorker(self)
        self._games_w.found.connect(self._games_found)
        self._games_w.measured.connect(self.games_measured.emit)
        self._games_w.finished_all.connect(self._games_done)
        self._games_w.start()

    def _games_found(self, res) -> None:
        self.games = res
        self.games_found.emit(res)

    def _games_done(self, res) -> None:
        self.games = res
        self.games_done.emit(res)

    @property
    def games_running(self) -> bool:
        return self._alive("_games_w")

    def start_insights(self) -> None:
        from ..core import analyzer, insights
        if not self._alive("_ins_w"):
            self._ins_w = FuncWorker(insights.collect, parent=self)
            self._ins_w.result.connect(self._insights_ready)
            self._ins_w.failed.connect(lambda _m: self._insights_ready([]))
            self._ins_w.start()
        if not self._alive("_hid_w"):
            paths = set(self.custom_paths)
            for e in self.catalog.entries:
                paths.update(e.resolve())
            self._hid_w = FuncWorker(analyzer.discover_hidden, paths, parent=self)
            self._hid_w.result.connect(self._hidden_ready)
            self._hid_w.failed.connect(lambda _m: self._hidden_ready([]))
            self._hid_w.start()

    def _insights_ready(self, items) -> None:
        self.insights = items
        self.insights_done.emit(items)

    def _hidden_ready(self, items) -> None:
        self.hidden = items
        self.hidden_done.emit(items)

    @property
    def insights_running(self) -> bool:
        return self._alive("_ins_w")

    def start_analysis(self, root: str) -> None:
        if self.analysis_scan is not None or self._alive("_an_w"):
            return
        self.analysis_scan = AnalysisScan(root)
        self._an_w = AnalyzeWorker(root, self)
        self._an_w.progress.connect(self._analysis_progress)
        self._an_w.done.connect(self._analysis_ready)
        self._an_w.failed.connect(self._analysis_failed)
        self._an_w.start()
        self.analysis_started.emit(root)

    def _analysis_progress(self, files: int, total: int, path: str) -> None:
        scan = self.analysis_scan
        if scan is not None:
            scan.files, scan.bytes_scanned, scan.path = files, total, path
            self.analysis_progress.emit(files, total, path)

    def _analysis_ready(self, a) -> None:
        self.analysis_scan = None
        self.analysis = a
        self.analysis_done.emit(a)

    def _analysis_failed(self, message: str) -> None:
        self.analysis_scan = None
        self.analysis_failed.emit(message)

    def cancel_analysis(self) -> None:
        if self.analysis_scan is not None:
            self.analysis_scan.cancelling = True
            self._an_w.stop()

    @property
    def analysis_running(self) -> bool:
        return self.analysis_scan is not None

    def start_duplicates(self) -> None:
        if self.duplicate_phase or not self.duplicate_roots:
            return
        self.duplicate_phase = "scan"
        self.duplicate_report = None
        self.duplicate_failures = ()
        self.duplicate_status = "Reading folders…"
        worker = self._duplicate_scan = DuplicateScanWorker(tuple(self.duplicate_roots), self)
        worker.progress.connect(self._duplicate_progress)
        worker.result.connect(self._duplicate_ready)
        worker.failed.connect(self._duplicate_failed)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        self.duplicates_changed.emit()

    def _duplicate_progress(self, phase: str, count: int) -> None:
        if self.duplicate_phase == "scan":
            self.duplicate_status = f"{phase} · {count:,} files"
            self.duplicates_progress.emit(self.duplicate_status)

    def cancel_duplicates(self) -> None:
        if self.duplicate_phase == "scan":
            self.duplicate_phase = "cancelling"
            self.duplicate_status = "Cancelling scan…"
            self._duplicate_scan.stop()
            self.duplicates_changed.emit()

    def _duplicate_ready(self, report: duplicates.DuplicateReport) -> None:
        if self.duplicate_phase == "cancelling":
            self._duplicate_failed("")
            return
        self.duplicate_report = report
        self.duplicate_phase = self.duplicate_status = ""
        self.duplicates_changed.emit()

    def _duplicate_failed(self, message: str) -> None:
        self.duplicate_status = ("Scan cancelled." if self.duplicate_phase == "cancelling" else
                                 f"Could not finish: {message}")
        self.duplicate_phase = ""
        self.duplicates_changed.emit()

    def recycle_duplicates(self, selected: frozenset[str]) -> None:
        if self.duplicate_phase or not self.duplicate_report or not selected:
            return
        self.duplicate_phase = "recycle"
        self.duplicate_status = "Rechecking selected copies before sending them to the Recycle Bin…"
        self.duplicate_failures = ()
        worker = self._duplicate_recycle = FuncWorker(duplicates.recycle_copies, self.duplicate_report.groups,
                                                       selected, move_file_to_bin, parent=self)
        worker.result.connect(self._duplicates_recycled)
        worker.failed.connect(self._duplicate_failed)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        self.duplicates_changed.emit()

    def _duplicates_recycled(self, result: duplicates.RecycleResult) -> None:
        report = self.duplicate_report
        assert report is not None
        removed = {copy.path for copy in result.moved}
        remaining_groups = []
        for group in report.groups:
            remaining = tuple(copy for copy in group.copies if copy.path not in removed)
            if len(remaining) > 1:
                remaining_groups.append(duplicates.DuplicateGroup(group.digest, remaining))
        self.duplicate_report = duplicates.DuplicateReport(report.files - len(removed), report.skipped,
                                                            tuple(remaining_groups))
        self.duplicate_failures = result.failures
        self.duplicate_phase = ""
        self.duplicate_status = f"Sent {len(removed):,} to the Recycle Bin."
        if result.failures:
            self.duplicate_status += f" {len(result.failures):,} could not be moved."
        self.duplicates_changed.emit()

    def start_watchdog(self) -> None:
        from ..core import sysinfo, watchdog
        if getattr(self, "_wd_w", None) is not None:
            return
        sysinfo.clear_fact_cache()
        def scan():
            report = watchdog.full_report(self.watchdog_step.emit)
            try:
                changes = observations.compare_watchdog(report)
            except (OSError, ValueError, TypeError, KeyError):
                changes = None
            return report, changes

        worker = self._wd_w = FuncWorker(scan, parent=self)
        worker.result.connect(self._watchdog_ready)
        worker.failed.connect(self.watchdog_failed.emit)
        worker.finished.connect(self._watchdog_stopped)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _watchdog_stopped(self) -> None:
        self._wd_w = None

    def _watchdog_ready(self, result) -> None:
        report, changes = result
        self.watchdog = report
        self.watchdog_changes = changes
        if changes and self.settings.extra.get("watchdog_alerts"):
            count = len(changes.added) + len(changes.sensors)
            if count:
                items = (*changes.sensors, *changes.added)
                self.tray_notice.emit("Watchdog changes", "\n".join(items[:3]) + (f"\n+{count - 3} more" if count > 3 else ""))
        self.watchdog_done.emit(report)

    @property
    def watchdog_running(self) -> bool:
        return getattr(self, "_wd_w", None) is not None

    def start_privacy(self) -> None:
        from ..core import privacy
        if self._alive("_pv_w"):
            return
        self._pv_w = FuncWorker(lambda: (privacy.traces(), privacy.settings(), privacy.backups()), parent=self)
        self._pv_w.result.connect(self._privacy_ready)
        self._pv_w.start()

    def _privacy_ready(self, res) -> None:
        self.privacy = res
        self.privacy_done.emit(res)

    def tool_running(self, key: str) -> bool:
        return key in self._tool_workers

    def start_leftover_scan(self) -> None:
        self.run_tool("leftovers-auto", app_leftovers.scan_leftovers, cancellable=True)

    def run_tool(self, key: str, fn, *args, cancellable: bool = False) -> bool:
        if self.tool_running(key):
            return False
        if cancellable:
            stop = self._tool_stops[key] = threading.Event()
            worker = FuncWorker(fn, *args, parent=self, cancel=stop.is_set)
        else:
            worker = FuncWorker(fn, *args, parent=self)
        self._tool_workers[key] = worker
        self.tool_errors.pop(key, None)
        worker.result.connect(partial(self._tool_done, key), Qt.QueuedConnection)
        worker.failed.connect(partial(self._tool_failed, key), Qt.QueuedConnection)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        self.tool_changed.emit(key)
        return True

    def cancel_tool(self, key: str) -> None:
        if stop := self._tool_stops.get(key):
            stop.set()
            self.tool_changed.emit(key)

    def tool_cancelling(self, key: str) -> bool:
        stop = self._tool_stops.get(key)
        return bool(stop and stop.is_set())

    def _tool_done(self, key: str, result) -> None:
        self._tool_workers.pop(key, None)
        self._tool_stops.pop(key, None)
        self.tool_results[key] = result
        if key == "budgets":
            limits = self.folder_budgets
            for reading in result:
                if reading.limit != limits.get(reading.path) or reading.used is None:
                    continue
                if (reading.used > reading.limit and self.settings.extra.get("tray")
                        and self._over_budget.get(reading.path) != reading.limit):
                    biggest = ", ".join(os.path.basename(path) for path, _ in reading.biggest[:2])
                    message = f"{human_size(reading.used)} used of {human_size(reading.limit)}."
                    if biggest:
                        message += f" Largest items: {biggest}."
                    self.tray_notice.emit(f"Folder budget exceeded: {os.path.basename(reading.path) or reading.path}",
                                          message)
                    self._over_budget[reading.path] = reading.limit
                elif reading.used <= reading.limit:
                    self._over_budget.pop(reading.path, None)
        self.tool_changed.emit(key)

    def _tool_failed(self, key: str, message: str) -> None:
        self._tool_workers.pop(key, None)
        self._tool_stops.pop(key, None)
        self.tool_errors[key] = message
        self.tool_changed.emit(key)

    @property
    def folder_budgets(self) -> dict[str, int]:
        return self.settings.extra.get("folder_budgets", {})

    def set_folder_budget(self, path: str, amount: int | None) -> None:
        key = os.path.normcase(os.path.abspath(path))
        limits = {p: n for p, n in self.folder_budgets.items() if os.path.normcase(p) != key}
        if amount is not None:
            limits[path] = amount
        self.settings.extra["folder_budgets"] = limits
        self.settings.save()
        self._over_budget = {p: n for p, n in self._over_budget.items() if p in limits}
        if not self.check_budgets():
            self.tool_changed.emit("budgets")

    def check_budgets(self) -> bool:
        return bool(self.folder_budgets) and self.run_tool("budgets", storage_tools.read_budgets,
                                                           dict(self.folder_budgets))

    def shutdown(self) -> None:
        """Stop every background job before the window closes."""
        self.stop_scan()
        for stop in self._tool_stops.values():
            stop.set()
        for worker in self._tool_workers.values():
            if worker.isRunning():
                worker.wait()
        if self.duplicate_phase in ("scan", "cancelling"):
            self._duplicate_scan.stop()
            self._duplicate_scan.wait()
        elif self.duplicate_phase == "recycle":
            self._duplicate_recycle.wait()
        for name in ("_games_w", "_an_w"):
            w = getattr(self, name, None)
            if w and w.isRunning():
                w.stop()
        for name in ("_games_w", "_an_w", "_ins_w", "_hid_w", "_wd_w", "_pv_w"):
            w = getattr(self, name, None)
            if w and w.isRunning():
                w.wait(15000)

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

    def clean(self, items: list[ScanItem], project_root: str = "") -> None:
        items = [i for i in items if i.entry and i.entry.clean_safe]
        if not items:
            return
        rows = [(i.name, i.link_target or i.path, i.size, i.entry.clean_note) for i in items]
        if CleanConfirmDialog(self.window, rows).exec() != CleanConfirmDialog.Accepted:
            return
        jobs_ = [{"kind": "clean", "source": i.path, "processes": i.entry.processes, "admin": i.entry.admin,
                  "entry_id": i.entry.id, "label": i.name} for i in items]
        if project_root:
            for job in jobs_:
                job["project_root"] = project_root
        spec = {"kind": "batch", "jobs": jobs_, "source": ", ".join(i.name for i in items)}
        total = sum(i.size for i in items)
        self._dialog("clean", spec, size=total, title_suffix=human_size(total), skip_review=True)
