"""Reusable widgets built on the design tokens in theme.py."""

from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from . import theme
from .icons import IconLabel, icon


# ------------------------------------------------------------------ basics
def label(text: str = "", role: str | None = None, wrap: bool = False, rich: bool = False) -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    lab.setTextFormat(Qt.RichText if rich else Qt.PlainText)
    if rich:
        lab.setOpenExternalLinks(True)
    return lab


def set_role(w: QWidget, role: str) -> None:
    w.setProperty("role", role)
    w.style().unpolish(w)
    w.style().polish(w)


def button(text: str = "", icon_name: str | None = None, variant: str = "secondary", *, tooltip: str = "",
           icon_only: bool = False) -> QPushButton:
    # Qt puts icon and text almost together; a thin leading space gives a 6 px gap.
    b = QPushButton("" if icon_only else (f" {text}" if icon_name and text else text))
    if variant != "secondary":
        b.setProperty("variant", variant)
    if icon_only:
        b.setProperty("iconOnly", True)
        b.setToolTip(tooltip or text)
    elif tooltip:
        b.setToolTip(tooltip)
    if icon_name:
        set_button_icon(b, icon_name)
    b.setCursor(Qt.PointingHandCursor)
    return b


def set_button_icon(b: QPushButton, icon_name: str) -> None:
    p = theme.current()
    variant = b.property("variant") or "secondary"
    color = {"primary": p.on_accent, "danger": "#ffffff", "ghost": p.text2, "link": p.accent_text}.get(variant, p.text)
    b.setIcon(icon(icon_name, color, disabled=p.text3))
    b.setIconSize(QSize(16, 16))


