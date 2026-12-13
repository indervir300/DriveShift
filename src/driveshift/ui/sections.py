"""Tabbed panels and list/grid sections shared by the Watchdog, Privacy and System pages.

* ``TabSet``: a segmented tab bar plus a list/grid switch. Only the selected panel is visible, so a long page
  scrolls only as far as the open tab. The last tab and the view mode are remembered per page.
* ``Section``: heading, optional subtitle, and entries. The same ``Entry`` is drawn as a row (list view)
  or as a card in a responsive grid (grid view), so both views always show the same information.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QRect, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..core import watchdog
from . import theme
from .design import badge_icon
from .file_icon import read_file_icon
from .icons import IconLabel, pixmap
from .widgets import (Card, Dot, ElidedLabel, MiniRing, Segmented, StatusText, TileGrid, ViewToggle, clear_layout, divider, hbox,
                      label, vbox)


# ------------------------------------------------------------------ small pieces
def badge(text: str, state: str) -> QWidget:
    color = theme.state_color(state)
    lab = label(text)
    lab.setStyleSheet(f"color: {color}; border: 1px solid {theme.rgba(color, 0.45)}; background: "
                      f"{theme.rgba(color, 0.10)}; border-radius: 4px; padding: 1px 6px; font-size: 11px; "
                      f"font-weight: 600;")
    return lab


def reasons_widget(reasons, limit: int | None = None) -> QWidget | None:
    if not reasons:
        return None
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 0)
    lay.setSpacing(2)
    seen: list[tuple] = []
    for lvl, text in reasons:
        if text not in (t for _, t in seen):
            seen.append((lvl, text))
    for lvl, text in seen[:limit] if limit else seen:
        lay.addLayout(hbox(IconLabel("alert" if lvl in (watchdog.WARN, watchdog.DANGER) else "info",
                                     theme.state_color({"danger": "danger", "warn": "warn"}.get(lvl, "muted")), 12),
                           label(text, "caption", wrap=True), spacing=6))
    if limit and len(seen) > limit:
        lay.addWidget(label(f"+{len(seen) - limit} more", "caption"))
    return w


class AppIcon(QFrame):
    """A program's own icon in a rounded tile, or a line icon when it has none."""

    def __init__(self, path: str, fallback: str, size: int = 32):
        super().__init__()
        self.path = path
        self.fallback = fallback
        self.setFixedSize(size, size)
        pal = theme.current()
        self.setStyleSheet(f"background: {pal.hover}; border: 1px solid {pal.border}; border-radius: 7px;")

    def paintEvent(self, event):
        super().paintEvent(event)
        art = read_file_icon(self.path, fixed_drive_only=True) if self.path else None
        big = self.width() >= 36
        if art is not None and not art.isNull():
            icon, edge = QPixmap.fromImage(art), 26 if big else 22
        else:
            edge = 20 if big else 16
            icon = pixmap(self.fallback, theme.current().text2, edge, self.devicePixelRatioF())
        inset = (self.width() - edge) // 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(QRect(inset, inset, edge, edge), icon)


def _glyph(e: "Entry", big: bool) -> QWidget:
    if e.app_path is not None:
        return AppIcon(e.app_path, e.icon, 40 if big else 32)
    if big:
        holder = QFrame()
        holder.setFixedSize(40, 40)
        pal = theme.current()
        holder.setStyleSheet(f"background: {pal.hover}; border: 1px solid {pal.border}; border-radius: 8px;")
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        ic = IconLabel(e.icon, e.icon_color or pal.text2, 20)
        ic.setStyleSheet("background: transparent; border: none;")
        hl.addWidget(ic, 0, Qt.AlignCenter)
        return holder
    return IconLabel(e.icon, e.icon_color or theme.current().text2, 18)


# ------------------------------------------------------------------ entries
@dataclass
class Entry:
    icon: str
    title: str
    sub: str = ""                       # one line, elided (paths, publisher, counts)
    desc: str = ""                      # wrapped explanation
    right: list = field(default_factory=list)   # widgets: buttons, labels
    reasons: list | None = None         # watchdog (level, text) findings
    icon_color: str | None = None
    badge: QWidget | None = None
    app_path: str | None = None         # draw the program's own icon
    value: str = ""                     # headline figure: size, count
    value_tip: str = ""
    status: tuple[str, str] | None = None   # (text, state) shown with a coloured dot
    share: float | None = None          # list view: a small donut with this share of the section's total
    share_color: str | None = None
    ring_slot: bool = False             # keep the donut's column even when this row has no share
    indent: int = 0                     # list view only


