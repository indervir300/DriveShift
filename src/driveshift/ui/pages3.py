"""Pages: Watchdog (what watches, talks or starts by itself) and Privacy (activity traces, data sharing)."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QMessageBox,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import observations, privacy, privacy_tools, watchdog
from ..core.fsutil import human_size
from ..core.winapi import is_admin, open_in_explorer, open_uri
from . import theme
from .file_icon import read_file_icon
from .icons import IconLabel, pixmap
from .pages import Page, make_table
from .state import AppState
from .widgets import (Callout, Card, ElidedLabel, EmptyState, SearchField, Segmented, Spinner, StatusText, button, clear_layout,
                      divider, hbox, label, vbox)
from .winstyle import apply_title_bar

LEVEL_TEXT = {watchdog.DANGER: ("Needs attention", "danger"), watchdog.WARN: ("Worth a look", "warn"),
              watchdog.INFO: ("Note", "info"), watchdog.OK: ("Looks normal", "ok")}
SENSOR_ICON = {"webcam": "camera", "microphone": "mic", "location": "location", "graphicsCaptureProgrammatic": "monitor",
               "graphicsCaptureWithoutBorder": "monitor", "userNotificationListener": "bell", "humanPresence": "eye"}
SENSOR_URI = {"webcam": "ms-settings:privacy-webcam", "microphone": "ms-settings:privacy-microphone",
              "location": "ms-settings:privacy-location",
              "graphicsCaptureProgrammatic": "ms-settings:privacy-graphicscaptureprogrammatic",
              "graphicsCaptureWithoutBorder": "ms-settings:privacy-graphicscapturewithoutborder",
              "userNotificationListener": "ms-settings:privacy-notifications",
              "humanPresence": "ms-settings:privacy-presence"}
KIND_TEXT = {"run": "Run key", "startup": "Startup folder", "task": "Scheduled task", "service": "Service",
             "winlogon": "Winlogon", "ifeo": "Program hijack", "appinit": "AppInit DLL", "wmi": "WMI subscription"}


def _ago(t: float) -> str:
    if not t:
        return "never"
    d = time.time() - t
    if d < 90:
        return "just now"
    if d < 3600:
        return f"{int(d / 60)} min ago"
    if d < 86400:
        return f"{int(d / 3600)} h ago"
    if d < 86400 * 60:
        return f"{int(d / 86400)} days ago"
    return time.strftime("%d %b %Y", time.localtime(t))


def _when(t: float) -> str:
    return time.strftime("%d %b %Y  %H:%M", time.localtime(t)) if t else ""


def _open(uri: str) -> None:
    try:
        if uri.startswith("file:"):
            open_in_explorer(os.path.dirname(uri[5:]))
        else:
            open_uri(uri[5:] if uri.startswith("open:") else uri)
    except OSError:
        pass


def _icon_btn(icon_name: str, tip: str, fn) -> QWidget:
    b = button("", icon_name, "ghost", icon_only=True, tooltip=tip)
    b.setFixedSize(26, 26)
    b.clicked.connect(fn)
    return b


def _reveal(path: str):
    return lambda: open_in_explorer(path if os.path.isdir(path) else os.path.dirname(path))


def _reasons(reasons) -> QWidget | None:
    if not reasons:
        return None
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 0)
    lay.setSpacing(2)
    seen = set()
    for lvl, text in reasons:
        if text in seen:
            continue
        seen.add(text)
        lay.addLayout(hbox(IconLabel("alert" if lvl in (watchdog.WARN, watchdog.DANGER) else "info",
                                     theme.state_color({"danger": "danger", "warn": "warn"}.get(lvl, "muted")), 12),
                           label(text, "caption", wrap=True), spacing=6))
    return w


class _Section:
    """Heading + card with rows separated by dividers."""

    def __init__(self, body: QVBoxLayout, title: str, subtitle: str = "", side: QWidget | None = None):
        head = hbox(label(title, "section"), None, spacing=8)
        if side is not None:
            head.addWidget(side)
        body.addLayout(head)
        if subtitle:
            body.addWidget(label(subtitle, "secondary", wrap=True))
        self.card = Card((0, 4, 0, 4), 0)
        body.addWidget(self.card)
        self.n = 0

    def clear(self):
        clear_layout(self.card.lay)
        self.n = 0

    def add(self, w):
        if self.n:
            self.card.add(divider())
        self.card.add(w)
        self.n += 1

    def message(self, text: str, icon_name: str = "check-circle", state: str = "ok"):
        self.add(hbox(IconLabel(icon_name, theme.state_color(state), 16), label(text, "secondary", wrap=True), None,
                      margins=(20, 14, 20, 14), spacing=10))


class _AppIcon(QFrame):
    def __init__(self, path: str, fallback: str):
        super().__init__()
        self.path = path
        self.fallback = fallback
        self.setFixedSize(32, 32)
        pal = theme.current()
        self.setStyleSheet(f"background: {pal.hover}; border: 1px solid {pal.border}; border-radius: 7px;")

    def paintEvent(self, event):
        super().paintEvent(event)
        art = read_file_icon(self.path, fixed_drive_only=True) if self.path else None
        if art is not None and not art.isNull():
            icon, edge = QPixmap.fromImage(art), 22
        else:
            icon, edge = pixmap(self.fallback, theme.current().text2, 16, self.devicePixelRatioF()), 16
        inset = (self.width() - edge) // 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(QRect(inset, inset, edge, edge), icon)


def _row(icon_name: str, title: str, sub: str, right: list, reasons=None, icon_color: str | None = None,
         title_extra: QWidget | None = None, *, app_path: str | None = None) -> QFrame:
    row = QFrame()
    row.setObjectName("Row")
    lay = QHBoxLayout(row)
    lay.setContentsMargins(20, 11, 16, 11)
    lay.setSpacing(12)
    glyph = (IconLabel(icon_name, icon_color or theme.current().text2, 18) if app_path is None
             else _AppIcon(app_path, icon_name))
    lay.addWidget(glyph, 0, Qt.AlignTop)
    col = vbox(spacing=2)
    t = hbox(label(title, "strong", wrap=app_path is not None), spacing=8)
    if title_extra is not None:
        t.addWidget(title_extra)
    t.addStretch(1)
    col.addLayout(t)
    if sub:
        col.addWidget(ElidedLabel(sub, "caption"))
    r = _reasons(reasons)
    if r:
        col.addWidget(r)
    lay.addLayout(col, 1)
    for w in right:
        if isinstance(w, QWidget):
            lay.addWidget(w, 0, Qt.AlignVCenter)
        else:
            lay.addLayout(w)
    return row


def _badge(text: str, state: str) -> QWidget:
    pal = theme.current()
    color = theme.state_color(state)
    lab = label(text)
    lab.setStyleSheet(f"color: {color}; border: 1px solid {theme.rgba(color, 0.45)}; background: "
                      f"{theme.rgba(color, 0.10)}; border-radius: 4px; padding: 1px 6px; font-size: 11px; "
                      f"font-weight: 600;")
    _ = pal
    return lab


# ================================================================== Watchdog
class WatchdogPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Watchdog", "What on this PC uses your camera and microphone, talks to the internet, "
                                            "or starts by itself. Read-only: nothing changes unless you choose to.")
        self.scan_btn = button("Scan again", "refresh")
        self.scan_btn.clicked.connect(self.start)
        self.passport_btn = button("Program passport", "search")
        self.passport_btn.clicked.connect(self._passport)
        self.passport_btn.setEnabled(False)
        self.actions.addWidget(self.passport_btn)
        self.actions.addWidget(self.scan_btn)
        self.status = Callout("Starting...", "info", "radar")
        self.body.addWidget(self.status)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.m_attention = self._metric(row, "Needs attention")
        self.m_look = self._metric(row, "Worth a look")
        self.m_sensors = self._metric(row, "Camera or mic in use")
        self.m_online = self._metric(row, "Programs online")
        self.body.addLayout(row)

        alerts = QCheckBox("Tray alerts for Watchdog changes")
        alerts.setChecked(bool(state.settings.extra.get("watchdog_alerts")))
        alerts.toggled.connect(self._set_alerts)
        self.watchdog_delta = _Section(self.body, "Changes since the previous scan", "", alerts)

        self.search = SearchField("Search apps, startup entries or extensions")
        self.search.setAccessibleName("Search Watchdog findings")
        self.body.addWidget(self.search)
        self._search_timer = QTimer(self, singleShot=True, interval=160)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        self._search_timer.timeout.connect(self._render_report)

        self.s_sensors = _Section(self.body, "Camera, microphone, location and screen",
                                  "Windows logs every app that uses these. Apps that are using one right now are "
                                  "listed first.")
        self.s_net = _Section(self.body, "Programs talking to the internet",
                              "Live connections right now, and programs that accept connections from the network.")
        self.auto_filter = Segmented([("review", "Needs review"), ("third", "Not Microsoft"), ("all", "All")])
        self.auto_filter.changed.connect(lambda _: self._render_autoruns())
        self.s_auto = _Section(self.body, "Starts automatically", "Startup programs, scheduled tasks, services and "
                               "the places malware hides to survive a restart.", self.auto_filter)
        self.s_tools = _Section(self.body, "Remote access and monitoring software",
                                "Programs that let someone see or control this PC, or record keystrokes and screens.")
        self.s_ext = _Section(self.body, "Browser extensions", "Extensions see what you do in the browser. Broad "
                              "access is normal for some (password managers, ad blockers) but worth knowing.")
        self.s_checks = _Section(self.body, "Network and protection")
        self.body.addStretch(1)
        self.listen(state.watchdog_step, self._step)
        self.listen(state.watchdog_done, self._done)
        self.listen(state.watchdog_failed, self._scan_failed)
        if state.watchdog is not None:
            self._done(state.watchdog)
        elif not state.watchdog_running:
            self.start()
        else:
            self._busy(True)

    def _scan_failed(self, message):
        self._busy(False)
        self.status.set("Scan could not finish · " + message, "warn")

    def _set_alerts(self, enabled):
        self.state.settings.extra["watchdog_alerts"] = enabled
        self.state.settings.save()
        if enabled and not self.state.settings.extra.get("tray"):
            QMessageBox.information(self, "Watchdog alerts", "Enable the notification-area tray in Settings for background alerts.")

    def _passport(self):
        report = self.state.watchdog
        if report is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Program passport")
        dlg.resize(660, 470)
        content = QVBoxLayout(dlg)
        app = QComboBox()
        app.setAccessibleName("Observed application")
        app.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for path, name in sorted(observations.observed_apps(report).items(), key=lambda row: row[1].casefold()):
            app.addItem(f"{name} · {path}", path)
        content.addWidget(app)
        table = make_table(["Signal", "Value"], [1])
        table.setAccessibleName("Recorded details for the selected application")
        content.addWidget(table, 1)

        def show():
            path = app.currentData()
            tracked = {i.path: i.size for i in self.state.items.values() if i.size}
            details = observations.program_details(report, path, tracked) if path else {}
            table.setRowCount(len(details))
            for row, (key, value) in enumerate(details.items()):
                table.setItem(row, 0, QTableWidgetItem(key))
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                table.setItem(row, 1, item)

        app.currentIndexChanged.connect(show)
        show()
        dlg.exec()

    @staticmethod
    def _metric(row, caption):
        card = Card((18, 14, 18, 14), 4)
        card.add(ElidedLabel(caption, "label", Qt.ElideRight))
        v = label("—", "value")
        card.add(v)
        s = ElidedLabel("", "caption", Qt.ElideRight)
        card.add(s)
        row.addWidget(card, 1)
        return v, s

    def _busy(self, on: bool):
        self.scan_btn.setEnabled(not on)
        self.scan_btn.setText("Scanning..." if on else "Scan again")

    def start(self):
        if self.state.watchdog_running:
            return
        self._busy(True)
        self.status.set("Scanning...", "info", "radar")
        self.state.start_watchdog()

    def _step(self, text: str):
        self.status.set(text + "...", "info", "radar")

    def _done(self, r: watchdog.Report):
        self._search_timer.stop()
        read_file_icon.cache_clear()
        self._busy(False)
        self.passport_btn.setEnabled(bool(observations.observed_apps(r)))
        self.watchdog_delta.clear()
        changes = self.state.watchdog_changes
        if changes is None:
            self.watchdog_delta.message("The Watchdog snapshot could not be saved.", "info", "info")
        elif changes.previous is None:
            self.watchdog_delta.message("Baseline saved. Scan again to compare changes.", "info", "info")
        else:
            items = (*changes.sensors, *changes.added)
            self.watchdog_delta.message(f"{len(items)} changes observed since {_when(changes.previous)}.", "info", "info")
            for item in items[:15]:
                self.watchdog_delta.add(_row("history", item, "", []))
            if len(items) > 15:
                self.watchdog_delta.message(f"{len(items) - 15} more changes recorded.", "info", "info")
        c = r.counts()
        in_use = [u for s in r.sensors for u in s.uses if u.in_use]
        online = [n for n in r.network if n.remotes]
        pal = theme.current()
        self.m_attention[0].setText(str(c[watchdog.DANGER]))
        self.m_attention[0].setStyleSheet(f"color: {pal.danger};" if c[watchdog.DANGER] else "")
        self.m_attention[1].setText("Unusual activity")
        self.m_look[0].setText(str(c[watchdog.WARN]))
        self.m_look[1].setText("Items to review")
        self.m_sensors[0].setText(str(len(in_use)) if in_use else "None")
        self.m_sensors[0].setStyleSheet(f"color: {pal.danger};" if in_use else "")
        self.m_sensors[1].setText(", ".join(sorted({u.label for u in in_use})) or "Nothing is recording now")
        self.m_online[0].setText(str(len(online)))
        connections = sum(len(n.remotes) for n in online)
        self.m_online[1].setText(f"{connections} {'connection' if connections == 1 else 'connections'}")
        if c[watchdog.DANGER]:
            self.status.set(f"<b>{c[watchdog.DANGER]} finding(s) need your attention.</b> Each one says why. A "
                            "finding is not proof of malware; check that you recognise the program.", "danger")
        elif c[watchdog.WARN]:
            self.status.set(f"<b>Nothing alarming.</b> {c[watchdog.WARN]} item(s) are worth a look. Scanned in "
                            f"{r.seconds:.0f} s.", "ok")
        else:
            self.status.set(f"<b>Nothing unusual found.</b> Scanned in {r.seconds:.0f} s.", "ok")
        self._render_report()

    def _render_report(self):
        r = self.state.watchdog
        if r is None:
            return
        self._render_sensors(r)
        self._render_net(r)
        self._render_autoruns()
        self._render_tools(r)
        self._render_ext(r)
        self._render_checks(r)

    def _matches(self, *fields: str) -> bool:
        query = self.search.text().strip().casefold()
        return not query or query in " ".join(fields).casefold()

    def _empty(self, section: _Section, text: str):
        if self.search.text().strip():
            section.message("No matches in this section.", "search", "muted")
        else:
            section.message(text)

    # ----------------------------------------------------------- sensors
    def _render_sensors(self, r):
        s = self.s_sensors
        s.clear()
        any_rows = False
        for st in r.sensors:
            seen, uses = set(), []
            for u in st.uses:                      # one row per app, newest first (in-use sorts first)
                name = watchdog.describe_app(u.path, r.facts) if not u.packaged else u.app
                if name.casefold() not in seen and self._matches(name, u.path, st.label):
                    seen.add(name.casefold())
                    uses.append((name, u))
            if not uses:
                continue
            any_rows = True
            head = QFrame()
            hl = QHBoxLayout(head)
            hl.setContentsMargins(20, 12, 16, 6)
            hl.setSpacing(10)
            hl.addWidget(IconLabel(SENSOR_ICON.get(st.sensor, "eye"), theme.current().text, 18))
            hl.addWidget(label(st.label, "strong"))
            hl.addWidget(StatusText("Allowed" if st.allowed else "Blocked", "info" if st.allowed else "muted"))
            hl.addStretch(1)
            hl.addWidget(label(f"{len(uses)} app(s) used it", "caption"))
            b = button("Settings", "external", "ghost")
            b.clicked.connect(lambda _=False, u=SENSOR_URI.get(st.sensor, "ms-settings:privacy"): _open(u))
            hl.addWidget(b)
            s.add(head)
            for name, u in uses[:6]:
                dur = ""
                if u.last_stop > u.last_start > 0:
                    sec = u.last_stop - u.last_start
                    dur = "" if sec < 1 else f"  ·  for {int(sec)} s" if sec < 120 else f"  ·  for {int(sec / 60)} min"
                when = "In use now" if u.in_use else f"Last used {_ago(u.last_start)}{dur}"
                right = [label(_when(u.last_start), "caption")]
                if not u.packaged and os.path.exists(u.path):
                    right.append(_icon_btn("external", "Show in File Explorer", _reveal(u.path)))
                extra = _badge("IN USE NOW", "danger") if u.in_use else None
                sub = f"{when}  ·  {u.path}" + ("" if u.exists else "  ·  no longer installed")
                row = _row("monitor", name, sub, right, title_extra=extra, app_path="" if u.packaged else u.path)
                row.layout().setContentsMargins(46, 6, 16, 6)
                s.card.add(row)
            if len(uses) > 6:
                more = label(f"      + {len(uses) - 6} more in Windows Settings", "caption")
                more.setContentsMargins(46, 0, 0, 8)
                s.card.add(more)
        if not any_rows:
            self._empty(s, "No app has used the camera, microphone, location or screen capture.")

    # ----------------------------------------------------------- network
    def _render_net(self, r):
        s = self.s_net
        s.clear()
        items = []
        for n in r.network:
            names = [n.name, n.path]
            if n.facts:
                names.extend((n.facts.desc, n.facts.signer))
            if (n.remotes or n.level != watchdog.OK) and self._matches(*names):
                items.append(n)
        if not items:
            self._empty(s, "No program has an internet connection right now.")
            return
        for n in items[:40]:
            f = n.facts
            title = (f.desc if f and f.desc else n.name)
            who = f.signer if f and f.signed else ("Unsigned" if f and f.status == "NotSigned" else "")
            parts = [n.name + (f"  ·  PID {n.pid}" if n.pid else "")]
            if who:
                parts.append(who)
            if n.remotes:
                parts.append(f"{len(n.remotes)} internet connection(s)")
            if n.exposed_ports:
                parts.append("listening on " + ", ".join(map(str, n.exposed_ports[:5])))
            conns = label(f"{len(n.remotes)}", "size")
            conns.setToolTip("\n".join(f"{a}:{p}" for a, p in n.remotes[:30]) or "No internet connections")
            right = [conns]
            if n.path:
                right.append(_icon_btn("external", "Show in File Explorer", _reveal(n.path)))
            right.append(_icon_btn("copy", "Copy remote addresses", lambda _=False, n=n: QGuiApplication.clipboard()
                                   .setText("\n".join(f"{a}:{p}" for a, p in n.remotes))))
            extra = _badge(LEVEL_TEXT[n.level][0], LEVEL_TEXT[n.level][1]) if n.level in (watchdog.WARN,
                                                                                          watchdog.DANGER) else None
            s.add(_row("globe", title, "  ·  ".join(parts), right,
                       [x for x in n.reasons if x[0] != watchdog.OK], title_extra=extra, app_path=n.path))

    # ----------------------------------------------------------- autoruns
    def _render_autoruns(self):
        r = self.state.watchdog
        s = self.s_auto
        if r is None:
            return
        s.clear()
        mode = self.auto_filter.value()
        items = [a for a in r.autoruns if self._matches(a.name, a.publisher, a.command, KIND_TEXT.get(a.kind, a.kind))]
        if mode == "review":
            items = [a for a in items if a.level in (watchdog.WARN, watchdog.DANGER) or
                     (a.level == watchdog.INFO and a.kind in ("run", "startup"))]
        elif mode == "third":
            items = [a for a in items if not a.microsoft and not a.extra.get("microsoft_path")]
        items = sorted(items, key=lambda a: (watchdog.RANK[a.level], not a.enabled, a.kind, a.name.lower()))
        if not items:
            self._empty(s, "Nothing here needs review." if mode == "review" else "No entries.")
        for a in items[:150]:
            pub = a.publisher or ("Microsoft" if a.extra.get("microsoft_path") else "Unknown publisher")
            sub = f"{KIND_TEXT.get(a.kind, a.kind)}  ·  {pub}  ·  {a.command}"
            right = []
            if not a.enabled:
                right.append(StatusText("Disabled", "muted"))
            if a.kind in ("run", "startup") and a.extra.get("approved"):
                t = button("Enable" if not a.enabled else "Disable")
                t.setToolTip("Same switch as Task Manager > Startup apps. Reversible.")
                t.clicked.connect(lambda _=False, a=a: self._toggle(a))
                right.append(t)
            if a.exe and os.path.isabs(a.exe):
                right.append(_icon_btn("external", "Show in File Explorer", _reveal(a.exe)))
            right.append(_icon_btn("copy", "Copy command", lambda _=False, a=a: QGuiApplication.clipboard()
                                   .setText(a.command)))
            extra = _badge(LEVEL_TEXT[a.level][0], LEVEL_TEXT[a.level][1]) if a.level in (watchdog.WARN,
                                                                                          watchdog.DANGER) else None
            name = a.name if a.kind != "task" else a.extra.get("task", a.name)
            s.add(_row("power", name, sub, right, a.reasons, title_extra=extra, app_path=a.exe))
        if len(items) > 150:
            s.message(f"{len(items) - 150} more not shown.", "info", "info")

    def _toggle(self, a: watchdog.Autorun):
        if watchdog.startup_switch_needs_admin(a) and not is_admin():
            QMessageBox.information(self, "DriveShift", "This entry is set for all users. Restart DriveShift as "
                                    "administrator (Settings) or use Task Manager > Startup apps.")
            return
        try:
            watchdog.set_startup_enabled(a, not a.enabled)
        except OSError as exc:
            QMessageBox.warning(self, "DriveShift", f"Could not change it: {exc}")
            return
        a.enabled = not a.enabled
        self._render_autoruns()
        self.window().show_toast(f"{'Enabled' if a.enabled else 'Disabled'} {a.name} at startup", "ok")

    # ----------------------------------------------------------- tools / ext / checks
    def _render_tools(self, r):
        s = self.s_tools
        s.clear()
        tools = [t for t in r.tools if self._matches(t.name, *t.running, *t.installed)]
        if not tools:
            self._empty(s, "No remote-access, keylogging or employee-monitoring software found.")
            return
        for t in tools:
            kind = "Monitoring / keylogging" if t.category == "monitor" else "Remote access"
            bits = [kind]
            if t.running:
                bits.append("running now")
            if t.installed:
                bits.append("installed: " + ", ".join(t.installed[:2]))
            if t.autostart:
                bits.append("starts with Windows")
            reasons = []
            if t.category == "monitor":
                reasons.append((watchdog.DANGER if t.running else watchdog.WARN,
                                "Can record what you type and see. If you did not install it, someone else did."))
            elif t.running:
                reasons.append((watchdog.INFO, "Someone with its ID and password can connect to this PC."))
            path = next((p for p in t.running if os.path.isabs(p)), "")
            right = [_icon_btn("external", "Show in File Explorer", _reveal(path))] if path else []
            s.add(_row("eye", t.name, "  ·  ".join(bits), right, reasons,
                       title_extra=_badge(LEVEL_TEXT[t.level][0], LEVEL_TEXT[t.level][1]), app_path=path))

    def _render_ext(self, r):
        s = self.s_ext
        s.clear()
        extensions = [e for e in r.extensions if self._matches(e.name, e.browser, e.profile, e.id)]
        if not extensions:
            self._empty(s, "No browser extensions found.")
            return
        for e in extensions:
            bits = [f"{e.browser} · {e.profile}", f"v{e.version}"]
            if not e.enabled:
                bits.append("disabled")
            extra = _badge(LEVEL_TEXT[e.level][0], LEVEL_TEXT[e.level][1]) if e.enabled and e.level in (
                watchdog.WARN, watchdog.DANGER) else None
            right = [_icon_btn("external", "Open the extension's folder", _reveal(e.path))]
            s.add(_row("puzzle", e.name, "  ·  ".join(bits), right, e.reasons if e.enabled else [], title_extra=extra,
                       app_path=""))

    def _render_checks(self, r):
        s = self.s_checks
        s.clear()
        icon = {watchdog.OK: "check-circle", watchdog.INFO: "info", watchdog.WARN: "alert", watchdog.DANGER: "x-circle"}
        state = {watchdog.OK: "ok", watchdog.INFO: "info", watchdog.WARN: "warn", watchdog.DANGER: "danger"}
        checks = [c for c in r.checks if self._matches(c.title, c.detail)]
        if not checks:
            self._empty(s, "No network or protection checks available.")
        for c in checks:
            right = []
            if c.action:
                b = button("Open", "external", "ghost")
                b.clicked.connect(lambda _=False, a=c.action: _open(a))
                right.append(b)
            s.add(_row(icon[c.level], c.title, c.detail, right, icon_color=theme.state_color(state[c.level])))


# ================================================================== Privacy
class EntriesDialog(QDialog):
    def __init__(self, parent, t: privacy.Trace):
        super().__init__(parent)
        self.setWindowTitle(f"{t.title} - DriveShift")
        self.resize(820, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)
        head = label(t.title)
        head.setStyleSheet("font-size: 18px; font-weight: 600;")
        lay.addWidget(head)
        lay.addWidget(label(t.description, "secondary", wrap=True))
        cols = ["Item", "Details", "When", "Count"]
        tab = make_table(cols, [1])
        tab.setRowCount(len(t.entries))
        from PySide6.QtWidgets import QTableWidgetItem
        for i, e in enumerate(t.entries):
            for j, v in enumerate((e.text, e.detail, _when(e.when), str(e.count) if e.count else "")):
                it = QTableWidgetItem(v)
                it.setToolTip(v)
                tab.setItem(i, j, it)
        lay.addWidget(tab, 1)
        close = button("Close", variant="primary")
        close.clicked.connect(self.accept)
        lay.addLayout(hbox(label(f"{len(t.entries)} entries", "caption"), None, close))

    def showEvent(self, e):
        super().showEvent(e)
        apply_title_bar(self, caption=theme.current().base)


class PrivacyPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Privacy", "The traces Windows keeps about what you do, and the switches that share "
                                           "data with Microsoft and advertisers.")
        self.refresh_btn = button("Refresh", "refresh")
        self.refresh_btn.clicked.connect(self.start)
        self.actions.addWidget(self.refresh_btn)
        self.status = Callout("Reading traces...", "info", "fingerprint")
        self.body.addWidget(self.status)
        self.s_traces = _Section(self.body, "Activity traces", "Clearing keeps a backup: registry traces are exported "
                                 "to a .reg file and file traces are moved, so every clear can be undone below.")
        self.s_settings = _Section(self.body, "Data sharing", "Per-user switches can be turned off here and restored "
                                   "later. Machine-wide ones open the matching Windows Settings page.")
        profile = QComboBox()
        profile.addItems(list(privacy_tools.PROFILES))
        profile.setAccessibleName("Privacy profile")
        preview = button("Preview profile", "shield")
        preview.clicked.connect(lambda: self._preview_profile(profile.currentText()))
        self.restore_profile = button("Restore profile settings", "undo", "ghost")
        self.restore_profile.clicked.connect(self._restore_profile)
        self.s_profiles = _Section(self.body, "Privacy profiles", "Review the affected per-user settings before applying.")
        self.s_profiles.add(hbox(profile, preview, self.restore_profile, None, margins=(16, 8, 16, 8)))
        self.restore_profile.setEnabled(privacy_tools.has_profile_backup())
        self.secret_scan = button("Choose folder", "search")
        self.secret_scan.clicked.connect(self._secret_scan)
        self.s_secrets = _Section(self.body, "Local secret check", "Scan configuration files in a folder you choose. "
                                  "Results show paths and possible secret types.", self.secret_scan)
        bf = button("Open folder", "external", "ghost")
        bf.clicked.connect(lambda: open_in_explorer(privacy.backup_dir()))
        self.s_backups = _Section(self.body, "Backups", "", bf)
        self.body.addStretch(1)
        self.listen(state.privacy_done, self._done)
        self.listen(state.tool_changed, self._secret_changed)
        self._secret_changed("secrets")
        if state.privacy is not None:
            self._done(state.privacy)
        else:
            self.start()

    def start(self):
        self.refresh_btn.setEnabled(False)
        self.state.start_privacy()

    def _done(self, res):
        traces, settings, backups = res
        self.refresh_btn.setEnabled(True)
        records = sum(t.count for t in traces)
        places = sum(1 for t in traces if t.count)
        on = [s for s in settings if s.state == "on"]
        self.status.set(f"Windows keeps <b>{records:,} records</b> of your activity in {places} places on this PC. "
                        f"{len(on)} data-sharing switch(es) are on.", "info", "fingerprint")
        self._render_traces(traces)
        self._render_settings(settings)
        self._render_backups(backups)
        self.restore_profile.setEnabled(privacy_tools.has_profile_backup())

    def _preview_profile(self, name):
        affected = privacy_tools.profile_preview(name, privacy.settings())
        if not affected:
            QMessageBox.information(self, name, "There are no enabled settings to change in this profile.")
            return
        text = "Turn off these settings? DriveShift saves their current values first.\n\n"
        text += "\n".join(f"• {setting.title}" for setting in affected)
        if QMessageBox.question(self, f"{name} profile", text, QMessageBox.Yes | QMessageBox.Cancel,
                                QMessageBox.Cancel) == QMessageBox.Yes:
            try:
                privacy_tools.apply_profile(affected)
                self.start()
            except (OSError, ValueError) as exc:
                self.restore_profile.setEnabled(privacy_tools.has_profile_backup())
                QMessageBox.warning(self, "Could not apply profile", str(exc))

    def _restore_profile(self):
        if QMessageBox.question(self, "Restore profile settings", "Restore the values saved before applying a profile?",
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            restored, skipped = privacy_tools.restore_profile()
            self.start()
            QMessageBox.information(self, "Profile settings", f"Restored {restored} values. {skipped} changed values were left as is.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not restore profile", str(exc))

    def _secret_scan(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a project or configuration folder")
        if path:
            self.state.run_tool("secrets", privacy_tools.secret_check, path)

    def _secret_changed(self, key):
        if key != "secrets":
            return
        busy = self.state.tool_running(key)
        self.secret_scan.setEnabled(not busy)
        self.s_secrets.clear()
        if busy:
            self.s_secrets.message("Checking files…", "search", "info")
            return
        if error := self.state.tool_errors.get(key):
            self.s_secrets.message(f"Could not scan · {error}", "alert", "warn")
            return
        result = self.state.tool_results.get(key)
        if result is None:
            self.s_secrets.message("Choose a folder to start.", "search", "muted")
            return
        hits, files = result
        self.s_secrets.message(f"{len(hits):,} possible findings in {files:,} files checked.", "info", "info")
        for path, kind in hits[:50]:
            self.s_secrets.add(_row("lock", kind, path, []))
        if len(hits) > 50:
            self.s_secrets.message("Showing the first 50 findings.", "info", "info")

    def _render_traces(self, traces):
        s = self.s_traces
        s.clear()
        for t in sorted(traces, key=lambda t: (t.empty, not t.clear)):
            stat = []
            if t.count:
                stat.append(f"{t.count:,} entr{'y' if t.count == 1 else 'ies'}")
            if t.size:
                stat.append(human_size(t.size))
            right = [label("  ·  ".join(stat) or "Empty", "size" if stat else "caption")]
            if t.entries:
                v = button("View")
                v.clicked.connect(lambda _=False, t=t: EntriesDialog(self, t).exec())
                right.append(v)
            if t.clear and not t.empty:
                c = button("Clear...", "trash")
                c.clicked.connect(lambda _=False, t=t: self._clear(t))
                right.append(c)
            elif t.setting:
                o = button("Settings", "external", "ghost")
                o.clicked.connect(lambda _=False, u=t.setting: _open(u))
                right.append(o)
            sub = t.description + (f"  {t.note}" if t.note else "")
            row = _row(t.icon, t.title, "", right)
            col = row.layout().itemAt(1).layout()
            col.addWidget(label(sub, "caption", wrap=True))
            s.add(row)

    def _clear(self, t: privacy.Trace):
        how = {"registry": "The registry entries are exported to a .reg backup first, then removed.",
               "files": "The files are moved to a backup folder, not deleted.",
               "cache": "Cache files are deleted. Files Windows has open are skipped."}[t.clear]
        msg = f"Clear '{t.title}' ({t.count:,} entries)?\n\n{how}"
        if t.caution:
            msg += f"\n\nSide effect: {t.caution}"
        if QMessageBox.question(self, "Clear trace", msg) != QMessageBox.Yes:
            return
        try:
            res = privacy.clear_trace(t)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "DriveShift", f"Could not clear it: {exc}")
            return
        text = f"Cleared {t.title.lower()}"
        if res.get("skipped"):
            text += f" ({res['skipped']} in use, skipped)"
        self.window().show_toast(text, "ok")
        self.start()

    def _render_settings(self, settings):
        s = self.s_settings
        s.clear()
        for st in settings:
            right = []
            state = {"on": ("On", "warn"), "off": ("Off", "ok")}.get(st.state, ("Unknown", "muted"))
            right.append(StatusText(*state))
            if st.switchable and st.state == "on":
                b = button("Turn off")
                b.clicked.connect(lambda _=False, st=st: self._turn_off(st))
                right.append(b)
            if st.switchable and privacy.can_restore(st):
                r = button("Restore", "undo", "ghost")
                r.setToolTip("Put back the value it had before DriveShift changed it")
                r.clicked.connect(lambda _=False, st=st: self._restore(st))
                right.append(r)
            o = _icon_btn("external", "Open in Windows Settings", lambda _=False, u=st.uri: _open(u))
            right.append(o)
            sub = st.description + (f"  {st.machine}" if st.machine else "")
            row = _row("lock", st.title, "", right)
            row.layout().itemAt(1).layout().addWidget(label(sub, "caption", wrap=True))
            s.add(row)

    def _turn_off(self, st):
        try:
            privacy.turn_off(st)
        except OSError as exc:
            QMessageBox.warning(self, "DriveShift", f"Could not change it: {exc}")
            return
        self.window().show_toast(f"Turned off {st.title.lower()}. Some changes apply after signing in again.", "ok")
        self.start()

    def _restore(self, st):
        try:
            privacy.restore_setting(st)
        except OSError as exc:
            QMessageBox.warning(self, "DriveShift", f"Could not restore it: {exc}")
            return
        self.window().show_toast(f"Restored {st.title.lower()}", "ok")
        self.start()

    def _render_backups(self, backups):
        s = self.s_backups
        s.clear()
        items = [b for b in backups if b.kind in ("reg", "files")]
        if not items:
            s.message("No backups yet. Clearing a trace creates one here.", "info", "info")
            return
        for b in items[:30]:
            r = button("Restore", "undo")
            r.clicked.connect(lambda _=False, b=b: self._restore_backup(b))
            s.add(_row("save", b.trace_id, f"{_when(b.when)}  ·  {b.path}", [r]))

    def _restore_backup(self, b):
        if QMessageBox.question(self, "Restore backup", f"Put back the '{b.trace_id}' entries saved on "
                                f"{_when(b.when)}?") != QMessageBox.Yes:
            return
        ok = privacy.restore_backup(b)
        self.window().show_toast("Restored" if ok else "Restore failed", "ok" if ok else "danger")
        self.start()
