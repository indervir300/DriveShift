"""GUI entry point."""

from __future__ import annotations

import ctypes
import sys

from .. import APP_NAME


def run_gui(tray: bool = False) -> int:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    if sys.platform == "win32":
        # Own taskbar group and icon instead of python.exe's.
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DriveShift.App")
        except (AttributeError, OSError):
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    from .main_window import MainWindow

    win = MainWindow()
    if tray and win.tray is not None:
        app.setQuitOnLastWindowClosed(False)
    else:
        win.show()
    return app.exec()
