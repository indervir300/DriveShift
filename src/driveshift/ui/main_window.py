"""Main window: sidebar navigation, page stack, toasts."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QProgressBar,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..core import history
from ..core.winapi import is_admin
from . import theme
from .icon import app_icon, logo_pixmap
from .icons import IconLabel, icon
from .pages import AboutPage, CleanPage, DashboardPage, HistoryPage, LinksPage, ScanPage, SettingsPage
from .state import AppState
from .widgets import Toast, button, label
from .winstyle import apply_title_bar

NAV_MAIN = [
    ("dashboard", "Overview", "dashboard", DashboardPage),
    ("scan", "Folders", "folder", ScanPage),
    ("links", "Links", "link", LinksPage),
    ("clean", "Clean up", "trash", CleanPage),
    ("history", "History", "history", HistoryPage),
]
NAV_BOTTOM = [
    ("settings", "Settings", "settings", SettingsPage),
    ("about", "About", "info", AboutPage),
]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME + (" (Administrator)" if is_admin() else ""))
        self.setWindowIcon(app_icon())
        self.resize(1240, 800)
        self.setMinimumSize(1000, 640)
        self.state = AppState(self)
        self.state.navigate.connect(self.go)
        self.state.theme_changed.connect(self.apply_theme)
        self.state.operation_done.connect(self._on_operation)
        self.state.scan_started.connect(self._scan_state)
        self.state.scan_finished.connect(self._scan_state)
        self.current = "dashboard"
        self.toasts: list[Toast] = []
        self.apply_theme(self.state.settings.theme, rebuild=False)
        self._build()
        self.state.start_scan()

    # ----------------------------------------------------------------- UI
    def _nav_button(self, key: str, text: str, icon_name: str) -> QPushButton:
        p = theme.current()
        b = QPushButton(f"  {text}")
        b.setObjectName("Nav")
        b.setCheckable(True)
        b.setCursor(Qt.PointingHandCursor)
        b.setIconSize(QSize(16, 16))
        b.setIcon(icon(icon_name, p.text2))
        b.toggled.connect(lambda on, b=b, n=icon_name: b.setIcon(icon(n, p.text if on else p.text2)))
        b.clicked.connect(lambda _=False, k=key: self.go(k))
        self.nav_group.addButton(b)
        self.nav_buttons[key] = b
        return b

    def _build(self) -> None:
        p = theme.current()
        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(224)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 14, 10, 0)
        sl.setSpacing(2)
        brand = QHBoxLayout()
        brand.setContentsMargins(8, 2, 0, 14)
        brand.setSpacing(10)
        logo = QLabel()
        pm = logo_pixmap(48)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        brand.addWidget(logo)
        name = QLabel(APP_NAME)
        name.setObjectName("AppName")
        brand.addWidget(name)
        brand.addStretch(1)
        sl.addLayout(brand)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        for key, text, ic, _ in NAV_MAIN:
            sl.addWidget(self._nav_button(key, text, ic))
        sl.addStretch(1)
        for key, text, ic, _ in NAV_BOTTOM:
            sl.addWidget(self._nav_button(key, text, ic))
        sl.addSpacing(8)

        footer = QFrame()
        footer.setObjectName("SidebarFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(8, 10, 0, 10)
        fl.setSpacing(8)
        admin = is_admin()
        fl.addWidget(IconLabel("shield-check" if admin else "shield", p.warning if admin else p.text3, 14))
        who = label("Administrator" if admin else "Standard user", "caption")
        who.setToolTip("DriveShift asks for administrator rights only for the operations that need them.")
        fl.addWidget(who)
        fl.addStretch(1)
        self.theme_btn = button("", "sun" if p.name == "dark" else "moon", "ghost", icon_only=True,
                                tooltip="Switch to light theme" if p.name == "dark" else "Switch to dark theme")
        self.theme_btn.clicked.connect(self._toggle_theme)
        fl.addWidget(self.theme_btn)
        sl.addWidget(footer)
        lay.addWidget(side)

        content = QWidget()
        content.setObjectName("Content")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.scan_line = QProgressBar()
        self.scan_line.setObjectName("Thin")
        self.scan_line.setRange(0, 0)
        self.scan_line.setTextVisible(False)
        cl.addWidget(self.scan_line)
        self.stack = QStackedWidget()
        self.stack.setObjectName("Pages")
        self.pages: dict[str, QWidget] = {}
        for key, _, _, cls in NAV_MAIN + NAV_BOTTOM:
            page = cls(self.state)
            self.pages[key] = page
            self.stack.addWidget(page)
        cl.addWidget(self.stack, 1)
        lay.addWidget(content, 1)
        self.setCentralWidget(central)
        self._scan_state()
        self.go(self.current)

    def go(self, key: str) -> None:
        if key not in self.pages:
            return
        self.current = key
        self.nav_buttons[key].setChecked(True)
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        page.on_show()

    def _scan_state(self) -> None:
        if hasattr(self, "scan_line"):
            self.scan_line.setVisible(self.state.scanning)

    # -------------------------------------------------------------- toasts
    def show_toast(self, text: str, state: str = "ok", action=None) -> None:
        for t in list(self.toasts):
            try:
                t.close_toast()
            except RuntimeError:
                pass
        toast = Toast(self.centralWidget(), text, state, action)
        self.toasts = [toast]

    def _on_operation(self, result: dict) -> None:
        status = result.get("status")
        if status not in ("ok", "partial"):
            return
        action = None
        hid = result.get("history_id")
        entry = next((h for h in history.load() if h.id == hid), None) if hid else None
        if entry and entry.op == "move":
            action = ("Undo", lambda e=entry: self.state.restore(e.source, e.target, "", [], e.entry_id, e.id))
        self.show_toast(result.get("message", "Done"), "ok" if status == "ok" else "warn", action)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        for t in self.toasts:
            try:
                t.reposition()
            except RuntimeError:
                pass

    # -------------------------------------------------------------- theme
    def _toggle_theme(self) -> None:
        self.state.settings.theme = "light" if theme.current().name == "dark" else "dark"
        self.state.settings.save()
        self.apply_theme(self.state.settings.theme)

    def apply_theme(self, name: str, rebuild: bool = True) -> None:
        pal = theme.by_name(name)
        theme.set_current(pal)
        QApplication.instance().setStyleSheet(theme.stylesheet(pal))
        apply_title_bar(self, pal)
        if rebuild:
            old = self.centralWidget()
            for page in getattr(self, "pages", {}).values():
                page.detach()
            self._build()
            if old:
                old.deleteLater()
            self.state.items_changed.emit()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        apply_title_bar(self, theme.current())

    def closeEvent(self, e) -> None:
        self.state.stop_scan()
        super().closeEvent(e)