def entry_row(e: Entry) -> QFrame:
    row = QFrame()
    row.setObjectName("Row")
    lay = QHBoxLayout(row)
    lay.setContentsMargins(20 + e.indent, 11, 16, 11)
    lay.setSpacing(12)
    lay.addWidget(_glyph(e, False), 0, Qt.AlignTop)
    col = vbox(spacing=2)
    t = hbox(label(e.title, "strong", wrap=e.app_path is not None), spacing=8)
    if e.badge is not None:
        t.addWidget(e.badge)
    t.addStretch(1)
    col.addLayout(t)
    if e.sub:
        col.addWidget(ElidedLabel(e.sub, "caption"))
    if e.desc:
        col.addWidget(label(e.desc, "caption", wrap=True))
    if r := reasons_widget(e.reasons):
        col.addWidget(r)
    lay.addLayout(col, 1)
    if e.status:
        s = StatusText(*e.status)
        s.setFixedWidth(158)
        lay.addWidget(s, 0, Qt.AlignVCenter)
    if e.share is not None:
        ring = MiniRing(38)
        ring.setToolTip(f"{e.share:.1%} of everything listed here")
        ring.set_share(e.share, e.share_color or theme.current().accent)
        lay.addWidget(ring, 0, Qt.AlignVCenter)
    elif e.ring_slot:
        slot = QWidget()
        slot.setFixedSize(38, 38)
        lay.addWidget(slot, 0, Qt.AlignVCenter)
    if e.value:
        v = label(e.value, "size")
        v.setToolTip(e.value_tip)
        v.setMinimumWidth(70)
        v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(v, 0, Qt.AlignVCenter)
    # actions sit in a box the Section widens to its widest, so the columns to their left line up
    row.actions = QWidget()
    acts = QHBoxLayout(row.actions)
    acts.setContentsMargins(0, 0, 0, 0)
    acts.setSpacing(8)
    acts.addStretch(1)
    for w in e.right:
        if isinstance(w, QWidget):
            acts.addWidget(w, 0, Qt.AlignVCenter)
        else:
            acts.addLayout(w)
    lay.addWidget(row.actions, 0, Qt.AlignVCenter)
    return row


def _alive(w) -> bool:
    try:
        w.objectName()
        return True
    except RuntimeError:
        return False


class ClampLabel(QLabel):
    """Wrapped text cut to *lines* lines with an ellipsis; the full text is in the tooltip."""

    def __init__(self, text: str, role: str = "caption", lines: int = 2):
        super().__init__()
        self.setProperty("role", role)
        self._full, self._lines = text, lines
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(40)

    def sizeHint(self):  # noqa: N802
        return QSize(200, self.fontMetrics().lineSpacing() * self._lines)

    def minimumSizeHint(self):  # noqa: N802
        return QSize(40, self.fontMetrics().lineSpacing() * self._lines)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        fm, width = self.fontMetrics(), max(20, self.width())
        words, out, line = self._full.split(), [], ""
        while words and len(out) < self._lines - 1:
            trial = f"{line} {words[0]}".strip()
            if fm.horizontalAdvance(trial) <= width or not line:
                line = trial
                words.pop(0)
            else:
                out.append(line)
                line = ""
        rest = " ".join([line, *words]).strip() if len(out) == self._lines - 1 else line
        out.append(fm.elidedText(rest, Qt.ElideRight, width))
        self.setText("\n".join(o for o in out if o))


