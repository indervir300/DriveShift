"""PC health (Windows checks, folder limits) and Projects (build output, space breakdown) pages."""

from __future__ import annotations

import os

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QInputDialog, QMessageBox

from ..core import health, scanner, storage_tools
from ..core.catalog import CatalogEntry
from ..core.fsutil import human_size
from ..core.winapi import open_in_explorer
from .inspection_page import InspectPanel
from .pages import Page
from .sections import TabSet
from .widgets import (Card, ElidedLabel, StorageBar, button, clear_layout, divider, hbox, label)
from . import theme


def _disk_text(disk: dict) -> str:
    parts = [disk["label"], disk["health"]]
    if disk.get("temperature") is not None:
        parts.append(f"{disk['temperature']} °C")
    if disk.get("wear") is not None:
        parts.append(f"{disk['wear']}% wear")
    return " · ".join(parts)


class _CardTabs(Page):
    """A page of tabs whose panels are cards redrawn from the shared tool results."""

    TABS: list[tuple[str, str]] = []

    def __init__(self, state, title, subtitle, extra_panels: dict | None = None):
        super().__init__(state, title, subtitle, scroll=True)
        self.tabs = TabSet(self.body, state.settings, self.KEY, self.TABS, plain={k for k, _ in self.TABS})
        self.cards = {}
        for key, _ in self.TABS:
            if extra_panels and key in extra_panels:
                self.tabs.layout(key).addWidget(extra_panels[key](self), 1)
                continue
            card = self.cards[key] = Card((20, 16, 20, 16), 12)
            self.tabs.layout(key).addWidget(card)
        self.body.addStretch(1)
        self.tabs.changed.connect(self._show)
        self.listen(state.tool_changed, self._tool_changed)
        self._show(self.tabs.current())

    def _tool_changed(self, key):
        if key in self.cards:
            self._show(key)

    def _show(self, key):
        card = self.cards.get(key)
        if card is None:
            return
        clear_layout(card.lay)
        getattr(self, "_" + key)(card)
        if error := self.state.tool_errors.get(key):
            card.add(label(f"Could not finish · {error}", "secondary", wrap=True))


class HealthPage(_CardTabs):
    KEY = "health"
    TABS = [("health", "Windows health"), ("budgets", "Folder limits")]

    def __init__(self, state):
        super().__init__(state, "PC health", "Read-only checks of memory, battery, drives and PATH, plus size limits "
                                             "for folders you want to keep an eye on.")
        self.listen(state.tools_requested, self._request)

    def _request(self, key):
        self.tabs.select(key)

    def on_show(self):
        if self.tabs.current() == "budgets" and "budgets" not in self.state.tool_results:
            self.state.check_budgets()

    def _show(self, key):
        super()._show(key)
        if key == "budgets" and self.isVisible() and "budgets" not in self.state.tool_results \
                and not self.state.tool_running("budgets"):
            self.state.check_budgets()

    def _budgets(self, card):
        busy = self.state.tool_running("budgets")
        add = button("Add budget", "folder-plus", "primary")
        add.clicked.connect(lambda: self._budget_dialog())
        check = button("Checking…" if busy else "Check now", "refresh")
        check.clicked.connect(self.state.check_budgets)
        check.setEnabled(not busy and bool(self.state.folder_budgets))
        card.add(hbox(label("Folder limits", "section"), None, check, add))
        card.add(label("When the tray is enabled, DriveShift checks budgets and alerts when a folder crosses its limit.",
                       "secondary", wrap=True))
        readings = {r.path: r for r in self.state.tool_results.get("budgets", [])}
        if not self.state.folder_budgets:
            card.add(label("Add a folder and set a limit in GB.", "caption"))
        for path, limit in self.state.folder_budgets.items():
            reading = readings.get(path)
            used = reading.used if reading and reading.limit == limit else None
            status = f"{human_size(used)} of {human_size(limit)}" if used is not None else f"Limit {human_size(limit)}"
            edit = button("Edit", variant="ghost")
            edit.clicked.connect(lambda _=False, p=path, n=limit: self._budget_dialog(p, n))
            remove = button("Remove", variant="ghost")
            remove.clicked.connect(lambda _=False, p=path: self.state.set_folder_budget(p, None))
            edit.setEnabled(not busy)
            remove.setEnabled(not busy)
            card.add(divider())
            row = hbox(spacing=8)
            row.addWidget(ElidedLabel(path, "strong"), 1)
            row.addWidget(label(status, "size"))
            row.addWidget(edit)
            row.addWidget(remove)
            card.add(row)
            if used is not None:
                bar = StorageBar(6)
                bar.set_segments([(used, theme.current().warning if used > limit else theme.current().accent)],
                                 max(used, limit))
                card.add(bar)
                if reading.skipped:
                    card.add(label(f"{reading.skipped} folders could not be read.", "caption"))
                for item, size in reading.biggest:
                    detail = QHBoxLayout()
                    detail.addWidget(ElidedLabel(item, "secondary"), 1)
                    detail.addWidget(label(human_size(size), "caption"))
                    card.add(detail)
            elif reading and not busy:
                card.add(label("This folder is unavailable for measurement.", "caption"))
        add.setEnabled(not busy)

    def _budget_dialog(self, path="", amount=0):
        path = path or QFileDialog.getExistingDirectory(self, "Choose a folder for the budget")
        if not path:
            return
        gb, ok = QInputDialog.getDouble(self, "Folder budget", "Size limit in GB", amount / 1024**3 or 20,
                                        0.01, 1_000_000, 2)
        if ok:
            try:
                self.state.set_folder_budget(os.path.abspath(path), round(gb * 1024**3))
            except OSError as exc:
                QMessageBox.warning(self, "Could not save budget", str(exc))

    def _health(self, card):
        busy = self.state.tool_running("health")
        check = button("Checking…" if busy else "Run checks", "refresh", "primary")
        check.setEnabled(not busy)
        check.clicked.connect(lambda: self.state.run_tool("health", health.read_health))
        export = button("Export redacted report", "save")
        export.clicked.connect(self._export_report)
        copy = button("Copy diagnostics", "copy", "ghost")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self._report()))
        card.add(hbox(label("Windows health", "section"), None, copy, export, check))
        data = self.state.tool_results.get("health")
        if not data:
            card.add(label("Run read-only checks for memory pressure, recent application errors, battery and drives.",
                           "secondary", wrap=True))
            return
        memory = data.get("memory")
        memory_text = (f"{human_size(memory['used'])} committed of {human_size(memory['limit'])}"
                       if memory else "Unavailable")
        card.add(hbox(label("Memory commit", "strong"), None, label(memory_text, "secondary")))
        for field, title, render in (
            ("batteries", "Battery health", lambda x: f"{x['full'] / x['design']:.0%} of design capacity"),
            ("disks", "Drive health", _disk_text),
            ("events", "Recent application errors", lambda x: f"{x['time']} · {x['provider']} · Event {x['id']}"),
        ):
            card.add(divider())
            card.add(label(title, "strong"))
            rows = data.get(field) or []
            for item in rows:
                card.add(ElidedLabel(render(item), "secondary"))
            if not rows:
                card.add(label("No data returned by Windows.", "caption"))
        card.add(divider())
        card.add(label("PATH doctor", "strong"))
        paths = data["path"]
        for kind, title in (("missing", "Missing"), ("duplicates", "Duplicate"), ("relative", "Relative or empty")):
            entries = paths[kind]
            if entries:
                card.add(label(f"{len(entries)} {title.lower()} entries", "label"))
                for path in entries:
                    card.add(ElidedLabel(path or "(empty entry)", "secondary"))
        for name, path in paths["tools"].items():
            card.add(ElidedLabel(f"{name} · {path or 'Unavailable on PATH'}", "secondary"))

    def _report(self):
        watchdog = self.state.watchdog
        result = health.redacted_report(self.state.tool_results.get("health"),
                                        watchdog.counts() if watchdog else None, len(self.state.folder_budgets))
        return health.report_json(result)

    def _export_report(self):
        name, _ = QFileDialog.getSaveFileName(self, "Save redacted report", "DriveShift-report.json", "JSON (*.json)")
        if name:
            try:
                with open(name, "w", encoding="utf-8") as out:
                    out.write(self._report())
            except OSError as exc:
                QMessageBox.warning(self, "Could not export report", str(exc))


