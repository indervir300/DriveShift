"""Design building blocks shared by every page: tinted icon badges, the page hero card with summary chips,
ring and sparkline charts, and clickable stat / action tiles."""

from __future__ import annotations

import re
import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QVBoxLayout, QWidget

from . import theme
from .icons import IconLabel
from .widgets import ElidedLabel, hbox, vbox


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
        width = max(5, self.width() // 12)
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
class FlowLayout(QLayout):
    """Lays widgets out left to right and wraps them onto the next line when the row is full."""

    def __init__(self, parent=None, spacing: int = 8):
        super().__init__(parent)
        self._items: list = []
        self._gap = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._place(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, rect, apply: bool) -> int:
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x > rect.x() and x + hint.width() > rect.right() + 1:
                x, y, line = rect.x(), y + line + self._gap, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._gap
            line = max(line, hint.height())
        return y + line - rect.y()


def chip(icon_name: str, caption: str, value: str, state: str = "muted", tip: str = "") -> QFrame:
    """One figure of a page summary: a rounded pill with an icon, a caption and the value."""
    p = theme.current()
    color = theme.state_color(state) if state != "muted" else p.text2
    box = QFrame()
    box.setObjectName("Pill")
    tinted = state in ("warn", "danger")
    box.setStyleSheet(f"QFrame#Pill {{ background: {_tint(color, 30) if tinted else p.hover}; "
                      f"border: 1px solid {_tint(color, 90) if tinted else p.border}; border-radius: 15px; }}")
    box.setFixedHeight(30)
    lay = QHBoxLayout(box)
    lay.setContentsMargins(10, 0, 12, 0)
    lay.setSpacing(7)
    lay.addWidget(IconLabel(icon_name, color, 14))
    cap = QLabel(caption)
    cap.setProperty("role", "pillcap")
    val = QLabel(value)
    val.setProperty("role", "pillval")
    if tinted:
        val.setStyleSheet(f"color: {color};")
    lay.addWidget(cap)
    lay.addWidget(val)
    box.setToolTip(tip or f"{caption}: {value}")
    return box


class _Pie(QWidget):
    """A small donut for the lead pill: the share in *color* over the track."""

    def __init__(self, size: int = 16):
        super().__init__()
        self.setFixedSize(size, size)
        self.share, self.color = 0.0, theme.current().accent

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(theme.current().track), 3)
        qp.setPen(pen)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        qp.drawEllipse(r)
        if self.share > 0:
            pen.setColor(QColor(self.color))
            pen.setCapStyle(Qt.FlatCap)
            qp.setPen(pen)
            qp.drawArc(r, 90 * 16, -int(self.share * 360 * 16))


class PageHero(QWidget):
    """The summary under a page's title: a row of rounded pills that wraps when it runs out of room.
    The lead pill holds the page's verdict, tinted with its state colour; the detail sits in its tooltip.
    Each figure gets a pill of its own. ``compact`` is accepted for older callers and changes nothing."""

    def __init__(self, icon_name: str, compact: bool = False, ring: bool = False, parent=None):
        super().__init__(parent)
        self.icon_name = icon_name
        self.state = "info"
        self.flow = FlowLayout(self, spacing=8)
        self.lead = QFrame()
        self.lead.setObjectName("LeadPill")
        self.lead.setFixedHeight(30)
        lay = QHBoxLayout(self.lead)
        lay.setContentsMargins(10, 0, 14, 0)
        lay.setSpacing(8)
        self.pie = _Pie() if ring else None
        self.icon = IconLabel(icon_name, theme.current().accent_text, 15)
        lay.addWidget(self.pie or self.icon)
        if self.pie:
            self.icon.hide()
        self.headline = QLabel()
        self.headline.setProperty("role", "pillhead")
        self.headline.setTextFormat(Qt.RichText)
        lay.addWidget(self.headline)
        self.detail = self.lead          # tooltips set on .detail land on the lead pill
        self.flow.addWidget(self.lead)
        self.chips: list[QWidget] = []
        self.set_state("info")

    def set_state(self, state: str, icon_name: str | None = None) -> None:
        self.state = state
        p = theme.current()
        color = theme.state_color(state) if state != "muted" else p.text2
        if not self.pie:
            self.icon.set(icon_name or self.icon_name, color)
        self.lead.setStyleSheet(f"QFrame#LeadPill {{ background: {_tint(color, 34)}; border: 1px solid "
                                f"{_tint(color, 110)}; border-radius: 15px; }}")

    def set_text(self, headline: str, detail: str = "", state: str | None = None) -> None:
        self.headline.setText(headline)
        self._detail(detail)
        if state:
            self.set_state(state)

    def set_message(self, html: str, state: str = "info", icon_name: str | None = None) -> None:
        """Callout-style text: a leading <b>…</b> becomes the headline and the rest the detail."""
        if html.startswith("<b>") and "</b>" in html:
            head, rest = html[3:].split("</b>", 1)
            self.headline.setText(head.strip())
            self._detail(rest)
        else:
            self.headline.setText(html)
            self._detail("")
        self.set_state(state, icon_name)

    # Callout compatibility, so pages can swap a Callout for a hero without other changes
    def set(self, html: str, state: str = "info", icon_name: str | None = None) -> None:
        self.set_message(html, state, icon_name)

    def _detail(self, text: str) -> None:
        plain = " ".join(re.sub(r"<[^>]+>", " ", text or "").replace("&nbsp;", " ").split())
        self.lead.setToolTip(plain)

    def set_ring(self, share: float, text: str, caption: str, color: str) -> None:
        if self.pie:
            self.pie.share, self.pie.color = max(0.0, min(1.0, share)), color
            self.pie.update()

    def set_chips(self, chips: list[tuple]) -> None:
        """chips: (icon, caption, value[, state[, tooltip]])"""
        for w in self.chips:
            self.flow.removeWidget(w)
            w.deleteLater()
        self.chips = [chip(*c) for c in chips]
        for w in self.chips:
            self.flow.addWidget(w)
        self.updateGeometry()
