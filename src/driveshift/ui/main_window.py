"""Main window: sidebar navigation and a stack of pages."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..core.winapi import is_admin
from . import theme
from .icon import app_icon, logo_pixmap
from .pages import AboutPage, CleanPage, DashboardPage, HistoryPage, LinksPage, ScanPage, SettingsPage
from .state import AppState
from .theme import Glyph
from .widgets import Chip, glyph_pixmap

NAV = [
    ("dashboard", "Dashboard", Glyph.HOME, DashboardPage),
    ("scan", "Scan", Glyph.SCAN, ScanPage),
    ("links", "Links", Glyph.LINK, LinksPage),
    ("history", "History", Glyph.HISTORY, HistoryPage),
    ("clean", "Clean caches", Glyph.DELETE, CleanPage),
    ("settings", "Settings", Glyph.SETTINGS, SettingsPage),
    ("about", "About", Glyph.INFO, AboutPage),
]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME + (" (Administrator)" if is_admin() else ""))
        self.setWindowIcon(app_icon())
        self.resize(1240, 820)
        self.setMinimumSize(980, 640)
        self.state = AppState(self)
        self.state.navigate.connect(self.go)
        self.state.theme_changed.connect(self.apply_theme)
        self.current = "dashboard"
        self.apply_theme(self.state.settings.theme, rebuild=False)
        self._build()
        self.state.start_scan()

    # ----------------------------------------------------------------- UI
    def _build(self) -> None:
        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 18, 14, 14)
        sl.setSpacing(4)
        brand = QHBoxLayout()
        logo = QLabel()
        pm = logo_pixmap(72)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        n = QLabel(APP_NAME)
        n.setObjectName("Brand")
        names.addWidget(n)
        sub = QLabel("Keep your system drive healthy")
        sub.setObjectName("BrandSub")
        names.addWidget(sub)
        brand.addLayout(names, 1)
        sl.addLayout(brand)
        sl.addSpacing(18)

        self.nav_group = QButtonGroup(self)
        self.nav_buttons: dict[str, QPushButton] = {}
        p = theme.current()
        for key, label, glyph, _ in NAV:
            b = QPushButton(f"  {label}")
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            from PySide6.QtGui import QIcon

            b.setIcon(QIcon(glyph_pixmap(glyph, 16, p.text)))
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.nav_group.addButton(b)
            self.nav_buttons[key] = b
            sl.addWidget(b)
            if key == "clean":
                sl.addStretch(1)
        footer = QHBoxLayout()
        footer.addWidget(Chip("Administrator" if is_admin() else "Standard user",
                              p.warning if is_admin() else p.muted))
        footer.addStretch(1)
        theme_btn = QPushButton()
        theme_btn.setObjectName("Nav")
        theme_btn.setToolTip("Switch dark / light theme")
        from PySide6.QtGui import QIcon

        theme_btn.setIcon(QIcon(glyph_pixmap(Glyph.THEME, 16, p.text)))
        theme_btn.setFixedWidth(40)
        theme_btn.setCursor(Qt.PointingHandCursor)
        theme_btn.clicked.connect(self._toggle_theme)
        footer.addWidget(theme_btn)
        sl.addLayout(footer)
        ver = QLabel(f"v{__version__}")
        ver.setObjectName("BrandSub")
        sl.addWidget(ver)
        lay.addWidget(side)

        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}
        for key, _, _, cls in NAV:
            page = cls(self.state)
            self.pages[key] = page
            self.stack.addWidget(page)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.go(self.current)

    def go(self, key: str) -> None:
        if key not in self.pages:
            return
        self.current = key
        self.nav_buttons[key].setChecked(True)
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        page.on_show()

    # -------------------------------------------------------------- theme
    def _toggle_theme(self) -> None:
        self.state.settings.theme = "light" if theme.current().name == "dark" else "dark"
        self.state.settings.save()
        self.apply_theme(self.state.settings.theme)

    def apply_theme(self, name: str, rebuild: bool = True) -> None:
        pal = theme.by_name(name)
        theme.set_current(pal)
        QApplication.instance().setStyleSheet(theme.stylesheet(pal))
        if rebuild:
            # Custom-painted widgets and chips read the palette when built.
            old = self.centralWidget()
            for page in getattr(self, "pages", {}).values():
                page.detach()
            self._build()
            if old:
                old.deleteLater()
            self.state.items_changed.emit()

    def closeEvent(self, e) -> None:
        self.state.stop_scan()
        super().closeEvent(e)