class ProjectsPage(_CardTabs):
    KEY = "projects"
    TABS = [("projects", "Build output"), ("footprint", "Space breakdown")]

    def __init__(self, state):
        super().__init__(state, "Projects", "Find rebuildable build output and caches inside a code project, and see "
                                            "where a project spends its space.",
                         {"footprint": lambda page: InspectPanel(page, ["footprint"], min_height=560)})

    def _projects(self, card):
        busy = self.state.tool_running("projects")
        scan = button("Scanning…" if busy else "Choose project", "folder", "primary")
        scan.clicked.connect(self._choose_project)
        scan.setEnabled(not busy)
        card.add(hbox(label("Rebuildable project folders", "section"), None, scan))
        result = self.state.tool_results.get("projects")
        if not result:
            card.add(label("Choose a project root to preview the build output and caches DriveShift recognizes.",
                           "secondary", wrap=True))
            return
        root, outputs = result
        card.add(ElidedLabel(root, "secondary"))
        if not outputs:
            card.add(label("No supported project output found.", "secondary"))
        for item in outputs:
            inspect = button("Open", "external", "ghost")
            inspect.clicked.connect(lambda _=False, p=item.path: open_in_explorer(p))
            clean = button("Clean…", "trash")
            clean.setEnabled(not busy and item.size > 0)
            clean.clicked.connect(lambda _=False, r=root, output=item: self._clean_project(r, output))
            card.add(divider())
            name = os.path.relpath(item.path, root)
            card.add(hbox(ElidedLabel(f"{name} · {item.project_type}", "strong"),
                          label(human_size(item.size), "size"), inspect, clean))

    def _choose_project(self):
        root = QFileDialog.getExistingDirectory(self, "Choose a project root")
        if root:
            self._scan_project(root)

    def _scan_project(self, root):
        self.state.run_tool("projects", lambda p: (p, storage_tools.scan_project(p)), root)

    def _clean_project(self, root, output):
        title = f"{output.project_type} · {os.path.relpath(output.path, root)}"
        entry = CatalogEntry(id="project-output", name=title, category="dev", paths=[output.path], clean_safe=True,
                             clean_note="Rebuildable project output. The next build may take longer.",
                             move=False, processes=list(output.processes))
        self.state.clean([scanner.ScanItem(output.path, entry, scanner.classify(output.path)[0], size=output.size)],
                         project_root=root)
        self._scan_project(root)
