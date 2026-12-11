"""The DriveShift logo, drawn in code so no binary asset is required."""

from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from ..core.appdata import resource_path


def logo_pixmap(size: int = 256) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size
    grad = QLinearGradient(0, 0, s, s)
    grad.setColorAt(0, QColor("#6d9bff"))
    grad.setColorAt(1, QColor("#3a5ee8"))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(s * 0.04, s * 0.04, s * 0.92, s * 0.92), s * 0.22, s * 0.22)
    # Two drive slabs with an arrow hopping from the lower one to the upper one.
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawRoundedRect(QRectF(s * 0.20, s * 0.62, s * 0.36, s * 0.16), s * 0.05, s * 0.05)
    p.setBrush(QColor(255, 255, 255, 140))
    p.drawRoundedRect(QRectF(s * 0.44, s * 0.24, s * 0.36, s * 0.16), s * 0.05, s * 0.05)
    pen = QPen(QColor("white"), s * 0.065, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    path = QPainterPath(QPointF(s * 0.36, s * 0.56))
    path.cubicTo(QPointF(s * 0.36, s * 0.42), QPointF(s * 0.46, s * 0.40), QPointF(s * 0.60, s * 0.46))
    p.drawPath(path)
    head = QPainterPath(QPointF(s * 0.52, s * 0.52))
    head.lineTo(QPointF(s * 0.62, s * 0.465))
    head.lineTo(QPointF(s * 0.555, s * 0.375))
    p.drawPath(head)
    p.end()
    return pm


def app_icon() -> QIcon:
    ico = resource_path("data", "driveshift.ico")
    if os.path.exists(ico):
        return QIcon(ico)
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(logo_pixmap(size))
    return icon
