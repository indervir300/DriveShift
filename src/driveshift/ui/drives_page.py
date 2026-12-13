"""Drives: Windows-style drive tiles and a deep scan shown two ways.

The tiles mirror File Explorer's "This PC" view (drive icon, label, usage bar and
"free of total"). Picking a drive runs a full analysis. Its result can be read as a
folder tree, where every level is sorted by size with a share-of-parent bar, or as a
space map (treemap plus largest files, untouched folders and file types).
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QFileInfo, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFileIconProvider, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QMenu, QMessageBox, QProgressBar, QSizePolicy, QStackedWidget,
                               QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core import analyzer, scanner
from ..core.fsutil import human_size
from ..core.scanner import ScanItem
from ..core.winapi import DriveInfo, list_drives, open_in_explorer, system_drive
from . import theme
from .design import PageHero
from .pages import Page
from .pages2 import SpaceMap
from .state import AppState
from .widgets import Card, ElidedLabel, EmptyState, Segmented, StorageBar, ViewToggle, button, hbox, label

FULL_WARN = 0.90          # Explorer turns the bar red past this share used
NODE_ROLE = Qt.UserRole
SHARE_ROLE = Qt.UserRole + 1
COLS = ["Name", "Size", "Share of parent", "Files", "Folders", "Last changed"]
C_NAME, C_SIZE, C_SHARE, C_FILES, C_FOLDERS, C_CHANGED = range(len(COLS))

_icons = None


def _icon_provider() -> QFileIconProvider:
    global _icons
    if _icons is None:
        _icons = QFileIconProvider()
    return _icons


def drive_title(d: DriveInfo) -> str:
    name = d.label or {"removable": "USB Drive", "network": "Network Drive"}.get(d.type_name, "Local Disk")
    return f"{name} ({d.letter})"


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


# ------------------------------------------------------------------ drive tile
class DriveTile(QFrame):
    """One drive, laid out like File Explorer's "Devices and drives" tiles."""

    clicked = Signal(str)

    def __init__(self, d: DriveInfo, scanned: str = "", selected: bool = False, parent=None):
        super().__init__(parent)
        self.root = d.root
        self.setObjectName("DriveTile")
        self.setProperty("selected", selected)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(f"{drive_title(d)}, {human_size(d.free)} free of {human_size(d.total)}")
        self.setMinimumWidth(260)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 12, 14, 12)
        lay.setSpacing(12)

        pic = QLabel()
        pic.setFixedSize(48, 48)
        pic.setPixmap(_icon_provider().icon(QFileInfo(d.root)).pixmap(QSize(48, 48)))
        pic.setStyleSheet("background: transparent;")
        lay.addWidget(pic, 0, Qt.AlignVCenter)

        col = QVBoxLayout()
        col.setSpacing(5)
        title = ElidedLabel(drive_title(d), "strong", Qt.ElideRight)
        col.addWidget(title)
        pal = theme.current()
        share = d.used / d.total if d.total else 0
        bar = StorageBar(12)
        bar.set_segments([(d.used, pal.danger if share >= FULL_WARN else pal.accent)], d.total or 1)
        col.addWidget(bar)
        col.addWidget(label(f"{human_size(d.free)} free of {human_size(d.total)}", "secondary"))
        meta = [d.filesystem or d.type_name, f"{share:.0%} used"]
        if d.is_system:
            meta.insert(0, "System")
        if scanned:
            meta.append(scanned)
        col.addWidget(ElidedLabel("  ·  ".join(meta), "caption", Qt.ElideRight))
        lay.addLayout(col, 1)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.root)
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.root)
            return
        super().keyPressEvent(e)


class DriveRow(DriveTile):
    """List-view row for a drive, like File Explorer's Details view: one line per drive."""

    def __init__(self, d: DriveInfo, scanned: str = "", selected: bool = False, parent=None):
        QFrame.__init__(self, parent)
        self.root = d.root
        self.setObjectName("DriveTile")
        self.setProperty("selected", selected)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(f"{drive_title(d)}, {human_size(d.free)} free of {human_size(d.total)}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 14, 6)
        lay.setSpacing(12)
        pic = QLabel()
        pic.setFixedSize(24, 24)
        pic.setPixmap(_icon_provider().icon(QFileInfo(d.root)).pixmap(QSize(24, 24)))
        lay.addWidget(pic)
        name = ElidedLabel(drive_title(d), "strong", Qt.ElideRight)
        name.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)   # ElidedLabel defaults to Ignored
        name.setFixedWidth(190)
        lay.addWidget(name)
        pal = theme.current()
        share = d.used / d.total if d.total else 0
        bar = StorageBar(8)
        bar.set_segments([(d.used, pal.danger if share >= FULL_WARN else pal.accent)], d.total or 1)
        lay.addWidget(bar, 1)
        for text, width, role in ((f"{share:.0%} used", 70, "secondary"),
                                  (f"{human_size(d.free)} free", 90, "secondary"),
                                  (human_size(d.total), 80, "size"),
                                  (d.filesystem or d.type_name, 60, "caption"),
                                  (scanned or ("System" if d.is_system else ""), 120, "caption")):
            cell = label(text, role)
            cell.setFixedWidth(width)
            cell.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lay.addWidget(cell)


