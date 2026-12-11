"""Render the logo to src/driveshift/data/driveshift.ico (multi-size).

Usage:  python scripts/make_icon.py      (needs PySide6 and Pillow)
"""

import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from driveshift.ui.icon import logo_pixmap  # noqa: E402

app = QGuiApplication(sys.argv)
buf = QBuffer()
buf.open(QIODevice.WriteOnly)
logo_pixmap(256).save(buf, "PNG")
img = Image.open(io.BytesIO(bytes(buf.data())))
out = os.path.join(ROOT, "src", "driveshift", "data", "driveshift.ico")
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.save(os.path.join(ROOT, "docs", "logo.png")) if os.path.isdir(os.path.join(ROOT, "docs")) else None
print("wrote", out)