def _pill(text: str, state: str) -> QWidget:
    """A status as a small tinted capsule with a dot."""
    color = theme.state_color(state)
    box = QFrame()
    box.setObjectName("StatusPill")
    box.setStyleSheet(f"QFrame#StatusPill {{ background: {theme.rgba(color, 0.12)}; border: 1px solid "
                      f"{theme.rgba(color, 0.30)}; border-radius: 11px; }}")
    box.setFixedHeight(22)
    lay = QHBoxLayout(box)
    lay.setContentsMargins(8, 0, 10, 0)
    lay.setSpacing(6)
    lay.addWidget(Dot(color, 6), 0, Qt.AlignVCenter)
    t = label(text)
    t.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: 600; background: transparent;")
    lay.addWidget(t)
    return box


def entry_tile(e: Entry) -> QFrame:
    """Grid card: tinted icon with title and subtitle, a two-line description, the figure with its status,
    and the actions in a footer."""
    tile = QFrame()
    tile.setObjectName("InfoTile")
    lay = QVBoxLayout(tile)
    lay.setContentsMargins(16, 16, 16, 14)
    lay.setSpacing(10)
    pal = theme.current()
    state = e.status[1] if e.status else ""
    if e.app_path is not None:
        glyph = AppIcon(e.app_path, e.icon, 40)
    else:
        color = e.icon_color or (theme.state_color(state) if state and state != "muted" else pal.text2)
        glyph = badge_icon(e.icon, color, 40)
    title = ElidedLabel(e.title, "strong", Qt.ElideRight)
    title.setToolTip(e.title)
    head = vbox(title, spacing=2)
    if e.sub:
        head.addWidget(ElidedLabel(e.sub, "caption"))
    top = hbox(glyph, spacing=12)
    top.addLayout(head, 1)
    if e.badge is not None:
        top.addWidget(e.badge, 0, Qt.AlignTop)
    lay.addLayout(top)
    if e.desc:
        lay.addWidget(ClampLabel(e.desc, "caption", 2))
    if r := reasons_widget(e.reasons, limit=2):
        lay.addWidget(r)
    lay.addStretch(1)
    figure = hbox(spacing=8)
    if e.value:
        v = ElidedLabel(e.value, "metric", Qt.ElideRight)
        v.setToolTip(e.value_tip or e.value)
        figure.addWidget(v, 1)
    else:
        figure.addStretch(1)
    if e.status:
        figure.addWidget(_pill(*e.status), 0, Qt.AlignVCenter)
    if e.value or e.status:
        lay.addLayout(figure)
    actions = [w for w in e.right]
    if actions:
        lay.addWidget(divider())
        bottom = hbox(spacing=6)
        bottom.addStretch(1)
        for w in actions:
            if isinstance(w, QWidget):
                bottom.addWidget(w)
            else:
                bottom.addLayout(w)
        lay.addLayout(bottom)
    return tile


# ------------------------------------------------------------------ section
class Section:
    """Heading + entries drawn as rows in a card (list) or as cards in a grid. ``mode`` returns the view."""

    def __init__(self, body: QVBoxLayout, title: str, subtitle: str = "", side: QWidget | None = None,
                 mode=lambda: "list", min_tile: int = 260):
        self.mode = mode
        head = hbox(label(title, "section"), None, spacing=8)
        if side is not None:
            head.addWidget(side)
        body.addLayout(head)
        if subtitle:
            body.addWidget(label(subtitle, "secondary", wrap=True))
        self.card = Card((0, 4, 0, 4), 0)
        body.addWidget(self.card)
        self.grid = TileGrid(min_tile, 12)
        body.addWidget(self.grid)
        self.foot = QWidget()
        self.foot_lay = QVBoxLayout(self.foot)
        self.foot_lay.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.foot)
        self.n = 0
        self.tiles = 0
        self._sync()

    def _sync(self):
        self.card.setVisible(self.n > 0)
        self.grid.setVisible(self.tiles > 0)
        self.foot.setVisible(self.foot_lay.count() > 0)

    def clear(self):
        clear_layout(self.card.lay)
        clear_layout(self.foot_lay)
        self._action_boxes = []
        self.grid.set_tiles([])
        self.n = 0
        self.tiles = 0
        self._sync()

    def add(self, w):
        """A raw widget or layout, always in the card (headers, controls, messages)."""
        if self.n:
            self.card.add(divider())
        self.card.add(w)
        self.n += 1
        self._sync()

    def entry(self, e: Entry):
        if self.mode() == "grid":
            self.grid.add_tile(entry_tile(e))
            self.tiles += 1
            self._sync()
        else:
            row = entry_row(e)
            self.add(row)
            self._align(row)

    def _align(self, row) -> None:
        boxes = getattr(self, "_action_boxes", [])
        boxes = [b for b in boxes if _alive(b)]
        boxes.append(row.actions)
        self._action_boxes = boxes
        width = max((b.sizeHint().width() for b in boxes), default=0)
        for b in boxes:
            b.setMinimumWidth(width)

    def attach(self, e: Entry):
        """A list row that belongs to the row above it (no divider between them)."""
        self.card.add(entry_row(e))
        self._sync()

    def footer(self, w):
        """Below the entries in either view (e.g. a "show more" link)."""
        if isinstance(w, QWidget):
            self.foot_lay.addWidget(w)
        else:
            self.foot_lay.addLayout(w)
        self._sync()

    def message(self, text: str, icon_name: str = "check-circle", state: str = "ok"):
        row = hbox(IconLabel(icon_name, theme.state_color(state), 16), margins=(20, 14, 20, 14), spacing=10)
        row.addWidget(label(text, "secondary", wrap=True), 1)
        self.add(row)


