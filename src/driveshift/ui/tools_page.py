"""PC health (Windows checks, folder limits) and Projects (build output, space breakdown) pages."""

from __future__ import annotations

import os
import time

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QInputDialog, QMessageBox, QVBoxLayout,
                               QWidget)

from ..core import health, scanner, storage_tools
from ..core.catalog import CatalogEntry
from ..core.fsutil import human_size
from ..core.winapi import open_in_explorer
from .design import PageHero
from .inspection_page import InspectPanel
from .pages import Page
from .sections import Entry, Section, TabSet
from .widgets import (Card, ElidedLabel, StorageBar, button, clear_layout, divider, hbox, label)
from . import theme


def _rows(value) -> list[dict]:
    """PowerShell returns a lone object instead of a one-item list; accept both."""
    if isinstance(value, dict):
        return [value]
    return [v for v in value or [] if isinstance(v, dict)]


def _disk_state(disk: dict) -> str:
    health_text = str(disk.get("health") or "")
    if health_text == "Healthy":
        wear = disk.get("wear")
        return "warn" if isinstance(wear, (int, float)) and wear >= 80 else "ok"
    return "danger" if health_text == "Unhealthy" else "warn" if health_text else "muted"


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
        self._checked_at = None
        super().__init__(state, "PC health", "Read-only checks of your drives, memory, battery, crashing programs and "
                                             "command-line PATH, plus size limits for folders you want to watch.",
                         {"health": lambda page: page._build_health()})
        self.listen(state.tools_requested, self._request)

    def _request(self, key):
        self.tabs.select(key)

    def on_show(self):
        current = self.tabs.current()
        if current == "budgets" and "budgets" not in self.state.tool_results:
            self.state.check_budgets()
        elif current == "health" and "health" not in self.state.tool_results \
                and not self.state.tool_running("health") and "health" not in self.state.tool_errors:
            self._run_checks()

    def _tool_changed(self, key):
        if key == "health":
            if not self.state.tool_running("health") and "health" in self.state.tool_results:
                self._checked_at = self._checked_at or time.localtime()
            self._render_health()
        else:
            super()._tool_changed(key)

    def _show(self, key):
        if key == "health":
            self._render_health()
            return
        super()._show(key)
        if key == "budgets" and self.isVisible() and "budgets" not in self.state.tool_results \
                and not self.state.tool_running("budgets"):
            self.state.check_budgets()

    def _run_checks(self):
        self._checked_at = None
        self.state.run_tool("health", health.read_health)

    # ----------------------------------------------------------- Windows health
    def _build_health(self) -> QWidget:
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.h_checked = label("", "caption")
        self.h_run = button("Run checks", "refresh", "primary")
        self.h_run.clicked.connect(self._run_checks)
        copy = button("Copy diagnostics", "copy", "ghost", tooltip="Copy a redacted summary for a support request")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self._report()))
        export = button("Export report", "save", "ghost", tooltip="Save the redacted summary as JSON")
        export.clicked.connect(self._export_report)
        self.h_extras = (copy, export)
        lay.addLayout(hbox(self.h_checked, None, copy, export, self.h_run, spacing=8))
        self.h_note = PageHero("activity")
        lay.addWidget(self.h_note)
        self.h_tiles = {"disks": ("drive", "Drives"), "memory": ("database", "Memory in use"),
                        "battery": ("power", "Battery"), "events": ("alert", "Crashes · 7 days")}
        self._chip_values: dict = {}
        mode = lambda: "list"
        self.h_disks = Section(lay, "Drives", "What each physical drive reports about itself (S.M.A.R.T.).", mode=mode)
        self.h_battery = Section(lay, "Battery", "How much charge the battery still holds compared with when it was "
                                 "new. Below 80% it runs noticeably shorter.", mode=mode)
        self.h_events = Section(lay, "Programs that crashed recently", "Errors programs wrote to the Windows "
                                "Application log in the last 7 days, grouped by program.", mode=mode)
        self.h_path = Section(lay, "Command-line PATH", "The folders Windows searches when you type a command. Broken "
                              "or repeated entries slow terminals down and can start the wrong program.", mode=mode)
        return host

    def _set_tile(self, key, value, sub, state="ok"):
        icon_name, caption = self.h_tiles[key]
        self._chip_values[key] = (icon_name, caption, value, state if value != "—" else "muted", sub or value)
        self.h_note.set_chips([self._chip_values[k] for k in self.h_tiles if k in self._chip_values])

    def _render_health(self):
        if not hasattr(self, "h_tiles"):
            return
        busy = self.state.tool_running("health")
        data = self.state.tool_results.get("health")
        error = self.state.tool_errors.get("health")
        self.h_run.setEnabled(not busy)
        self.h_run.setText("Checking…" if busy else "Run checks again" if data else "Run checks")
        for b in self.h_extras:
            b.setEnabled(bool(data) and not busy)
        self.h_checked.setText(time.strftime("Checked at %H:%M", self._checked_at) if data and self._checked_at
                               else "")
        sections = (self.h_disks, self.h_battery, self.h_events, self.h_path)
        for sec in sections:
            sec.clear()
        if busy:
            self.h_note.set("<b>Checking…</b> Drives, memory, battery and recent crashes. This takes a few seconds.", "info",
                            "activity")
        elif error:
            self.h_note.set(f"<b>The checks could not finish.</b> {error}", "warn", "alert")
        elif not data:
            self.h_note.set("<b>Not checked yet.</b> Run checks reads what Windows already records; it changes "
                            "nothing.", "info", "activity")
        if not data:
            for key in self.h_tiles:
                self._set_tile(key, "—", "")
            return
        problems = []
        # drives
        disks = _rows(data.get("disks"))
        bad = [d for d in disks if str(d.get("health")) not in ("Healthy", "")]
        for d in disks:
            st = _disk_state(d)
            details = []
            if d.get("temperature") is not None:
                details.append(f"{d['temperature']} °C")
            if d.get("wear") is not None:
                details.append(f"{d['wear']}% worn")
            self.h_disks.entry(Entry("drive", d.get("label") or "Drive", desc=" · ".join(details) or
                                     "No temperature or wear reported.",
                                     status=(str(d.get("health") or "Unknown"), st)))
        if not disks:
            self.h_disks.message("Windows did not report any physical drives.", "info", "muted")
        self._set_tile("disks", f"{len(disks) - len(bad)} of {len(disks)}" if disks else "—",
                       "healthy" if disks else "Not reported", "danger" if bad else "ok")
        if bad:
            problems.append(f"{len(bad)} drive(s) report a problem; back up their data")
        # memory
        memory = data.get("memory")
        if memory and memory.get("limit"):
            share = memory["used"] / memory["limit"]
            st = "danger" if share > 0.9 else "warn" if share > 0.75 else "ok"
            self._set_tile("memory", f"{share:.0%}", f"{human_size(memory['used'])} of {human_size(memory['limit'])}",
                           st)
            if st != "ok":
                problems.append("memory is nearly full; close programs you are not using")
        else:
            self._set_tile("memory", "—", "Not reported")
        # battery
        batteries = [b for b in _rows(data.get("batteries")) if b.get("design")]
        for i, b in enumerate(batteries, 1):
            share = b["full"] / b["design"]
            st = "ok" if share >= 0.8 else "warn" if share >= 0.6 else "danger"
            self.h_battery.entry(Entry("power", f"Battery {i}" if len(batteries) > 1 else "Battery",
                                       desc=f"Holds {share:.0%} of its original charge.",
                                       status=("Good" if st == "ok" else "Worn" if st == "warn" else "Replace soon",
                                               st)))
        if batteries:
            worst = min(b["full"] / b["design"] for b in batteries)
            self._set_tile("battery", f"{worst:.0%}", "of original capacity",
                           "ok" if worst >= 0.8 else "warn" if worst >= 0.6 else "danger")
        else:
            self.h_battery.message("No battery found. This is normal on a desktop PC.", "info", "muted")
            self._set_tile("battery", "None", "Desktop or not reported")
        # crashes
        events = _rows(data.get("events"))
        groups: dict[str, list[dict]] = {}
        for e in events:
            groups.setdefault(str(e.get("provider") or "Unknown"), []).append(e)
        for provider, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            latest = max(str(e.get("time", "")) for e in items)
            ids = ", ".join(sorted({str(e.get("id")) for e in items}))
            self.h_events.entry(Entry("alert", provider, f"{len(items)} error(s) · latest {latest}",
                                      desc=f"Event ID {ids}", icon_color=theme.state_color("warn")))
        if not events:
            self.h_events.message("No program reported an error in the last 7 days.")
        elif len(events) >= 12:
            self.h_events.footer(label("Showing the 12 most recent errors.", "caption"))
        self._set_tile("events", str(len(events)) if events else "None",
                       f"from {len(groups)} program(s)" if events else "No errors", "warn" if events else "ok")
        # PATH
        paths = data.get("path") or {}
        kinds = (("missing", "Folder does not exist", "x-circle", "warn"),
                 ("duplicates", "Listed more than once", "copy", "muted"),
                 ("relative", "Not a full path, so it depends on the current folder", "alert", "warn"))
        issues = 0
        for kind, why, ic, st in kinds:
            for entry in paths.get(kind) or []:
                issues += 1
                self.h_path.entry(Entry(ic, entry or "(empty entry)", why, icon_color=theme.state_color(st)))
        if not issues:
            self.h_path.message("Every PATH entry exists and none is repeated.")
        for name, where in (paths.get("tools") or {}).items():
            self.h_path.entry(Entry("check-circle" if where else "info", name, where or "Not found on PATH",
                                    icon_color=theme.state_color("ok" if where else "muted"),
                                    status=("Found", "ok") if where else ("Not installed", "muted")))
        if issues:
            problems.append(f"{issues} PATH entr{'y' if issues == 1 else 'ies'} could be cleaned up")
        if not busy and not error:
            if problems:
                self.h_note.set("<b>Worth a look:</b> " + "; ".join(problems) + ".", "warn", "alert")
            else:
                self.h_note.set("<b>Everything looks healthy.</b> Drives, memory and battery are fine.", "ok",
                                "check-circle")

    def _budgets(self, card):
        busy = self.state.tool_running("budgets")
        add = button("Add folder", "folder-plus", "primary")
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
        path = path or QFileDialog.getExistingDirectory(self, "Choose a folder to watch")
        if not path:
            return
        gb, ok = QInputDialog.getDouble(self, "Folder limit", "Warn me when this folder is bigger than (GB)", amount / 1024**3 or 20,
                                        0.01, 1_000_000, 2)
        if ok:
            try:
                self.state.set_folder_budget(os.path.abspath(path), round(gb * 1024**3))
            except OSError as exc:
                QMessageBox.warning(self, "Could not save the limit", str(exc))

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
        self.hero = PageHero("code")
        self.body.insertWidget(1, self.hero)
        self._hero()

    def _tool_changed(self, key):
        super()._tool_changed(key)
        if key == "projects":
            self._hero()

    def _hero(self) -> None:
        result = self.state.tool_results.get("projects")
        if self.state.tool_running("projects"):
            self.hero.set_text("Scanning the project...", "", "info")
            self.hero.set_chips([])
            return
        if not result:
            self.hero.set_text("Choose a code project to inspect",
                               "DriveShift recognises build output and caches of Node, Rust, .NET, Python, Java, "
                               "Unreal, Unity and more. Nothing is deleted without asking.", "muted")
            self.hero.set_chips([])
            return
        root, outputs = result
        total = sum(o.size for o in outputs)
        types = sorted({o.project_type for o in outputs})
        biggest = max(outputs, key=lambda o: o.size, default=None)
        self.hero.set_text(f"{human_size(total)} of rebuildable output" if total else "Nothing rebuildable found",
                           root, "info" if total else "ok")
        self.hero.set_chips([
            ("folder", "Output folders", str(len(outputs)), "info" if outputs else "muted"),
            ("trending-up", "Largest", f"{os.path.relpath(biggest.path, root)} · {human_size(biggest.size)}"
             if biggest else "—", "warn" if biggest and biggest.size > 1024 ** 3 else "info"),
            ("code", "Project types", ", ".join(types) or "—", "info" if types else "muted"),
        ])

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
