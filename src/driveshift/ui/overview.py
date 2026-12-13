"""Overview: the system drive at a glance, how much space can be freed and where, the state of every other area
(security, firewall, health, privacy, moved folders), quick actions, growth between scans and recent activity.

Everything here is read from AppState; the page never starts a slow scan by itself except through a quick action.
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from ..core import firewall, history, insights, scanner, snapshots, watchdog
from ..core.fsutil import human_size
from ..core.scanner import ScanItem
from ..core.winapi import list_drives, system_drive
from . import theme
from .icons import IconLabel
from .pages import Page, other_used_color
from .state import AppState
from .widgets import (Card, CategoryIcon, ElidedLabel, MiniRing, StorageBar, TileGrid, button, clear_layout, divider, hbox,
                      label, vbox)


def _tint(color: str, alpha: int) -> str:
    c = QColor(color)
    c.setAlpha(alpha)
    return c.name(QColor.HexArgb)


def _badge_icon(icon_name: str, color: str, size: int = 36) -> QFrame:
    """A rounded square tinted with *color*, holding the icon in that colour."""
    box = QFrame()
    box.setFixedSize(size, size)
    box.setStyleSheet(f"background: {_tint(color, 38)}; border-radius: {size // 3}px; border: none;")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(IconLabel(icon_name, color, size // 2), 0, Qt.AlignCenter)
    return box


def _greeting() -> str:
    hour = time.localtime().tm_hour
    part = "Good morning" if 5 <= hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    return f"{part}  ·  {time.strftime('%A %d %B').replace(' 0', ' ')}"


# ------------------------------------------------------------------ painted widgets
class RingGauge(QWidget):
    """Donut showing a share, with the figure and a caption in the middle."""

    def __init__(self, size: int = 148, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.value = 0.0
        self.text = "—"
        self.caption = ""
        self.color = theme.current().accent

    def set(self, value: float, text: str, caption: str, color: str) -> None:
        self.value, self.text, self.caption, self.color = max(0.0, min(1.0, value)), text, caption, color
        self.update()

    def paintEvent(self, _):
        p = theme.current()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        width = 12
        rect = QRectF(width / 2 + 2, width / 2 + 2, self.width() - width - 4, self.height() - width - 4)
        pen = QPen(QColor(p.track), width)
        pen.setCapStyle(Qt.RoundCap)
        qp.setPen(pen)
        qp.drawArc(rect, 0, 360 * 16)
        if self.value > 0:
            pen.setColor(QColor(self.color))
            qp.setPen(pen)
            qp.drawArc(rect, 90 * 16, -int(self.value * 360 * 16))
        qp.setPen(QColor(p.text))
        font = QFont(self.font())
        font.setPixelSize(30)
        font.setWeight(QFont.DemiBold)
        qp.setFont(font)
        top = QRectF(0, self.height() / 2 - 26, self.width(), 36)
        qp.drawText(top, Qt.AlignCenter, self.text)
        font.setPixelSize(12)
        font.setWeight(QFont.Normal)
        qp.setFont(font)
        qp.setPen(QColor(p.text2))
        qp.drawText(QRectF(0, self.height() / 2 + 10, self.width(), 18), Qt.AlignCenter, self.caption)


class Sparkline(QWidget):
    """Small area chart of free space over time."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(180, 64)
        self.points: list[tuple[float, int]] = []

    def set_points(self, points: list[tuple[float, int]]) -> None:
        self.points = points[-60:]
        self.update()

    def paintEvent(self, _):
        p = theme.current()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if len(self.points) < 2:
            qp.setPen(QColor(p.text3))
            qp.drawText(QRectF(0, 0, w, h), Qt.AlignCenter | Qt.TextWordWrap,
                        "The trend appears after a few saved scans.")
            return
        t0, t1 = self.points[0][0], self.points[-1][0]
        values = [v for _, v in self.points]
        lo, hi = min(values), max(values)
        span = (hi - lo) or max(hi * 0.02, 1)
        lo -= span * 0.15
        hi += span * 0.15
        pts = [QPointF(4 + (t - t0) / max(t1 - t0, 1) * (w - 8), 4 + (1 - (v - lo) / (hi - lo)) * (h - 8))
               for t, v in self.points]
        line = QPainterPath(pts[0])
        for pt in pts[1:]:
            line.lineTo(pt)
        area = QPainterPath(line)
        area.lineTo(pts[-1].x(), h)
        area.lineTo(pts[0].x(), h)
        area.closeSubpath()
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, QColor(_tint(p.accent, 90)))
        grad.setColorAt(1, QColor(_tint(p.accent, 0)))
        qp.fillPath(area, grad)
        pen = QPen(QColor(p.accent), 2)
        pen.setJoinStyle(Qt.RoundJoin)
        qp.setPen(pen)
        qp.drawPath(line)
        qp.setBrush(QColor(p.accent))
        qp.drawEllipse(pts[-1], 3.5, 3.5)


