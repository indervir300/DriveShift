"""Background activity: a pill in the bottom-right corner that lists running scans and cancels them.

Work keeps running when the user switches pages; this is the one place that shows all of it.
The pill appears only while something runs. Clicking it opens a panel with one row per task:
title (click to open the page that shows its result), live progress, and a Cancel button.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import theme
from .icons import icon
from .widgets import ElidedLabel, Spinner, button, divider, label

MARGIN = 20
PANEL_WIDTH = 380


class _TaskRow(QFrame):
    """One task; clicking the row opens the page that shows its result."""

    def __init__(self, act, navigate):
        super().__init__()
        self.key = act.key
        self.page = act.page
        self.navigate = navigate
        self.setObjectName("Row")
        if act.page:
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip("Open the page that shows this")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 4, 6)
        lay.setSpacing(10)
        lay.addWidget(Spinner(14), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(ElidedLabel(act.title, "strong", Qt.ElideRight))
        self.detail = ElidedLabel(act.detail, "caption", Qt.ElideRight)
        col.addWidget(self.detail)
        lay.addLayout(col, 1)
        if act.cancelling:
            lay.addWidget(label("Stopping…", "caption"), 0, Qt.AlignVCenter)
        elif act.cancel:
            stop = button("Cancel", variant="ghost")
            stop.setAccessibleName(f"Cancel {act.title}")
            stop.clicked.connect(act.cancel)
            lay.addWidget(stop, 0, Qt.AlignVCenter)

    def mouseReleaseEvent(self, e):
        if self.page and e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.navigate(self.page)
        super().mouseReleaseEvent(e)


class ActivityCenter(QWidget):
    """Floating pill + expandable panel, parented to the window's central widget."""

    changed = Signal(int)          # number of running tasks

    def __init__(self, host: QWidget, state, navigate):
        super().__init__(host)
        self.state = state
        self.navigate = navigate
        self.setObjectName("ActivityCenter")
        self._signature: tuple = ()
        self._rows: dict[str, _TaskRow] = {}
        self._count = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        self.panel = QFrame()
        self.panel.setObjectName("ActivityPanel")
        self.panel.setFixedWidth(PANEL_WIDTH)
        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(16, 12, 12, 12)
        pl.setSpacing(4)
        head = QHBoxLayout()
        head.addWidget(label("Background activity", "section"), 1)
        self.cancel_all = button("Cancel all", variant="ghost")
        self.cancel_all.clicked.connect(self.state.cancel_all)
        head.addWidget(self.cancel_all)
        close = button("", "chevron-down", "ghost", icon_only=True, tooltip="Hide")
        close.setFixedSize(26, 26)
        close.clicked.connect(lambda: self._expand(False))
        head.addWidget(close)
        pl.addLayout(head)
        pl.addWidget(label("Scans keep running while you use other pages.", "caption", wrap=True))
        pl.addWidget(divider())
        self.rows = QVBoxLayout()
        self.rows.setSpacing(0)
        pl.addLayout(self.rows)
        self.panel.hide()
        outer.addWidget(self.panel, 0, Qt.AlignRight)

        self.pill = QPushButton()
        self.pill.setObjectName("ActivityPill")
        self.pill.setCursor(Qt.PointingHandCursor)
        self.pill.clicked.connect(lambda: self._expand(not self.panel.isVisible()))
        pill_lay = QHBoxLayout(self.pill)
        pill_lay.setContentsMargins(12, 0, 10, 0)
        pill_lay.setSpacing(8)
        self.pill_spin = Spinner(14)
        pill_lay.addWidget(self.pill_spin)
        self.pill_text = QLabel()
        self.pill_text.setObjectName("ActivityPillText")
        pill_lay.addWidget(self.pill_text)
        self.pill_chev = QLabel()
        pill_lay.addWidget(self.pill_chev)
        for child in self.pill.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        outer.addWidget(self.pill, 0, Qt.AlignRight)

        self.hide()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(400)
        self.refresh()

    # ------------------------------------------------------------ state
    def count(self) -> int:
        return self._count

    def refresh(self) -> None:
        acts = self.state.activities()
        signature = tuple((a.key, a.cancelling, bool(a.cancel), a.title) for a in acts)
        if signature != self._signature:
            self._signature = signature
            self._rebuild(acts)
        else:
            for a in acts:
                row = self._rows.get(a.key)
                if row is not None and row.detail.full_text() != a.detail:
                    row.detail.setText(a.detail)
        if len(acts) != self._count:
            self._count = len(acts)
            self.changed.emit(self._count)

    def _rebuild(self, acts) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self._rows = {}
        for a in acts:
            row = self._rows[a.key] = _TaskRow(a, self._go)
            self.rows.addWidget(row)
        n = len(acts)
        self.cancel_all.setVisible(any(a.cancel and not a.cancelling for a in acts))
        self.pill_text.setText(f"{n} task running" if n == 1 else f"{n} tasks running")
        # a QPushButton sizes itself from its own text, not its layout: size it to the layout
        self.pill.setFixedWidth(self.pill.layout().sizeHint().width())
        self.pill.setToolTip("\n".join(a.title for a in acts))
        self.pill.setAccessibleName(f"{n} background tasks running. Show details.")
        if not acts:
            self.panel.hide()
            self.hide()
        else:
            self.show()
            self.raise_()
        self._update_chevron()
        self.reposition()

    def _go(self, page: str) -> None:
        self._expand(False)
        self.navigate(page)

    def _expand(self, on: bool) -> None:
        self.panel.setVisible(on and bool(self._rows))
        self._update_chevron()
        self.reposition()

    def _update_chevron(self) -> None:
        pal = theme.current()
        self.pill_chev.setPixmap(icon("chevron-down" if self.panel.isVisible() else "chevron-right",
                                      pal.text2).pixmap(QSize(14, 14)))

    # ------------------------------------------------------------ geometry
    def pill_height(self) -> int:
        return self.pill.sizeHint().height() if self.isVisible() else 0

    def reposition(self) -> None:
        host = self.parentWidget()
        if host is None:
            return
        self.adjustSize()
        self.move(host.width() - self.width() - MARGIN, host.height() - self.height() - MARGIN)
        self.raise_()
