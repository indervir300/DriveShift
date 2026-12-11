"""Pages: Games, Space map, System."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QHBoxLayout, QMenu, QMessageBox, QProgressBar,
                               QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from ..core import analyzer, games, insights, scanner
from ..core.catalog import CatalogEntry
from ..core.fsutil import human_size
from ..core.scanner import ScanItem
from ..core.winapi import empty_recycle_bin, is_admin, list_drives, open_in_explorer, open_uri, system_drive
from . import theme
from .icons import IconLabel
from .pages import Page
from .state import AppState
from .treemap import HUES, Treemap
from .widgets import (Callout, Card, CategoryIcon, ElidedLabel, EmptyState, Segmented, Spinner, StatusText, button,
                      clear_layout, divider, hbox, label, vbox)


def _scroll(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setWidget(widget)
    return area


def _list_holder() -> tuple[QWidget, QVBoxLayout]:
    holder = QWidget()
    lay = QVBoxLayout(holder)
    lay.setContentsMargins(0, 4, 4, 4)
    lay.setSpacing(2)
    return holder, lay


def _metric(row: QHBoxLayout, caption: str):
    card = Card((18, 14, 18, 14), 4)
    card.add(label(caption, "label"))
    value = label("—", "value")
    card.add(value)
    sub = label("", "caption")
    card.add(sub)
    row.addWidget(card, 1)
    return value, sub


def _icon_btn(icon_name: str, tip: str, fn) -> QWidget:
    b = button("", icon_name, "ghost", icon_only=True, tooltip=tip)
    b.setFixedSize(26, 26)
    b.clicked.connect(fn)
    return b


def _path_row(caption: str, path: str) -> QVBoxLayout:
    copy = _icon_btn("copy", "Copy path", lambda: QGuiApplication.clipboard().setText(path))
    opn = _icon_btn("external", "Open in File Explorer", lambda: open_in_explorer(path))
    return vbox(label(caption, "label"), hbox(ElidedLabel(path), copy, opn, spacing=2), spacing=3)


def _clean_item(path: str, name: str, note: str, size: int, processes=None, admin=False) -> ScanItem:
    entry = CatalogEntry(id="adhoc-" + os.path.basename(path).lower(), name=name, category="system", paths=[path],
                         processes=list(processes or []), clean_safe=True, clean_note=note, admin=admin, move=False)
    return ScanItem(path, entry, scanner.classify(path)[0], size=size)


# ===================================================================== Games
class GameRow(QFrame):
    clicked = Signal(object)

    def __init__(self, g: games.Game, selected: bool, measured: bool):
        super().__init__()
        self.game = g
        self.setObjectName("Row")
        self.setProperty("selected", selected)
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 16, 9)
        lay.setSpacing(12)
        lay.addWidget(CategoryIcon("game-dev"))
        lay.addLayout(vbox(label(g.name, "strong"), ElidedLabel(f"{g.launcher}  ·  {g.install_path}", "caption"),
                           spacing=2), 1)
        text, st = game_status(g)
        s = StatusText(text, st)
        s.setFixedWidth(130)
        lay.addWidget(s)
        data = label(human_size(g.data_size) if measured and g.data else "—", "secondary")
        data.setFixedWidth(80)
        data.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(data)
        size = label(human_size(g.size or g.reported_size) if (measured or g.reported_size) else "—", "size")
        size.setFixedWidth(80)
        size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(size)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.game)
        super().mousePressEvent(e)


def game_status(g: games.Game) -> tuple[str, str]:
    if g.is_link:
        return f"Moved to {os.path.splitdrive(g.link_target)[0]}", "ok"
    if g.on_system:
        return "On system drive", "info"
    return f"On {g.drive}", "muted"


class GamesPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Games", "Every installed game across launchers, and the data games hide in "
                                         "AppData, Saved Games and launcher folders.", scroll=False)
        self.scan_btn = button("Rescan", "refresh")
        self.scan_btn.clicked.connect(self.start)
        self.actions.addWidget(self.scan_btn)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.m_games = _metric(row, "Installed games")
        self.m_sys = _metric(row, "On the system drive")
        self.m_data = _metric(row, "Hidden game data")
        self.m_clean = _metric(row, "Safe to clean")
        self.body.addLayout(row)
        self.libs = label("", "secondary", wrap=True)
        self.body.addWidget(self.libs)

        split = QHBoxLayout()
        split.setSpacing(16)
        card = Card((6, 6, 6, 6), 0)
        head = QHBoxLayout()
        head.setContentsMargins(56, 6, 22, 8)
        head.setSpacing(12)
        head.addWidget(label("GAME", "th"), 1)
        for text, w in (("LOCATION", 130), ("DATA", 80), ("SIZE", 80)):
            h = label(text, "th")
            h.setFixedWidth(w)
            if text != "LOCATION":
                h.setAlignment(Qt.AlignRight)
            head.addWidget(h)
        card.add(head)
        card.add(divider())
        holder, self.rows = _list_holder()
        card.add(_scroll(holder), 1)
        split.addWidget(card, 1)
        self.inspector = Card((20, 20, 20, 20), 14)
        self.inspector.setFixedWidth(360)
        split.addWidget(self.inspector)
        self.body.addLayout(split, 1)
        self.selected: str | None = None
        self.measured: set[str] = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.rebuild)
        self.listen(state.games_found, self._found)
        self.listen(state.games_measured, self._measured)
        self.listen(state.games_done, self._done)
        self.listen(state.operation_done, self._after_op)
        if state.games is not None and not state.games_running:
            self.measured = {g.key for g in state.games.games}
        self._busy(state.games_running)
        if state.games is None and not state.games_running:
            state.start_games()
            self._busy(True)
        self.rebuild()

    def _after_op(self, _):
        self.start()

    def start(self):
        if self.state.games_running:
            return
        self.measured.clear()
        self.state.start_games()
        self._busy(True)

    def _busy(self, on: bool):
        self.scan_btn.setEnabled(not on)
        self.scan_btn.setText("Scanning..." if on else "Rescan")

    def _found(self, res):
        self.rebuild()

    def _measured(self, g):
        self.measured.add(g.key)
        self._timer.start(150)

    def _done(self, res):
        self.measured = {g.key for g in res.games}
        self._busy(False)
        self.rebuild()

    def rebuild(self):
        res = self.state.games
        clear_layout(self.rows)
        if res is None:
            self.rows.addWidget(EmptyState("search", "Looking for games", "Reading Steam, Epic, GOG, Ubisoft, EA, "
                                           "Battle.net, Riot, Rockstar and Xbox libraries."))
            self.rows.addStretch(1)
            self._inspect(None)
            return
        gl = sorted(res.games, key=lambda g: g.size or g.reported_size, reverse=True)
        for g in gl:
            r = GameRow(g, g.key == self.selected, g.key in self.measured)
            r.clicked.connect(self._select)
            self.rows.addWidget(r)
        if not gl:
            self.rows.addWidget(EmptyState("cat-game-dev", "No games found",
                                           "DriveShift reads the libraries of the common launchers. Games installed "
                                           "by hand can be added on the Folders page."))
        if res.orphans:
            self.rows.addSpacing(10)
            self.rows.addWidget(label("  Data left by games that are no longer installed", "th"))
            for o in sorted(res.orphans, key=lambda o: o.size, reverse=True):
                self.rows.addWidget(self._orphan_row(o))
        self.rows.addStretch(1)
        on_sys = [g for g in gl if g.on_system]
        total = sum(g.size or g.reported_size for g in gl)
        self.m_games[0].setText(str(len(gl)))
        self.m_games[1].setText(f"{human_size(total)} installed")
        self.m_sys[0].setText(human_size(sum(g.size or g.reported_size for g in on_sys)))
        self.m_sys[1].setText(f"{len(on_sys)} game(s)")
        data = sum(g.data_size for g in gl) + sum(o.size for o in res.orphans)
        self.m_data[0].setText(human_size(data))
        self.m_data[1].setText("Saves, shader caches, logs, mods")
        self.m_clean[0].setText(human_size(sum(g.cleanable_size for g in gl)))
        self.m_clean[1].setText("Shader caches, logs, crash reports")
        libs = [f"{l.launcher}: {l.path} ({l.games})" for l in res.libraries]
        launchers = ", ".join(res.launchers) or "none"
        self.libs.setText(f"Launchers found: {launchers}" + ("   ·   Libraries: " + "   ".join(libs) if libs else ""))
        sel = next((g for g in gl if g.key == self.selected), gl[0] if gl else None)
        if sel and not self.selected:
            self.selected = sel.key
            self._mark()
        self._inspect(sel)

    def _orphan_row(self, o: games.GameData) -> QWidget:
        row = QFrame()
        row.setObjectName("Row")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(12, 8, 16, 8)
        lay.setSpacing(12)
        lay.addWidget(CategoryIcon("game-dev"))
        lay.addLayout(vbox(label(o.note or os.path.basename(o.path), "strong"), ElidedLabel(o.path, "caption"),
                           spacing=2), 1)
        lay.addWidget(StatusText("Saves kept" if o.kind == games.SAVES else "Leftover data", "muted"))
        lay.addWidget(label(human_size(o.size), "size"))
        lay.addWidget(_icon_btn("external", "Open in File Explorer", lambda: open_in_explorer(o.path)))
        return row

    def _select(self, g):
        self.selected = g.key
        self._mark()
        self._inspect(g)

    def _mark(self):
        for i in range(self.rows.count()):
            w = self.rows.itemAt(i).widget()
            if isinstance(w, GameRow):
                w.setProperty("selected", w.game.key == self.selected)
                w.style().unpolish(w)
                w.style().polish(w)

    def _inspect(self, g: games.Game | None):
        lay = self.inspector.lay
        clear_layout(lay)
        if g is None:
            lay.addWidget(EmptyState("cat-game-dev", "No game selected", "Select a game to see its install folder "
                                     "and the hidden data it keeps."))
            lay.addStretch(1)
            return
        measured = g.key in self.measured
        lay.addLayout(hbox(CategoryIcon("game-dev", 40), vbox(label(g.name, "section", wrap=True),
                                                              label(g.launcher, "caption"), spacing=2), spacing=12))
        text, st = game_status(g)
        lay.addLayout(hbox(vbox(label("Install size", "label"),
                                label(human_size(g.size or g.reported_size) if measured or g.reported_size else "—",
                                      "value"), spacing=2), None,
                           vbox(label("Location", "label"), StatusText(text, st), spacing=6)))
        lay.addWidget(divider())
        lay.addLayout(_path_row("Install folder", g.install_path))
        lay.addWidget(label("Hidden data", "label"))
        if not g.data:
            lay.addWidget(label("No extra data folders found.", "caption"))
        shown = [d for d in g.data if d.size > 0 or not measured]
        if g.data and not shown:
            lay.addWidget(label("Its data folders are empty.", "caption"))
        for d in sorted(shown, key=lambda d: d.size, reverse=True):
            tag = "Never cleaned" if d.kind in (games.SAVES, games.SETTINGS) else (
                "Safe to clean" if d.clean_safe else "Kept")
            row = hbox(vbox(hbox(label(d.label, "strong"), label(d.note, "caption"), None, spacing=6),
                            ElidedLabel(d.path, "caption"), spacing=1),
                       vbox(label(human_size(d.size) if measured else "—", "size"), label(tag, "caption"), spacing=1),
                       _icon_btn("external", "Open in File Explorer", lambda _=False, p=d.path: open_in_explorer(p)),
                       spacing=8)
            lay.addLayout(row)
        lay.addStretch(1)
        if g.launcher == "Steam" and g.on_system:
            lay.addWidget(Callout("Steam can move games between libraries itself: Settings > Storage. DriveShift's "
                                  "move works too and keeps the path.", "info", "sparkles"))
        if g.on_system:
            b = button("Move to another drive", "move", "primary")
            b.clicked.connect(lambda: self._move(g))
            lay.addWidget(b)
        elif g.is_link:
            b = button("Move back to original drive", "undo")
            b.clicked.connect(lambda: self.state.restore(g.install_path, g.link_target, g.name, g.processes))
            lay.addWidget(b)
        cleanable = [d for d in g.data if d.clean_safe and d.size > 0]
        if cleanable:
            c = button(f"Clean caches and logs ({human_size(sum(d.size for d in cleanable))})", "trash")
            c.clicked.connect(lambda: self.state.clean([
                _clean_item(d.path, f"{g.name}: {d.label}", games.CLEAN_NOTE.get(d.kind, ""), d.size,
                            g.processes if d.kind == games.SHADERS else []) for d in cleanable]))
            lay.addWidget(c)

    def _move(self, g: games.Game):
        entry = CatalogEntry(id="game-" + (g.app_id or os.path.basename(g.install_path).lower()), name=g.name,
                             category="game-dev", paths=[g.install_path], processes=g.processes, risk="medium",
                             tip="Close the game and its launcher first. Updates keep working through the link.")
        self.state.move(ScanItem(g.install_path, entry, scanner.ON_SYSTEM, size=g.size or g.reported_size))


# ================================================================ Space map
class SpacePage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Space map", "See exactly what fills a drive: every folder sized, the largest "
                                             "files, and big folders nobody has touched in months.", scroll=False)
        self.target = QComboBox()
        self.target.setMinimumWidth(200)
        for d in list_drives():
            self.target.addItem(f"{d.letter}  {d.label or 'Local disk'}  ({human_size(d.used)} used)", d.root)
        self.target.addItem("Choose a folder...", "")
        self.target.activated.connect(self._target_chosen)
        self.actions.addWidget(self.target)
        self.go_btn = button("Analyze", "play", "primary")
        self.go_btn.clicked.connect(self.start)
        self.actions.addWidget(self.go_btn)

        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)
        # 0: intro
        intro = QWidget()
        il = QVBoxLayout(intro)
        il.addStretch(1)
        start = button("Analyze system drive", "play", "primary")
        start.clicked.connect(self.start)
        il.addWidget(EmptyState("pie-chart", "Map your drive", "A full pass reads every folder (about a minute for a "
                                "typical system drive) and never follows links, so moved folders aren't counted twice.",
                                start))
        il.addStretch(2)
        self.stack.addWidget(intro)
        # 1: progress
        prog = QWidget()
        pl = QVBoxLayout(prog)
        pl.addStretch(1)
        pc = Card((24, 20, 24, 20), 10)
        pc.setMaximumWidth(620)
        self.p_title = label("Analyzing...", "section")
        pc.add(hbox(Spinner(18), self.p_title, None, spacing=12))
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        pc.add(bar)
        self.p_stats = label("", "secondary")
        pc.add(self.p_stats)
        self.p_path = ElidedLabel("", "caption")
        pc.add(self.p_path)
        cancel = button("Cancel")
        cancel.clicked.connect(self.cancel)
        pc.add(hbox(None, cancel))
        pl.addWidget(pc, 0, Qt.AlignHCenter)
        pl.addStretch(2)
        self.stack.addWidget(prog)
        # 2: results
        res = QWidget()
        rl = QVBoxLayout(res)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(12)
        crumbs_row = QHBoxLayout()
        crumbs_row.setSpacing(4)
        self.back = button("", "arrow-left", "ghost", icon_only=True, tooltip="Up one level")
        self.back.setFixedSize(28, 28)
        self.back.clicked.connect(self.up)
        crumbs_row.addWidget(self.back)
        self.crumbs = QHBoxLayout()
        self.crumbs.setSpacing(0)
        crumbs_row.addLayout(self.crumbs)
        crumbs_row.addSpacing(16)
        self.summary = ElidedLabel("", "secondary")
        self.summary.setMinimumWidth(120)
        crumbs_row.addWidget(self.summary, 1)
        rl.addLayout(crumbs_row)
        split = QHBoxLayout()
        split.setSpacing(16)
        tm_card = Card((10, 10, 10, 10), 0)
        self.tree = Treemap()
        self.tree.drill.connect(self.open_node)
        self.tree.context.connect(self._context)
        tm_card.add(self.tree, 1)
        split.addWidget(tm_card, 1)
        side = Card((16, 14, 16, 14), 10)
        side.setFixedWidth(380)
        self.tabs = Segmented([("files", "Largest files"), ("cold", "Untouched"), ("types", "File types")])
        self.tabs.changed.connect(self._side)
        side.add(self.tabs)
        holder, self.side_rows = _list_holder()
        side.add(_scroll(holder), 1)
        split.addWidget(side)
        rl.addLayout(split, 1)
        self.stack.addWidget(res)

        self.path: list[analyzer.Node] = []
        self._t0 = time.monotonic()
        self.listen(state.analysis_progress, self._progress)
        self.listen(state.analysis_done, self._done)
        self.listen(state.analysis_failed, self._failed)
        if state.analysis_running:
            self.stack.setCurrentIndex(1)
            self.go_btn.setEnabled(False)
        elif state.analysis is not None:
            self._show(state.analysis)

    def _target_chosen(self, idx):
        if not self.target.itemData(idx):
            folder = QFileDialog.getExistingDirectory(self, "Choose a folder to analyze")
            if folder:
                folder = os.path.normpath(folder)
                self.target.insertItem(idx, folder, folder)
                self.target.setCurrentIndex(idx)
            else:
                self.target.setCurrentIndex(0)

    def start(self):
        root = self.target.currentData() or system_drive() + "\\"
        if self.state.analysis_running:
            return
        self.stack.setCurrentIndex(1)
        self.p_title.setText(f"Analyzing {root}")
        self.go_btn.setEnabled(False)
        self._t0 = time.monotonic()
        self.state.start_analysis(root)

    def cancel(self):
        self.state.cancel_analysis()

    def _progress(self, files, total, path):
        self.p_stats.setText(f"{files:,} files  ·  {human_size(total)}  ·  {time.monotonic() - self._t0:.0f} s")
        self.p_path.setText(path)

    def _failed(self, msg):
        self.go_btn.setEnabled(True)
        self.stack.setCurrentIndex(2 if self.state.analysis else 0)
        if msg != "cancelled":
            QMessageBox.warning(self, "DriveShift", f"Analysis failed: {msg}")

    def _done(self, a):
        self.go_btn.setEnabled(True)
        self.state.analysis = a
        self._show(a)

    def _show(self, a: analyzer.Analysis):
        self.path = [a.root]
        self.stack.setCurrentIndex(2)
        root = a.root.path
        text = f"{human_size(a.root.size)} in {a.scanned_files:,} files  ·  {a.seconds:.0f} s"
        drive = next((d for d in list_drives() if os.path.normcase(d.root) == os.path.normcase(root)), None)
        if drive:
            hidden = drive.used - a.root.size
            if hidden > 512 * 1024 * 1024:
                text += f"  ·  {human_size(hidden)} not readable (restore points, system files)"
        if a.skipped:
            text += f"  ·  {a.skipped} folders skipped"
        self.summary.setText(text)
        self._refresh()
        self._side()

    def open_node(self, node):
        cur = self.path[-1]
        chain = []
        n = cur
        target = os.path.normcase(node.path)
        while n is not node:
            nxt = next((c for c in n.children if c.is_dir and (c is node or target.startswith(
                os.path.normcase(c.path) + "\\"))), None)
            if nxt is None:
                break
            chain.append(nxt)
            n = nxt
        if not chain or chain[-1] is not node:
            chain = [node]
        self.path.extend(chain)
        self._refresh()

    def up(self):
        if len(self.path) > 1:
            self.path.pop()
            self._refresh()

    def _jump(self, i):
        self.path = self.path[:i + 1]
        self._refresh()

    def _refresh(self):
        node = self.path[-1]
        self.tree.set_node(node)
        self.back.setEnabled(len(self.path) > 1)
        clear_layout(self.crumbs)
        for i, n in enumerate(self.path):
            if i:
                self.crumbs.addWidget(IconLabel("chevron-right", theme.current().text3, 14))
            name = n.name if i else n.path
            b = button(name, variant="link" if i < len(self.path) - 1 else "ghost")
            b.clicked.connect(lambda _=False, i=i: self._jump(i))
            self.crumbs.addWidget(b)
        self.crumbs.addWidget(label(f"  {human_size(node.size)}", "secondary"))

    def _context(self, node, pos):
        if node.name == "Smaller items":
            return
        m = QMenu(self)
        m.addAction("Open in File Explorer", lambda: open_in_explorer(node.path if node.is_dir else
                                                                       os.path.dirname(node.path)))
        m.addAction("Copy path", lambda: QGuiApplication.clipboard().setText(node.path))
        if node.is_dir and not node.is_link:
            m.addSeparator()
            if node.children:
                m.addAction("Open in map", lambda: self.open_node(node))
            if os.path.splitdrive(node.path)[0].upper() == system_drive():
                m.addAction("Move to another drive...", lambda: self.state.move(
                    ScanItem(node.path, None, scanner.ON_SYSTEM, size=node.size)))
            m.addAction("Add to Folders list", lambda: self._add(node.path))
        m.exec(pos)

    def _add(self, path):
        self.state.add_custom_path(path)
        self.state.start_scan()
        self.state.navigate.emit("scan")

    def _side(self, *_):
        a = self.state.analysis
        clear_layout(self.side_rows)
        if not a:
            return
        tab = self.tabs.value()
        if tab == "files":
            for f in a.files[:80]:
                self.side_rows.addWidget(self._file_row(os.path.basename(f.path), f.path, f.size,
                                                        time.strftime("%d %b %Y", time.localtime(f.mtime)),
                                                        os.path.dirname(f.path)))
        elif tab == "cold":
            self.side_rows.addWidget(label(f"Folders over 512 MB with no file changed in {analyzer.COLD_DAYS} days. "
                                           "Good candidates to move or archive.", "caption", wrap=True))
            if not a.cold:
                self.side_rows.addWidget(label("Nothing found.", "secondary"))
            for n in a.cold[:60]:
                age = int((time.time() - n.newest) / 86400)
                self.side_rows.addWidget(self._file_row(n.name, n.path, n.size, f"untouched {age} days", n.path,
                                                        node=n))
        else:
            total = sum(v[0] for v in a.types.values()) or 1
            for i, (g, (b, n)) in enumerate(sorted(a.types.items(), key=lambda kv: kv[1][0], reverse=True)):
                bar = QFrame()
                bar.setFixedHeight(4)
                w = max(2, int(320 * b / total))
                color = HUES[i % len(HUES)]
                bar.setStyleSheet(f"background: {color}; border-radius: 2px; max-width: {w}px; min-width: {w}px;")
                self.side_rows.addLayout(vbox(hbox(label(g, "strong"), None, label(human_size(b), "size")),
                                              hbox(bar, None), label(f"{n:,} files  ·  {b * 100 / total:.1f}%",
                                                                     "caption"), spacing=4, margins=(4, 6, 4, 6)))
        self.side_rows.addStretch(1)

    def _file_row(self, name, path, size, meta, open_path, node=None) -> QWidget:
        row = QFrame()
        row.setObjectName("Row")
        row.setToolTip(path)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(8)
        lay.addLayout(vbox(ElidedLabel(name, "strong", Qt.ElideMiddle), ElidedLabel(path, "caption"),
                           label(meta, "caption"), spacing=1), 1)
        lay.addWidget(label(human_size(size), "size"), 0, Qt.AlignTop)
        lay.addWidget(_icon_btn("external", "Show in File Explorer", lambda: open_in_explorer(open_path)), 0,
                      Qt.AlignTop)
        if node is not None and os.path.splitdrive(path)[0].upper() == system_drive():
            lay.addWidget(_icon_btn("move", "Move to another drive", lambda: self.state.move(
                ScanItem(path, None, scanner.ON_SYSTEM, size=size))), 0, Qt.AlignTop)
        return row


# =================================================================== System
SAFETY = {"safe": ("Safe to clean", "ok"), "caution": ("Use with care", "warn"), "info": ("Managed by Windows",
                                                                                         "muted")}


class SystemPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "System", "Space Windows keeps out of sight, and heavy app data no catalog knows "
                                          "about. Each item explains what it is before anything is changed.")
        self.refresh_btn = button("Refresh", "refresh")
        self.refresh_btn.clicked.connect(self.start)
        self.actions.addWidget(self.refresh_btn)
        self.summary = Callout("Measuring hidden system space...", "info", "eye-off")
        self.body.addWidget(self.summary)
        self.body.addWidget(label("Hidden system space", "section"))
        self.card = Card((0, 4, 0, 4), 0)
        self.body.addWidget(self.card)
        self.body.addWidget(label("Heavy app data not in the catalog", "section"))
        self.body.addWidget(label("Folders over 500 MB in AppData, LocalLow, ProgramData and your profile's hidden "
                                  "dot-folders that DriveShift has no entry for. Check what owns one before moving it.",
                                  "secondary", wrap=True))
        self.hidden_card = Card((0, 4, 0, 4), 0)
        self.body.addWidget(self.hidden_card)
        self.body.addStretch(1)
        self.show_empty = False
        self.listen(state.insights_done, self._got_insights)
        self.listen(state.hidden_done, self._got_hidden)
        self.listen(state.operation_done, self._after_op)
        if state.insights is None:
            self.start()
        else:
            self._render()

    def _after_op(self, _):
        self.start()

    def start(self):
        self.refresh_btn.setEnabled(False)
        self.state.start_insights()
        if self.state.hidden is None:
            clear_layout(self.hidden_card.lay)
            self.hidden_card.add(hbox(Spinner(16), label("Measuring AppData and ProgramData...", "secondary"), None,
                                      margins=(20, 14, 20, 14), spacing=12))

    def _got_insights(self, items):
        self.refresh_btn.setEnabled(True)
        self._render()

    def _got_hidden(self, items):
        self._render_hidden()

    def _render(self):
        items = self.state.insights or []
        lay = self.card.lay
        clear_layout(lay)
        shown = [i for i in items if i.size or i.size is None]
        empty = [i for i in items if i not in shown]
        for n, ins in enumerate(shown):
            if n:
                lay.addWidget(divider())
            lay.addWidget(self._row(ins))
        if empty:
            lay.addWidget(divider())
            more = button(("Hide" if self.show_empty else "Show") + f" {len(empty)} item(s) with nothing to reclaim",
                          variant="link")
            more.clicked.connect(self._toggle_empty)
            lay.addLayout(hbox(more, None, margins=(20, 8, 20, 8)))
            if self.show_empty:
                for ins in empty:
                    lay.addWidget(divider())
                    lay.addWidget(self._row(ins))
        total = sum(i.size or 0 for i in items if i.action in (insights.CLEAN, insights.RECYCLE, insights.COMMAND))
        unread = sum(1 for i in items if i.size is None and i.unreadable)
        text = f"<b>{human_size(total)}</b> found in places Windows normally hides."
        if unread and not is_admin():
            text += f" {unread} location(s) can only be measured as administrator (Settings > Restart as administrator)."
        self.summary.set(text, "info", "eye-off")
        self._render_hidden()

    def _toggle_empty(self):
        self.show_empty = not self.show_empty
        self._render()

    def _row(self, ins: insights.Insight) -> QWidget:
        p = theme.current()
        row = QFrame()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(20, 14, 20, 14)
        lay.setSpacing(14)
        lay.addWidget(IconLabel(ins.icon, p.text2, 18), 0, Qt.AlignTop)
        text = vbox(label(ins.title, "strong"), label(ins.description, "caption", wrap=True), spacing=3)
        lay.addLayout(text, 1)
        tag, st = SAFETY.get(ins.safety, ("", "muted"))
        if ins.action == insights.INFO:
            tag, st = "Keep", "muted"
        s = StatusText(tag, st)
        s.setFixedWidth(150)
        lay.addWidget(s, 0, Qt.AlignVCenter)
        size = label(human_size(ins.size) if ins.size is not None else ("Admin only" if ins.unreadable else "—"),
                     "size" if ins.size is not None else "caption")
        size.setFixedWidth(90)
        size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(size)
        holder = QWidget()
        holder.setFixedWidth(210)
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addStretch(1)
        if ins.action != insights.INFO and ins.action_label:
            b = button(ins.action_label, "shield" if ins.admin and not is_admin() and ins.action != insights.OPEN
                       else None)
            b.clicked.connect(lambda: self._act(ins))
            if ins.action in (insights.CLEAN, insights.RECYCLE) and not ins.size:
                b.setEnabled(ins.size is None and ins.action == insights.CLEAN)
            hl.addWidget(b)
        lay.addWidget(holder)
        return row

    def _act(self, ins: insights.Insight):
        if ins.action == insights.OPEN:
            try:
                if ins.uri.startswith("control.exe"):
                    os.system("start \"\" " + ins.uri)
                else:
                    open_uri(ins.uri)
            except OSError as exc:
                QMessageBox.warning(self, "DriveShift", str(exc))
        elif ins.action == insights.RECYCLE:
            if QMessageBox.question(self, "Empty Recycle Bin", ins.confirm) == QMessageBox.Yes:
                empty_recycle_bin()
                self.state.operation_done.emit({"status": "ok", "message": f"Emptied the Recycle Bin "
                                                f"({human_size(ins.size or 0)})", "bytes": ins.size or 0})
        elif ins.action == insights.COMMAND:
            if QMessageBox.question(self, ins.title, ins.confirm + "\n\nWindows will ask for administrator "
                                    "permission.") == QMessageBox.Yes:
                if insights.run_command(ins) is None:
                    QMessageBox.information(self, "DriveShift", "Cancelled: administrator permission was not given.")
                else:
                    QTimer.singleShot(4000, self.state.start_insights)
        elif ins.action == insights.CLEAN:
            items = [_clean_item(p, ins.title, ins.clean_note, 0, admin=ins.admin) for p in ins.paths
                     if os.path.isdir(p)]
            if items and ins.size:
                items[0].size = ins.size
            self.state.clean(items)

    def _render_hidden(self):
        lay = self.hidden_card.lay
        items = self.state.hidden
        if items is None:
            return
        clear_layout(lay)
        if not items:
            lay.addWidget(label("Nothing over 500 MB outside the catalog.", "secondary"))
            lay.itemAt(0).widget().setContentsMargins(20, 14, 20, 14)
            return
        for n, d in enumerate(items[:25]):
            if n:
                lay.addWidget(divider())
            row = QFrame()
            row.setObjectName("Row")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(20, 10, 20, 10)
            rl.setSpacing(12)
            rl.addWidget(IconLabel("folder", theme.current().text2, 18))
            rl.addLayout(vbox(label(os.path.basename(d.path), "strong"),
                              ElidedLabel(f"{d.where}  ·  {d.path}", "caption"), spacing=2), 1)
            rl.addWidget(label(f"{d.files:,} files", "caption"))
            sz = label(human_size(d.size), "size")
            sz.setFixedWidth(80)
            sz.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            rl.addWidget(sz)
            rl.addWidget(_icon_btn("external", "Open in File Explorer", lambda _=False, p=d.path: open_in_explorer(p)))
            mv = button("Move")
            mv.clicked.connect(lambda _=False, d=d: self.state.move(ScanItem(d.path, None, scanner.ON_SYSTEM,
                                                                              size=d.size)))
            mv.setEnabled(os.path.splitdrive(d.path)[0].upper() == system_drive())
            rl.addWidget(mv)
            lay.addWidget(row)
