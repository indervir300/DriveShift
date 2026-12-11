"""The app's pages: Dashboard, Scan, Links, History, Clean, Settings, About."""

from __future__ import annotations

import html
import os

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
                               QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..core import history, links, scanner, verify
from ..core.appdata import data_dir, history_path, user_catalog_dir
from ..core.fsutil import human_size
from ..core.scanner import ScanItem
from ..core.winapi import is_admin, list_drives, open_in_explorer, run_elevated
from . import theme
from .state import AppState
from .theme import Glyph
from .widgets import (Avatar, Banner, Card, Chip, ElidedLabel, GlyphLabel, UsageBar, button, glyph_font, initials,
                      muted, page_header)
from .workers import FuncWorker

SMALL = 50 * 1024 * 1024


class Page(QWidget):
    def __init__(self, state: AppState, title: str, subtitle: str = "", scroll: bool = True):
        super().__init__()
        self.state = state
        self._connections: list = []
        self.setObjectName("Page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(32, 28, 32, 28)
        self.body.setSpacing(16)
        head = QHBoxLayout()
        head.addWidget(page_header(title, subtitle), 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        head.addLayout(self.actions)
        self.body.addLayout(head)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(inner)
            outer.addWidget(area)
        else:
            outer.addWidget(inner)

    def listen(self, signal, slot) -> None:
        """Connect to an AppState signal; undone by detach() when the page is rebuilt."""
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


def status_chip(item: ScanItem) -> Chip:
    p = theme.current()
    if item.status == scanner.LINKED:
        drive = os.path.splitdrive(item.link_target)[0] or "?"
        return Chip(f"Moved to {drive}", p.success)
    if item.status == scanner.BROKEN:
        return Chip("Broken link", p.danger)
    if item.status == scanner.ELSEWHERE:
        return Chip("Not on system drive", p.muted)
    return Chip("On system drive", p.accent)


def risk_chip(risk: str) -> Chip:
    p = theme.current()
    return Chip({"low": "Low risk", "medium": "Check notes", "high": "Advanced"}[risk],
                {"low": p.muted, "medium": p.warning, "high": p.danger}[risk])


# ------------------------------------------------------------------ dashboard
class DashboardPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Dashboard", "How full your drives are and what DriveShift can do about it.")
        scan_btn = button("Scan now", Glyph.SCAN, primary=True)
        scan_btn.clicked.connect(lambda: (state.start_scan(), state.navigate.emit("scan")))
        self.actions.addWidget(scan_btn)

        self.drives = QGridLayout()
        self.drives.setSpacing(14)
        self.body.addLayout(self.drives)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.stat_moved = self._stat(stats, Glyph.LINK, "Moved off the system drive", theme.current().success)
        self.stat_movable = self._stat(stats, Glyph.MOVE, "Could be moved", theme.current().accent)
        self.stat_clean = self._stat(stats, Glyph.DELETE, "Cache that can be cleaned", theme.current().warning)
        self.stat_links = self._stat(stats, Glyph.SHIELD, "Link health", theme.current().success)
        self.body.addLayout(stats)

        self.top_card = Card(padding=18, spacing=4)
        head = QHBoxLayout()
        t = QLabel("Biggest folders on the system drive")
        t.setObjectName("SectionTitle")
        head.addWidget(t)
        head.addStretch(1)
        see = button("See all", flat=True)
        see.clicked.connect(lambda: state.navigate.emit("scan"))
        head.addWidget(see)
        self.top_card.add(head)
        self.top_list = QVBoxLayout()
        self.top_list.setSpacing(2)
        self.top_card.add(self.top_list)
        self.body.addWidget(self.top_card)
        self.body.addStretch(1)

        self.listen(state.items_changed, self.refresh)
        self.listen(state.operation_done, lambda _: self.refresh_drives())
        self.refresh_drives()
        self.refresh()

    def _stat(self, row: QHBoxLayout, glyph: str, caption: str, color: str):
        card = Card(padding=16, spacing=4)
        top = QHBoxLayout()
        top.addWidget(GlyphLabel(glyph, 13, color))
        top.addStretch(1)
        card.add(top)
        value = QLabel("-")
        value.setObjectName("StatValue")
        card.add(value)
        card.add(muted(caption))
        row.addWidget(card, 1)
        return value

    def refresh_drives(self) -> None:
        while self.drives.count():
            w = self.drives.takeAt(0).widget()
            if w:
                w.deleteLater()
        drives = list_drives()
        for idx, d in enumerate(drives):
            card = Card(padding=16, spacing=8)
            top = QHBoxLayout()
            top.addWidget(GlyphLabel(Glyph.DRIVE, 15, theme.current().accent))
            name = QLabel(f"<b>{d.letter}</b>  {html.escape(d.label or d.type_name.title() + ' drive')}")
            name.setStyleSheet("font-size: 11.5pt;")
            top.addWidget(name, 1)
            if d.is_system:
                top.addWidget(Chip("System", theme.current().accent))
            card.add(top)
            bar = UsageBar(height=10)
            bar.set_ratio(d.used / d.total if d.total else 0)
            card.add(bar)
            card.add(muted(f"{human_size(d.free)} free of {human_size(d.total)}  -  {d.filesystem}", wrap=False))
            self.drives.addWidget(card, idx // 3, idx % 3)

    def refresh(self) -> None:
        t = self.state.totals()
        self.stat_moved.setText(human_size(t["moved"]))
        self.stat_movable.setText(human_size(t["movable"]))
        self.stat_clean.setText(human_size(t["cleanable"]))
        self.stat_links.setText("All good" if not t["broken"] else f"{t['broken']} broken")
        self.stat_links.setStyleSheet(f"color: {theme.current().danger};" if t["broken"] else "")
        while self.top_list.count():
            item = self.top_list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        top = [i for i in self.state.sorted_items() if i.status == scanner.ON_SYSTEM and i.size > 0][:6]
        if not top:
            self.top_list.addWidget(muted("Scanning..." if self.state.scanning else "Nothing found yet. Run a scan."))
        for it in top:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 6, 0, 6)
            h.addWidget(Avatar(initials(it.name), theme.category_color(it.entry.category if it.entry else "custom"), 32))
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(QLabel(f"<b>{html.escape(it.name)}</b>"))
            path = ElidedLabel(it.path)
            path.setObjectName("Muted")
            col.addWidget(path)
            h.addLayout(col, 1)
            size = QLabel(human_size(it.size))
            size.setObjectName("BigSize")
            h.addWidget(size)
            if not it.entry or it.entry.move:
                mv = button("Move", Glyph.MOVE)
                mv.clicked.connect(lambda _=False, i=it: self.state.move(i))
                h.addWidget(mv)
            self.top_list.addWidget(row)

    def on_show(self) -> None:
        self.refresh_drives()


# ----------------------------------------------------------------------- scan
class ItemCard(Card):
    def __init__(self, state: AppState, item: ScanItem):
        super().__init__(padding=14, spacing=6)
        self.state = state
        self.item = item
        p = theme.current()
        row = QHBoxLayout()
        row.setSpacing(14)
        cat = item.entry.category if item.entry else "custom"
        row.addWidget(Avatar(initials(item.name), theme.category_color(cat)), 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title = QLabel(item.name)
        title.setObjectName("ItemTitle")
        title_row.addWidget(title)
        title_row.addWidget(status_chip(item))
        if item.entry and item.entry.risk != "low":
            title_row.addWidget(risk_chip(item.entry.risk))
        if not item.entry:
            title_row.addWidget(Chip("Custom", p.muted))
        title_row.addStretch(1)
        col.addLayout(title_row)
        path = ElidedLabel(item.path + (f"   ->   {item.link_target}" if item.link_target else ""))
        path.setObjectName("Muted")
        col.addWidget(path)
        desc = []
        if item.entry:
            desc.append(item.entry.description)
            if item.entry.tip:
                desc.append(f"Tip: {item.entry.tip}")
        if desc:
            d = muted(" ".join(desc))
            d.setStyleSheet("font-size: 9pt;")
            col.addWidget(d)
        row.addLayout(col, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        measured = item.key in state.measured
        size = QLabel(human_size(item.size) if (measured or item.size) else "measuring...")
        size.setObjectName("BigSize" if (measured or item.size) else "Muted")
        size.setAlignment(Qt.AlignRight)
        right.addWidget(size)
        btns = QHBoxLayout()
        btns.setSpacing(6)
        btns.addStretch(1)
        self._buttons(btns)
        right.addLayout(btns)
        row.addLayout(right)
        self.add(row)

    def _buttons(self, lay: QHBoxLayout) -> None:
        it, st = self.item, self.state
        entry = it.entry
        more = QPushButton("...")
        more.setFixedWidth(34)
        more.setCursor(Qt.PointingHandCursor)
        menu = QMenu(more)
        menu.addAction("Open folder", lambda: open_in_explorer(it.path))
        if it.link_target:
            menu.addAction("Open relocated folder", lambda: open_in_explorer(it.link_target))
        if not entry and os.path.normcase(it.path) in map(os.path.normcase, st.custom_paths):
            menu.addAction("Remove from list", lambda: st.remove_custom_path(it.path))
        if it.status == scanner.ON_SYSTEM:
            if not entry or entry.move:
                b = button("Move", Glyph.MOVE, primary=True)
                b.clicked.connect(lambda: st.move(it))
                lay.addWidget(b)
            if entry and entry.clean_safe:
                b = button("Clean", Glyph.DELETE)
                b.setToolTip("Permanently delete the contents (asks for confirmation)")
                b.clicked.connect(lambda: st.clean([it]))
                lay.addWidget(b)
        elif it.status == scanner.LINKED:
            b = button("Move back", Glyph.UNDO)
            b.clicked.connect(lambda: st.restore_item(it))
            lay.addWidget(b)
            if entry and entry.clean_safe:
                menu.addAction("Clean contents...", lambda: st.clean([it]))
        elif it.status == scanner.BROKEN:
            b = button("Repair", Glyph.REPAIR)
            b.clicked.connect(lambda: st.navigate.emit("links"))
            lay.addWidget(b)
        more.setMenu(menu)
        lay.addWidget(more)


class ScanPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Scan", "Known space-heavy folders found on this PC. Moving leaves a link behind, "
                                        "so programs keep working.")
        add = button("Add folder...", Glyph.ADD)
        add.clicked.connect(self._add_folder)
        self.actions.addWidget(add)
        self.scan_btn = button("Rescan", Glyph.REFRESH, primary=True)
        self.scan_btn.clicked.connect(state.start_scan)
        self.actions.addWidget(self.scan_btn)

        self.summary = Banner("", "info", Glyph.SPARKLE)
        self.body.addWidget(self.summary)

        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name or path")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._schedule)
        filters.addWidget(self.search, 2)
        self.category = QComboBox()
        self.category.addItem("All categories", "")
        for key, name in state.catalog.categories.items():
            self.category.addItem(name, key)
        self.category.addItem("Custom folders", "custom")
        self.category.currentIndexChanged.connect(self._schedule)
        filters.addWidget(self.category, 1)
        self.view = QComboBox()
        for label, key in [("On system drive", "system"), ("Moved", "moved"), ("Everything found", "all")]:
            self.view.addItem(label, key)
        self.view.currentIndexChanged.connect(self._schedule)
        filters.addWidget(self.view, 1)
        self.small = QCheckBox("Show small (< 50 MB)")
        self.small.toggled.connect(self._schedule)
        filters.addWidget(self.small)
        self.body.addLayout(filters)

        self.list = QVBoxLayout()
        self.list.setSpacing(10)
        self.body.addLayout(self.list)
        self.body.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.rebuild)
        self.listen(state.items_changed, self._schedule)
        self.listen(state.scan_started, self._scan_state)
        self.listen(state.scan_finished, self._scan_state)

    def _schedule(self, *_):
        self._timer.start(120)

    def _scan_state(self):
        self.scan_btn.setEnabled(not self.state.scanning)
        self.scan_btn.setText("  Scanning..." if self.state.scanning else "  Rescan")
        self._schedule()

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Pick any folder to measure and move")
        if folder:
            self.state.add_custom_path(os.path.normpath(folder))
            self.state.start_scan()

    def rebuild(self):
        while self.list.count():
            w = self.list.takeAt(0).widget()
            if w:
                w.deleteLater()
        q = self.search.text().strip().lower()
        cat = self.category.currentData()
        view = self.view.currentData()
        shown = 0
        hidden_small = 0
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
            if measured and it.size < SMALL and not self.small.isChecked() and it.entry \
                    and it.status == scanner.ON_SYSTEM:
                hidden_small += 1
                continue
            self.list.addWidget(ItemCard(self.state, it))
            shown += 1
        if not shown:
            self.list.addWidget(muted("Scanning..." if self.state.scanning else "Nothing matches these filters."))
        t = self.state.totals()
        text = (f"<b>{human_size(t['movable'])}</b> could be moved off the system drive "
                f"({t['movable_count']} folders). <b>{human_size(t['moved'])}</b> already moved "
                f"({t['moved_count']} links).")
        if hidden_small:
            text += f" {hidden_small} small folders hidden."
        if self.state.scanning:
            text = "Scanning... " + text
        self.summary.set_text(text)


# ---------------------------------------------------------------------- links
class LinksPage(Page):
    COLS = ["", "Original path", "Relocated to", "Type", "State"]

    def __init__(self, state: AppState):
        super().__init__(state, "Links", "Every relocation DriveShift made, checked for problems. Broken links "
                                         "can be repaired here.", scroll=False)
        scan_btn = button("Find broken links in a folder...", Glyph.SCAN)
        scan_btn.clicked.connect(self._scan_folder)
        self.actions.addWidget(scan_btn)
        verify_btn = button("Verify now", Glyph.SHIELD, primary=True)
        verify_btn.clicked.connect(self.refresh)
        self.actions.addWidget(verify_btn)
        self.summary = Banner("", "ok")
        self.body.addWidget(self.summary)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 36)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._sel_changed)
        self.body.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.repair_btn = button("Repair", Glyph.REPAIR, primary=True)
        self.repair_menu = QMenu(self.repair_btn)
        self.repair_btn.setMenu(self.repair_menu)
        self.restore_btn = button("Move back", Glyph.UNDO)
        self.restore_btn.clicked.connect(self._restore)
        self.open_src = button("Open original", Glyph.OPEN)
        self.open_src.clicked.connect(lambda: self._open(0))
        self.open_dst = button("Open relocated", Glyph.FOLDER)
        self.open_dst.clicked.connect(lambda: self._open(1))
        for b in (self.repair_btn, self.restore_btn, self.open_src, self.open_dst):
            row.addWidget(b)
        row.addStretch(1)
        self.body.addLayout(row)
        self.statuses: list[verify.LinkStatus] = []
        self.extra: list[verify.LinkStatus] = []
        self.listen(state.operation_done, lambda _: self.refresh())
        self.listen(state.scan_finished, self.refresh)
        self._sel_changed()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        self.statuses = verify.verify_all()
        known = {os.path.normcase(s.source) for s in self.statuses}
        # Links found by the scan that DriveShift did not create (e.g. made by hand
        # earlier). They can still be verified and moved back.
        for it in self.state.items.values():
            if it.status in (scanner.LINKED, scanner.BROKEN) and os.path.normcase(it.path) not in known:
                st = verify.check(it.path, it.link_target)
                st.entry_id = it.entry.id if it.entry else ""
                st.external = True
                self.statuses.append(st)
                known.add(os.path.normcase(it.path))
        self.extra = [e for e in self.extra if os.path.normcase(e.source) not in known and os.path.lexists(e.source)]
        rows = self.statuses + self.extra
        self.table.setRowCount(len(rows))
        p = theme.current()
        for r, st in enumerate(rows):
            ok = st.state in (verify.HEALTHY, verify.UNTRACKED) and os.path.isdir(st.actual_target or st.target)
            glyph = QTableWidgetItem(Glyph.CHECK if ok else Glyph.WARNING)
            glyph.setFont(glyph_font(11))
            glyph.setForeground(QColor(p.success if ok else p.danger))
            glyph.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(r, 0, glyph)
            self.table.setItem(r, 1, QTableWidgetItem(st.source))
            self.table.setItem(r, 2, QTableWidgetItem(st.target or st.actual_target))
            self.table.setItem(r, 3, QTableWidgetItem(st.link_type or "-"))
            self.table.setItem(r, 4, QTableWidgetItem(st.description))
            for c in range(1, 5):
                self.table.item(r, c).setToolTip(self.table.item(r, c).text())
        bad = [s for s in rows if s.state not in (verify.HEALTHY, verify.UNTRACKED)]
        if not rows:
            self._banner("No relocations yet. Move a folder from the Scan page and it will be tracked here.", "info")
        elif bad:
            self._banner(f"<b>{len(bad)} problem(s) found.</b> Select a row and use Repair.", "danger")
        else:
            self._banner(f"<b>All {len(rows)} link(s) work.</b> Programs reading the original paths reach the "
                         "relocated data.", "ok")
        self._sel_changed()

    def _banner(self, text: str, kind: str) -> None:
        self.summary.setProperty("kind", kind)
        self.summary.style().unpolish(self.summary)
        self.summary.style().polish(self.summary)
        p = theme.current()
        self.summary.icon.set_color({"ok": p.success, "danger": p.danger}.get(kind, p.accent))
        self.summary.icon.setText({"ok": Glyph.CHECK, "danger": Glyph.WARNING}.get(kind, Glyph.INFO))
        self.summary.set_text(text)

    def _current(self) -> verify.LinkStatus | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        all_rows = self.statuses + self.extra
        idx = rows[0].row()
        return all_rows[idx] if idx < len(all_rows) else None

    def _sel_changed(self) -> None:
        st = self._current()
        self.repair_menu.clear()
        for action in (st.repairs if st else []):
            self.repair_menu.addAction(verify.ACTION_LABELS[action],
                                       lambda a=action, s=st: self.state.repair(
                                           s.source, s.target, a, verify.DESCRIPTIONS.get(s.state, ""), s.entry_id))
        self.repair_btn.setEnabled(bool(st and st.repairs))
        tracked = st is not None and st in self.statuses
        self.restore_btn.setEnabled(bool(tracked and st.state in (verify.HEALTHY, verify.WRONG_TARGET,
                                                                  verify.LINK_MISSING)))
        self.open_src.setEnabled(st is not None)
        self.open_dst.setEnabled(st is not None)

    def _restore(self) -> None:
        st = self._current()
        if not st:
            return
        entry = self.state.catalog.by_id(st.entry_id) if st.entry_id else None
        self.state.restore(st.source, st.target, entry.name if entry else "", entry.processes if entry else [],
                           st.entry_id, st.history_id)

    def _open(self, which: int) -> None:
        st = self._current()
        if st:
            path = st.source if which == 0 else (st.target or st.actual_target)
            if os.path.exists(path):
                open_in_explorer(path)
            else:
                QMessageBox.information(self, APP_NAME, f"{path} does not exist.")

    def _scan_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Search this folder (4 levels deep) for links",
                                                  os.environ.get("USERPROFILE", ""))
        if not folder:
            return
        self._banner("Searching for links...", "info")
        self._worker = FuncWorker(verify.scan_folder_for_links, folder, 4, parent=self)
        self._worker.result.connect(self._scan_done)
        self._worker.start()

    def _scan_done(self, found: list) -> None:
        self.extra = found
        self.refresh()
        broken = sum(1 for f in found if f.state == verify.TARGET_MISSING)
        self._banner(f"Found {len(found)} link(s) not made by DriveShift; {broken} broken. "
                     "Broken ones can be removed with Repair.", "danger" if broken else "info")


