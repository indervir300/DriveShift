"""Pages: Overview, Folders, Links, Clean up, History, Settings, About."""

from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..core import history, scanner, updates, verify
from ..core.appdata import data_dir, history_path, user_catalog_dir
from ..core.fsutil import human_size
from ..core.scanner import ScanItem
from ..core.winapi import is_admin, open_in_explorer, run_elevated
from . import theme
from .design import PageHero, badge_icon
from .state import AppState
from .widgets import (Callout, Card, CategoryIcon, MiniRing, ElidedLabel, EmptyState, SearchField, Segmented, StatusText,
                      TileGrid, ViewToggle, button, clear_layout, divider, hbox, label, page_header, vbox)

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
        self.body.setContentsMargins(28, 20, 28, 24)
        self.body.setSpacing(16)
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
        # size and growth on the left, share of the listed total as a ring on the right
        text, st = item_status(item)
        color = {"info": pal.accent, "ok": pal.success, "danger": pal.danger}.get(st, other_used_color())
        figures = vbox(label(human_size(item.size) if measured else "Measuring…", "metric" if measured else "caption"),
                       spacing=2)
        if grew and measured:
            g = label(("▲ " if grew > 0 else "▼ ") + human_size(abs(grew)), "caption")
            g.setToolTip("Change since the scan about a day ago")
            if grew >= 100 * 1024 * 1024:
                g.setStyleSheet(f"color: {pal.warning};")
            figures.addWidget(g)
        figures.addWidget(StatusText(text, st))
        size_row = hbox(spacing=10)
        size_row.addLayout(figures, 1)
        if measured and total:
            ring = MiniRing(52)
            ring.set_share(item.size / total, color)
            size_row.addWidget(ring, 0, Qt.AlignBottom)
            self.setToolTip(self.toolTip() + f"\n{item.size * 100 / total:.1f}% of the folders listed")
        lay.addLayout(size_row)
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

        self.hero = PageHero("folder", compact=True)
        self.body.addWidget(self.hero)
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

    def _hero(self) -> None:
        t = self.state.totals()
        growing = [d for d in self.state.growth.values() if d >= 100 * 1024 * 1024]
        if self.state.scanning and not t["movable"]:
            self.hero.set_text("Measuring folders...", "", "info")
        elif t["movable"]:
            self.hero.set_text(f"{human_size(t['movable'])} can move off the system drive",
                               f"{t['movable_count']} folder(s). Each move leaves a link, so programs keep working.",
                               "info")
        else:
            self.hero.set_text("Nothing left to move", "Your system drive holds no large movable folders.", "ok")
        self.hero.set_chips([
            ("link", "Moved off", human_size(t["moved"]) if t["moved"] else "None",
             "danger" if t["broken"] else "ok" if t["moved"] else "muted",
             f"{t['moved_count']} folder(s)" + (f", {t['broken']} broken link(s)" if t["broken"] else "")),
            ("trash", "Rebuildable", human_size(t["cleanable"]) if t["cleanable"] else "None", "info",
             "Caches programs rebuild by themselves"),
            ("trending-up", "Growing fast", f"{len(growing)} folder(s)" if growing else "None",
             "warn" if growing else "ok", "Grew 100 MB or more since about a day ago"),
        ])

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
        self._hero()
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

        self.summary = PageHero("link", compact=True)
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
        t = self.state.totals()
        targets = {os.path.splitdrive(r.target)[0].upper() for r in self.rows if getattr(r, "target", "")}
        self.summary.set_chips([
            ("link", "Links", str(len(self.rows)), "info"),
            ("move", "Data relocated", human_size(t["moved"]) if t["moved"] else "—", "ok" if t["moved"] else "muted"),
            ("drive", "Stored on", ", ".join(sorted(targets)) or "—", "info" if targets else "muted"),
            ("wrench", "Need repair", str(len(bad)) if bad else "None", "danger" if bad else "ok"),
        ])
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
        self.hero = PageHero("history", compact=True)
        self.body.addWidget(self.hero)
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

    def _hero(self) -> None:
        e = self.entries
        moves = [h for h in e if h.op == "move" and h.status == "ok"]
        cleans = [h for h in e if h.op in ("clean", "recycle") and h.status == "ok"]
        failed = [h for h in e if h.status in ("failed", "rolled-back")]
        self.hero.setVisible(bool(e))
        if not e:
            return
        last = e[0]
        self.hero.set_text(f"{len(e)} operation{'' if len(e) == 1 else 's'} recorded",
                           f"Latest: {last.when}. Every move can be undone from here.", "info")
        self.hero.set_chips([
            ("move", "Moved", f"{human_size(sum(h.bytes for h in moves))} · {len(moves)}" if moves else "None",
             "info" if moves else "muted"),
            ("link", "Still moved", str(len(self.active)), "ok" if self.active else "muted"),
            ("trash", "Cleaned", human_size(sum(h.bytes for h in cleans)) if cleans else "None",
             "ok" if cleans else "muted"),
            ("x-circle", "Failed or rolled back", str(len(failed)) if failed else "None", "warn" if failed else "ok"),
        ])

    def refresh(self) -> None:
        self.entries = list(reversed(history.load()))
        self.active = {h.id for h in history.active_moves()}
        self._hero()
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
        self.hero = PageHero("trash", ring=True)
        self.body.addWidget(self.hero)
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
        items = [it for _, it in self.checks]
        total = sum(i.size for i in items)
        chosen = sum(i.size for i in sel)
        p = theme.current()
        if sel:
            self.hero.set_ring(chosen / total if total else 0, human_size(chosen), "selected", p.danger)
        else:
            self.hero.set_ring(1.0 if total else 0, human_size(total) if total else "0", "rebuildable",
                               p.accent)
        self.hero.set_text(f"{human_size(total)} of rebuildable caches" if total else "No rebuildable caches",
                           "Programs download or rebuild these by themselves. Deleting is permanent and always asks "
                           "first; moving a folder instead frees the same space and keeps everything.")
        on_sys = sum(i.size for i in items if i.status == scanner.ON_SYSTEM)
        biggest = max(items, key=lambda i: i.size, default=None)
        self.hero.set_chips([
            ("database", "Caches found", str(len(items)), "info" if items else "muted"),
            ("drive", "On the system drive", human_size(on_sys) if on_sys else "None", "warn" if on_sys else "ok"),
            ("trending-up", "Largest", f"{biggest.name} · {human_size(biggest.size)}" if biggest else "—", "info"),
            ("check-circle", "Selected", f"{len(sel)} · {human_size(chosen)}" if sel else "None",
             "danger" if sel else "muted"),
        ])

    def _clean(self) -> None:
        self.state.clean([it for cb, it in self.checks if cb.isChecked()])


