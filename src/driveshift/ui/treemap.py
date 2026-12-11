"""Squarified treemap of an analyzer.Node tree, two levels deep, with drill-down."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ..core.analyzer import Node
from ..core.fsutil import human_size
from . import theme

HUES = ["#3b82f6", "#8b5cf6", "#14b8a6", "#f59e0b", "#ec4899", "#22c55e", "#06b6d4", "#f97316", "#a3a3a3"]


def squarify(values: list[float], rect: QRectF) -> list[QRectF]:
    """Bruls et al. squarified layout. *values* must be sorted descending and positive."""
    out: list[QRectF] = []
    total = sum(values)
    if total <= 0 or rect.width() <= 0 or rect.height() <= 0:
        return [QRectF() for _ in values]
    scale = rect.width() * rect.height() / total
    areas = [v * scale for v in values]
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    i = 0
    while i < len(areas):
        short = min(w, h)
        row = [areas[i]]
        j = i + 1

        def worst(r):
            s = sum(r)
            return max(max(short * short * a / (s * s), (s * s) / (short * short * a)) for a in r)

        while j < len(areas) and worst(row + [areas[j]]) <= worst(row):
            row.append(areas[j])
            j += 1
        s = sum(row)
        if w >= h:   # lay the row out vertically on the left
            col_w = s / h if h else 0
            yy = y
            for a in row:
                hh = a / col_w if col_w else 0
                out.append(QRectF(x, yy, col_w, hh))
                yy += hh
            x += col_w
            w -= col_w
        else:        # horizontally on top
            row_h = s / w if w else 0
            xx = x
            for a in row:
                ww = a / row_h if row_h else 0
                out.append(QRectF(xx, y, ww, row_h))
                xx += ww
            y += row_h
            h -= row_h
        i = j
    return out


def _mix(a: str, b: str, t: float) -> QColor:
    ca, cb = QColor(a), QColor(b)
    return QColor(int(ca.red() + (cb.red() - ca.red()) * t), int(ca.green() + (cb.green() - ca.green()) * t),
                  int(ca.blue() + (cb.blue() - ca.blue()) * t))


class Treemap(QWidget):
    drill = Signal(object)          # Node clicked (a folder with children)
    context = Signal(object, object)  # Node, global QPoint
    hovered = Signal(object)

    HEADER = 20
    GAP = 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self.node: Node | None = None
        self.blocks: list[tuple[QRectF, Node, str, int]] = []
        self.hover: Node | None = None
        self.setMouseTracking(True)
        self.setMinimumHeight(320)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_node(self, node: Node | None) -> None:
        self.node = node
        self.hover = None
        self._layout()
        self.update()

    def resizeEvent(self, e):
        self._layout()
        super().resizeEvent(e)

    def _layout(self) -> None:
        self.blocks = []
        self.chains: dict[int, Node] = {}
        if not self.node:
            return
        kids = [c for c in self.node.children if c.size > 0]
        kids.sort(key=lambda c: c.size, reverse=True)
        rects = squarify([c.size for c in kids], QRectF(self.rect()).adjusted(0, 0, -1, -1))
        for i, (r, c) in enumerate(zip(rects, kids)):
            hue = HUES[-1] if c.name == "Smaller items" or c.is_link else HUES[i % (len(HUES) - 1)]
            outer = r.adjusted(self.GAP / 2, self.GAP / 2, -self.GAP / 2, -self.GAP / 2)
            self.blocks.append((outer, c, hue, 1))
            # collapse single-folder chains (Users > hp > ...) so the inner level shows something useful
            src = c
            while src.is_dir:
                dirs = [k for k in src.children if k.is_dir and k.children]
                if len(dirs) == 1 and dirs[0].size >= src.size * 0.9:
                    src = dirs[0]
                else:
                    break
            self.chains[id(c)] = src
            inner_kids = [k for k in src.children if k.size > 0] if src.is_dir else []
            if inner_kids and outer.width() > 60 and outer.height() > self.HEADER + 30:
                inner = outer.adjusted(4, self.HEADER, -4, -4)
                inner_kids.sort(key=lambda k: k.size, reverse=True)
                for r2, k in zip(squarify([k.size for k in inner_kids], inner), inner_kids):
                    self.blocks.append((r2.adjusted(1, 1, -1, -1), k, hue, 2))

    def paintEvent(self, _):
        pal = theme.current()
        dark = pal.name == "dark"
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.blocks:
            p.setPen(QColor(pal.text3))
            p.drawText(self.rect(), Qt.AlignCenter, "Nothing to show")
            return
        f_head = QFont(self.font())
        f_head.setPixelSize(12)
        f_head.setWeight(QFont.DemiBold)
        f_small = QFont(self.font())
        f_small.setPixelSize(11)
        for rect, node, hue, depth in self.blocks:
            if rect.width() < 2 or rect.height() < 2:
                continue
            hot = node is self.hover
            if depth == 1:
                fill = _mix(pal.surface, hue, 0.22 if dark else 0.16)
                edge = _mix(pal.surface, hue, 0.55 if dark else 0.45)
            else:
                fill = _mix(pal.surface, hue, (0.40 if dark else 0.30) + (0.12 if hot else 0))
                edge = _mix(pal.surface, hue, 0.65 if dark else 0.55)
            if hot and depth == 1:
                fill = _mix(pal.surface, hue, 0.32 if dark else 0.24)
            p.setPen(QPen(edge, 1.4 if hot else 1))
            p.setBrush(fill)
            p.drawRoundedRect(rect, 4 if depth == 1 else 3, 4 if depth == 1 else 3)
            text_col = QColor(pal.text)
            if depth == 1 and rect.width() > 46 and rect.height() > 18:
                p.setFont(f_head)
                fm = QFontMetrics(f_head)
                label = node.name if node.name != "Smaller items" else f"Smaller items ({node.folded})"
                deep = self.chains.get(id(node))
                if deep is not None and deep is not node:
                    label = node.name + deep.path[len(node.path):]
                size = human_size(node.size)
                avail = int(rect.width() - 16)
                show_size = fm.horizontalAdvance(label + size) + 14 < avail
                p.setPen(text_col)
                p.drawText(QRectF(rect.x() + 8, rect.y() + 2, avail, self.HEADER - 2), Qt.AlignLeft | Qt.AlignVCenter,
                           fm.elidedText(label, Qt.ElideRight, avail - (fm.horizontalAdvance(size) + 12
                                                                        if show_size else 0)))
                if show_size:
                    p.setFont(f_small)
                    p.setPen(QColor(pal.text2))
                    p.drawText(QRectF(rect.x() + 8, rect.y() + 2, avail, self.HEADER - 2),
                               Qt.AlignRight | Qt.AlignVCenter, size)
                if not node.children and rect.height() > 44 and node.is_dir is False:
                    pass
            elif depth == 2 and rect.width() > 54 and rect.height() > 30:
                p.setFont(f_small)
                fm = QFontMetrics(f_small)
                p.setPen(text_col)
                inner = rect.adjusted(6, 4, -6, -4)
                name = node.name if node.name != "Smaller items" else "Smaller items"
                p.drawText(inner, Qt.AlignLeft | Qt.AlignTop, fm.elidedText(name, Qt.ElideRight, int(inner.width())))
                if rect.height() > 44:
                    p.setPen(QColor(pal.text2))
                    p.drawText(inner.adjusted(0, 15, 0, 0), Qt.AlignLeft | Qt.AlignTop, human_size(node.size))

    def _hit(self, pos: QPointF) -> tuple[Node | None, int]:
        found, depth = None, 0
        for rect, node, _, d in self.blocks:
            if rect.contains(pos) and d >= depth:
                found, depth = node, d
        return found, depth

    def mouseMoveEvent(self, e):
        node, _ = self._hit(e.position())
        if node is not self.hover:
            self.hover = node
            self.update()
            self.hovered.emit(node)
        if node and self.node and self.node.size:
            pct = node.size * 100 / self.node.size
            what = (f"{node.folded} smaller items" if node.name == "Smaller items" else
                    "Link (not counted)" if node.is_link else node.path)
            extra = f"\n{node.files:,} files" if node.is_dir and node.files else ""
            QToolTip.showText(e.globalPosition().toPoint(),
                              f"{node.name}\n{human_size(node.size)}  ·  {pct:.1f}%{extra}\n{what}", self)
        self.setCursor(Qt.PointingHandCursor if node and node.is_dir and node.children else Qt.ArrowCursor)

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        node, depth = self._hit(e.position())
        if not node:
            return
        if e.button() == Qt.RightButton:
            self.context.emit(node, e.globalPosition().toPoint())
            return
        if e.button() == Qt.LeftButton:
            if node.is_dir and node.children:
                self.drill.emit(self.chains.get(id(node), node) if depth == 1 else node)
            elif depth == 2:
                # a file or a leaf: drill into its parent block instead
                for rect, n, _, d in self.blocks:
                    if d == 1 and rect.contains(e.position()) and n.children:
                        self.drill.emit(n)
                        break