# ------------------------------------------------------------------ clickable tiles
class _Clickable(QFrame):
    clicked = Signal()

    def __init__(self, name: str = "Tile"):
        super().__init__()
        self.setObjectName(name)
        self.setCursor(Qt.PointingHandCursor)

    def finish(self):
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


def stat_tile(icon_name: str, caption: str, value: str, sub: str, state: str = "muted") -> _Clickable:
    tile = _Clickable()
    tile.setFixedHeight(118)
    lay = QVBoxLayout(tile)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(4)
    color = theme.state_color(state) if state != "muted" else theme.current().text2
    head = hbox(_badge_icon(icon_name, color, 30), ElidedLabel(caption, "label", Qt.ElideRight), spacing=10)
    head.setStretch(1, 1)
    lay.addLayout(head)
    lay.addStretch(1)
    v = ElidedLabel(value, "metric", Qt.ElideRight)
    if state in ("warn", "danger"):
        v.setStyleSheet(f"color: {theme.state_color(state)};")
    lay.addWidget(v)
    lay.addWidget(ElidedLabel(sub, "caption", Qt.ElideRight))
    tile.setToolTip(f"{caption}: {value}\n{sub}")
    tile.finish()
    return tile


def action_tile(icon_name: str, title: str, sub: str) -> _Clickable:
    tile = _Clickable()
    tile.setFixedHeight(64)
    lay = QHBoxLayout(tile)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(10)
    lay.addWidget(_badge_icon(icon_name, theme.current().accent_text, 34))
    lay.addLayout(vbox(ElidedLabel(title, "strong", Qt.ElideRight), ElidedLabel(sub, "caption", Qt.ElideRight),
                       spacing=1), 1)
    tile.setToolTip(f"{title}\n{sub}")
    tile.finish()
    return tile


OP_TEXT = {"move": ("Moved", "move"), "restore": ("Moved back", "undo"), "repair": ("Repaired", "wrench"),
           "clean": ("Cleaned", "trash"), "unlink": ("Unlinked", "unlink"), "recycle": ("Emptied", "trash")}


