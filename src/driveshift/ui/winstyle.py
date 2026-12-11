"""Native window styling: theme-matched title bar on Windows 10/11."""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtWidgets import QWidget

from . import theme


def _colorref(hex_: str) -> ctypes.c_uint:
    h = hex_.lstrip("#")
    return ctypes.c_uint(int(h[4:6], 16) << 16 | int(h[2:4], 16) << 8 | int(h[0:2], 16))


def apply_title_bar(widget: QWidget, pal: theme.Palette | None = None, caption: str | None = None) -> None:
    if sys.platform != "win32":
        return
    pal = pal or theme.current()
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1 if pal.name == "dark" else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), 4)                 # immersive dark mode
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(_colorref(caption or pal.sidebar)), 4)  # caption (11)
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(_colorref(pal.border)), 4)  # border (11)
    except (AttributeError, OSError):
        pass
