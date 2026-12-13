"""Design building blocks shared by every page: tinted icon badges, the page hero card with summary chips,
ring and sparkline charts, and clickable stat / action tiles."""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import theme
from .icons import IconLabel
from .widgets import ElidedLabel, clear_layout, hbox, label, vbox


def _tint(color: str, alpha: int) -> str:
    c = QColor(color)
    c.setAlpha(alpha)
    return c.name(QColor.HexArgb)


def badge_icon(icon_name: str, color: str, size: int = 36) -> QFrame:
    """A rounded square tinted with *color*, holding the icon in that colour."""
    box = QFrame()
    box.setFixedSize(size, size)
    box.setStyleSheet(f"background: {_tint(color, 38)}; border-radius: {size // 3}px; border: none;")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(IconLabel(icon_name, color, size // 2), 0, Qt.AlignCenter)
    return box


def greeting() -> str:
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
        width = max(8, self.width() // 12)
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
        big = max(12, self.width() // 5)
        font.setWeight(QFont.DemiBold)
        inner = self.width() - 2 * width - 12      # the hole of the donut
        while True:                                # shrink long figures until they fit the hole
            font.setPixelSize(big)
            if big <= 12 or QFontMetrics(font).horizontalAdvance(self.text) <= inner:
                break
            big -= 1
        qp.setFont(font)
        top = QRectF(0, self.height() / 2 - big * 0.9, self.width(), big * 1.2)
        qp.drawText(top, Qt.AlignCenter, self.text)
        small = max(10, self.width() // 12)
        font.setWeight(QFont.Normal)
        while True:
            font.setPixelSize(small)
            if small <= 8 or QFontMetrics(font).horizontalAdvance(self.caption) <= inner:
                break
            small -= 1
        qp.setFont(font)
        qp.setPen(QColor(p.text2))
        qp.drawText(QRectF(0, self.height() / 2 + big * 0.3, self.width(), small * 1.6), Qt.AlignCenter,
                    self.caption)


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
    head = hbox(badge_icon(icon_name, color, 30), ElidedLabel(caption, "label", Qt.ElideRight), spacing=10)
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
    lay.addWidget(badge_icon(icon_name, theme.current().accent_text, 34))
    lay.addLayout(vbox(ElidedLabel(title, "strong", Qt.ElideRight), ElidedLabel(sub, "caption", Qt.ElideRight),
                       spacing=1), 1)
    tile.setToolTip(f"{title}\n{sub}")
    tile.finish()
    return tile


# ------------------------------------------------------------------ page hero
def chip(icon_name: str, caption: str, value: str, state: str = "muted", tip: str = "") -> QFrame:
    """Small summary box: tinted icon, caption and a value."""
    box = QFrame()
    box.setObjectName("StatChip")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(10, 7, 12, 7)
    lay.setSpacing(9)
    color = theme.state_color(state) if state != "muted" else theme.current().text2
    lay.addWidget(badge_icon(icon_name, color, 26))
    v = ElidedLabel(value, "size", Qt.ElideRight)
    if state in ("warn", "danger"):
        v.setStyleSheet(f"color: {color};")
    lay.addLayout(vbox(ElidedLabel(caption, "caption", Qt.ElideRight), v, spacing=1), 1)
    box.setToolTip(tip or f"{caption}: {value}")
    return box


class PageHero(QFrame):
    """Gradient summary card at the top of a page: an icon badge (or a ring), a one-line verdict with detail,
    and a row of summary chips. The chips sit beside the text when the card is wide enough and wrap below it
    otherwise, so the card stays short. ``compact`` lowers the width needed to keep them beside the text."""

    CHIP_W = 180     # width one chip needs beside the text
    TEXT_W = 300     # width the headline needs beside the chips

    def __init__(self, icon_name: str, compact: bool = False, ring: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("HeroCard")
        self.icon_name = icon_name
        self.compact = compact
        top = QHBoxLayout(self)
        top.setContentsMargins(16, 12, 16, 12)
        top.setSpacing(14)
        self.badge_holder = QHBoxLayout()
        top.addLayout(self.badge_holder)
        self.ring = RingGauge(76) if ring else None
        if self.ring:
            self.badge_holder.addWidget(self.ring)
        self.headline = QLabel()
        self.headline.setProperty("role", "title2")
        self.headline.setTextFormat(Qt.RichText)
        self.headline.setWordWrap(True)
        self.detail = label("", "secondary", wrap=True)
        self.text = vbox(self.headline, self.detail, spacing=2)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(8)
        self.main = QBoxLayout(QBoxLayout.LeftToRight)
        self.main.setSpacing(14)
        self.main.addLayout(self.text, 1)
        self.main.addLayout(self.chips, 2)
        top.addLayout(self.main, 1)
        self.set_state("info")

    def _arrange(self) -> None:
        n = self.chips.count()
        need = (self.TEXT_W - (60 if self.compact else 0)) + n * self.CHIP_W + (96 if self.ring else 60)
        side = n == 0 or self.width() >= need
        direction = QBoxLayout.LeftToRight if side else QBoxLayout.TopToBottom
        if self.main.direction() != direction:
            self.main.setDirection(direction)
            self.main.setSpacing(14 if side else 10)
            self.main.setStretch(0, 1 if side else 0)
            self.main.setStretch(1, 2 if side else 0)
            self.main.setAlignment(self.text, Qt.AlignVCenter if side else Qt.AlignmentFlag(0))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._arrange()

    def set_state(self, state: str, icon_name: str | None = None) -> None:
        if self.ring:
            return
        clear_layout(self.badge_holder)
        color = theme.state_color(state) if state != "muted" else theme.current().text2
        self.badge_holder.addWidget(badge_icon(icon_name or self.icon_name, color, 42), 0, Qt.AlignVCenter)

    def set_text(self, headline: str, detail: str = "", state: str | None = None) -> None:
        self.headline.setText(headline)
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))
        if state:
            self.set_state(state)

    def set_message(self, html: str, state: str = "info", icon_name: str | None = None) -> None:
        """Callout-style text: a leading <b>…</b> becomes the headline and the rest the detail."""
        if html.startswith("<b>") and "</b>" in html:
            head, rest = html[3:].split("</b>", 1)
            self.headline.setText(head.strip())
            self.detail.setText(rest.strip())
        else:
            self.headline.setText(html)
            self.detail.setText("")
        self.detail.setVisible(bool(self.detail.text()))
        self.set_state(state, icon_name)

    # Callout compatibility, so pages can swap a Callout for a hero without other changes
    def set(self, html: str, state: str = "info", icon_name: str | None = None) -> None:
        self.set_message(html, state, icon_name)

    def set_ring(self, share: float, text: str, caption: str, color: str) -> None:
        if self.ring:
            self.ring.set(share, text, caption, color)

    def set_chips(self, chips: list[tuple]) -> None:
        """chips: (icon, caption, value[, state[, tooltip]])"""
        clear_layout(self.chips)
        for c in chips:
            self.chips.addWidget(chip(*c), 1)
        self._arrange()