# -------------------------------------------------------------------- history
class HistoryPage(Page):
    COLS = ["When", "Operation", "Status", "Size", "Path", "Details"]

    def __init__(self, state: AppState):
        super().__init__(state, "History", "Every operation DriveShift performed, newest first.", scroll=False)
        log_btn = button("Open log file", Glyph.OPEN)
        log_btn.clicked.connect(lambda: open_in_explorer(history_path()) if os.path.exists(history_path())
                                else QMessageBox.information(self, APP_NAME, "No operations yet."))
        self.actions.addWidget(log_btn)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        for c in range(4):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        hh.setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._sel)
        self.body.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.undo_btn = button("Undo this move", Glyph.UNDO, primary=True)
        self.undo_btn.clicked.connect(self._undo)
        row.addWidget(self.undo_btn)
        row.addStretch(1)
        self.body.addLayout(row)
        self.entries: list[history.HistoryEntry] = []
        self.listen(state.operation_done, lambda _: self.refresh())
        self._sel()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        self.entries = list(reversed(history.load()))
        self.active = {h.id for h in history.active_moves()}
        p = theme.current()
        self.table.setRowCount(len(self.entries))
        for r, h in enumerate(self.entries):
            op = {"move": "Move & link", "restore": "Move back", "repair": "Repair", "clean": "Clean",
                  "unlink": "Remove link"}.get(h.op, h.op)
            vals = [h.when, op, h.status, human_size(h.bytes) if h.bytes else "-", h.source, h.message]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setToolTip(v)
                if c == 2:
                    it.setForeground(QColor({"ok": p.success, "partial": p.warning, "cancelled": p.muted}
                                            .get(h.status, p.danger)))
                self.table.setItem(r, c, it)
        self._sel()

    def _selected(self) -> history.HistoryEntry | None:
        rows = self.table.selectionModel().selectedRows()
        return self.entries[rows[0].row()] if rows else None

    def _sel(self) -> None:
        h = self._selected()
        self.undo_btn.setEnabled(bool(h and h.op == "move" and h.id in getattr(self, "active", set())))

    def _undo(self) -> None:
        h = self._selected()
        if not h:
            return
        entry = self.state.catalog.by_id(h.entry_id) if h.entry_id else None
        self.state.restore(h.source, h.target, entry.name if entry else "", entry.processes if entry else [],
                           h.entry_id, h.id)