# ================================================================== Settings
class SettingRow(QFrame):
    def __init__(self, icon_name: str, title: str, description: str, control: QWidget | QHBoxLayout | None = None):
        super().__init__()
        self.setObjectName("SettingRow")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 14, 18, 14)
        lay.setSpacing(16)
        lay.addWidget(badge_icon(icon_name, theme.current().accent_text, 36))
        lay.addLayout(vbox(label(title, "strong"), label(description, "caption", wrap=True), spacing=2), 1)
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

        self.auto_update = QCheckBox()
        self.auto_update.setChecked(self.state.auto_update)
        self.auto_update.toggled.connect(self._auto_update)
        self._add(SettingRow("download", "Check for updates", "Look for a newer DriveShift on GitHub when the app "
                             "starts and once a day while it runs.", self.auto_update))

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
        self._group = Card((4, 4, 4, 4), 0)
        self._rows = 0
        self.body.addLayout(vbox(label(text, "section"), self._group, spacing=8))

    def _add(self, row: QWidget) -> None:
        if self._rows:
            self._group.add(divider())
        self._group.add(row)
        self._rows += 1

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

    def _auto_update(self, on: bool):
        self.state.settings.extra["auto_update"] = on
        self.state.settings.save()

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

        head = Card((24, 22, 24, 22), 14)
        head.setObjectName("HeroCard")
        logo = label()
        pm = logo_pixmap(144)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        head.add(hbox(logo, vbox(label(APP_NAME, "title"), label(f"Version {__version__}  ·  MIT License  ·  Windows 10 "
                                                                   "and 11", "caption"), spacing=4), None, spacing=18))
        head.add(label("DriveShift moves large developer and tool folders off your system drive and leaves a "
                       "directory junction at the original path, so every program keeps working.", "secondary",
                       wrap=True))
        self.body.addWidget(head)
        releases = Card((20, 16, 20, 16), 10)
        self.update_check = button("Check now", "refresh", "ghost")
        self.update_check.clicked.connect(self.state.check_updates)
        self.update_page = button("Release notes", "external", "ghost")
        self.update_page.clicked.connect(self._open_release_page)
        self.update_get = button("Download update", "download", "primary")
        self.update_get.clicked.connect(self.state.download_update)
        self.update_show = button("Show in folder", "folder", "secondary")
        self.update_show.clicked.connect(self._show_download)
        self.update_cancel = button("Cancel", variant="ghost")
        self.update_cancel.clicked.connect(lambda: self.state.cancel_tool("release-download"))
        releases.add(hbox(label("Updates", "section"), None, self.update_page, self.update_check,
                          self.update_cancel, self.update_show, self.update_get))
        self.update_status = label("", "secondary", wrap=True)
        self.update_status.setTextFormat(Qt.RichText)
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
            num.setStyleSheet(f"background: {p.accent}; border: none; border-radius: 12px; "
                              f"font-size: 12px; font-weight: 600; color: {p.on_accent};")
            steps.add(hbox(num, vbox(label(title, "strong"), label(text, "secondary", wrap=True), spacing=2),
                           spacing=14))
        self.body.addWidget(steps)
        self.body.addStretch(1)

    def _open_release_page(self) -> None:
        release = self.state.tool_results.get("release")
        QDesktopServices.openUrl(QUrl(release.page if release else updates.RELEASES_PAGE))

    def _show_download(self) -> None:
        path = self.state.tool_results.get("release-download")
        if path and os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    def _update_state(self, key: str) -> None:
        if key not in ("release", "release-download"):
            return
        st = self.state
        checking, fetching = st.tool_running("release"), st.tool_running("release-download")
        release = st.tool_results.get("release")
        saved = st.tool_results.get("release-download")
        newer = bool(release and release.newer)
        self.update_check.setEnabled(not checking and not fetching)
        self.update_check.setText("Checking…" if checking else "Check now")
        self.update_page.setVisible(release is not None or "release" in st.tool_errors)
        self.update_get.setVisible(newer and bool(release.asset_url) and not fetching and not saved)
        self.update_cancel.setVisible(fetching)
        self.update_show.setVisible(bool(saved) and not fetching)
        if fetching:
            text = f"Downloading DriveShift {release.version}…"
        elif saved:
            text = (f"<b>DriveShift {release.version} is downloaded.</b> Close DriveShift and start the new file to "
                    "update. It was checked against the checksum GitHub publishes.")
        elif err := st.tool_errors.get("release-download"):
            text = f"The download failed: {err}"
        elif checking:
            text = "Checking GitHub for a newer version…"
        elif err := st.tool_errors.get("release"):
            text = f"Could not reach GitHub: {err}"
        elif newer:
            text = (f"<b>DriveShift {release.version} is available.</b> You have {__version__}."
                    + ("" if release.asset_url else " Open the release notes to download it."))
        elif "release" in st.tool_results:
            text = (f"You have the latest version, {__version__}." if release else
                    f"You have version {__version__}. No release has been published on GitHub yet.")
        else:
            text = ("Not checked yet." if not st.auto_update else "DriveShift checks GitHub for a newer version "
                    "when it starts.")
        self.update_status.setText(text)
