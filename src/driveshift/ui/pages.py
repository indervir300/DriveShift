"""Pages: Overview, Folders, Links, Clean up, History, Settings, About."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QInputDialog,
                               QHBoxLayout, QHeaderView, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..core import history, scanner, snapshots, updates, verify
from ..core.appdata import data_dir, history_path, user_catalog_dir
from ..core.fsutil import human_size
from ..core.scanner import ScanItem
from ..core.winapi import is_admin, list_drives, open_in_explorer, run_elevated
from . import theme
from .icons import IconLabel
from .state import AppState
from .widgets import (Callout, Card, CategoryIcon, ElidedLabel, EmptyState, SearchField, Segmented, StatusText,
                      StorageBar, TileGrid, ViewToggle, button, clear_layout, divider, hbox, label, page_header, vbox)

SMALL = 50 * 1024 * 1024
RISK_TEXT = {
    "low": "Low. A cache or downloads; safe to relocate.",
    "medium": "Medium. Tools or SDKs. Programs keep working through the link; read the notes first.",
    "high": "High. Virtual disks. Prefer the program's own option for moving its data.",
}


def other_used_color() -> str:
    return "#5a5a64" if theme.current().name == "dark" else "#bdbdc6"


def item_status(item: ScanItem) -> tuple[str, str]:
    if item.status == scanner.LINKED:
        return f"Moved to {os.path.splitdrive(item.link_target)[0] or '?'}", "ok"
    if item.status == scanner.BROKEN:
        return "Broken link", "danger"
    if item.status == scanner.ELSEWHERE:
        return "On another drive", "muted"
    if item.entry and not item.entry.move:
        return "Clean only", "muted"
    return "On system drive", "info"


def dot_icon(state: str) -> QIcon:
    pm = QPixmap(16, 16)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.state_color(state)))
    p.drawEllipse(4, 4, 8, 8)
    p.end()
    return QIcon(pm)


class Page(QWidget):
    def __init__(self, state: AppState, title: str, subtitle: str = "", scroll: bool = True):
        super().__init__()
        self.state = state
        self._connections: list = []
        self.setObjectName("Page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        inner = QWidget()
        inner.setObjectName("Page")
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(32, 28, 32, 28)
        self.body.setSpacing(20)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(page_header(title, subtitle), 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        head.addLayout(self.actions)
        head.setAlignment(self.actions, Qt.AlignTop)
        self.body.addLayout(head)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.NoFrame)
            area.setWidget(inner)
            outer.addWidget(area, 1)
        else:
            outer.addWidget(inner, 1)
        self._outer = outer

    def add_footer(self, w: QWidget) -> None:
        self._outer.addWidget(w)

    def listen(self, signal, slot) -> None:
        signal.connect(slot)
        self._connections.append((signal, slot))

    def detach(self) -> None:
        for signal, slot in self._connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._connections.clear()

    def on_show(self) -> None:
        pass


def make_table(columns: list[str], stretch: list[int]) -> QTableWidget:
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels([c.upper() for c in columns])
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(44)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setShowGrid(False)
    t.setFocusPolicy(Qt.NoFocus)
    t.setWordWrap(False)
    t.setTextElideMode(Qt.ElideMiddle)
    t.setMouseTracking(True)
    t.setIconSize(QSize(16, 16))
    hh = t.horizontalHeader()
    hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    hh.setHighlightSections(False)
    for c in range(len(columns)):
        hh.setSectionResizeMode(c, QHeaderView.Stretch if c in stretch else QHeaderView.ResizeToContents)
    return t


# ================================================================== Overview
class DashboardPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Overview", "Storage on this PC and what DriveShift can free up.")
        rescan = button("Rescan", "refresh")
        rescan.clicked.connect(state.start_scan)
        self.actions.addWidget(rescan)

        # System drive
        self.sys_card = Card(20, 14)
        self.sys_title = label("", "section")
        self.sys_free = label("", "secondary")
        self.sys_card.add(hbox(IconLabel("drive", theme.current().text2, 18), self.sys_title, None, self.sys_free,
                               spacing=10))
        self.sys_bar = StorageBar(10)
        self.sys_card.add(self.sys_bar)
        self.legend = QHBoxLayout()
        self.legend.setSpacing(20)
        self.sys_card.add(self.legend)
        self.sys_card.add(divider())
        self.reco = label("", wrap=True, rich=True)
        review = button("Review folders", "arrow-right", "primary")
        review.setLayoutDirection(Qt.RightToLeft)
        review.setText("Review folders ")
        review.clicked.connect(lambda: state.navigate.emit("scan"))
        reco_row = QHBoxLayout()
        reco_row.setSpacing(16)
        reco_row.addWidget(self.reco, 1)
        reco_row.addWidget(review, 0, Qt.AlignVCenter)
        self.sys_card.add(reco_row)
        self.body.addWidget(self.sys_card)

        # Metrics
        grid = QHBoxLayout()
        grid.setSpacing(16)
        self.m_moved = self._metric(grid, "Moved off system drive")
        self.m_movable = self._metric(grid, "Can be moved")
        self.m_clean = self._metric(grid, "Rebuildable caches")
        self.m_links = self._metric(grid, "Links")
        self.body.addLayout(grid)

        story = Card((20, 16, 20, 16), 8)
        story.add(label("Explain my PC", "section"))
        self.story_storage = label("", "secondary", wrap=True)
        self.story_watchdog = label("", "secondary", wrap=True)
        self.story_health = label("", "secondary", wrap=True)
        for key, text, line in (("scan", "Large folders", self.story_storage), ("watchdog", "Security", self.story_watchdog),
                                ("health", "PC health", self.story_health)):
            jump = button(text, "arrow-right", "ghost")
            jump.clicked.connect(lambda _=False, page=key: self._open_story_panel(page))
            row = QHBoxLayout()
            row.addWidget(line, 1)
            row.addWidget(jump)
            story.add(row)
        self.body.addWidget(story)

        growth = Card((20, 16, 20, 16), 12)
        growth.add(label("What filled my drive?", "section"))
        self.growth_from = QComboBox()
        self.growth_to = QComboBox()
        self.growth_from.setEnabled(False)
        self.growth_to.setEnabled(False)
        self.growth_from.setAccessibleName("Earlier scan")
        self.growth_to.setAccessibleName("Later scan")
        growth.add(hbox(vbox(label("Earlier scan", "label"), self.growth_from),
                        vbox(label("Later scan", "label"), self.growth_to), None, spacing=12))
        self.growth_rows = QVBoxLayout()
        self.growth_rows.setSpacing(8)
        growth.add(self.growth_rows)
        self.body.addWidget(growth)
        self._growth_dates = ()
        self.growth_from.currentIndexChanged.connect(self._show_growth)
        self.growth_to.currentIndexChanged.connect(self._show_growth)

        # Largest + drives
        cols = QHBoxLayout()
        cols.setSpacing(16)
        self.top_card = Card((0, 16, 0, 8), 0)
        view_all = button("View all", variant="link")
        view_all.clicked.connect(lambda: state.navigate.emit("scan"))
        self.top_card.add(hbox(label("Largest folders on the system drive", "section"), None, view_all,
                               margins=(20, 0, 20, 10)))
        self.top_list = QVBoxLayout()
        self.top_list.setSpacing(0)
        self.top_card.add(self.top_list)
        cols.addWidget(self.top_card, 3)
        self.drive_card = Card((20, 16, 20, 16), 14)
        self.drive_card.add(label("Drives", "section"))
        self.drive_list = QVBoxLayout()
        self.drive_list.setSpacing(16)
        self.drive_card.add(self.drive_list)
        self.drive_card.lay.addStretch(1)
        cols.addWidget(self.drive_card, 2)
        self.body.addLayout(cols)
        self.body.addStretch(1)

        self.listen(state.items_changed, self.refresh)
        self.listen(state.scan_finished, self._refresh_growth)
        self.listen(state.watchdog_done, self._refresh_story)
        self.listen(state.tool_changed, self._refresh_story)
        self.listen(state.operation_done, self._after_op)
        self.refresh()
        self._refresh_growth()
        self._refresh_story()

    def _open_story_panel(self, page: str) -> None:
        self.state.navigate.emit(page)
        if page == "health":
            self.state.tools_requested.emit("health")

    def _refresh_story(self, *_):
        growing = [(delta, path) for path, delta in self.state.growth.items() if delta > 0]
        if growing:
            delta, path = max(growing)
            folder = self.state.items.get(path)
            name = folder.name if folder else os.path.basename(path) or path
            self.story_storage.setText(f"{name} grew by {human_size(delta)}, the most of the folders measured in both scans.")
        else:
            self.story_storage.setText("No tracked folder growth to highlight. Compare your saved scans below.")
        changes = self.state.watchdog_changes
        if changes and changes.previous is not None:
            self.story_watchdog.setText(f"The security scan observed {len(changes.added)} new entries and "
                                        f"{len(changes.sensors)} new camera or microphone records since its previous scan.")
        else:
            self.story_watchdog.setText("Security needs two saved scans to show changes.")
        health = self.state.tool_results.get("health", {})
        memory = health.get("memory")
        if memory and memory.get("limit"):
            self.story_health.setText(f"Windows memory commit was at {memory['used'] / memory['limit']:.0%} of its limit at the last check.")
        else:
            self.story_health.setText("Run PC health checks to see memory commit, drive health, and recent errors.")

    def _refresh_growth(self) -> None:
        self._refresh_story()
        dates = tuple(s["t"] for s in self.state.snaps)
        if dates != self._growth_dates:
            for combo, default in ((self.growth_from, len(dates) - 2), (self.growth_to, len(dates) - 1)):
                previous = combo.currentData()
                combo.blockSignals(True)
                combo.clear()
                for stamp in dates:
                    combo.addItem(time.strftime("%d %b %Y, %H:%M", time.localtime(stamp)), stamp)
                index = combo.findData(previous) if previous in dates else -1
                # Follow the newest scan if the later selector was already showing the latest one.
                if combo is self.growth_to and self._growth_dates and previous == self._growth_dates[-1]:
                    index = -1
                combo.setCurrentIndex(index if index >= 0 else max(0, default))
                combo.setEnabled(len(dates) >= 2)
                combo.blockSignals(False)
            self._growth_dates = dates
        self._show_growth()

    def _show_growth(self) -> None:
        clear_layout(self.growth_rows)
        if len(self._growth_dates) < 2:
            self.growth_rows.addWidget(label("Two saved scans are needed. DriveShift keeps one scan per hour.",
                                             "secondary", wrap=True))
            return
        before, after = self.growth_from.currentIndex(), self.growth_to.currentIndex()
        if before >= after:
            self.growth_rows.addWidget(label("Choose a later date for the second scan.", "secondary"))
            return
        base, newest = self.state.snaps[before], self.state.snaps[after]
        changes = snapshots.growth(newest.get("sizes", {}), base)
        growing = sorted(((key, delta) for key, delta in changes.items() if delta > 0), key=lambda row: -row[1])
        if not growing:
            self.growth_rows.addWidget(label("No folders measured in both scans grew by at least 1 MB.",
                                             "secondary", wrap=True))
            return
        count = len(growing)
        self.growth_rows.addWidget(label(f"{count:,} growing {'folder' if count == 1 else 'folders'} measured in both scans",
                                         "caption"))
        for key, delta in growing[:10]:
            it = self.state.items.get(key)
            path = it.path if it else key
            details = vbox(ElidedLabel(it.name if it else os.path.basename(path) or path, "strong", Qt.ElideRight),
                           ElidedLabel(path, "caption"), spacing=2)
            open_btn = button("View folder" if it else "Analyze folder", "arrow-right", "ghost")
            open_btn.clicked.connect(lambda _checked=False, p=path: self._open_growth_folder(p))
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addLayout(details, 1)
            row.addWidget(label(f"+{human_size(delta)}", "size"))
            row.addWidget(open_btn)
            self.growth_rows.addLayout(row)
        if len(growing) > 10:
            self.growth_rows.addWidget(label("Showing the 10 folders that grew most.", "caption"))

    def _open_growth_folder(self, path: str) -> None:
        if os.path.normcase(path) in self.state.items:
            self.state.navigate.emit("scan")
            self.state.folder_requested.emit(path)
        elif os.path.isdir(path) and not self.state.analysis_running:
            self.state.navigate.emit("drives")
            self.state.start_analysis(path)
        else:
            message = "Wait for the current deep scan to finish." if self.state.analysis_running else (
                "This folder is no longer available at the saved path.")
            QMessageBox.information(self, "DriveShift", message)

    def _metric(self, row: QHBoxLayout, caption: str):
        card = Card((18, 16, 18, 16), 4)
        card.add(label(caption, "label"))
        value = label("—", "value")
        card.add(value)
        sub = label("", "caption")
        card.add(sub)
        row.addWidget(card, 1)
        return value, sub

    def _after_op(self, _):
        self.refresh()

    def refresh(self) -> None:
        p = theme.current()
        t = self.state.totals()
        drives = list_drives()
        sysd = next((d for d in drives if d.is_system), None)
        clear_layout(self.legend)
        if sysd:
            self.sys_title.setText(f"System drive  ({sysd.letter})")
            free_text = f"{human_size(sysd.free)} free of {human_size(sysd.total)}"
            base = self.state.baseline
            if base and sysd.letter in base.get("free", {}):
                delta = sysd.free - base["free"][sysd.letter]
                if abs(delta) >= 256 * 1024 * 1024:
                    hours = (time.time() - base.get("t", time.time())) / 3600
                    since = f"{hours:.0f} h" if hours < 48 else f"{hours / 24:.0f} days"
                    free_text += (f"   ·   {'+' if delta > 0 else '−'}{human_size(abs(delta))} free space "
                                  f"in the last {since}")
            self.sys_free.setText(free_text)
            movable = min(t["movable"], sysd.used)
            other = max(sysd.used - movable, 0)
            self.sys_bar.set_segments([(other, other_used_color()), (movable, p.accent)], sysd.total)
            for text, color in ((f"Other files  {human_size(other)}", other_used_color()),
                                (f"Movable folders  {human_size(movable)}", p.accent),
                                (f"Free  {human_size(sysd.free)}", p.track)):
                self.legend.addLayout(self._legend_item(text, color))
            self.legend.addStretch(1)
            if t["movable"] > 0:
                gain = t["movable"] / max(sysd.free, 1) * 100
                self.reco.setText(f"Moving the folders DriveShift found would free <b>{human_size(t['movable'])}</b>"
                                  f" on {sysd.letter}" + (f", {gain:.0f}% more free space." if gain >= 1 else "."))
            else:
                self.reco.setText("Scanning for movable folders..." if self.state.scanning
                                  else "Nothing left to move. Your system drive is in good shape.")
        self.m_moved[0].setText(human_size(t["moved"]))
        self.m_moved[1].setText(f"{t['moved_count']} folder(s) linked")
        self.m_movable[0].setText(human_size(t["movable"]))
        self.m_movable[1].setText(f"{t['movable_count']} folder(s)")
        self.m_clean[0].setText(human_size(t["cleanable"]))
        self.m_clean[1].setText("Safe to delete, rebuilt when needed")
        self.m_links[0].setText("Healthy" if not t["broken"] else f"{t['broken']} broken")
        self.m_links[0].setStyleSheet(f"color: {p.danger};" if t["broken"] else "")
        self.m_links[1].setText(f"{t['moved_count']} active")

        clear_layout(self.top_list)
        top = [i for i in self.state.sorted_items() if i.status == scanner.ON_SYSTEM and i.size > 0][:5]
        if not top:
            self.top_list.addWidget(label("Measuring folders..." if self.state.scanning else "No large folders found.",
                                          "secondary"))
        for i, it in enumerate(top):
            if i:
                d = divider()
                self.top_list.addWidget(d)
            self.top_list.addWidget(self._top_row(it))

        clear_layout(self.drive_list)
        for d in drives:
            name = label(f"{d.letter}  {d.label or d.type_name.title()}", "strong")
            bar = StorageBar(6)
            ratio = d.used / d.total if d.total else 0
            color = p.danger if ratio > 0.9 else p.accent if d.is_system else other_used_color()
            bar.set_segments([(d.used, color)], d.total)
            self.drive_list.addLayout(vbox(hbox(name, None, label(f"{human_size(d.free)} free", "caption")), bar,
                                           spacing=8))

    @staticmethod
    def _legend_item(text: str, color: str) -> QHBoxLayout:
        sw = QFrame()
        sw.setFixedSize(10, 10)
        sw.setStyleSheet(f"background: {color}; border-radius: 3px;")
        return hbox(sw, label(text, "secondary"), spacing=8)

    def _top_row(self, it: ScanItem) -> QWidget:
        row = QFrame()
        row.setObjectName("Row")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(20, 10, 20, 10)
        lay.setSpacing(12)
        lay.addWidget(CategoryIcon(it.entry.category if it.entry else ""))
        path = ElidedLabel(it.path, "caption")
        lay.addLayout(vbox(label(it.name, "strong"), path, spacing=2), 1)
        size = label(human_size(it.size), "size")
        size.setMinimumWidth(70)
        size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(size)
        if not it.entry or it.entry.move:
            mv = button("Move")
            mv.clicked.connect(lambda _=False, i=it: self.state.move(i))
            lay.addWidget(mv)
        else:
            spacer = QWidget()
            spacer.setFixedWidth(64)
            lay.addWidget(spacer)
        return row


# =================================================================== Folders
class FolderRow(QFrame):
    clicked = Signal(object)
    activated = Signal(object)

    def __init__(self, item: ScanItem, measured: bool, selected: bool, grew: int = 0):
        super().__init__()
        self.item = item
        self.setObjectName("Row")
        self.setProperty("selected", selected)
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 16, 9)
        lay.setSpacing(12)
        lay.addWidget(CategoryIcon(item.entry.category if item.entry else ""))
        name = label(item.name, "strong")
        path = ElidedLabel(item.path, "caption")
        lay.addLayout(vbox(name, path, spacing=2), 1)
        text, st = item_status(item)
        status = StatusText(text, st)
        status.setFixedWidth(150)
        lay.addWidget(status)
        size = label(human_size(item.size) if measured else "—", "size" if measured else "caption")
        size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        col = vbox(size, spacing=1)
        if grew and measured:
            g = label(("+" if grew > 0 else "−") + human_size(abs(grew)), "caption")
            g.setAlignment(Qt.AlignRight)
            if grew >= 100 * 1024 * 1024:
                g.setStyleSheet(f"color: {theme.current().warning};")
            g.setToolTip("Change since the scan about a day ago")
            col.addWidget(g)
        holder = QWidget()
        holder.setFixedWidth(80)
        holder.setLayout(col)
        lay.addWidget(holder)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.item)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.activated.emit(self.item)


class FolderTile(QFrame):
    """Grid-view card for a folder: icon, status, a large size figure and a bar relative to the biggest folder."""

    clicked = Signal(object)
    activated = Signal(object)

    def __init__(self, item: ScanItem, measured: bool, selected: bool, grew: int = 0, largest: int = 0,
                 total: int = 0, category: str = ""):
        super().__init__()
        self.item = item
        self.setObjectName("Tile")
        self.setProperty("selected", selected)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(156)
        self.setToolTip(f"{item.name}\n{item.path}\nDouble-click to move or restore")
        pal = theme.current()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(4)
        # header: icon, name, category
        head = hbox(CategoryIcon(item.entry.category if item.entry else "", 40), spacing=12)
        names = vbox(ElidedLabel(item.name, "strong", Qt.ElideRight),
                     ElidedLabel(category or "Custom folder", "caption", Qt.ElideRight), spacing=1)
        head.addLayout(names, 1)
        lay.addLayout(head)
        lay.addStretch(1)
        # size and growth
        size_row = hbox(label(human_size(item.size) if measured else "Measuring…", "metric" if measured else "caption"),
                        None, spacing=6)
        if grew and measured:
            g = label(("▲ " if grew > 0 else "▼ ") + human_size(abs(grew)), "caption")
            g.setToolTip("Change since the scan about a day ago")
            if grew >= 100 * 1024 * 1024:
                g.setStyleSheet(f"color: {pal.warning};")
            size_row.addWidget(g, 0, Qt.AlignBottom)
        lay.addLayout(size_row)
        text, st = item_status(item)
        color = {"info": pal.accent, "ok": pal.success, "danger": pal.danger}.get(st, other_used_color())
        bar = StorageBar(6)
        bar.set_segments([(item.size if measured else 0, color)], max(largest, 1))
        lay.addSpacing(2)
        lay.addWidget(bar)
        lay.addSpacing(2)
        foot = hbox(StatusText(text, st), None, spacing=6)
        if measured and total:
            share = label(f"{item.size * 100 / total:.0f}% of listed", "caption")
            share.setToolTip("Share of the total size of the folders listed")
            foot.addWidget(share)
        lay.addLayout(foot)
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.item)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.activated.emit(self.item)


class Inspector(QFrame):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.setObjectName("Card")
        self.setFixedWidth(340)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(20, 20, 20, 20)
        self.lay.setSpacing(16)
        self.show_item(None)

    def show_item(self, it: ScanItem | None) -> None:
        clear_layout(self.lay)
        p = theme.current()
        if it is None:
            self.lay.addWidget(EmptyState("folder", "No folder selected",
                                          "Select a folder to see where it is, what uses it and what you can do."))
            self.lay.addStretch(1)
            return
        entry = it.entry
        cat = self.state.catalog.category_name(entry.category) if entry else "Custom folder"
        self.lay.addLayout(hbox(CategoryIcon(entry.category if entry else "", 40),
                                vbox(label(it.name, "section", wrap=True), label(cat, "caption"), spacing=2),
                                spacing=12))
        measured = it.key in self.state.measured or not self.state.scanning
        text, st = item_status(it)
        self.lay.addLayout(hbox(vbox(label("Size", "label"), label(human_size(it.size) if measured else "—", "value"),
                                     spacing=2), None,
                                vbox(label("Status", "label"), StatusText(text, st), spacing=6)))
        self.lay.addWidget(divider())
        self._path_field("Location", it.path)
        if it.link_target:
            self._path_field("Stored on", it.link_target)
        if entry:
            if entry.description:
                self.lay.addWidget(label(entry.description, "secondary", wrap=True))
            details = []
            if entry.processes:
                details.append(("Close before moving", ", ".join(entry.processes[:6])))
            details.append(("Risk", RISK_TEXT.get(entry.risk, entry.risk)))
            for k, v in details:
                self.lay.addLayout(vbox(label(k, "label"), label(v, wrap=True), spacing=3))
            if entry.tip:
                self.lay.addWidget(Callout(entry.tip, "info", "sparkles"))
        self.lay.addStretch(1)
        self.lay.addLayout(self._actions(it))

    def _path_field(self, caption: str, path: str) -> None:
        val = ElidedLabel(path)
        copy = button("", "copy", "ghost", icon_only=True, tooltip="Copy path")
        copy.setFixedSize(26, 26)
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(path))
        opn = button("", "external", "ghost", icon_only=True, tooltip="Open in File Explorer")
        opn.setFixedSize(26, 26)
        opn.clicked.connect(lambda: open_in_explorer(path))
        self.lay.addLayout(vbox(label(caption, "label"), hbox(val, copy, opn, spacing=2), spacing=3))

    def _actions(self, it: ScanItem) -> QVBoxLayout:
        st, entry = self.state, it.entry
        lay = QVBoxLayout()
        lay.setSpacing(8)
        if it.status == scanner.ON_SYSTEM and (not entry or entry.move):
            b = button("Move to another drive", "move", "primary")
            b.clicked.connect(lambda: st.move(it))
            lay.addWidget(b)
        elif it.status == scanner.ON_SYSTEM and entry and not entry.move:
            lay.addWidget(label("This folder should not be relocated. You can clean it instead.", "caption", wrap=True))
        elif it.status == scanner.LINKED:
            b = button("Move back to original drive", "undo")
            b.clicked.connect(lambda: st.restore_item(it))
            lay.addWidget(b)
        elif it.status == scanner.BROKEN:
            b = button("Repair in Moved folders", "wrench", "primary")
            b.clicked.connect(lambda: st.navigate.emit("links"))
            lay.addWidget(b)
        row = QHBoxLayout()
        row.setSpacing(8)
        if entry and entry.clean_safe and it.status in (scanner.ON_SYSTEM, scanner.LINKED):
            c = button("Clean...", "trash")
            c.setToolTip("Permanently delete the contents. You will be asked to confirm.")
            c.clicked.connect(lambda: st.clean([it]))
            row.addWidget(c, 1)
        if not entry and os.path.normcase(it.path) in map(os.path.normcase, st.custom_paths):
            r = button("Remove from list", variant="ghost")
            r.clicked.connect(lambda: st.remove_custom_path(it.path))
            row.addWidget(r, 1)
        if row.count():
            lay.addLayout(row)
        return lay


class ScanPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Large folders", "Large folders found on this PC. Moving one leaves a link behind, so "
                                           "programs keep working.", scroll=False)
        add = button("Add folder", "folder-plus")
        add.clicked.connect(self._add_folder)
        self.actions.addWidget(add)
        self.scan_btn = button("Rescan", "refresh")
        self.scan_btn.clicked.connect(state.start_scan)
        self.actions.addWidget(self.scan_btn)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.search = SearchField("Search folders")
        self.search.setFixedWidth(260)
        self.search.textChanged.connect(self._schedule)
        bar.addWidget(self.search)
        self.view = Segmented([("system", "On system drive"), ("moved", "Moved"), ("all", "All")])
        self.view.changed.connect(self._schedule)
        bar.addWidget(self.view)
        self.category = QComboBox()
        self.category.addItem("All categories", "")
        for key, name in state.catalog.categories.items():
            self.category.addItem(name, key)
        self.category.addItem("Custom folders", "custom")
        self.category.setMinimumWidth(170)
        self.category.currentIndexChanged.connect(self._schedule)
        bar.addWidget(self.category)
        bar.addStretch(1)
        self.summary = label("", "secondary")
        bar.addWidget(self.summary)
        self.mode = ViewToggle(state.settings, "folders")
        self.mode.changed.connect(lambda _m: self.rebuild())
        bar.addWidget(self.mode)
        self.body.addLayout(bar)

        split = QHBoxLayout()
        split.setSpacing(16)
        self.list_card = Card((6, 6, 6, 6), 0)
        self.list_head = QWidget()
        head = QHBoxLayout(self.list_head)
        head.setContentsMargins(56, 6, 22, 8)
        head.setSpacing(12)
        head.addWidget(label("NAME", "th"), 1)
        s = label("STATUS", "th")
        s.setFixedWidth(150)
        head.addWidget(s)
        z = label("SIZE", "th")
        z.setFixedWidth(80)
        z.setAlignment(Qt.AlignRight)
        head.addWidget(z)
        self.list_card.add(self.list_head)
        self.list_rule = self.list_card.add(divider())
        self._cards: list[QWidget] = []
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        self.rows = QVBoxLayout(holder)
        self.rows.setContentsMargins(0, 6, 4, 6)
        self.rows.setSpacing(2)
        area.setWidget(holder)
        self.list_card.add(area, 1)
        split.addWidget(self.list_card, 1)
        self.inspector = Inspector(state)
        split.addWidget(self.inspector)
        self.body.addLayout(split, 1)

        self.selected: str | None = None
        self.show_small = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.rebuild)
        self.listen(state.items_changed, self._schedule)
        self.listen(state.scan_started, self._scan_state)
        self.listen(state.scan_finished, self._scan_state)
        self.listen(state.folder_requested, self._focus_folder)
        self._scan_state()

    def _focus_folder(self, path: str) -> None:
        self.selected = os.path.normcase(path)
        self.view.set_value("all")
        self.category.setCurrentIndex(0)
        self.show_small = True
        self.search.setText(path)
        self._timer.stop()
        self.rebuild()

    def _schedule(self, *_):
        self._timer.start(100)

    def _scan_state(self):
        self.scan_btn.setEnabled(not self.state.scanning)
        self.scan_btn.setText("Scanning..." if self.state.scanning else "Rescan")
        self._schedule()

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder to measure and move")
        if folder:
            path = os.path.normpath(folder)
            self.state.add_custom_path(path)
            self.selected = os.path.normcase(path)
            self.view.set_value("all")
            self.state.start_scan()

    def _select(self, item: ScanItem):
        self.selected = item.key
        for w in self._cards:
            w.setProperty("selected", w.item.key == item.key)
            w.style().unpolish(w)
            w.style().polish(w)
        self.inspector.show_item(item)

    def _activate(self, item: ScanItem):
        if item.status == scanner.ON_SYSTEM and (not item.entry or item.entry.move):
            self.state.move(item)
        elif item.status == scanner.LINKED:
            self.state.restore_item(item)

    def _filtered(self) -> tuple[list[ScanItem], int]:
        q = self.search.text().strip().lower()
        cat = self.category.currentData()
        view = self.view.value()
        out, small = [], 0
        for it in self.state.sorted_items():
            if view == "system" and it.status not in (scanner.ON_SYSTEM, scanner.BROKEN):
                continue
            if view == "moved" and it.status not in (scanner.LINKED, scanner.BROKEN):
                continue
            if cat == "custom" and it.entry:
                continue
            if cat and cat != "custom" and (not it.entry or it.entry.category != cat):
                continue
            if q and q not in it.name.lower() and q not in it.path.lower():
                continue
            measured = it.key in self.state.measured or not self.state.scanning
            if measured and it.size < SMALL and it.entry and it.status == scanner.ON_SYSTEM and not self.show_small:
                small += 1
                continue
            out.append(it)
        return out, small

    def rebuild(self):
        clear_layout(self.rows)
        items, small = self._filtered()
        grid = self.mode.value() == "grid"
        self.list_head.setVisible(not grid)
        self.list_rule.setVisible(not grid)
        # in grid view the cards stand on the page: no card-inside-a-card
        self.list_card.setProperty("flat", grid)
        self.list_card.style().unpolish(self.list_card)
        self.list_card.style().polish(self.list_card)
        self.list_card.lay.setContentsMargins(*((0, 0, 0, 0) if grid else (6, 6, 6, 6)))
        self.rows.setContentsMargins(*((0, 0, 8, 0) if grid else (0, 6, 4, 6)))
        largest = max((i.size for i in items), default=0)
        total = sum(i.size for i in items)
        cats = self.state.catalog.categories
        self._cards = []
        for it in items:
            measured = it.key in self.state.measured or not self.state.scanning
            grew = self.state.growth.get(it.key, 0)
            category = cats.get(it.entry.category, it.entry.category) if it.entry else ""
            card = (FolderTile(it, measured, it.key == self.selected, grew, largest, total, category) if grid
                    else FolderRow(it, measured, it.key == self.selected, grew))
            card.clicked.connect(self._select)
            card.activated.connect(self._activate)
            self._cards.append(card)
        if grid and self._cards:
            tiles = TileGrid(250, 12)
            tiles.set_tiles(self._cards)
            self.rows.addWidget(tiles)
        else:
            for card in self._cards:
                self.rows.addWidget(card)
        if not items:
            if self.state.scanning:
                self.rows.addWidget(EmptyState("search", "Scanning", "Looking for large folders on this PC."))
            else:
                self.rows.addWidget(EmptyState("inbox", "No folders match", "Try another filter or search term."))
        if small or self.show_small:
            more = button(f"Show {small} smaller folders" if not self.show_small else "Hide small folders",
                          variant="link")
            more.clicked.connect(self._toggle_small)
            self.rows.addLayout(hbox(more, None, margins=(12, 8, 0, 4)))
        self.rows.addStretch(1)
        total = sum(i.size for i in items)
        self.summary.setText(f"{len(items)} folders  ·  {human_size(total)}")
        sel = self.state.items.get(self.selected) if self.selected else None
        self.inspector.show_item(sel)

    def _toggle_small(self):
        self.show_small = not self.show_small
        self.rebuild()


# ===================================================================== Links
class LinksPage(Page):
    COLS = ["Status", "Folder", "Stored on", "Type"]

    def __init__(self, state: AppState):
        super().__init__(state, "Moved folders", "Every relocated folder, checked to make sure programs still reach their "
                                         "data.", scroll=False)
        find = button("Find broken links", "search")
        find.setToolTip("Search a folder (4 levels deep) for links whose target is missing")
        find.clicked.connect(self._scan_folder)
        self.actions.addWidget(find)
        verify_btn = button("Verify", "shield-check")
        verify_btn.clicked.connect(self.refresh)
        self.actions.addWidget(verify_btn)

        self.summary = Callout("", "ok")
        self.body.addWidget(self.summary)
        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.count = label("", "secondary")
        tools.addWidget(self.count)
        tools.addStretch(1)
        self.open_btn = button("Open", "external", "ghost")
        self.open_menu = QMenu(self.open_btn)
        self.open_btn.setMenu(self.open_menu)
        self.restore_btn = button("Move back", "undo")
        self.restore_btn.clicked.connect(self._restore)
        self.repair_btn = button("Repair", "wrench", "primary")
        self.repair_menu = QMenu(self.repair_btn)
        self.repair_btn.setMenu(self.repair_menu)
        for b in (self.open_btn, self.restore_btn, self.repair_btn):
            tools.addWidget(b)
        self.body.addLayout(tools)
        self.table = make_table(self.COLS, stretch=[1, 2])
        self.table.itemSelectionChanged.connect(self._sel_changed)
        self.body.addWidget(self.table, 1)
        self.empty = EmptyState("link", "No relocated folders yet",
                                "Folders you move from Large folders appear here, so you can verify, repair or "
                                "undo them.")
        self.body.addWidget(self.empty, 1)
        self.rows: list[verify.LinkStatus] = []
        self.extra: list[verify.LinkStatus] = []
        self.listen(state.operation_done, lambda _: self.refresh())
        self.listen(state.scan_finished, self.refresh)
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        statuses = verify.verify_all()
        known = {os.path.normcase(s.source) for s in statuses}
        for it in self.state.items.values():
            if it.status in (scanner.LINKED, scanner.BROKEN) and os.path.normcase(it.path) not in known:
                st = verify.check(it.path, it.link_target)
                st.entry_id = it.entry.id if it.entry else ""
                st.external = True
                statuses.append(st)
                known.add(os.path.normcase(it.path))
        self.extra = [e for e in self.extra if os.path.normcase(e.source) not in known and os.path.lexists(e.source)]
        self.rows = statuses + self.extra
        self.table.setRowCount(len(self.rows))
        for r, st in enumerate(self.rows):
            ok = st.state in (verify.HEALTHY, verify.UNTRACKED) and os.path.isdir(st.actual_target or st.target)
            status = QTableWidgetItem(dot_icon("ok" if ok else "danger"),
                                      "Working" if ok else verify.DESCRIPTIONS.get(st.state, st.state).split(" (")[0])
            status.setToolTip(st.description)
            self.table.setItem(r, 0, status)
            self.table.setItem(r, 1, QTableWidgetItem(st.source))
            self.table.setItem(r, 2, QTableWidgetItem(st.target or st.actual_target))
            kind = (st.link_type or "-").capitalize() + ("  ·  external" if st.external else "")
            self.table.setItem(r, 3, QTableWidgetItem(kind))
            for c in (1, 2):
                self.table.item(r, c).setToolTip(self.table.item(r, c).text())
        bad = [s for s in self.rows if s.state not in (verify.HEALTHY, verify.UNTRACKED)]
        has = bool(self.rows)
        self.table.setVisible(has)
        self.empty.setVisible(not has)
        self.summary.setVisible(has)
        self.count.setVisible(has)
        self.count.setText(f"{len(self.rows)} link(s)")
        if bad:
            self.summary.set(f"<b>{len(bad)} link(s) need attention.</b> Select one and choose Repair.", "danger")
        else:
            self.summary.set(f"<b>All links are working.</b> Programs that open the original paths reach the "
                             f"relocated data.", "ok")
        self._sel_changed()

    def _current(self) -> verify.LinkStatus | None:
        rows = self.table.selectionModel().selectedRows()
        return self.rows[rows[0].row()] if rows and rows[0].row() < len(self.rows) else None

    def _sel_changed(self) -> None:
        st = self._current()
        self.repair_menu.clear()
        for action in (st.repairs if st else []):
            self.repair_menu.addAction(verify.ACTION_LABELS[action],
                                       lambda a=action, s=st: self.state.repair(
                                           s.source, s.target, a, verify.DESCRIPTIONS.get(s.state, ""), s.entry_id))
        self.repair_btn.setEnabled(bool(st and st.repairs))
        self.restore_btn.setEnabled(bool(st and st.state in (verify.HEALTHY, verify.WRONG_TARGET,
                                                             verify.LINK_MISSING) and st not in self.extra))
        self.open_menu.clear()
        if st:
            self.open_menu.addAction("Original location", lambda: self._open(st.source))
            self.open_menu.addAction("Relocated data", lambda: self._open(st.target or st.actual_target))
        self.open_btn.setEnabled(st is not None)

    def _restore(self) -> None:
        st = self._current()
        if st:
            entry = self.state.catalog.by_id(st.entry_id) if st.entry_id else None
            self.state.restore(st.source, st.target, entry.name if entry else "",
                               entry.processes if entry else [], st.entry_id, st.history_id)

    def _open(self, path: str) -> None:
        if path and os.path.exists(path):
            open_in_explorer(path)
        else:
            QMessageBox.information(self, APP_NAME, f"{path} does not exist.")

    def _scan_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Search this folder for broken links",
                                                  os.environ.get("USERPROFILE", ""))
        if not folder:
            return
        from .workers import FuncWorker

        self.summary.set("Searching for links...", "info")
        self.summary.setVisible(True)
        self._worker = FuncWorker(verify.scan_folder_for_links, folder, 4, parent=self)
        self._worker.result.connect(self._scan_done)
        self._worker.start()

    def _scan_done(self, found: list) -> None:
        self.extra = found
        self.refresh()
        broken = sum(1 for f in found if f.state == verify.TARGET_MISSING)
        self.summary.set(f"Found {len(found)} link(s) not created by DriveShift, {broken} broken. "
                         "Broken links can be removed with Repair.", "danger" if broken else "info")


# =================================================================== History
class HistoryPage(Page):
    COLS = ["Date", "Action", "Folder", "Size", "Result"]

    def __init__(self, state: AppState):
        super().__init__(state, "History", "Every operation DriveShift performed, newest first.", scroll=False)
        log_btn = button("Open log file", "file-text")
        log_btn.clicked.connect(lambda: open_in_explorer(history_path()) if os.path.exists(history_path())
                                else None)
        self.actions.addWidget(log_btn)
        tools = QHBoxLayout()
        self.count = label("", "secondary")
        tools.addWidget(self.count)
        tools.addStretch(1)
        self.undo_btn = button("Undo move", "undo")
        self.undo_btn.clicked.connect(self._undo)
        tools.addWidget(self.undo_btn)
        self.body.addLayout(tools)
        self.table = make_table(self.COLS, stretch=[2])
        self.table.itemSelectionChanged.connect(self._sel)
        self.body.addWidget(self.table, 1)
        self.empty = EmptyState("history", "No activity yet", "Moves, undos, repairs and clean-ups are recorded here.")
        self.body.addWidget(self.empty, 1)
        self.entries: list[history.HistoryEntry] = []
        self.active: set[str] = set()
        self.listen(state.operation_done, lambda _: self.refresh())
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        self.entries = list(reversed(history.load()))
        self.active = {h.id for h in history.active_moves()}
        self.table.setRowCount(len(self.entries))
        names = {"move": "Moved", "restore": "Moved back", "repair": "Repaired", "clean": "Cleaned",
                 "unlink": "Removed link", "recycle": "Recycled"}
        for r, h in enumerate(self.entries):
            result_state = {"ok": "ok", "partial": "warn", "cancelled": "muted"}.get(h.status, "danger")
            result_text = {"ok": "Completed", "partial": "Completed with warnings", "cancelled": "Cancelled",
                           "failed": "Failed"}.get(h.status, h.status)
            vals = [h.when, names.get(h.op, h.op), h.source, human_size(h.bytes) if h.bytes else "—"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 2:
                    it.setToolTip(f"{h.source}\n{h.message}")
                if c == 3:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(r, c, it)
            res = QTableWidgetItem(dot_icon(result_state), result_text)
            res.setToolTip(h.message)
            self.table.setItem(r, 4, res)
        has = bool(self.entries)
        self.table.setVisible(has)
        self.empty.setVisible(not has)
        self.count.setText(f"{len(self.entries)} operation(s)" if has else "")
        self._sel()

    def _selected(self) -> history.HistoryEntry | None:
        rows = self.table.selectionModel().selectedRows()
        return self.entries[rows[0].row()] if rows else None

    def _sel(self) -> None:
        h = self._selected()
        ok = bool(h and h.op == "move" and h.id in self.active)
        self.undo_btn.setEnabled(ok)
        self.undo_btn.setToolTip("" if ok else "Select a move that is still active")

    def _undo(self) -> None:
        h = self._selected()
        if h:
            entry = self.state.catalog.by_id(h.entry_id) if h.entry_id else None
            self.state.restore(h.source, h.target, entry.name if entry else "", entry.processes if entry else [],
                               h.entry_id, h.id)


# ================================================================== Clean up
class CleanPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Clean up", "Empty caches that programs rebuild or download again by themselves.")
        self.body.addWidget(Callout(
            "Deleting is permanent and is never done without your confirmation. Moving a folder frees the same "
            "space on the system drive and keeps everything.", "warn"))
        self.card = Card((6, 6, 6, 6), 0)
        head = QHBoxLayout()
        head.setContentsMargins(12, 6, 22, 8)
        head.setSpacing(12)
        self.all_box = QCheckBox()
        self.all_box.setToolTip("Select all")
        self.all_box.toggled.connect(self._toggle_all)
        head.addWidget(self.all_box)
        head.addSpacing(44)
        head.addWidget(label("CACHE", "th"), 1)
        z = label("SIZE", "th")
        z.setFixedWidth(80)
        z.setAlignment(Qt.AlignRight)
        head.addWidget(z)
        self.card.add(head)
        self.card.add(divider())
        self.list = QVBoxLayout()
        self.list.setContentsMargins(0, 6, 0, 6)
        self.list.setSpacing(2)
        self.card.add(self.list)
        self.body.addWidget(self.card)
        self.body.addStretch(1)

        footer = QFrame()
        footer.setObjectName("Footer")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(32, 12, 32, 12)
        self.total = label("", "secondary")
        fl.addWidget(self.total)
        fl.addStretch(1)
        self.go = button("Delete selected", "trash", "danger")
        self.go.clicked.connect(self._clean)
        fl.addWidget(self.go)
        self.add_footer(footer)
        self.checks: list[tuple[QCheckBox, ScanItem]] = []
        self.listen(state.items_changed, self.rebuild)
        self.rebuild()

    def rebuild(self) -> None:
        keep = {it.key for cb, it in self.checks if cb.isChecked()}
        clear_layout(self.list)
        self.checks = []
        items = [i for i in self.state.sorted_items() if i.entry and i.entry.clean_safe
                 and i.status in (scanner.ON_SYSTEM, scanner.LINKED, scanner.ELSEWHERE) and i.size > 0]
        for it in items:
            row = QFrame()
            row.setObjectName("Row")
            lay = QHBoxLayout(row)
            lay.setContentsMargins(12, 9, 16, 9)
            lay.setSpacing(12)
            cb = QCheckBox()
            cb.setChecked(it.key in keep)
            cb.toggled.connect(self._update)
            lay.addWidget(cb)
            lay.addWidget(CategoryIcon(it.entry.category))
            title = hbox(label(it.name, "strong"), spacing=8)
            if it.status == scanner.LINKED:
                title.addWidget(label(f"on {os.path.splitdrive(it.link_target)[0]}", "caption"))
            if it.entry.admin:
                title.addWidget(label("needs administrator", "caption"))
            title.addStretch(1)
            lay.addLayout(vbox(title, label(it.entry.clean_note, "caption", wrap=True), spacing=2), 1)
            size = label(human_size(it.size), "size")
            size.setFixedWidth(80)
            size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lay.addWidget(size)
            row.mousePressEvent = lambda e, c=cb: c.toggle()
            self.list.addWidget(row)
            self.checks.append((cb, it))
        if not items:
            self.list.addWidget(EmptyState("sparkles", "Nothing to clean" if not self.state.scanning else "Scanning",
                                           "No rebuildable caches were found." if not self.state.scanning else ""))
        self._update()

    def _toggle_all(self, on: bool) -> None:
        for cb, _ in self.checks:
            cb.blockSignals(True)
            cb.setChecked(on)
            cb.blockSignals(False)
        self._update()

    def _update(self) -> None:
        sel = [it for cb, it in self.checks if cb.isChecked()]
        self.go.setEnabled(bool(sel))
        self.go.setText(f"Delete {human_size(sum(i.size for i in sel))}" if sel else "Delete selected")
        self.total.setText(f"{len(sel)} of {len(self.checks)} selected" if sel else "Select the caches to empty.")

    def _clean(self) -> None:
        self.state.clean([it for cb, it in self.checks if cb.isChecked()])


# ================================================================== Settings
class SettingRow(QFrame):
    def __init__(self, icon_name: str, title: str, description: str, control: QWidget | QHBoxLayout | None = None):
        super().__init__()
        self.setObjectName("Card")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(16)
        lay.addWidget(IconLabel(icon_name, theme.current().text2, 18))
        lay.addLayout(vbox(label(title), label(description, "caption", wrap=True), spacing=2), 1)
        if isinstance(control, QWidget):
            lay.addWidget(control)
        elif control is not None:
            lay.addLayout(control)


class SettingsPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Settings")
        s = state.settings

        self._section("Storage")
        self.target = QLineEdit(s.target_root)
        self.target.setMinimumWidth(260)
        self.target.editingFinished.connect(self._save)
        browse = button("Browse")
        browse.clicked.connect(self._browse)
        self._add(SettingRow("folder", "Location for moved folders",
                             "Moved folders go here, under a path that mirrors where they came from.",
                             hbox(self.target, browse)))

        self._section("Appearance")
        self.theme = Segmented([("dark", "Dark"), ("light", "Light")])
        self.theme.set_value("light" if s.theme == "light" else "dark")
        self.theme.changed.connect(self._theme)
        self._add(SettingRow("palette", "Theme", "Choose how DriveShift looks.", self.theme))

        self._section("Copying")
        self.threads = QSpinBox()
        self.threads.setRange(1, 64)
        self.threads.setValue(s.robocopy_threads)
        self.threads.setFixedWidth(80)
        self.threads.setAlignment(Qt.AlignCenter)
        self.threads.valueChanged.connect(self._save)
        self._add(SettingRow("copy", "Parallel copy threads",
                             "More threads copy folders with many small files faster. 8 suits most PCs.",
                             self.threads))
        self.mtime = QCheckBox()
        self.mtime.setChecked(s.check_timestamps)
        self.mtime.toggled.connect(self._save)
        self._add(SettingRow("shield-check", "Verify timestamps",
                             "After copying, compare modification times as well as file sizes.", self.mtime))

        self._section("Background")
        self.tray = QCheckBox()
        self.tray.setChecked(bool(s.extra.get("tray")))
        self.tray.toggled.connect(self._tray)
        self._add(SettingRow("bell", "Watch free space",
                             "Keep DriveShift in the notification area when the window is closed and warn when "
                             "the system drive runs low.", self.tray))
        self.low = QSpinBox()
        self.low.setRange(1, 500)
        self.low.setSuffix(" GB")
        self.low.setValue(int(s.extra.get("low_space_gb", 15)))
        self.low.setFixedWidth(100)
        self.low.setAlignment(Qt.AlignCenter)
        self.low.valueChanged.connect(self._save)
        self._add(SettingRow("alert", "Warn below", "Show a notification when free space on the system drive "
                             "falls below this.", self.low))
        from ..core import autostart
        self.autostart = QCheckBox()
        self.autostart.setChecked(autostart.is_enabled())
        self.autostart.toggled.connect(self._autostart)
        self._add(SettingRow("play", "Start with Windows", "Start minimized to the notification area when you "
                             "sign in.", self.autostart))

        self._section("Permissions")
        if is_admin():
            ctl = label("Running as administrator", "secondary")
        else:
            ctl = button("Restart as administrator", "shield")
            ctl.clicked.connect(self._elevate)
        self._add(SettingRow("shield", "Administrator rights",
                             "DriveShift runs as a standard user and asks Windows for permission only for the "
                             "operations that need it.", ctl))

        self._section("Data")
        b1 = button("Open")
        b1.clicked.connect(lambda: open_in_explorer(data_dir()))
        self._add(SettingRow("database", "Settings and history", data_dir(), b1))
        b2 = button("Open")
        b2.clicked.connect(self._open_catalog)
        self._add(SettingRow("file-text", "Custom catalog",
                             "Add your own programs by placing catalog files (*.json) in this folder.", b2))
        self.body.addStretch(1)

    def _section(self, text: str) -> None:
        self._group = QVBoxLayout()
        self._group.setSpacing(4)
        self._group.addWidget(label(text, "section"))
        self._group.addSpacing(6)
        self.body.addLayout(self._group)

    def _add(self, row: QWidget) -> None:
        self._group.addWidget(row)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Location for moved folders", self.target.text())
        if folder:
            self.target.setText(os.path.normpath(folder))
            self._save()

    def _save(self, *_):
        s = self.state.settings
        s.target_root = os.path.normpath(self.target.text().strip()) if self.target.text().strip() else ""
        s.robocopy_threads = self.threads.value()
        s.check_timestamps = self.mtime.isChecked()
        s.extra["low_space_gb"] = self.low.value()
        s.save()

    def _tray(self, on: bool):
        self.state.settings.extra["tray"] = on
        self.state.settings.save()
        self.state.tray_changed.emit()

    def _autostart(self, on: bool):
        from ..core import autostart
        try:
            autostart.set_enabled(on)
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"Could not change the startup setting: {exc}")
            return
        if on and not self.tray.isChecked():
            self.tray.setChecked(True)

    def _theme(self, value: str):
        self.state.settings.theme = value
        self.state.settings.save()
        QTimer.singleShot(0, lambda: self.state.theme_changed.emit(value))

    def _open_catalog(self):
        os.makedirs(user_catalog_dir(), exist_ok=True)
        open_in_explorer(user_catalog_dir())

    def _elevate(self):
        from PySide6.QtWidgets import QApplication

        if run_elevated([], show=True):
            QApplication.quit()


# ===================================================================== About
class AboutPage(Page):
    STEPS = [
        ("Check", "Free space, protected locations, running programs and open files are checked first."),
        ("Copy", "robocopy copies the folder to the other drive. Links inside it stay links."),
        ("Verify", "The original is frozen, late changes are copied, then every file's size and date are compared."),
        ("Link", "A junction replaces the original folder, so programs find their data on the new drive."),
        ("Clean up", "Only after all of that succeeds is the original deleted. Any failure rolls everything back."),
    ]

    def __init__(self, state: AppState):
        super().__init__(state, "About")
        from .icon import logo_pixmap

        head = Card(20, 8)
        logo = label()
        pm = logo_pixmap(112)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        head.add(hbox(logo, vbox(label(APP_NAME, "section"), label(f"Version {__version__}  ·  MIT License",
                                                                     "caption"), spacing=2), None, spacing=14))
        head.add(label("DriveShift moves large developer and tool folders off your system drive and leaves a "
                       "directory junction at the original path, so every program keeps working.", "secondary",
                       wrap=True))
        self.body.addWidget(head)
        releases = Card((20, 16, 20, 16), 8)
        self.update_button = button("Check for signed update", "refresh")
        self.update_button.clicked.connect(self._check_update)
        releases.add(hbox(label("Releases", "section"), None, self.update_button))
        self.update_status = label("", "secondary", wrap=True)
        releases.add(self.update_status)
        self.body.addWidget(releases)
        self.listen(state.tool_changed, self._update_state)
        self._update_state("release")
        steps = Card((20, 18, 20, 18), 14)
        steps.add(label("How a move works", "section"))
        p = theme.current()
        for i, (title, text) in enumerate(self.STEPS, 1):
            num = label(str(i))
            num.setFixedSize(24, 24)
            num.setAlignment(Qt.AlignCenter)
            num.setStyleSheet(f"background: {p.hover}; border: 1px solid {p.border}; border-radius: 12px; "
                              f"font-size: 12px; font-weight: 600; color: {p.text2};")
            steps.add(hbox(num, vbox(label(title, "strong"), label(text, "secondary", wrap=True), spacing=2),
                           spacing=14))
        self.body.addWidget(steps)
        self.body.addStretch(1)

    def _check_update(self) -> None:
        repo, ok = QInputDialog.getText(self, "GitHub release source", "Public GitHub repository (owner/repository)",
                                        text=self.state.settings.extra.get("update_repository", ""))
        if not ok:
            return
        repo = repo.strip()
        if not updates.valid_repo(repo):
            QMessageBox.information(self, "GitHub release source", "Enter an owner and repository separated by a slash.")
            return
        self.state.settings.extra["update_repository"] = repo
        try:
            self.state.settings.save()
        except OSError as exc:
            QMessageBox.warning(self, "Could not save release source", str(exc))
            return
        self.state.run_tool("release", updates.check_release, repo)

    def _update_state(self, key: str) -> None:
        if key != "release":
            return
        busy = self.state.tool_running(key)
        self.update_button.setEnabled(not busy)
        message = self.state.tool_errors.get(key) or self.state.tool_results.get(key)
        self.update_status.setText("Checking the release and verifying its signature…" if busy else message or
                                   "Checks a GitHub release and saves a verified update for manual installation. "
                                   "Requires a signed portable build.")
