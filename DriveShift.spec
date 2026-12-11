# PyInstaller spec for a single-file, windowed DriveShift.exe
# Build with:  scripts\build.ps1   (or: pyinstaller --noconfirm DriveShift.spec)
# -*- mode: python ; coding: utf-8 -*-

import os

ROOT = os.path.abspath(SPECPATH)
SRC = os.path.join(ROOT, "src")

a = Analysis(
    [os.path.join(ROOT, "scripts", "entry.py")],
    pathex=[SRC],
    datas=[
        (os.path.join(SRC, "driveshift", "data", "catalog.json"), "driveshift/data"),
        (os.path.join(SRC, "driveshift", "data", "catalog.schema.json"), "driveshift/data"),
        (os.path.join(SRC, "driveshift", "data", "driveshift.ico"), "driveshift/data"),
    ],
    hiddenimports=["PySide6.QtSvg"],
    excludes=[
        # Keep the exe small: DriveShift only uses QtCore/QtGui/QtWidgets/QtSvg.
        "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets", "PySide6.QtMultimedia", "PySide6.Qt3DCore", "PySide6.QtCharts",
        "PySide6.QtDataVisualization", "PySide6.QtPdf", "PySide6.QtSql", "PySide6.QtTest",
        "PySide6.QtOpenGL", "PySide6.QtBluetooth", "PySide6.QtPositioning",
        "tkinter", "unittest", "pydoc", "PIL", "numpy",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="DriveShift",
    icon=os.path.join(SRC, "driveshift", "data", "driveshift.ico"),
    version=os.path.join(ROOT, "scripts", "version_info.txt"),
    console=False,
    upx=False,
    uac_admin=False,   # elevation is requested per operation, only when needed
)