class Card(QFrame):
    def __init__(self, padding: int | tuple = 16, spacing: int = 12, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.lay = QVBoxLayout(self)
        if isinstance(padding, int):
            padding = (padding,) * 4
        self.lay.setContentsMargins(*padding)
        self.lay.setSpacing(spacing)

    def add(self, item, stretch: int = 0):
        if isinstance(item, QWidget):
            self.lay.addWidget(item, stretch)
        else:
            self.lay.addLayout(item, stretch)
        return item


def divider() -> QFrame:
    f = QFrame()
    f.setObjectName("Divider")
    return f


def hbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        if it is None:
            lay.addStretch(1)
        elif isinstance(it, int):
            lay.addSpacing(it)
        elif isinstance(it, QWidget):
            lay.addWidget(it)
        else:
            lay.addLayout(it)
    return lay


def vbox(*items, spacing: int = 4, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        if it is None:
            lay.addStretch(1)
        elif isinstance(it, QWidget):
            lay.addWidget(it)
        else:
            lay.addLayout(it)
    return lay


def clear_layout(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        if item.widget():
            item.widget().hide()      # deleteLater is deferred; hide now so stale widgets never overlap new ones
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


# ------------------------------------------------------------------ status
class Dot(QWidget):
    def __init__(self, color: str, size: int = 8, parent=None):
        super().__init__(parent)
        self.color = color
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.color))
        p.drawEllipse(self.rect())


class StatusText(QWidget):
    """A coloured dot followed by text, e.g. '● Moved to D:'."""

    def __init__(self, text: str, state: str = "muted", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.dot = Dot(theme.state_color(state), 7)
        lay.addWidget(self.dot, 0, Qt.AlignVCenter)
        self.text = label(text, "secondary")
        lay.addWidget(self.text)
        lay.addStretch(1)


class StorageBar(QWidget):
    """Segmented bar: [(value, colour), ...] out of *total*; the rest is track."""

    def __init__(self, height: int = 8, parent=None):
        super().__init__(parent)
        self.segments: list[tuple[float, str]] = []
        self.total = 1.0
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_segments(self, segments: list[tuple[float, str]], total: float) -> None:
        self.segments = [(max(0.0, v), c) for v, c in segments]
        self.total = max(total, 1.0)
        self.update()

    def paintEvent(self, _):
        pal = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        rad = r.height() / 2
        clip = QPainterPath()
        clip.addRoundedRect(r, rad, rad)
        p.setClipPath(clip)
        p.fillRect(r, QColor(pal.track))
        x = r.x()
        gap = 2.0
        for i, (value, color) in enumerate(self.segments):
            w = r.width() * value / self.total
            if w <= 0.5:
                continue
            seg = QRectF(x, r.y(), max(w - (gap if i < len(self.segments) - 1 else 0), 1.0), r.height())
            p.fillRect(seg, QColor(color))
            x += w


class MiniRing(QWidget):
    """Small donut chart for one share (0..1), with the percentage in the middle. Used instead of a linear bar
    wherever a row or tile shows "how much of the whole" something is."""

    def __init__(self, size: int = 44, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.share = 0.0
        self.color = theme.current().accent
        self.text = ""

    def set_share(self, share: float, color: str | None = None, text: str | None = None) -> None:
        self.share = max(0.0, min(1.0, share))
        if color:
            self.color = color
        pct = self.share * 100
        self.text = text if text is not None else ("<1%" if 0 < pct < 1 else f"{pct:.0f}%")
        self.setToolTip(self.toolTip() or f"{pct:.1f}%")
        self.update()

    def paintEvent(self, _):
        p = theme.current()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        size = min(self.width(), self.height())
        thick = max(3.0, size / 9)
        rect = QRectF(thick / 2 + 1, thick / 2 + 1, size - thick - 2, size - thick - 2)
        pen = QPen(QColor(p.track), thick)
        qp.setPen(pen)
        qp.drawEllipse(rect)
        if self.share > 0:
            pen.setColor(QColor(self.color))
            pen.setCapStyle(Qt.RoundCap)
            qp.setPen(pen)
            qp.drawArc(rect, 90 * 16, -max(int(self.share * 360 * 16), 16 * 6))
        if self.text:
            font = qp.font()
            font.setPixelSize(max(9, int(size * 0.26)))
            font.setBold(True)
            qp.setFont(font)
            qp.setPen(QColor(p.text))
            qp.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, self.text)


class Spinner(QWidget):
    def __init__(self, size: int = 16, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.angle = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)

    def _tick(self):
        self.angle = (self.angle + 6) % 360
        self.update()

    def paintEvent(self, _):
        pal = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = max(1.5, self.width() / 8)
        r = QRectF(w, w, self.width() - 2 * w, self.height() - 2 * w)
        p.setPen(QPen(QColor(pal.track), w))
        p.drawEllipse(r)
        pen = QPen(QColor(pal.accent), w)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(r, int(-self.angle * 16), 100 * 16)


# ------------------------------------------------------------------ containers
class Callout(QFrame):
    """Quiet inline message: coloured icon, normal text, neutral surface."""

    ICONS = {"info": "info", "warn": "alert", "danger": "alert", "ok": "check-circle"}

    def __init__(self, text: str, state: str = "info", icon_name: str | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("Callout")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        self.icon = IconLabel(icon_name or self.ICONS.get(state, "info"), theme.state_color(state), 16)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        self.text = label(text, wrap=True, rich=True)
        lay.addWidget(self.text, 1)
        self.side = QHBoxLayout()
        lay.addLayout(self.side)

    def set(self, text: str, state: str | None = None, icon_name: str | None = None) -> None:
        self.text.setText(text)
        if state:
            self.icon.set(icon_name or self.ICONS.get(state, "info"), theme.state_color(state))


class EmptyState(QWidget):
    def __init__(self, icon_name: str, title: str, text: str = "", action: QPushButton | None = None, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 48, 24, 48)
        lay.setSpacing(8)
        lay.setAlignment(Qt.AlignCenter)
        holder = QFrame()
        holder.setFixedSize(48, 48)
        pal = theme.current()
        holder.setStyleSheet(f"background: {pal.hover}; border-radius: 24px;")
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(IconLabel(icon_name, pal.text2, 22), 0, Qt.AlignCenter)
        lay.addWidget(holder, 0, Qt.AlignHCenter)
        lay.addSpacing(6)
        self.title = label(title, "section")
        self.title.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.title)
        if text:
            self.description = label(text, "secondary", wrap=True)
            self.description.setAlignment(Qt.AlignCenter)
            self.description.setMaximumWidth(420)
            # centred by stretches rather than an alignment flag, so the label gets a real width and wraps to
            # as many lines as it needs instead of being cut off
            self.description.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.description, 100)
            row.addStretch(1)
            lay.addLayout(row)
        if action:
            lay.addSpacing(8)
            lay.addWidget(action, 0, Qt.AlignHCenter)


class SearchField(QLineEdit):
    def __init__(self, placeholder: str = "Search", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setProperty("search", True)
        self.setClearButtonEnabled(True)
        self._icon = IconLabel("search", theme.current().text3, 14, self)
        self._icon.move(10, 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._icon.move(11, (self.height() - 14) // 2)


class Segmented(QFrame):
    """Segmented control (exclusive choice)."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        pal = theme.current()
        self.setObjectName("Segmented")
        self.setStyleSheet(f"""
            QFrame#Segmented {{ background: {pal.hover}; border: 1px solid {pal.border}; border-radius: 7px; }}
            QFrame#Segmented QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 5px;
                min-height: 26px; padding: 0 14px; color: {pal.text2}; font-weight: 500; }}
            QFrame#Segmented QPushButton:hover {{ color: {pal.text}; background: {pal.surface}; }}
            QFrame#Segmented QPushButton:checked {{ background: {pal.accent}; border-color: {pal.accent};
                color: {pal.on_accent}; }}
            QFrame#Segmented QPushButton:checked:hover {{ background: {pal.accent_hover}; }}
            QFrame#Segmented QPushButton:focus {{ border-color: {pal.accent_text}; }}
        """)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        for key, text in options:
            b = QPushButton(text.replace("&", "&&"))   # a lone "&" would mark a shortcut key
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)
        if options:
            self.buttons[options[0][0]].setChecked(True)

    def value(self) -> str:
        for k, b in self.buttons.items():
            if b.isChecked():
                return k
        return ""

    def set_value(self, key: str) -> None:
        if key in self.buttons:
            self.buttons[key].setChecked(True)


class ViewToggle(QFrame):
    """Icon-only list / grid switch. The choice is remembered per page in settings.extra["view_modes"]."""

    changed = Signal(str)
    MODES = (("list", "list", "List view"), ("grid", "layout-grid", "Grid view"))

    def __init__(self, settings, page_key: str, default: str = "list", parent=None):
        super().__init__(parent)
        self.settings = settings
        self.page_key = page_key
        pal = theme.current()
        self.setObjectName("ViewToggle")
        self.setStyleSheet(f"""
            QFrame#ViewToggle {{ background: {pal.hover}; border: 1px solid {pal.border}; border-radius: 7px; }}
            QFrame#ViewToggle QPushButton {{ background: transparent; border: 1px solid transparent;
                border-radius: 5px; min-height: 24px; max-height: 24px; min-width: 30px; max-width: 30px; padding: 0; }}
            QFrame#ViewToggle QPushButton:hover {{ background: {pal.active}; }}
            QFrame#ViewToggle QPushButton:checked {{ background: {pal.surface}; border-color: {pal.border_strong}; }}
        """)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        current = (settings.extra.get("view_modes") or {}).get(page_key, default)
        for key, icon_name, tip in self.MODES:
            b = QPushButton()
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setIconSize(QSize(16, 16))
            b.setIcon(icon(icon_name, pal.text2))
            b.toggled.connect(lambda on, b=b, n=icon_name: b.setIcon(icon(n, pal.text if on else pal.text2)))
            b.clicked.connect(lambda _=False, k=key: self._pick(k))
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)
        self.buttons.get(current, self.buttons[default]).setChecked(True)

    def value(self) -> str:
        return next((k for k, b in self.buttons.items() if b.isChecked()), "list")

    def _pick(self, key: str) -> None:
        modes = dict(self.settings.extra.get("view_modes") or {})
        if modes.get(self.page_key) != key:
            modes[self.page_key] = key
            self.settings.extra["view_modes"] = modes
            try:
                self.settings.save()
            except OSError:
                pass
        self.changed.emit(key)


class TileGrid(QWidget):
    """Responsive grid: as many equal columns of at least *min_width* as fit, reflowed on resize."""

    def __init__(self, min_width: int = 230, spacing: int = 10, parent=None, even: tuple[int, ...] = ()):
        """``even`` lists the only column counts allowed (e.g. (6, 3, 2)), so a fixed set of tiles never leaves
        one alone on the last row."""
        super().__init__(parent)
        self.min_width = min_width
        self.even = tuple(sorted(even, reverse=True))
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(spacing)
        self.grid.setVerticalSpacing(spacing)
        self.grid.setAlignment(Qt.AlignTop)
        self.tiles: list[QWidget] = []
        self._cols = 0

    def set_tiles(self, tiles: list[QWidget]) -> None:
        for t in self.tiles:
            self.grid.removeWidget(t)
            t.hide()
            t.deleteLater()
        self.tiles = list(tiles)
        for t in self.tiles:
            # tiles take the column width; their content may shrink, so the grid never scrolls sideways
            t.setMinimumWidth(max(120, self.min_width - 40))
            t.setSizePolicy(QSizePolicy.Ignored, t.sizePolicy().verticalPolicy())
        self._cols = 0
        self._relayout()

    def add_tile(self, tile: QWidget) -> None:
        """Append one tile without re-placing the others."""
        tile.setMinimumWidth(max(120, self.min_width - 40))
        tile.setSizePolicy(QSizePolicy.Ignored, tile.sizePolicy().verticalPolicy())
        self.tiles.append(tile)
        if self._cols <= 0:
            self._relayout()
            return
        i = len(self.tiles) - 1
        self.grid.addWidget(tile, i // self._cols, i % self._cols)

    def _columns(self) -> int:
        sp = self.grid.horizontalSpacing()
        fit = max(1, (self.width() + sp) // (self.min_width + sp))
        return next((n for n in self.even if n <= fit), 1) if self.even else fit

    def _relayout(self) -> None:
        cols = self._columns()
        if cols == self._cols:
            return
        old = self._cols
        self._cols = cols
        for t in self.tiles:
            self.grid.removeWidget(t)
        for i, t in enumerate(self.tiles):
            self.grid.addWidget(t, i // cols, i % cols)
        for c in range(max(cols, old)):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()


class CategoryIcon(QFrame):
    """Neutral rounded tile holding a category icon."""

    def __init__(self, category: str, size: int = 32, parent=None):
        super().__init__(parent)
        pal = theme.current()
        self.setFixedSize(size, size)
        self.setStyleSheet(f"background: {pal.hover}; border: 1px solid {pal.border}; border-radius: 7px;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        name = f"cat-{category}" if category else "folder"
        from .icons import ICONS

        if name not in ICONS:
            name = "folder"
        ic = IconLabel(name, pal.text2, int(size * 0.5))
        ic.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(ic, 0, Qt.AlignCenter)


class ElidedLabel(QLabel):
    def __init__(self, text: str = "", role: str | None = None, mode=Qt.ElideMiddle, parent=None):
        super().__init__(parent)
        self._full = ""
        self._mode = mode
        if role:
            self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(40)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full = text or ""
        self.setToolTip(self._full if len(self._full) > 40 else "")
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full, self._mode, max(10, self.width())))


# ------------------------------------------------------------------ toast
class Toast(QFrame):
    """Transient notification shown at the bottom right of the window."""

    def __init__(self, host: QWidget, text: str, state: str = "ok", action: tuple[str, callable] | None = None,
                 timeout: int = 6000):
        super().__init__(host)
        self.setObjectName("Toast")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(10)
        lay.addWidget(IconLabel(Callout.ICONS.get(state, "info"), theme.state_color(state), 16))
        t = label(text, wrap=True)
        t.setMaximumWidth(360)
        lay.addWidget(t, 1)
        if action:
            b = button(action[0], variant="ghost")
            b.clicked.connect(lambda: (action[1](), self.close_toast()))
            lay.addWidget(b)
        x = button("", "x", "ghost", icon_only=True, tooltip="Dismiss")
        x.setFixedSize(26, 26)
        x.clicked.connect(self.close_toast)
        lay.addWidget(x)
        self.adjustSize()
        self.setFixedWidth(min(460, max(320, self.sizeHint().width())))
        self.adjustSize()
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.reposition()
        self.show()
        self.raise_()
        self._fade(0.0, 1.0)
        QTimer.singleShot(timeout, self.close_toast)

    def reposition(self) -> None:
        host = self.parentWidget()
        offset = int(host.property("toast_offset") or 0)     # room for the activity pill below
        self.move(QPoint(host.width() - self.width() - 20, host.height() - self.height() - 20 - offset))

    def _fade(self, a: float, b: float, then=None) -> None:
        self._anim.stop()
        self._anim.setStartValue(a)
        self._anim.setEndValue(b)
        if then:
            self._anim.finished.connect(then)
        self._anim.start()

    def close_toast(self) -> None:
        if self.isVisible():
            self._fade(1.0, 0.0, self.deleteLater)


def page_header(title: str, subtitle: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    lay.addWidget(label(title, "title"))
    if subtitle:
        lay.addWidget(label(subtitle, "subtitle", wrap=True))
    return w
