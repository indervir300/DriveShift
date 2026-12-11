"""Reusable widgets: cards, chips, usage bars, glyph labels and banners."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import theme
from .theme import ICON_FONT


def glyph_font(size: float = 12) -> QFont:
    f = QFont()
    f.setFamilies([s.strip() for s in ICON_FONT.split(",")])
    f.setPointSizeF(size)
    return f


class GlyphLabel(QLabel):
    def __init__(self, glyph: str, size: float = 12, color: str | None = None, parent=None):
        super().__init__(glyph, parent)
        self.setFont(glyph_font(size))
        self.setObjectName("Glyph")
        if color:
            self.set_color(color)
        self.setAlignment(Qt.AlignCenter)

    def set_color(self, color: str) -> None:
        self.setStyleSheet(f"color: {color}; font-family: {ICON_FONT};")


def button(text: str, glyph: str | None = None, *, primary: bool = False, danger: bool = False,
           flat: bool = False, tooltip: str = "") -> QPushButton:
    b = QPushButton(f"{text}" if not glyph else f"  {text}")
    if glyph:
        from PySide6.QtGui import QIcon, QPixmap

        b.setIcon(QIcon(glyph_pixmap(glyph, 14, theme.current().accent_text if (primary or danger)
                                     else theme.current().text)))
        b.setIconSize(QSize(14, 14))
        b.setProperty("glyph", glyph)
    if primary:
        b.setProperty("primary", True)
    if danger:
        b.setProperty("danger", True)
    if flat:
        b.setProperty("flat", True)
    if tooltip:
        b.setToolTip(tooltip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def refresh_button_icon(b: QPushButton) -> None:
    from PySide6.QtGui import QIcon

    glyph = b.property("glyph")
    if glyph:
        colored = b.property("primary") or b.property("danger")
        b.setIcon(QIcon(glyph_pixmap(glyph, 14, theme.current().accent_text if colored else theme.current().text)))


def glyph_pixmap(glyph: str, size: int, color: str):
    from PySide6.QtGui import QPixmap

    ratio = 2
    pm = QPixmap(size * ratio, size * ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QColor(color))
    f = glyph_font(size * 0.75 * ratio)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, glyph)
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


class Card(QFrame):
    clicked = Signal()

    def __init__(self, parent=None, padding: int = 16, spacing: int = 10, shadow: bool = False):
        super().__init__(parent)
        self.setObjectName("Card")
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(padding, padding, padding, padding)
        self.layout_.setSpacing(spacing)
        if shadow:
            eff = QGraphicsDropShadowEffect(self)
            eff.setBlurRadius(24)
            eff.setOffset(0, 4)
            eff.setColor(QColor(0, 0, 0, 60))
            self.setGraphicsEffect(eff)

    def add(self, w):
        if isinstance(w, QWidget):
            self.layout_.addWidget(w)
        else:
            self.layout_.addLayout(w)
        return w


class Chip(QLabel):
    def __init__(self, text: str, color: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("Chip")
        self.set(text, color)

    def set(self, text: str, color: str) -> None:
        self.setText(text)
        c = QColor(color)
        self.setStyleSheet(
            f"color: {color}; background: rgba({c.red()},{c.green()},{c.blue()},38);"
            f"border: 1px solid rgba({c.red()},{c.green()},{c.blue()},90);")


class UsageBar(QWidget):
    """Rounded bar showing used space; turns amber/red as the drive fills."""

    def __init__(self, parent=None, height: int = 10):
        super().__init__(parent)
        self.ratio = 0.0
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_ratio(self, ratio: float) -> None:
        self.ratio = max(0.0, min(1.0, ratio))
        self.update()

    def paintEvent(self, _):
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        rad = r.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.track))
        painter.drawRoundedRect(r, rad, rad)
        if self.ratio > 0:
            color = p.success if self.ratio < 0.75 else p.warning if self.ratio < 0.9 else p.danger
            fill = QRectF(r.x(), r.y(), max(r.height(), r.width() * self.ratio), r.height())
            path = QPainterPath()
            path.addRoundedRect(fill, rad, rad)
            painter.setBrush(QColor(color))
            painter.drawPath(path)


class Avatar(QWidget):
    """Coloured rounded square with initials, used as an item icon."""

    def __init__(self, text: str, color: str, size: int = 38, parent=None):
        super().__init__(parent)
        self.text = text
        self.color = color
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        c = QColor(self.color)
        bg = QColor(c.red(), c.green(), c.blue(), 46)
        painter.setPen(Qt.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)
        painter.setPen(c)
        f = QFont()
        f.setPointSizeF(10.5)
        f.setBold(True)
        painter.setFont(f)
        painter.drawText(self.rect(), Qt.AlignCenter, self.text)


def initials(name: str) -> str:
    words = [w for w in name.replace("/", " ").replace("-", " ").split() if w[:1].isalnum()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


class Banner(QFrame):
    def __init__(self, text: str, kind: str = "info", glyph: str | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("Banner")
        self.setProperty("kind", kind)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)
        p = theme.current()
        color = {"warn": p.warning, "danger": p.danger, "ok": p.success}.get(kind, p.accent)
        g = glyph or {"warn": theme.Glyph.WARNING, "danger": theme.Glyph.WARNING,
                      "ok": theme.Glyph.CHECK}.get(kind, theme.Glyph.INFO)
        self.icon = GlyphLabel(g, 14, color)
        self.icon.setFixedWidth(22)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.RichText)
        self.label.setOpenExternalLinks(True)
        lay.addWidget(self.label, 1)

    def set_text(self, text: str) -> None:
        self.label.setText(text)


class ElidedLabel(QLabel):
    """Single-line label that elides in the middle (good for long paths)."""

    def __init__(self, text: str = "", parent=None, mode=Qt.ElideMiddle):
        super().__init__(parent)
        self._full = text
        self._mode = mode
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(40)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt naming
        self._full = text
        self.setToolTip(text)
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full, self._mode, max(10, self.width())))


def page_header(title: str, subtitle: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("PageTitle")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setObjectName("PageSubtitle")
        s.setWordWrap(True)
        lay.addWidget(s)
    return w


def muted(text: str, wrap: bool = True) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("Muted")
    lab.setWordWrap(wrap)
    return lab


def hline() -> QFrame:
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background: {theme.current().border};")
    return f