# ---------------------------------------------------------------------- clean
class CleanPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Clean caches", "Optional. Only caches that programs can rebuild or download again "
                                                "are listed.")
        self.body.addWidget(Banner(
            "<b>Deleting is permanent and never the default.</b> Moving a folder keeps everything and frees the "
            "same space on the system drive. Clean only what you know you can do without; you will be asked "
            "to confirm.", "warn"))
        self.list = QVBoxLayout()
        self.list.setSpacing(8)
        self.body.addLayout(self.list)
        row = QHBoxLayout()
        self.total = muted("", wrap=False)
        row.addWidget(self.total)
        row.addStretch(1)
        self.go = button("Delete selected...", Glyph.DELETE, danger=True)
        self.go.clicked.connect(self._clean)
        row.addWidget(self.go)
        self.body.addLayout(row)
        self.body.addStretch(1)
        self.checks: list[tuple[QCheckBox, ScanItem]] = []
        self.listen(state.items_changed, self.rebuild)
        self.rebuild()

    def rebuild(self) -> None:
        while self.list.count():
            w = self.list.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.checks = []
        items = [i for i in self.state.sorted_items() if i.entry and i.entry.clean_safe
                 and i.status in (scanner.ON_SYSTEM, scanner.LINKED, scanner.ELSEWHERE) and i.size > 0]
        for it in items:
            card = Card(padding=12, spacing=2)
            h = QHBoxLayout()
            cb = QCheckBox()
            cb.toggled.connect(self._update)
            h.addWidget(cb, 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(1)
            top = QHBoxLayout()
            title = QLabel(it.name)
            title.setObjectName("ItemTitle")
            top.addWidget(title)
            top.addWidget(status_chip(it))
            if it.entry.admin:
                top.addWidget(Chip("Needs admin", theme.current().accent))
            top.addStretch(1)
            col.addLayout(top)
            path = ElidedLabel(it.link_target or it.path)
            path.setObjectName("Muted")
            col.addWidget(path)
            col.addWidget(muted(it.entry.clean_note))
            h.addLayout(col, 1)
            size = QLabel(human_size(it.size))
            size.setObjectName("BigSize")
            h.addWidget(size, 0, Qt.AlignTop)
            card.add(h)
            self.list.addWidget(card)
            self.checks.append((cb, it))
        if not items:
            self.list.addWidget(muted("Scanning..." if self.state.scanning else "No cleanable caches found."))
        self._update()

    def _update(self) -> None:
        sel = [it for cb, it in self.checks if cb.isChecked()]
        self.go.setEnabled(bool(sel))
        self.total.setText(f"{len(sel)} selected - {human_size(sum(i.size for i in sel))}" if sel
                           else "Tick the caches you want to empty.")

    def _clean(self) -> None:
        self.state.clean([it for cb, it in self.checks if cb.isChecked()])


# ------------------------------------------------------------------- settings
class SettingsPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Settings")
        s = state.settings

        target = Card(padding=18, spacing=8)
        t = QLabel("Default target folder")
        t.setObjectName("SectionTitle")
        target.add(t)
        target.add(muted("Moved folders go here, under a path that mirrors where they came from "
                         "(for example D:\\DriveShift\\C\\Users\\you\\.gradle)."))
        row = QHBoxLayout()
        self.target = QLineEdit(s.target_root)
        self.target.editingFinished.connect(self._save)
        row.addWidget(self.target, 1)
        browse = button("Browse...", Glyph.FOLDER)
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        target.add(row)
        self.body.addWidget(target)

        look = Card(padding=18, spacing=8)
        t = QLabel("Appearance")
        t.setObjectName("SectionTitle")
        look.add(t)
        row = QHBoxLayout()
        row.addWidget(QLabel("Theme"))
        self.theme = QComboBox()
        self.theme.addItem("Dark", "dark")
        self.theme.addItem("Light", "light")
        self.theme.setCurrentIndex(0 if s.theme != "light" else 1)
        self.theme.currentIndexChanged.connect(self._theme)
        row.addWidget(self.theme)
        row.addStretch(1)
        look.add(row)
        self.body.addWidget(look)

        copy = Card(padding=18, spacing=8)
        t = QLabel("Copying")
        t.setObjectName("SectionTitle")
        copy.add(t)
        row = QHBoxLayout()
        row.addWidget(QLabel("robocopy threads"))
        self.threads = QSpinBox()
        self.threads.setRange(1, 64)
        self.threads.setValue(s.robocopy_threads)
        self.threads.valueChanged.connect(self._save)
        row.addWidget(self.threads)
        row.addStretch(1)
        copy.add(row)
        self.mtime = QCheckBox("Verify timestamps as well as sizes after copying")
        self.mtime.setChecked(s.check_timestamps)
        self.mtime.toggled.connect(self._save)
        copy.add(self.mtime)
        self.body.addWidget(copy)

        adm = Card(padding=18, spacing=8)
        t = QLabel("Administrator rights")
        t.setObjectName("SectionTitle")
        adm.add(t)
        if is_admin():
            adm.add(Banner("DriveShift is running as administrator.", "ok", Glyph.SHIELD))
        else:
            adm.add(muted("DriveShift runs without administrator rights. When an operation needs them (for "
                          "example a folder in ProgramData), only that operation is started elevated, after "
                          "Windows asks you."))
            el = button("Restart as administrator", Glyph.SHIELD)
            el.clicked.connect(self._elevate)
            row = QHBoxLayout()
            row.addWidget(el)
            row.addStretch(1)
            adm.add(row)
        self.body.addWidget(adm)

        data = Card(padding=18, spacing=8)
        t = QLabel("Data and catalog")
        t.setObjectName("SectionTitle")
        data.add(t)
        data.add(muted(f"Settings and the history log are stored in {data_dir()}. Drop extra catalog files "
                       f"(*.json, same format as the built-in catalog) into {user_catalog_dir()} to add programs."))
        row = QHBoxLayout()
        b1 = button("Open data folder", Glyph.OPEN)
        b1.clicked.connect(lambda: open_in_explorer(data_dir()))
        b2 = button("Open catalog folder", Glyph.FOLDER)
        b2.clicked.connect(self._open_catalog)
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch(1)
        data.add(row)
        self.body.addWidget(data)
        self.body.addStretch(1)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Default target folder", self.target.text())
        if folder:
            self.target.setText(os.path.normpath(folder))
            self._save()

    def _save(self, *_):
        s = self.state.settings
        s.target_root = os.path.normpath(self.target.text().strip()) if self.target.text().strip() else ""
        s.robocopy_threads = self.threads.value()
        s.check_timestamps = self.mtime.isChecked()
        s.save()

    def _theme(self):
        self.state.settings.theme = self.theme.currentData()
        self.state.settings.save()
        self.state.theme_changed.emit(self.state.settings.theme)

    def _open_catalog(self):
        os.makedirs(user_catalog_dir(), exist_ok=True)
        open_in_explorer(user_catalog_dir())

    def _elevate(self):
        from PySide6.QtWidgets import QApplication

        if run_elevated([], show=True):
            QApplication.quit()


# ---------------------------------------------------------------------- about
class AboutPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, APP_NAME, f"Version {__version__}  -  MIT License")
        card = Card(padding=20, spacing=10)
        card.add(QLabel(
            "<p style='line-height:140%'>DriveShift keeps your system drive healthy. It moves big developer and "
            "tool folders to another drive and leaves a <b>directory junction</b> at the original path, so "
            "every program keeps working and writes to the new drive from then on.</p>"
            "<p><b>How a move works</b></p><ol>"
            "<li>Safety checks: free space, protected paths, running programs, open files.</li>"
            "<li>robocopy copies the folder (links inside are kept as links).</li>"
            "<li>The original is renamed (which fails if anything still has it open) and a second pass "
            "copies late changes.</li>"
            "<li>Every file is verified by path, size and timestamp.</li>"
            "<li>The junction is created and tested; only then is the original deleted.</li></ol>"
            "<p>Any failure before the last step rolls everything back. Every move can be undone from the "
            "History or Links page.</p>"))
        self.body.addWidget(card)
        self.body.addStretch(1)