# ------------------------------------------------------------------ share bar
class ShareDelegate(QStyledItemDelegate):
    """Paints a share-of-parent bar with the percentage beside it."""

    def paint(self, painter: QPainter, option, index):
        super().paint(painter, option, index)
        share = index.data(SHARE_ROLE)
        if share is None:
            return
        pal = theme.current()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(10, 0, -10, 0)
        text_w = 46
        bar = QRectF(r.x(), r.center().y() - 4, max(r.width() - text_w, 10), 8)
        clip = QPainterPath()
        clip.addRoundedRect(bar, 4, 4)
        painter.fillPath(clip, QColor(pal.track))
        fill = QRectF(bar.x(), bar.y(), max(bar.width() * share, 2 if share > 0 else 0), bar.height())
        path = QPainterPath()
        path.addRoundedRect(fill, 4, 4)
        painter.fillPath(path.intersected(clip), QColor(pal.danger if share >= 0.5 else pal.accent))
        painter.setPen(QColor(pal.text2))
        painter.drawText(QRectF(bar.right() + 6, r.y(), text_w - 6, r.height()), Qt.AlignVCenter | Qt.AlignRight,
                         f"{share * 100:.1f}%" if share < 0.995 else "100%")
        painter.restore()


# ------------------------------------------------------------------ page
class DrivesPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Drives", "Every drive at a glance, then a deep scan that shows which folders and "
                                          "files take up the most space.", scroll=False)
        self.selected = ""
        self.refresh_btn = button("Refresh", "refresh", "ghost")
        self.refresh_btn.clicked.connect(self._tiles)
        self.actions.addWidget(self.refresh_btn)
        self.folder_btn = button("Scan a folder…", "folder")
        self.folder_btn.clicked.connect(self._choose_folder)
        self.actions.addWidget(self.folder_btn)

        self.hero = PageHero("drive", compact=True)
        self.body.addWidget(self.hero)
        self.mode = ViewToggle(state.settings, "drives", default="grid")
        self.mode.changed.connect(lambda _m: self._tiles())
        self.body.addLayout(hbox(label("Devices and drives", "section"), None, self.mode))
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(12)
        self.body.addWidget(self.grid_host)

        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)
        # 0: intro
        intro = QWidget()
        il = QVBoxLayout(intro)
        il.addStretch(1)
        self.intro_btn = button("Scan system drive", "play", "primary")
        self.intro_btn.clicked.connect(lambda: self.scan(system_drive() + "\\"))
        il.addWidget(EmptyState("drive", "Pick a drive to scan", "Click a drive above. The deep scan reads every "
                                "folder (about a minute for a typical system drive), never follows links, and "
                                "lists everything largest first.", self.intro_btn))
        il.addStretch(2)
        self.stack.addWidget(intro)
        # 1: progress
        prog = Card((20, 16, 20, 16), 10)
        self.p_title = label("Scanning", "section")
        self.p_cancel = button("Cancel")
        self.p_cancel.clicked.connect(self.state.cancel_analysis)
        prog.add(hbox(self.p_title, None, self.p_cancel))
        self.p_stats = label("", "secondary")
        prog.add(self.p_stats)
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        bar.setAccessibleName("Drive scan in progress")
        prog.add(bar)
        self.p_path = ElidedLabel("", "caption")
        prog.add(self.p_path)
        prog.lay.addStretch(1)
        self.stack.addWidget(prog)
        # 2: results
        res = QWidget()
        rl = QVBoxLayout(res)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        self.r_title = label("", "section")
        self.r_summary = ElidedLabel("", "secondary", Qt.ElideRight)
        self.view = Segmented([("tree", "Folder tree"), ("map", "Space map")])
        self.view.set_value((self.state.settings.extra.get("view_modes") or {}).get("drives-result", "tree"))
        self.view.changed.connect(self._set_view)
        self.expand_btn = button("Expand largest", "chevron-down", "ghost",
                                 tooltip="Open the biggest folder at each level")
        self.expand_btn.clicked.connect(self._expand_largest)
        self.collapse_btn = button("Collapse all", "chevron-right", "ghost")
        self.rescan_btn = button("Rescan", "refresh")
        self.rescan_btn.clicked.connect(lambda: self.scan(self._result_root()))
        rl.addLayout(hbox(self.r_title, 12, self.view, None, self.rescan_btn, spacing=8))
        sub = hbox(spacing=8)
        sub.addWidget(self.r_summary, 1)
        sub.addWidget(self.expand_btn)
        sub.addWidget(self.collapse_btn)
        rl.addLayout(sub)
        self.views = QStackedWidget()
        rl.addWidget(self.views, 1)

        self.tree = QTreeWidget()
        self.tree.setObjectName("SizeTree")
        self.tree.setColumnCount(len(COLS))
        self.tree.setHeaderLabels([c.upper() for c in COLS])
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setItemDelegateForColumn(C_SHARE, ShareDelegate(self.tree))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context)
        self.tree.itemExpanded.connect(self._populate)
        self.tree.itemDoubleClicked.connect(self._double_click)
        self.collapse_btn.clicked.connect(self._collapse)
        h = self.tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(C_NAME, QHeaderView.Stretch)
        for col, width in ((C_SIZE, 96), (C_SHARE, 190), (C_FILES, 90), (C_FOLDERS, 80), (C_CHANGED, 110)):
            h.setSectionResizeMode(col, QHeaderView.Interactive)
            self.tree.setColumnWidth(col, width)
        self.views.addWidget(self.tree)
        self.space = SpaceMap(self)
        self.views.addWidget(self.space)
        self.stack.addWidget(res)
        self._set_view(self.view.value(), save=False)

        self.listen(state.analysis_started, self._started)
        self.listen(state.analysis_progress, self._progress)
        self.listen(state.analysis_done, self._done)
        self.listen(state.analysis_failed, self._failed)
        self._tiles()
        if state.analysis_running:
            self._started()
        elif state.analysis is not None:
            self._show(state.analysis)

    # ----------------------------------------------------------- tiles
    def on_show(self) -> None:
        self._tiles()

    def _scanned_note(self, root: str) -> str:
        a = self.state.drive_analyses.get(os.path.normcase(root))
        if not a:
            return ""
        mins = int((time.time() - a[1]) / 60)
        return "Scanned just now" if mins < 1 else f"Scanned {mins} min ago" if mins < 60 else \
            f"Scanned {mins // 60} h ago"

    def _tiles(self) -> None:
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.hide()          # deleteLater is deferred; keep stale tiles from overlapping new ones
                w.deleteLater()
        drives = list_drives()
        self._hero(drives)
        if not drives:
            self.grid.addWidget(label("No drives were reported by Windows.", "secondary"), 0, 0)
            return
        grid = self.mode.value() == "grid"
        cols = (3 if len(drives) > 4 else min(len(drives), 3) or 1) if grid else 1
        self.grid.setVerticalSpacing(12 if grid else 4)
        for i, d in enumerate(drives):
            tile = (DriveTile if grid else DriveRow)(d, self._scanned_note(d.root), _same(d.root, self.selected))
            tile.clicked.connect(self._tile_clicked)
            self.grid.addWidget(tile, i // cols, i % cols)
        for c in range(3):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)

    def _hero(self, drives) -> None:
        if not drives:
            self.hero.set_text("No drives found", "", "muted")
            self.hero.set_chips([])
            return
        total = sum(d.total for d in drives)
        free = sum(d.free for d in drives)
        fullest = max(drives, key=lambda d: d.used / d.total if d.total else 0)
        share = fullest.used / fullest.total if fullest.total else 0
        sysd = next((d for d in drives if d.is_system), None)
        scans = sorted(self.state.drive_analyses.values(), key=lambda v: v[1])
        self.hero.set_text(f"{human_size(free)} free across {len(drives)} drive{'s' if len(drives) > 1 else ''}",
                           f"{human_size(total)} of storage in total. Click a drive for a deep scan.",
                           "danger" if share > 0.9 else "info")
        self.hero.set_chips([
            ("drive", "System drive free", human_size(sysd.free) if sysd else "—",
             "warn" if sysd and sysd.free < 0.1 * sysd.total else "ok"),
            ("pie-chart", "Fullest", f"{fullest.letter} · {share:.0%} used", "danger" if share > 0.9 else
             "warn" if share > 0.8 else "info"),
            ("clock", "Last deep scan", self._scanned_note(scans[-1][0].root.path) if scans else "Not yet",
             "info" if scans else "muted"),
        ])

    def _tile_clicked(self, root: str) -> None:
        cached = self.state.drive_analyses.get(os.path.normcase(root))
        if cached and not self.state.analysis_running:
            self.selected = root
            self._show(cached[0])
            self._tiles()
            return
        self.scan(root)

    # ----------------------------------------------------------- scanning
    def scan(self, root: str) -> None:
        if not root:
            return
        if self.state.analysis_running:
            running = self.state.analysis_scan.root if self.state.analysis_scan else "another location"
            QMessageBox.information(self, "DriveShift", f"A deep scan of {running} is already running. You can "
                                    "follow or cancel it in the activity panel in the bottom-right corner.")
            return
        self.selected = root
        self.state.start_analysis(root)

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder to scan")
        if folder:
            self.scan(os.path.normpath(folder))

    def _started(self, *_):
        scan = self.state.analysis_scan
        if scan is None:
            return
        self.selected = scan.root
        self.stack.setCurrentIndex(1)
        self._busy(True)
        self._progress()
        self._tiles()

    def _busy(self, on: bool) -> None:
        for b in (self.folder_btn, self.rescan_btn, self.intro_btn):
            b.setEnabled(not on)
        self.grid_host.setEnabled(not on)

    def _progress(self, *_):
        scan = self.state.analysis_scan
        if scan is None:
            return
        self.p_title.setText("Cancelling scan…" if scan.cancelling else f"Scanning {scan.root}")
        self.p_cancel.setEnabled(not scan.cancelling)
        elapsed = time.monotonic() - scan.started_at
        self.p_stats.setText(f"{scan.files:,} files  ·  {human_size(scan.bytes_scanned)}  ·  {elapsed:.0f} s")
        self.p_path.setText(scan.path or "—")

    def _failed(self, msg: str) -> None:
        self._busy(False)
        self.stack.setCurrentIndex(2 if self.tree.topLevelItemCount() else 0)
        if msg != "cancelled":
            QMessageBox.warning(self, "DriveShift", f"Scan failed: {msg}")

    def _done(self, a) -> None:
        self._busy(False)
        if a is getattr(self, "_analysis", None):
            return
        self.selected = a.root.path
        self._show(a)
        self._tiles()

    # ----------------------------------------------------------- results
    def _result_root(self) -> str:
        item = self.tree.topLevelItem(0)
        node = item.data(C_NAME, NODE_ROLE) if item else None
        return node.path if node else self.selected

    def _show(self, a: analyzer.Analysis) -> None:
        self._analysis = a
        self.stack.setCurrentIndex(2)
        root = a.root
        drive = next((d for d in list_drives() if _same(d.root, root.path)), None)
        self.r_title.setText(drive_title(drive) if drive else root.path)
        text = f"{human_size(root.size)} in {a.scanned_files:,} files  ·  {a.seconds:.0f} s"
        if drive:
            text += f"  ·  {human_size(drive.free)} free of {human_size(drive.total)}"
            hidden = drive.used - root.size
            if hidden > 512 * 1024 * 1024:
                text += f"  ·  {human_size(hidden)} not readable (system files, restore points)"
        if a.skipped:
            text += f"  ·  {a.skipped} folders skipped"
        self.r_summary.setText(text)
        self.tree.clear()
        top = self._item(root, None, root.size)
        top.setText(C_NAME, root.path)
        self.tree.addTopLevelItem(top)
        top.setExpanded(True)
        self._expand_largest()
        if self.view.value() == "map":
            self.space.show_analysis(a)

    def _set_view(self, key: str, save: bool = True) -> None:
        tree = key != "map"
        self.views.setCurrentIndex(0 if tree else 1)
        self.expand_btn.setVisible(tree)
        self.collapse_btn.setVisible(tree)
        a = getattr(self, "_analysis", None)
        if not tree and a is not None:
            self.space.show_analysis(a)
        if save:
            modes = dict(self.state.settings.extra.get("view_modes") or {})
            modes["drives-result"] = key
            self.state.settings.extra["view_modes"] = modes
            try:
                self.state.settings.save()
            except OSError:
                pass

    def _item(self, node: analyzer.Node, parent: QTreeWidgetItem | None, parent_size: int) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent) if parent is not None else QTreeWidgetItem()
        item.setData(C_NAME, NODE_ROLE, node)
        pal = theme.current()
        folded = node.name == "Smaller items" and node.folded
        if folded:
            item.setText(C_NAME, f"{node.folded:,} smaller items")
            item.setForeground(C_NAME, QColor(pal.text3))
            font = item.font(C_NAME)
            font.setItalic(True)
            item.setFont(C_NAME, font)
        else:
            item.setText(C_NAME, node.name)
            item.setToolTip(C_NAME, node.path)
            if node.is_dir:
                item.setIcon(C_NAME, _icon_provider().icon(QFileIconProvider.Folder))
            elif node.is_link:
                item.setIcon(C_NAME, _icon_provider().icon(QFileIconProvider.Folder))
                item.setText(C_NAME, f"{node.name}  (link, not followed)")
                item.setForeground(C_NAME, QColor(pal.text3))
            else:
                item.setIcon(C_NAME, _icon_provider().icon(QFileInfo(node.path)))
        item.setText(C_SIZE, human_size(node.size))
        item.setData(C_SHARE, SHARE_ROLE, node.size / parent_size if parent_size else 0.0)
        if node.is_dir and not folded:
            item.setText(C_FILES, f"{node.files:,}")
            item.setText(C_FOLDERS, f"{node.folders:,}")
        if node.newest:
            item.setText(C_CHANGED, time.strftime("%d %b %Y", time.localtime(node.newest)))
        for col in (C_SIZE, C_FILES, C_FOLDERS):
            item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
        if node.error:
            item.setText(C_FILES, "No access")
            item.setForeground(C_FILES, QColor(pal.warning))
        if node.is_dir and node.children:
            item.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
        return item

    def _populate(self, item: QTreeWidgetItem) -> None:
        if item.childCount():
            return
        node = item.data(C_NAME, NODE_ROLE)
        if not node:
            return
        for child in sorted(node.children, key=lambda c: (c.name == "Smaller items", -c.size)):
            self._item(child, item, node.size)
        if not item.childCount():
            item.setChildIndicatorPolicy(QTreeWidgetItem.DontShowIndicatorWhenChildless)

    def _expand_largest(self, levels: int = 4) -> None:
        item = self.tree.topLevelItem(0)
        if item is None:
            return
        last = item
        for _ in range(levels + 1):
            item.setExpanded(True)
            self._populate(item)
            if not item.childCount():
                break
            nxt = item.child(0)
            node = nxt.data(C_NAME, NODE_ROLE)
            parent = item.data(C_NAME, NODE_ROLE)
            last = nxt
            # stop once the biggest child is no longer a meaningful part of its parent
            if not node or not node.is_dir or not node.children or (parent.size and node.size < parent.size * 0.3):
                break
            item = nxt
        self.tree.setCurrentItem(last)
        self.tree.scrollToItem(last)

    def _collapse(self) -> None:
        self.tree.collapseAll()
        top = self.tree.topLevelItem(0)
        if top is not None:
            top.setExpanded(True)

    def _double_click(self, item: QTreeWidgetItem, _col: int) -> None:
        node = item.data(C_NAME, NODE_ROLE)
        if node and not node.is_dir and not node.is_link and node.name != "Smaller items":
            open_in_explorer(os.path.dirname(node.path))

    def _context(self, pos) -> None:
        item = self.tree.itemAt(pos)
        node = item.data(C_NAME, NODE_ROLE) if item else None
        if not node:
            return
        m = QMenu(self)
        where = node.path if node.is_dir else os.path.dirname(node.path)
        m.addAction("Open in File Explorer", lambda: open_in_explorer(where))
        m.addAction("Copy path", lambda: QGuiApplication.clipboard().setText(node.path))
        if node.is_dir and not node.is_link and node.name != "Smaller items":
            m.addSeparator()
            m.addAction("Scan only this folder", lambda: self.scan(node.path))
            if os.path.splitdrive(node.path)[0].upper() == system_drive() and item.parent() is not None:
                m.addAction("Move to another drive…", lambda: self.state.move(
                    ScanItem(node.path, None, scanner.ON_SYSTEM, size=node.size)))
            m.addAction("Add to Large folders", lambda: (self.state.add_custom_path(node.path),
                                                        self.state.start_scan(),
                                                        self.state.navigate.emit("scan")))
        m.exec(self.tree.viewport().mapToGlobal(pos))
