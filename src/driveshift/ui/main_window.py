"""Main window: sidebar navigation, page stack, toasts."""

from __future__ import annotations

import time

from PySide6.QtCore import QEasingCurve, QEvent, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QProgressBar, QPushButton,
                               QScrollArea, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..core import history
from ..core.fsutil import human_size
from ..core.winapi import free_space, is_admin, system_drive
from . import theme
from .activity import ActivityCenter
from .icon import app_icon, logo_pixmap
from .drives_page import DrivesPage
from .icons import IconLabel, icon
from .overview import DashboardPage
from .pages import AboutPage, CleanPage, HistoryPage, LinksPage, ScanPage, SettingsPage
from .pages2 import GamesPage, SystemPage
from .pages3 import PrivacyPage, WatchdogPage
from .state import AppState
from .tools_page import HealthPage
from .widgets import Toast, button, label
from .winstyle import apply_title_bar

NAV_MAIN = [
    ("dashboard", "Overview", "dashboard", DashboardPage),
    ("drives", "Drives", "drive", DrivesPage),
    ("scan", "Large folders", "folder", ScanPage),
    ("games", "Games", "cat-game-dev", GamesPage),
    ("system", "Windows & apps", "monitor", SystemPage),
    ("clean", "Clean up", "trash", CleanPage),
    ("health", "PC health", "activity", HealthPage),
    ("links", "Moved folders", "link", LinksPage),
    ("history", "History", "history", HistoryPage),
    ("watchdog", "Security", "radar", WatchdogPage),
    ("privacy", "Privacy", "fingerprint", PrivacyPage),
]
# a section heading is drawn above these pages
NAV_SECTIONS = {"drives": "Storage", "health": "Maintenance", "watchdog": "Protection"}
# pages that were merged into others; old links and saved state still land somewhere sensible
NAV_ALIASES = {"space": "drives", "tools": "health", "inspect": "health", "projects": "health"}
NAV_BOTTOM = [
    ("settings", "Settings", "settings", SettingsPage),
    ("about", "About", "info", AboutPage),
]


