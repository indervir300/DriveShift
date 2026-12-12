"""Local artwork and fallback tiles for the Games page."""

from __future__ import annotations

from functools import lru_cache
from zlib import crc32

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..core.games import Game
from . import theme
from .file_icon import read_file_icon


@lru_cache(maxsize=128)
def _read_artwork(path: str) -> QImage:
    reader = QImageReader(path)
    size = reader.size()
    if not size.isValid():
        return QImage()
    if max(size.width(), size.height()) > 768:
        reader.setScaledSize(size.scaled(QSize(768, 768), Qt.KeepAspectRatio))
    return reader.read()


def clear_artwork_cache() -> None:
    _read_artwork.cache_clear()
    read_file_icon.cache_clear()


class GameArtwork(QWidget):
    def __init__(self, game: Game, *, banner: bool = False):
        super().__init__()
        self.game = game
        self.banner = banner
        if banner:
            self.setFixedHeight(104)
        else:
            self.setFixedSize(72, 44)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QPainterPath()
        shape.addRoundedRect(rect, 8, 8)
        painter.setClipPath(shape)

        hue = crc32(self.game.name.encode("utf-8")) % 360
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0, QColor.fromHsv(hue, 155, 112))
        gradient.setColorAt(1, QColor.fromHsv((hue + 32) % 360, 145, 55))
        painter.fillPath(shape, gradient)

        for path in self.game.artwork:
            art = _read_artwork(path)
            if not art.isNull():
                mode = Qt.KeepAspectRatioByExpanding if art.width() > art.height() else Qt.KeepAspectRatio
                size = art.size().scaled(rect.size().toSize(), mode)
                painter.drawImage(self._centered(rect, size), art)
                break
        else:
            self._paint_fallback(painter, rect)

        painter.setClipping(False)
        painter.setPen(QPen(QColor(theme.current().border_strong), 1))
        painter.drawPath(shape)

    @staticmethod
    def _centered(rect: QRectF, size: QSize) -> QRectF:
        target = QRectF(0, 0, size.width(), size.height())
        target.moveCenter(rect.center())
        return target

    def _paint_fallback(self, painter: QPainter, rect: QRectF) -> None:
        painter.setPen(QColor(255, 255, 255, 22))
        for factor in (0.9, 1.4, 1.9):
            radius = rect.height() * factor
            painter.drawEllipse(rect.topRight(), radius, radius)

        if self.game.icon_path:
            icon = read_file_icon(self.game.icon_path)
            if not icon.isNull():
                edge = 54 if self.banner else 28
                painter.drawImage(self._centered(rect, icon.size().scaled(edge, edge, Qt.KeepAspectRatio)), icon)
                return

        words = self.game.name.split()
        initials = "".join(word[0] for word in words[:2]) if len(words) > 1 else self.game.name[:2]
        font = painter.font()
        font.setPixelSize(32 if self.banner else 16)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(Qt.white)
        painter.drawText(rect, Qt.AlignCenter, initials.upper())
