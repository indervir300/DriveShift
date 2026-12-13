"""Design building blocks shared by every page: tinted icon badges, the page hero card with summary chips,
ring and sparkline charts, and clickable stat / action tiles."""

from __future__ import annotations

import re
import time

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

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
def chip(icon_name: str, caption: str, value: str, state: str = "muted", tip: str = "") -> QFrame:
    """One figure of a page summary: a structured cell with icon + caption above a bold value."""
    p = theme.current()
    color = theme.state_color(state) if state != "muted" else p.text2
    box = QFrame()
    box.setObjectName("SummaryMetric")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(14, 9, 14, 10)
    lay.setSpacing(3)
    head = QHBoxLayout()
    head.setContentsMargins(0, 0, 0, 0)
    head.setSpacing(6)
    head.addWidget(IconLabel(icon_name, color, 13), 0, Qt.AlignVCenter)
    cap = ElidedLabel(caption, "metriccap", Qt.ElideRight)
    head.addWidget(cap, 1)
    lay.addLayout(head)
    val = ElidedLabel(value, "metricval", Qt.ElideRight)
    if state in ("warn", "danger"):
        val.setStyleSheet(f"color: {color};")
    lay.addWidget(val)
    box.setToolTip(tip or f"{caption}: {value}")
    return box


class _Pie(QWidget):
    """A compact donut ring for the summary banner: the share in *color* over the track."""

    def __init__(self, size: int = 32):
        super().__init__()
        self.setFixedSize(size, size)
        self.share, self.color = 0.0, theme.current().accent

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(theme.current().track), 3.5)
        pen.setCapStyle(Qt.RoundCap)
        qp.setPen(pen)
        r = QRectF(3, 3, self.width() - 6, self.height() - 6)
        qp.drawEllipse(r)
        if self.share > 0:
            pen.setColor(QColor(self.color))
            qp.setPen(pen)
            qp.drawArc(r, 90 * 16, -int(self.share * 360 * 16))


class PageHero(QFrame):
    """Unified summary card under a page's title: a status banner with a tinted icon badge and
    optional detail line above a hairline-divided row of key metrics."""

    MIN_COL_W = 148

    def __init__(self, icon_name: str, compact: bool = False, ring: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("PageSummary")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.icon_name = icon_name
        self.state = "info"
        self._cols = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- top status banner
        self.banner = QFrame()
        self.banner.setObjectName("SummaryBanner")
        self.banner.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        blay = QHBoxLayout(self.banner)
        blay.setContentsMargins(14, 11, 16, 11)
        blay.setSpacing(12)

        self.pie = _Pie(32) if ring else None
        self.badge = QFrame()
        self.badge.setFixedSize(32, 32)
        badge_lay = QHBoxLayout(self.badge)
        badge_lay.setContentsMargins(0, 0, 0, 0)
        self.icon = IconLabel(icon_name, theme.current().accent_text, 16)
        badge_lay.addWidget(self.icon, 0, Qt.AlignCenter)
        if self.pie:
            blay.addWidget(self.pie, 0, Qt.AlignVCenter)
            self.badge.hide()
        else:
            blay.addWidget(self.badge, 0, Qt.AlignVCenter)

        self.headline = QLabel()
        self.headline.setProperty("role", "herohead")
        self.headline.setTextFormat(Qt.RichText)
        self.headline.setWordWrap(True)
        self.detail = ElidedLabel("", "caption", Qt.ElideRight)
        self.detail.hide()
        text_col = vbox(self.headline, self.detail, spacing=2)
        blay.addLayout(text_col, 1)
        root.addWidget(self.banner)

        # ---- hairline divider + metrics strip
        self.sep = QFrame()
        self.sep.setObjectName("Divider")
        self.sep.hide()
        root.addWidget(self.sep)

        self.metrics_box = QWidget()
        self.metrics_grid = QGridLayout(self.metrics_box)
        self.metrics_grid.setContentsMargins(0, 0, 0, 0)
        self.metrics_grid.setSpacing(0)
        self.metrics_box.hide()
        root.addWidget(self.metrics_box)

        self.chips: list[QWidget] = []
        self.set_state("info")

    def _apply_banner_style(self) -> None:
        p = theme.current()
        color = theme.state_color(self.state) if self.state != "muted" else p.text2
        has_chips = bool(self.chips)
        bottom_r = "0px" if has_chips else "9px"
        wash = theme.rgba(color, 0.11 if p.name == "dark" else 0.08)
        self.banner.setStyleSheet(
            f"QFrame#SummaryBanner {{ border: none; "
            f"border-top-left-radius: 9px; border-top-right-radius: 9px; "
            f"border-bottom-left-radius: {bottom_r}; border-bottom-right-radius: {bottom_r}; "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            f"stop:0 {wash}, stop:0.45 transparent, stop:1 transparent); }}"
        )

    def set_state(self, state: str, icon_name: str | None = None) -> None:
        self.state = state
        p = theme.current()
        color = theme.state_color(state) if state != "muted" else p.text2
        if not self.pie:
            self.icon.set(icon_name or self.icon_name, color)
            self.badge.setStyleSheet(f"background: {_tint(color, 36)}; border-radius: 8px; border: none;")
        self._apply_banner_style()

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
        self.detail.setText(plain)
        self.detail.setToolTip(plain)
        self.detail.setVisible(bool(plain))

    def set_ring(self, share: float, text: str, caption: str, color: str) -> None:
        if self.pie:
            self.pie.share, self.pie.color = max(0.0, min(1.0, share)), color
            self.pie.setToolTip(f"{text} {caption}".strip())
            self.pie.update()

    def _target_cols(self) -> int:
        n = len(self.chips)
        if n == 0:
            return 0
        avail = self.width() if self.width() > 200 else 900
        if n <= 3 or avail >= n * self.MIN_COL_W:
            return n
        return max(2, (n + 1) // 2)

    def _layout_chips(self, force: bool = False) -> None:
        n = len(self.chips)
        has = n > 0
        self.sep.setVisible(has)
        self.metrics_box.setVisible(has)
        self._apply_banner_style()
        if not has:
            self._cols = 0
            return
        cols = self._target_cols()
        if not force and cols == self._cols:
            return
        self._cols = cols
        while self.metrics_grid.count():
            self.metrics_grid.takeAt(0)
        for c in range(max(n, 6)):
            self.metrics_grid.setColumnStretch(c, 1 if c < cols else 0)
        border = theme.current().border
        for idx, w in enumerate(self.chips):
            r, c = divmod(idx, cols)
            rules = []
            if c > 0:
                rules.append(f"border-left: 1px solid {border};")
            if r > 0:
                rules.append(f"border-top: 1px solid {border};")
            w.setStyleSheet(f"QFrame#SummaryMetric {{ {' '.join(rules)} }}")
            self.metrics_grid.addWidget(w, r, c)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.chips:
            self._layout_chips()

    def set_chips(self, chips: list[tuple]) -> None:
        """chips: (icon, caption, value[, state[, tooltip]])"""
        while self.metrics_grid.count():
            self.metrics_grid.takeAt(0)
        for w in self.chips:
            w.setParent(None)
            w.deleteLater()
        self.chips = [chip(*c) for c in chips]
        self._layout_chips(force=True)
        self.updateGeometry()