# ------------------------------------------------------------------ page
class DashboardPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Overview", "Your PC at a glance: storage, safety, and what you can free up.")
        hint = label("Ctrl+K  to jump anywhere", "caption")
        self.actions.addWidget(hint, 0, Qt.AlignVCenter)
        rescan = button("Rescan", "refresh")
        rescan.clicked.connect(state.start_scan)
        self.actions.addWidget(rescan)

        # ---- hero: system drive
        hero = Card((24, 20, 24, 20), 14)
        hero.setObjectName("HeroCard")
        self.greeting = label("", "caption")
        hero.add(self.greeting)
        top = QHBoxLayout()
        top.setSpacing(28)
        self.ring = RingGauge()
        top.addWidget(self.ring, 0, Qt.AlignVCenter)
        mid = QVBoxLayout()
        mid.setSpacing(8)
        self.sys_title = label("", "title2")
        self.sys_free = label("", "secondary")
        self.sys_trend = label("", "caption")
        mid.addWidget(self.sys_title)
        mid.addWidget(self.sys_free)
        self.sys_bar = StorageBar(10)
        mid.addWidget(self.sys_bar)
        self.legend = QHBoxLayout()
        self.legend.setSpacing(18)
        mid.addLayout(self.legend)
        mid.addWidget(self.sys_trend)
        top.addLayout(mid, 1)
        spark_box = QVBoxLayout()
        spark_box.setSpacing(4)
        spark_box.addWidget(label("Free space trend", "label"))
        self.spark = Sparkline()
        self.spark.setFixedWidth(240)
        spark_box.addWidget(self.spark, 1)
        self.spark_caption = label("", "caption")
        spark_box.addWidget(self.spark_caption)
        top.addLayout(spark_box)
        hero.add(top)
        hero.add(divider())
        self.reco = label("", wrap=True, rich=True)
        review = button("Review folders", "arrow-right", "primary")
        review.clicked.connect(lambda: state.navigate.emit("scan"))
        reco_row = hbox(spacing=16)
        reco_row.addWidget(self.reco, 1)
        reco_row.addWidget(review, 0, Qt.AlignVCenter)
        hero.add(reco_row)
        self.body.addWidget(hero)

        # ---- at a glance
        self.body.addWidget(label("At a glance", "section"))
        self.glance = TileGrid(160, 12, even=(6, 3, 2))
        self.body.addWidget(self.glance)

        # ---- two columns
        cols = QHBoxLayout()
        cols.setSpacing(20)
        left = QVBoxLayout()
        left.setSpacing(20)
        right = QVBoxLayout()
        right.setSpacing(20)
        cols.addLayout(left, 3)
        cols.addLayout(right, 2)
        self.body.addLayout(cols)

        # space you can free
        self.free_card = Card((20, 16, 20, 12), 10)
        self.free_title = label("Space you can free", "section")
        self.free_total = label("", "metric")
        self.free_card.add(hbox(self.free_title, None, self.free_total))
        self.free_card.add(label("Everything DriveShift found that can be moved or rebuilt. Nothing happens until "
                                 "you review it.", "caption", wrap=True))
        self.free_rows = QVBoxLayout()
        self.free_rows.setSpacing(2)
        self.free_card.add(self.free_rows)
        left.addWidget(self.free_card)

        # largest folders
        self.top_card = Card((0, 16, 0, 8), 0)
        view_all = button("View all", variant="link")
        view_all.clicked.connect(lambda: state.navigate.emit("scan"))
        self.top_card.add(hbox(label("Largest folders on the system drive", "section"), None, view_all,
                               margins=(20, 0, 20, 10)))
        self.top_list = QVBoxLayout()
        self.top_list.setSpacing(0)
        self.top_card.add(self.top_list)
        left.addWidget(self.top_card)

        # growth
        growth = Card((20, 16, 20, 16), 12)
        growth.add(label("What filled my drive?", "section"))
        self.growth_from = QComboBox()
        self.growth_to = QComboBox()
        for combo, name in ((self.growth_from, "Earlier scan"), (self.growth_to, "Later scan")):
            combo.setMinimumWidth(180)
            combo.setEnabled(False)
            combo.setAccessibleName(name)
        growth.add(hbox(vbox(label("Earlier scan", "label"), self.growth_from),
                        vbox(label("Later scan", "label"), self.growth_to), None, spacing=12))
        self.growth_rows = QVBoxLayout()
        self.growth_rows.setSpacing(8)
        growth.add(self.growth_rows)
        left.addWidget(growth)
        left.addStretch(1)
        self._growth_dates = ()
        self.growth_from.currentIndexChanged.connect(self._show_growth)
        self.growth_to.currentIndexChanged.connect(self._show_growth)

        # quick actions
        qa = Card((16, 16, 16, 16), 10)
        qa.add(label("Quick actions", "section"))
        grid = TileGrid(150, 8)
        tiles = []
        for icon_name, title, sub, fn in (
            ("pie-chart", "Deep scan", f"Map drive {system_drive()}", self._deep_scan),
            ("trash", "Clean caches", "Rebuildable files", lambda: state.navigate.emit("clean")),
            ("radar", "Security scan", "Startup, network, sensors", self._security_scan),
            ("activity", "Health check", "Drives, memory, crashes", lambda: self._open_story_panel("health")),
            ("shield", "Firewall", "Block a program", lambda: state.navigate.emit("watchdog")),
            ("fingerprint", "Privacy", "Clear activity traces", lambda: state.navigate.emit("privacy")),
        ):
            t = action_tile(icon_name, title, sub)
            t.clicked.connect(fn)
            tiles.append(t)
        grid.set_tiles(tiles)
        qa.add(grid)
        right.addWidget(qa)

        # drives
        self.drive_card = Card((20, 16, 20, 16), 14)
        all_drives = button("Open", variant="link")
        all_drives.clicked.connect(lambda: state.navigate.emit("drives"))
        self.drive_card.add(hbox(label("Drives", "section"), None, all_drives))
        self.drive_list = QVBoxLayout()
        self.drive_list.setSpacing(14)
        self.drive_card.add(self.drive_list)
        right.addWidget(self.drive_card)

        # recent activity
        self.recent_card = Card((0, 16, 0, 8), 0)
        all_history = button("History", variant="link")
        all_history.clicked.connect(lambda: state.navigate.emit("history"))
        self.recent_card.add(hbox(label("Recent activity", "section"), None, all_history, margins=(20, 0, 20, 8)))
        self.recent_list = QVBoxLayout()
        self.recent_list.setSpacing(0)
        self.recent_card.add(self.recent_list)
        right.addWidget(self.recent_card)
        right.addStretch(1)
        self.body.addStretch(1)

        for sig, slot in ((state.items_changed, self.refresh), (state.scan_finished, self._refresh_growth),
                          (state.operation_done, self._after_op), (state.watchdog_done, self._refresh_glance),
                          (state.tool_changed, self._tool_changed), (state.insights_done, self._refresh_free),
                          (state.games_done, self._refresh_free), (state.privacy_done, self._refresh_glance)):
            self.listen(sig, slot)
        self.refresh()
        self._refresh_growth()

    # ----------------------------------------------------------- navigation helpers
    def _open_story_panel(self, page: str) -> None:
        self.state.navigate.emit(page)
        if page == "health":
            self.state.tools_requested.emit("health")

    def _deep_scan(self) -> None:
        self.state.navigate.emit("drives")
        if not self.state.analysis_running:
            self.state.start_analysis(system_drive() + "\\")

    def _security_scan(self) -> None:
        self.state.navigate.emit("watchdog")
        if not self.state.watchdog_running:
            self.state.start_watchdog()

    def on_show(self) -> None:
        self.greeting.setText(_greeting())
        self._refresh_recent()

    def _after_op(self, _):
        self.refresh()

    def _tool_changed(self, key: str) -> None:
        if key in ("health", "firewall", "firewall-change"):
            self._refresh_glance()

    # ----------------------------------------------------------- refresh
    def refresh(self, *_) -> None:
        self.greeting.setText(_greeting())
        self._refresh_hero()
        self._refresh_glance()
        self._refresh_free()
        self._refresh_top()
        self._refresh_drives()
        self._refresh_recent()

    def _refresh_hero(self) -> None:
        p = theme.current()
        t = self.state.totals()
        sysd = next((d for d in list_drives() if d.is_system), None)
        clear_layout(self.legend)
        if not sysd:
            self.sys_title.setText("System drive")
            return
        used = sysd.used / sysd.total if sysd.total else 0
        color = p.danger if used > 0.9 else p.warning if used > 0.8 else p.accent
        self.ring.set(used, f"{used:.0%}", "used", color)
        self.sys_title.setText(f"System drive  {sysd.letter}  ·  {sysd.label or 'Local disk'}")
        self.sys_free.setText(f"{human_size(sysd.free)} free of {human_size(sysd.total)}")
        movable = min(t["movable"], sysd.used)
        other = max(sysd.used - movable, 0)
        self.sys_bar.set_segments([(other, other_used_color()), (movable, p.accent)], sysd.total)
        for text, c in ((f"Other files  {human_size(other)}", other_used_color()),
                        (f"Movable  {human_size(movable)}", p.accent), (f"Free  {human_size(sysd.free)}", p.track)):
            self.legend.addLayout(self._legend_item(text, c))
        self.legend.addStretch(1)
        trend = ""
        base = self.state.baseline
        if base and sysd.letter in base.get("free", {}):
            delta = sysd.free - base["free"][sysd.letter]
            if abs(delta) >= 256 * 1024 * 1024:
                hours = (time.time() - base.get("t", time.time())) / 3600
                since = f"{hours:.0f} hours" if hours < 48 else f"{hours / 24:.0f} days"
                trend = (f"{'▲' if delta > 0 else '▼'} {human_size(abs(delta))} "
                         f"{'more' if delta > 0 else 'less'} free space than {since} ago")
        self.sys_trend.setText(trend or "Free space is steady.")
        points = snapshots.free_trend(self.state.snaps, sysd.letter)
        self.spark.set_points(points)
        if len(points) >= 2:
            days = (points[-1][0] - points[0][0]) / 86400
            self.spark_caption.setText(f"{len(points)} scans over {days:.0f} days" if days >= 1 else
                                       f"{len(points)} scans today")
        else:
            self.spark_caption.setText("")
        if t["movable"] > 0:
            gain = t["movable"] / max(sysd.free, 1) * 100
            self.reco.setText(f"Moving the folders DriveShift found would free <b>{human_size(t['movable'])}</b> on "
                              f"{sysd.letter}" + (f", <b>{gain:.0f}%</b> more free space." if gain >= 1 else "."))
        else:
            self.reco.setText("Looking for movable folders..." if self.state.scanning
                              else "Nothing left to move. Your system drive is in good shape.")

    @staticmethod
    def _legend_item(text: str, color: str) -> QHBoxLayout:
        sw = QFrame()
        sw.setFixedSize(10, 10)
        sw.setStyleSheet(f"background: {color}; border-radius: 3px;")
        return hbox(sw, label(text, "secondary"), spacing=8)

    def _reclaimable(self) -> list[tuple[str, str, str, int, str, str]]:
        """(icon, title, description, size, page, button) for every kind of space that can be freed."""
        t = self.state.totals()
        rows = [("move", "Move large folders", f"{t['movable_count']} folder(s) can live on another drive",
                 t["movable"], "scan", "Review")]
        rows.append(("trash", "Rebuildable caches", "Programs download or rebuild these by themselves",
                     t["cleanable"], "clean", "Clean up"))
        ins = self.state.insights
        if ins is not None:
            hidden = [i for i in ins if i.action in (insights.CLEAN, insights.RECYCLE, insights.COMMAND) and i.size]
            rows.append(("eye-off", "Hidden Windows space", f"{len(hidden)} place(s): Recycle Bin, updates, dumps…",
                         sum(i.size for i in hidden), "system", "Review"))
        games = self.state.games
        if games is not None:
            data = [d for g in games.games for d in g.data if d.clean_safe]
            rows.append(("cat-game-dev", "Game caches", f"Shader caches and downloads of {len(games.games)} game(s)",
                         sum(d.size for d in data), "games", "Review"))
        return rows

    def _refresh_free(self, *_) -> None:
        p = theme.current()
        clear_layout(self.free_rows)
        rows = [r for r in self._reclaimable() if r[3] >= 1024 * 1024]
        total = sum(r[3] for r in rows)
        self.free_total.setText(f"Up to {human_size(total)}" if total else "")
        if not rows:
            self.free_rows.addWidget(label("Measuring..." if self.state.scanning else
                                           "Nothing to free right now. Nice and tidy.", "secondary"))
            return
        hues = [p.accent, p.success, p.warning, "#a78bfa"]
        for i, (ic, title, desc, size, page, cta) in enumerate(sorted(rows, key=lambda r: -r[3])):
            row = QFrame()
            row.setObjectName("Row")
            lay = QHBoxLayout(row)
            lay.setContentsMargins(4, 8, 4, 8)
            lay.setSpacing(14)
            color = hues[i % len(hues)]
            ring = MiniRing(46)
            ring.setToolTip(f"{size / total:.0%} of the space you can free")
            ring.set_share(size / total, color)
            lay.addWidget(ring)
            lay.addLayout(vbox(hbox(IconLabel(ic, color, 15), label(title, "strong"), None, spacing=8),
                               ElidedLabel(desc, "caption", Qt.ElideRight), spacing=3), 1)
            lay.addWidget(label(human_size(size), "size"), 0, Qt.AlignVCenter)
            go = button(cta, "arrow-right", "ghost")
            go.setFixedWidth(104)
            go.clicked.connect(lambda _=False, pg=page: self.state.navigate.emit(pg))
            lay.addWidget(go, 0, Qt.AlignVCenter)
            self.free_rows.addWidget(row)

    def _refresh_glance(self, *_) -> None:
        st = self.state
        tiles = []

        def add(icon_name, caption, value, sub, state, page):
            tile = stat_tile(icon_name, caption, value, sub, state)
            tile.clicked.connect(lambda: self._open_story_panel(page))
            tiles.append(tile)

        t = st.totals()
        reclaim = sum(r[3] for r in self._reclaimable() if r[3] >= 1024 * 1024)
        add("sparkles", "Can be freed", human_size(reclaim) if reclaim else "—",
            "Moves, caches and hidden space", "info" if reclaim else "muted", "scan")
        r = st.watchdog
        if r is not None:
            c = r.counts()
            danger, warn = c[watchdog.DANGER], c[watchdog.WARN]
            add("radar", "Security", f"{danger} alert(s)" if danger else "All clear",
                f"{warn} item(s) worth a look" if warn else "Nothing unusual found",
                "danger" if danger else "warn" if warn else "ok", "watchdog")
        else:
            add("radar", "Security", "Scanning…" if st.watchdog_running else "Not scanned",
                "Camera, startup, network", "muted", "watchdog")
        fw = st.tool_results.get("firewall")
        if isinstance(fw, firewall.FirewallState) and fw.available:
            off = [x.name for x in fw.profiles if not x.enabled]
            blocked = len(fw.blocks)
            add("shield-check" if not off else "alert", "Firewall", "On" if not off else f"Off on {len(off)}",
                (f"{blocked} program(s) blocked" if blocked else "On for every network") if not off
                else ", ".join(off) + " network", "ok" if not off else "danger", "watchdog")
        else:
            add("shield", "Firewall", "—", "Reading status…" if st.tool_running("firewall") else "Not read yet",
                "muted", "watchdog")
        data = st.tool_results.get("health")
        if isinstance(data, dict):
            disks = data.get("disks") or []
            disks = [disks] if isinstance(disks, dict) else disks
            bad = [d for d in disks if isinstance(d, dict) and str(d.get("health")) not in ("Healthy", "")]
            memory = data.get("memory") or {}
            share = memory["used"] / memory["limit"] if memory.get("limit") else None
            sub = f"Memory {share:.0%} in use" if share is not None else "Memory not reported"
            add("activity", "PC health", f"{len(bad)} drive issue(s)" if bad else "Healthy", sub,
                "danger" if bad else "warn" if share and share > 0.9 else "ok", "health")
        else:
            add("activity", "PC health", "Checking…" if st.tool_running("health") else "Not checked",
                "Drives, memory, battery, crashes", "muted", "health")
        if st.privacy is not None:
            traces = st.privacy[0]
            records = sum(x.count for x in traces)
            add("fingerprint", "Privacy", f"{records:,} traces" if records else "Clean",
                f"in {sum(1 for x in traces if x.count)} place(s)", "info" if records else "ok", "privacy")
        else:
            add("fingerprint", "Privacy", "—", "Reading traces…", "muted", "privacy")
        add("link", "Moved folders", human_size(t["moved"]) if t["moved"] else "None yet",
            f"{t['broken']} broken link(s)" if t["broken"] else f"{t['moved_count']} folder(s), links healthy",
            "danger" if t["broken"] else "ok" if t["moved_count"] else "muted", "links")
        self.glance.set_tiles(tiles)

    def _refresh_top(self) -> None:
        clear_layout(self.top_list)
        top = [i for i in self.state.sorted_items() if i.status == scanner.ON_SYSTEM and i.size > 0][:5]
        if not top:
            self.top_list.addWidget(label("Measuring folders..." if self.state.scanning else "No large folders found.",
                                          "secondary"))
            return
        sysd = next((d for d in list_drives() if d.is_system), None)
        used = sysd.used if sysd else sum(i.size for i in top)
        for i, it in enumerate(top):
            if i:
                self.top_list.addWidget(divider())
            self.top_list.addWidget(self._top_row(it, used))

    def _top_row(self, it: ScanItem, used: int) -> QWidget:
        row = QFrame()
        row.setObjectName("Row")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(20, 10, 20, 10)
        lay.setSpacing(12)
        lay.addWidget(CategoryIcon(it.entry.category if it.entry else ""))
        lay.addLayout(vbox(label(it.name, "strong"), ElidedLabel(it.path, "caption"), spacing=2), 1)
        ring = MiniRing(40)
        ring.setToolTip(f"{it.size / max(used, 1):.1%} of the used space on the system drive")
        ring.set_share(it.size / max(used, 1), theme.current().accent)
        lay.addWidget(ring)
        size = label(human_size(it.size), "size")
        size.setMinimumWidth(64)
        size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(size)
        if not it.entry or it.entry.move:
            mv = button("Move")
            mv.setFixedWidth(72)
            mv.clicked.connect(lambda _=False, i=it: self.state.move(i))
            lay.addWidget(mv)
        else:
            spacer = QWidget()
            spacer.setFixedWidth(72)
            spacer.setToolTip("This folder should not be moved; it can be cleaned instead")
            lay.addWidget(spacer)
        return row

    def _refresh_drives(self) -> None:
        p = theme.current()
        clear_layout(self.drive_list)
        for d in list_drives():
            ratio = d.used / d.total if d.total else 0
            color = p.danger if ratio > 0.9 else p.warning if ratio > 0.8 else p.accent if d.is_system \
                else other_used_color()
            ring = MiniRing(48)
            ring.setToolTip(f"{ratio:.0%} used")
            ring.set_share(ratio, color)
            name = label(f"{d.letter}  {d.label or d.type_name.title()}", "strong")
            self.drive_list.addLayout(hbox(ring, vbox(name, label(f"{human_size(d.free)} free of "
                                                                  f"{human_size(d.total)}", "caption"), spacing=2),
                                           None, spacing=14))

    def _refresh_recent(self) -> None:
        clear_layout(self.recent_list)
        try:
            entries = [e for e in history.load() if e.op in OP_TEXT][-5:][::-1]
        except OSError:
            entries = []
        if not entries:
            self.recent_list.addWidget(label("Nothing yet. Moves and clean-ups show up here.", "secondary",
                                             wrap=True))
            self.recent_list.itemAt(0).widget().setContentsMargins(20, 4, 20, 8)
            return
        for e in entries:
            verb, ic = OP_TEXT[e.op]
            ok = e.status == "ok"
            row = QFrame()
            row.setObjectName("Row")
            lay = QHBoxLayout(row)
            lay.setContentsMargins(20, 8, 20, 8)
            lay.setSpacing(10)
            lay.addWidget(_badge_icon(ic, theme.state_color("ok" if ok else "danger"), 28))
            name = os.path.basename(e.source.rstrip("\\/")) or e.source
            lay.addLayout(vbox(ElidedLabel(f"{verb} {name}", "strong", Qt.ElideRight),
                               ElidedLabel(e.when + (f"  ·  {human_size(e.bytes)}" if e.bytes else "") +
                                           ("" if ok else f"  ·  {e.status}"), "caption", Qt.ElideRight),
                               spacing=1), 1)
            self.recent_list.addWidget(row)

    # ----------------------------------------------------------- growth
    def _refresh_growth(self, *_) -> None:
        dates = tuple(s["t"] for s in self.state.snaps)
        if dates != self._growth_dates:
            for combo, default in ((self.growth_from, len(dates) - 2), (self.growth_to, len(dates) - 1)):
                previous = combo.currentData()
                combo.blockSignals(True)
                combo.clear()
                for stamp in dates:
                    combo.addItem(time.strftime("%d %b %Y, %H:%M", time.localtime(stamp)), stamp)
                index = combo.findData(previous) if previous in dates else -1
                if combo is self.growth_to and self._growth_dates and previous == self._growth_dates[-1]:
                    index = -1
                combo.setCurrentIndex(index if index >= 0 else max(0, default))
                combo.setEnabled(len(dates) >= 2)
                combo.blockSignals(False)
            self._growth_dates = dates
        self._show_growth()
        self._refresh_hero()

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
        growing = sorted(((k, d) for k, d in changes.items() if d > 0), key=lambda row: -row[1])
        if not growing:
            self.growth_rows.addWidget(label("No folder measured in both scans grew by at least 1 MB.",
                                             "secondary", wrap=True))
            return
        count = len(growing)
        self.growth_rows.addWidget(label(f"{count:,} growing {'folder' if count == 1 else 'folders'} measured in "
                                         "both scans", "caption"))
        for key, delta in growing[:8]:
            it = self.state.items.get(key)
            path = it.path if it else key
            details = vbox(ElidedLabel(it.name if it else os.path.basename(path) or path, "strong", Qt.ElideRight),
                           ElidedLabel(path, "caption"), spacing=2)
            open_btn = button("View" if it else "Analyze", "arrow-right", "ghost")
            open_btn.clicked.connect(lambda _checked=False, p=path: self._open_growth_folder(p))
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addLayout(details, 1)
            grew = label(f"▲ {human_size(delta)}", "size")
            grew.setStyleSheet(f"color: {theme.current().warning};")
            row.addWidget(grew)
            row.addWidget(open_btn)
            self.growth_rows.addLayout(row)
        if len(growing) > 8:
            self.growth_rows.addWidget(label("Showing the 8 folders that grew most.", "caption"))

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
