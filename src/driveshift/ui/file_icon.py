"""Cached Windows icons for local executables and icon files."""

from __future__ import annotations

import os
import ctypes
from ctypes import wintypes
from functools import lru_cache

from PySide6.QtCore import QFileInfo
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QFileIconProvider

from ..core.winapi import DRIVE_FIXED, drive_type

if os.name == "nt":
    _extract_icon = ctypes.windll.shell32.ExtractIconExW
    _extract_icon.argtypes = (wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.HICON),
                              ctypes.POINTER(wintypes.HICON), wintypes.UINT)
    _extract_icon.restype = wintypes.UINT
    _destroy_icon = ctypes.windll.user32.DestroyIcon
    _destroy_icon.argtypes = (wintypes.HICON,)
    _destroy_icon.restype = wintypes.BOOL


@lru_cache(maxsize=512)
def read_file_icon(path: str, *, fixed_drive_only: bool = False) -> QImage:
    drive, tail = os.path.splitdrive(path)
    extension = os.path.splitext(tail)[1].lower()
    if not os.path.isabs(path) or extension not in (".exe", ".ico"):
        return QImage()
    if fixed_drive_only and (len(drive) != 2 or drive[1] != ":" or drive_type(drive + os.sep) != DRIVE_FIXED):
        return QImage()
    if not os.path.isfile(path):
        return QImage()
    from_hicon = getattr(QImage, "fromHICON", None)
    if os.name != "nt" or from_hicon is None:
        return QFileIconProvider().icon(QFileInfo(path)).pixmap(64, 64).toImage()

    # Read the embedded icon directly, so an iconless program gets a category tile.
    handle = wintypes.HICON()
    _extract_icon(os.path.normpath(path), 0, ctypes.byref(handle), None, 1)
    if not handle.value:
        return QImage()
    try:
        return from_hicon(handle.value)
    finally:
        _destroy_icon(handle)