# ------------------------------------------------------------------ tabs
class TabSet(QObject):
    """Tabs + list/grid switch above a set of panels; only the selected panel is shown."""

    changed = Signal(str)        # tab key
    mode_changed = Signal(str)   # "list" | "grid"

    def __init__(self, body: QVBoxLayout, settings, page_key: str, tabs: list[tuple[str, str]],
                 default_mode: str = "list", extra: QWidget | None = None, plain: set[str] | frozenset = frozenset(),
                 stretch: bool = False, grid: bool = True):
        """``plain`` tabs have no list/grid view (a form or a table), so the view switch hides on them.
        ``stretch`` lets panels take the page's free height (for pages that do not scroll).
        ``grid=False`` keeps every tab in the list view and leaves out the view switch."""
        super().__init__()
        self.plain = set(plain)
        self.settings = settings
        self.page_key = page_key
        self.labels = dict(tabs)
        self.bar = Segmented(tabs)
        self.grid = grid
        self.toggle = ViewToggle(settings, page_key, default_mode)
        if not grid:
            self.plain = set(self.labels)   # no tab shows the view switch
        if extra is not None:
            # many tabs: search + view switch on one row, the tabs get a row of their own
            body.addLayout(hbox(extra, None, self.toggle, spacing=8))
            body.addLayout(hbox(self.bar, None))
        else:
            body.addLayout(hbox(self.bar, None, self.toggle, spacing=8))
        self.panels: dict[str, QWidget] = {}
        self.layouts: dict[str, QVBoxLayout] = {}
        for key, _ in tabs:
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(12)
            body.addWidget(w, 1 if stretch else 0)
            self.panels[key], self.layouts[key] = w, lay
        last = (settings.extra.get("tabs") or {}).get(page_key)
        self.bar.set_value(last if last in self.panels else tabs[0][0])
        self.bar.changed.connect(self._pick)
        self.toggle.changed.connect(self.mode_changed.emit)
        self._show(self.bar.value())

    def mode(self) -> str:
        return self.toggle.value() if self.grid else "list"

    def layout(self, key: str) -> QVBoxLayout:
        return self.layouts[key]

    def current(self) -> str:
        return self.bar.value()

    def set_count(self, key: str, n: int | None) -> None:
        text = self.labels[key] + (f"  {n}" if n else "")
        self.bar.buttons[key].setText(text.replace("&", "&&"))

    def select(self, key: str) -> None:
        """Switch tabs from code (for example a link from another page)."""
        if key in self.panels and key != self.current():
            self.bar.set_value(key)
            self._pick(key)

    def _pick(self, key: str) -> None:
        tabs = dict(self.settings.extra.get("tabs") or {})
        tabs[self.page_key] = key
        self.settings.extra["tabs"] = tabs
        try:
            self.settings.save()
        except OSError:
            pass
        self._show(key)
        self.changed.emit(key)

    def _show(self, key: str) -> None:
        for k, w in self.panels.items():
            w.setVisible(k == key)
        self.toggle.setVisible(key not in self.plain)