class CommandPalette(QDialog):
    """Quick jump dialog (Ctrl+K) for pages, actions, and discovered folders."""

    def __init__(self, window: "MainWindow"):
        super().__init__(window)
        self.setWindowTitle("Quick jump")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setModal(True)
        self.resize(520, 380)
        self._entries: list[tuple[str, str, str, object]] = []

        p = theme.current()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("Card")
        frame.setStyleSheet(f"QFrame#Card {{ background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 10px; }}")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Jump to page, action, or folder…")
        self.search.setAccessibleName("Command palette search")
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        lay.addWidget(self.search)

        self.results = QListWidget()
        self.results.setAccessibleName("Matching commands")
        self.results.itemActivated.connect(self._run_selected)
        lay.addWidget(self.results, 1)

        hint = label("Enter to run  ·  Up/Down to move  ·  Esc to close", "caption")
        lay.addWidget(hint)
        outer.addWidget(frame)

        # Populate entries: pages, actions, and discovered folders.
        for key, text, _ic, _cls in NAV_MAIN + NAV_BOTTOM:
            self._entries.append((f"Page · {text}", key, text.lower(), lambda k=key: window.go(k)))
        self._entries.extend([
            ("Action · Rescan folders", "refresh scan", "rescan folders refresh", window.state.start_scan),
            ("Action · Toggle dark / light theme", "theme appearance", "toggle dark light theme", window._toggle_theme),
            ("Action · Toggle sidebar", "sidebar layout", "toggle sidebar collapse expand", window.toggle_sidebar),
            ("Action · Check links", "verify repair", "verify links repair", lambda: window.go("links")),
            ("Action · Run Windows health check", "doctor path", "health check doctor path",
             lambda: (window.go("health"), window.state.tools_requested.emit("health"))),
        ])
        for item in window.state.sorted_items():
            subtitle = f"{human_size(item.size)} · {item.path}"
            hay = f"{item.name} {item.path} {item.category}".lower()
            self._entries.append((f"Folder · {item.name}", subtitle, hay,
                                  lambda p=item.path: (window.go("scan"), window.state.folder_requested.emit(p))))

        self._filter("")
        self.search.setFocus()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.search and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Down, Qt.Key_Up):
                count = self.results.count()
                if count:
                    row = self.results.currentRow()
                    row = (row + (1 if key == Qt.Key_Down else -1)) % count
                    self.results.setCurrentRow(row)
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._run_selected()
                return True
            if key == Qt.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)

    def _filter(self, text: str) -> None:
        terms = [t for t in text.strip().lower().split() if t]
        self.results.clear()
        for title, detail, hay, callback in self._entries:
            if all(t in title.lower() or t in hay for t in terms):
                label_text = f"{title}   ({detail})" if detail and not title.startswith("Page") and not title.startswith("Action") else title
                row = QListWidgetItem(label_text)
                row.setData(Qt.UserRole, callback)
                self.results.addItem(row)
        if self.results.count():
            self.results.setCurrentRow(0)

    def _run_selected(self, item: QListWidgetItem | None = None) -> None:
        item = item or self.results.currentItem()
        if item is None:
            return
        callback = item.data(Qt.UserRole)
        self.accept()
        if callable(callback):
            callback()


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
        self.state.tray_notice.connect(self._tray_notice)
        self.state.analysis_done.connect(self._analysis_finished)
        self.current = "dashboard"
        self.toasts: list[Toast] = []
        self.apply_theme(self.state.settings.theme, rebuild=False)
        self._build()
        self.tray: QSystemTrayIcon | None = None
        self._quitting = False
        self._last_warn = 0.0
        self._watch = QTimer(self)
        self._watch.timeout.connect(self.check_space)
        self._leftover_watch = QTimer(self)
        self._leftover_watch.timeout.connect(self.state.start_leftover_scan)
        self._leftover_watch.start(10 * 60 * 1000)
        self.state.tray_changed.connect(self.update_tray)
        self._palette_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._palette_shortcut.activated.connect(self.open_command_palette)
        self.update_tray()
        self.state.start_scan()
        self.state.start_leftover_scan()
        # look for a newer release shortly after start, then once a day while DriveShift stays open
        self._announced_update = ""
        self.state.tool_changed.connect(self._on_update_checked)
        self._update_watch = QTimer(self)
        self._update_watch.timeout.connect(self._auto_update_check)
        self._update_watch.start(24 * 60 * 60 * 1000)
        QTimer.singleShot(6000, self._auto_update_check)

    # ------------------------------------------------------------- updates
    def _auto_update_check(self) -> None:
        if self.state.auto_update:
            self.state.check_updates()

    def _on_update_checked(self, key: str) -> None:
        release = self.state.tool_results.get("release") if key == "release" else None
        if not release or not release.newer or self.state.tool_running(key) or release.version == self._announced_update:
            return
        self._announced_update = release.version
        self.show_toast(f"DriveShift {release.version} is available", "ok", ("View", lambda: self.go("about")))
        if self.tray is not None and not self.isVisible():
            self.tray.showMessage(APP_NAME, f"DriveShift {release.version} is available. Open About to download it.")

    # ---------------------------------------------------------------- tray
    def update_tray(self) -> None:
        on = bool(self.state.settings.extra.get("tray"))
        QApplication.instance().setQuitOnLastWindowClosed(not on)
        if on and self.tray is None and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), self)
            self.tray.setToolTip(APP_NAME)
            menu = QMenu()
            menu.addAction("Open DriveShift", self.bring_up)
            menu.addAction("Check free space now", lambda: self.check_space(force=True))
            menu.addSeparator()
            menu.addAction("Quit", self.quit_app)
            self.tray.setContextMenu(menu)
            self._tray_menu = menu
            self.tray.activated.connect(lambda r: self.bring_up() if r in (QSystemTrayIcon.Trigger,
                                                                            QSystemTrayIcon.DoubleClick) else None)
            self.tray.messageClicked.connect(self.bring_up)
            self.tray.show()
            self._watch.start(10 * 60 * 1000)
            QTimer.singleShot(5000, self.check_space)
        elif not on and self.tray is not None:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
            self._watch.stop()

    def check_space(self, force: bool = False) -> None:
        if self.tray is not None:
            self.state.check_budgets()
            if self.state.settings.extra.get("watchdog_alerts"):
                self.state.start_watchdog()
        limit = int(self.state.settings.extra.get("low_space_gb", 15)) * 1024 ** 3
        try:
            free = free_space(system_drive() + "\\")
        except OSError:
            return
        if self.tray is None:
            return
        self.tray.setToolTip(f"{APP_NAME}: {human_size(free)} free on {system_drive()}")
        low = free < limit
        if force or (low and time.time() - self._last_warn > 6 * 3600):
            self._last_warn = time.time()
            if low:
                self.tray.showMessage(f"{system_drive()} is running low", f"Only {human_size(free)} free. Open "
                                      "DriveShift to move folders to another drive.", QSystemTrayIcon.Warning, 15000)
            else:
                self.tray.showMessage(APP_NAME, f"{human_size(free)} free on {system_drive()}.",
                                      QSystemTrayIcon.Information, 6000)

    def _tray_notice(self, title: str, message: str) -> None:
        if self.tray is not None:
            self.tray.showMessage(title, message, QSystemTrayIcon.Information, 10000)

    def bring_up(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self) -> None:
        self._quitting = True
        self.close()
        QApplication.instance().quit()

    # ----------------------------------------------------------------- UI
    def _nav_button(self, key: str, text: str, icon_name: str) -> QPushButton:
        p = theme.current()
        b = QPushButton("  " + text.replace("&", "&&"))   # a lone "&" would mark a shortcut key
        b.setObjectName("Nav")
        b.setAccessibleName(text)
        b.setToolTip(text)
        b.setProperty("nav_label", text)
        b.setCheckable(True)
        b.setCursor(Qt.PointingHandCursor)
        b.setIconSize(QSize(16, 16))
        b.setIcon(icon(icon_name, p.text2))
        b.toggled.connect(lambda on, b=b, n=icon_name: b.setIcon(icon(n, p.accent_text if on else p.text2)))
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

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setMinimumWidth(64)
        self.sidebar.setMaximumWidth(224)
        self.sidebar_collapsed = bool(self.state.settings.extra.get("sidebar_collapsed", False))
        self.sidebar.setFixedWidth(64 if self.sidebar_collapsed else 224)
        sl = QVBoxLayout(self.sidebar)
        sl.setContentsMargins(10, 14, 10, 0)
        sl.setSpacing(2)
        brand = QHBoxLayout()
        self.brand_layout = brand
        brand.setContentsMargins(8, 2, 0, 14)
        brand.setSpacing(10)
        self.brand_logo = QLabel()
        pm = logo_pixmap(48)
        pm.setDevicePixelRatio(2)
        self.brand_logo.setPixmap(pm)
        brand.addWidget(self.brand_logo)
        self.brand_name = QLabel(APP_NAME)
        self.brand_name.setObjectName("AppName")
        brand.addWidget(self.brand_name)
        brand.addStretch(1)
        self.sidebar_toggle = button("", "chevron-right" if self.sidebar_collapsed else "chevron-left",
                                      "ghost", icon_only=True,
                                      tooltip="Expand sidebar" if self.sidebar_collapsed else "Collapse sidebar")
        self.sidebar_toggle.setAccessibleName("Expand sidebar" if self.sidebar_collapsed else "Collapse sidebar")
        self.sidebar_toggle.clicked.connect(self.toggle_sidebar)
        brand.addWidget(self.sidebar_toggle)
        sl.addLayout(brand)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        self.nav_sections: list[tuple[QLabel, QFrame]] = []
        nav_host = QWidget()
        nav_host.setObjectName("NavHost")
        nl = QVBoxLayout(nav_host)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(2)
        for key, text, ic, _ in NAV_MAIN:
            if key in NAV_SECTIONS:
                heading = QLabel(NAV_SECTIONS[key].upper())
                heading.setObjectName("NavSection")
                rule = QFrame()
                rule.setObjectName("NavRule")
                nl.addWidget(heading)
                nl.addWidget(rule)
                self.nav_sections.append((heading, rule))
            nl.addWidget(self._nav_button(key, text, ic))
        nl.addStretch(1)
        nav_scroll = QScrollArea()
        nav_scroll.setObjectName("NavScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav_scroll.setWidget(nav_host)
        sl.addWidget(nav_scroll, 1)
        for key, text, ic, _ in NAV_BOTTOM:
            sl.addWidget(self._nav_button(key, text, ic))
        sl.addSpacing(8)

        footer = QFrame()
        footer.setObjectName("SidebarFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(8, 10, 0, 10)
        fl.setSpacing(8)
        admin = is_admin()
        self.sidebar_admin = IconLabel("shield-check" if admin else "shield", p.warning if admin else p.text3, 14)
        fl.addWidget(self.sidebar_admin)
        self.sidebar_who = label("Administrator" if admin else "Standard user", "caption")
        self.sidebar_who.setToolTip("DriveShift asks for administrator rights only for the operations that need them.")
        fl.addWidget(self.sidebar_who)
        fl.addStretch(1)
        self.palette_btn = button("", "search", "ghost", icon_only=True,
                                  tooltip="Quick jump (Ctrl+K)")
        self.palette_btn.setAccessibleName("Quick jump")
        self.palette_btn.clicked.connect(self.open_command_palette)
        fl.addWidget(self.palette_btn)
        self.theme_btn = button("", "sun" if p.name == "dark" else "moon", "ghost", icon_only=True,
                                tooltip="Switch to light theme" if p.name == "dark" else "Switch to dark theme")
        self.theme_btn.clicked.connect(self._toggle_theme)
        fl.addWidget(self.theme_btn)
        sl.addWidget(footer)
        lay.addWidget(self.sidebar)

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
        self.activity = ActivityCenter(central, self.state, self.go)
        self.activity.changed.connect(self._activity_changed)
        self._activity_changed(self.activity.count())
        self._apply_sidebar_state(animate=False)
        self._scan_state()
        self.go(self.current)

    def open_command_palette(self) -> None:
        dlg = CommandPalette(self)
        geom = self.frameGeometry()
        dlg.move(geom.center().x() - dlg.width() // 2, geom.top() + 90)
        dlg.exec()

    def toggle_sidebar(self) -> None:
        self.sidebar_collapsed = not self.sidebar_collapsed
        self.state.settings.extra["sidebar_collapsed"] = self.sidebar_collapsed
        self.state.settings.save()
        self._apply_sidebar_state(animate=True)

    def _apply_sidebar_state(self, animate: bool) -> None:
        if not hasattr(self, "sidebar"):
            return
        target = 64 if self.sidebar_collapsed else 224
        start = self.sidebar.width()

        if animate:
            for nav in getattr(self, "nav_buttons", {}).values():
                text = nav.property("nav_label")
                nav.setText("" if self.sidebar_collapsed else "  " + text.replace("&", "&&"))
                nav.setToolTip(text)
            self.brand_name.setVisible(not self.sidebar_collapsed)
            self.brand_logo.setVisible(not self.sidebar_collapsed)
            self.sidebar_who.setVisible(not self.sidebar_collapsed)
            self.sidebar_admin.setVisible(not self.sidebar_collapsed)
        else:
            for nav in getattr(self, "nav_buttons", {}).values():
                text = nav.property("nav_label")
                nav.setText("" if self.sidebar_collapsed else "  " + text.replace("&", "&&"))
                nav.setToolTip(text)
            self.brand_name.setVisible(not self.sidebar_collapsed)
            self.brand_logo.setVisible(not self.sidebar_collapsed)
            self.sidebar_who.setVisible(not self.sidebar_collapsed)
            self.sidebar_admin.setVisible(not self.sidebar_collapsed)

        for heading, rule in getattr(self, "nav_sections", []):
            heading.setVisible(not self.sidebar_collapsed)
            rule.setVisible(self.sidebar_collapsed)

        if self.sidebar_collapsed:
            self.brand_layout.setContentsMargins(18, 2, 18, 14)
        else:
            self.brand_layout.setContentsMargins(8, 2, 0, 14)

        self.sidebar_toggle.setIcon(icon("chevron-right" if self.sidebar_collapsed else "chevron-left",
                                         theme.current().text2))
        tooltip = "Expand sidebar" if self.sidebar_collapsed else "Collapse sidebar"
        self.sidebar_toggle.setToolTip(tooltip)
        self.sidebar_toggle.setAccessibleName(tooltip)
        self.sidebar.setProperty("collapsed", self.sidebar_collapsed)
        for nav in getattr(self, "nav_buttons", {}).values():
            nav.setProperty("sidebar_collapsed", self.sidebar_collapsed)
            nav.style().unpolish(nav)
            nav.style().polish(nav)
        self.sidebar.style().unpolish(self.sidebar)
        self.sidebar.style().polish(self.sidebar)

        if hasattr(self, "_sidebar_anim") and self._sidebar_anim.state() == QVariantAnimation.Running:
            self._sidebar_anim.stop()
        self._sidebar_anim = QVariantAnimation(self)
        self._sidebar_anim.setStartValue(start)
        self._sidebar_anim.setEndValue(target)
        self._sidebar_anim.setDuration(220 if animate else 0)
        self._sidebar_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._sidebar_anim.valueChanged.connect(self._set_sidebar_width)
        self._sidebar_anim.finished.connect(lambda: self._set_sidebar_width(target))
        if animate:
            self._sidebar_anim.start()
        else:
            self.sidebar.setFixedWidth(target)

    def _set_sidebar_width(self, value: int) -> None:
        width = int(value)
        self.sidebar.setMinimumWidth(width)
        self.sidebar.setMaximumWidth(width)

    def go(self, key: str) -> None:
        key = NAV_ALIASES.get(key, key)
        if key not in self.pages:
            return
        self.current = key
        self.nav_buttons[key].setChecked(True)
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        page.on_show()

    def _scan_state(self) -> None:
        if hasattr(self, "scan_line"):
            busy = self.state.scanning or (hasattr(self, "activity") and self.activity.count() > 0)
            self.scan_line.setVisible(busy)

    def _activity_changed(self, count: int) -> None:
        self._scan_state()
        central = self.centralWidget()
        if central is not None:
            central.setProperty("toast_offset", self.activity.pill_height() + 10 if count else 0)
        for t in self.toasts:
            try:
                t.reposition()
            except RuntimeError:
                pass

    def _analysis_finished(self, a) -> None:
        # Tell the user when a deep scan they left running on another page is ready.
        if self.current == "drives" or a is not self.state.analysis:
            return
        self.show_toast(f"Deep scan of {a.root.path} finished · {human_size(a.root.size)}", "ok",
                        ("View", lambda: self.go("drives")))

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
        if hasattr(self, "activity"):
            try:
                self.activity.reposition()
            except RuntimeError:
                pass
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
        if self.tray is not None and not self._quitting:
            e.ignore()
            self.hide()
            if not self.state.settings.extra.get("tray_hint_shown"):
                self.state.settings.extra["tray_hint_shown"] = True
                self.state.settings.save()
                self.tray.showMessage(APP_NAME, "DriveShift keeps watching free space from here. Right-click the "
                                      "icon to quit.", QSystemTrayIcon.Information, 6000)
            return
        self.state.shutdown()
        super().closeEvent(e)
