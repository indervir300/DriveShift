"""Pages: Watchdog (what watches, talks or starts by itself) and Privacy (activity traces, data sharing).

Both pages are split into tabs (only the open tab is laid out, so neither page becomes one endless scroll) and
every tab can be shown as a list or as a grid of cards. See ``sections.py``.
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QWidget, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QMessageBox,
                               QTableWidgetItem, QVBoxLayout)

from ..core import firewall, observations, privacy, privacy_tools, watchdog
from ..core.fsutil import human_size
from ..core.winapi import is_admin, open_in_explorer, open_uri
from . import theme
from .file_icon import read_file_icon
from .design import PageHero
from .icons import IconLabel
from .inspection_page import InspectPanel
from .pages import Page, make_table
from .sections import Entry, Section, TabSet, badge
from .state import AppState
from .widgets import SearchField, Segmented, StatusText, button, hbox, label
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


def _icon_btn(icon_name: str, tip: str, fn):
    b = button("", icon_name, "ghost", icon_only=True, tooltip=tip)
    b.setFixedSize(26, 26)
    b.clicked.connect(fn)
    return b


def _reveal(path: str):
    return lambda: open_in_explorer(path if os.path.isdir(path) else os.path.dirname(path))


def _level_badge(level):
    return badge(*LEVEL_TEXT[level]) if level in (watchdog.WARN, watchdog.DANGER) else None


# ================================================================== Watchdog
WATCHDOG_TABS = [("sensors", "Sensors"), ("network", "Online"), ("startup", "Startup"), ("remote", "Remote"),
                 ("extensions", "Extensions"), ("protection", "Firewall & protection"), ("changes", "Changes")]
FW_PROFILES = {"Domain": "Work network (domain)", "Private": "Home network (private)",
               "Public": "Public network (cafés, airports)"}


class WatchdogPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Security", "What on this PC uses your camera and microphone, talks to the internet, "
                                            "or starts by itself. Read-only: nothing changes unless you choose to.")
        self.scan_btn = button("Scan again", "refresh")
        self.scan_btn.clicked.connect(self.start)
        self.passport_btn = button("Program passport", "search")
        self.passport_btn.clicked.connect(self._passport)
        self.passport_btn.setEnabled(False)
        self.actions.addWidget(self.passport_btn)
        self.actions.addWidget(self.scan_btn)
        self.status = PageHero("radar")
        self.status.set("Starting the security scan...", "info")
        self.status.set_chips([("alert", "Needs attention", "—"), ("info", "Worth a look", "—"),
                               ("camera", "Camera or mic in use", "—"), ("globe", "Programs online", "—")])
        self.body.addWidget(self.status)

        self.search = SearchField("Search apps, startup entries or extensions")
        self.search.setAccessibleName("Search security findings")
        self.search.setFixedWidth(320)
        self._search_timer = QTimer(self, singleShot=True, interval=160)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        self._search_timer.timeout.connect(self._render_report)

        self.tabs = TabSet(self.body, state.settings, "watchdog", WATCHDOG_TABS, extra=self.search)
        self.tabs.mode_changed.connect(lambda _m: self._render_report())
        m, t = self.tabs.mode, self.tabs.layout
        self.s_sensors = Section(t("sensors"), "Camera, microphone, location and screen",
                                 "Windows logs every app that uses these. Apps that are using one right now are "
                                 "listed first.", mode=m, min_tile=280)
        self.s_net = Section(t("network"), "Programs talking to the internet",
                             "Live connections right now, and programs that accept connections from the network.",
                             mode=m)
        self.auto_filter = Segmented([("review", "Needs review"), ("third", "Not Microsoft"), ("all", "All")])
        self.auto_filter.changed.connect(lambda _: self._render_autoruns())
        self.s_auto = Section(t("startup"), "Starts automatically", "Startup programs, scheduled tasks, services and "
                              "the places malware hides to survive a restart.", self.auto_filter, mode=m)
        self.s_tools = Section(t("remote"), "Remote access and monitoring software",
                               "Programs that let someone see or control this PC, or record keystrokes and screens.",
                               mode=m)
        self.s_ext = Section(t("extensions"), "Browser extensions", "Extensions see what you do in the browser. Broad "
                             "access is normal for some (password managers, ad blockers) but worth knowing.", mode=m)
        fw_settings = button("Windows firewall settings", "external", "ghost")
        fw_settings.clicked.connect(lambda: _open("windowsdefender://network"))
        self.s_fw = Section(t("protection"), "Firewall status", "Windows Defender Firewall keeps a separate setting for "
                            "each kind of network. It should be on for all three.", fw_settings, mode=m, min_tile=260)
        self.fw_block_btn = button("Block a program…", "shield", "primary")
        self.fw_block_btn.clicked.connect(self._fw_pick)
        self.s_fw_apps = Section(t("protection"), "Programs blocked by DriveShift",
                                 "These programs cannot reach the network or be reached from it. DriveShift only lists "
                                 "and removes the rules it created; Windows asks for administrator permission for "
                                 "every change.", self.fw_block_btn, mode=m, min_tile=280)
        self.s_checks = Section(t("protection"), "Other network and protection checks",
                                "Hosts file, proxy, Remote Desktop, Defender status and exclusions.", mode=m)
        alerts = QCheckBox("Tray alerts for security changes")
        alerts.setChecked(bool(state.settings.extra.get("watchdog_alerts")))
        alerts.toggled.connect(self._set_alerts)
        self.watchdog_delta = Section(t("changes"), "Changes since the previous scan",
                                      "New startup entries, extensions and sensor use compared with the last scan.",
                                      alerts, mode=m)
        self.body.addStretch(1)
        self.listen(state.tool_changed, self._fw_tool)
        self.listen(state.watchdog_step, self._step)
        self.listen(state.watchdog_done, self._done)
        self.listen(state.watchdog_failed, self._scan_failed)
        if "firewall" not in state.tool_results:
            state.run_tool("firewall", firewall.read_state)
        self._render_firewall()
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
            QMessageBox.information(self, "Security alerts", "Enable the notification-area tray in Settings for background alerts.")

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

    def _hero_chips(self) -> None:
        r = self.state.watchdog
        if r is None:
            return
        c = r.counts()
        in_use = [u for s in r.sensors for u in s.uses if u.in_use]
        online = [n for n in r.network if n.remotes]
        connections = sum(len(n.remotes) for n in online)
        fw = self._fw_state()
        fw_off = [x.name for x in fw.profiles if not x.enabled] if fw else []
        self.status.set_chips([
            ("x-circle", "Needs attention", str(c[watchdog.DANGER]), "danger" if c[watchdog.DANGER] else "ok"),
            ("alert", "Worth a look", str(c[watchdog.WARN]), "warn" if c[watchdog.WARN] else "ok"),
            ("camera", "Camera or mic in use", ", ".join(sorted({u.label for u in in_use})) or "None",
             "danger" if in_use else "ok"),
            ("globe", "Programs online", f"{len(online)} · {connections} connection(s)", "info"),
            ("shield-check" if not fw_off else "alert", "Firewall",
             ("Off: " + ", ".join(fw_off)) if fw_off else "On" if fw else "—",
             "danger" if fw_off else "ok" if fw else "muted"),
        ])

    def _busy(self, on: bool):
        self.scan_btn.setEnabled(not on)
        self.scan_btn.setText("Scanning..." if on else "Scan again")

    def start(self):
        if self.state.watchdog_running:
            return
        self._busy(True)
        self.status.set("Scanning...", "info", "radar")
        self.state.start_watchdog()
        self.state.run_tool("firewall", firewall.read_state)

    def _step(self, text: str):
        self.status.set(text + "...", "info", "radar")

    def _done(self, r: watchdog.Report):
        self._search_timer.stop()
        read_file_icon.cache_clear()
        self._busy(False)
        self.passport_btn.setEnabled(bool(observations.observed_apps(r)))
        c = r.counts()
        self._hero_chips()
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
        self._render_changes()
        self._render_firewall()

    def _matches(self, *fields: str) -> bool:
        query = self.search.text().strip().casefold()
        return not query or query in " ".join(fields).casefold()

    def _empty(self, section: Section, text: str):
        if self.search.text().strip():
            section.message("No matches in this tab.", "search", "muted")
        else:
            section.message(text)

    # ----------------------------------------------------------- sensors
    def _render_sensors(self, r):
        s = self.s_sensors
        s.clear()
        grid = self.tabs.mode() == "grid"
        apps = 0
        for st in r.sensors:
            seen, uses = set(), []
            for u in st.uses:                      # one row per app, newest first (in-use sorts first)
                name = watchdog.describe_app(u.path, r.facts) if not u.packaged else u.app
                if name.casefold() not in seen and self._matches(name, u.path, st.label):
                    seen.add(name.casefold())
                    uses.append((name, u))
            if not uses:
                continue
            apps += len(uses)
            settings_btn = button("Settings", "external", "ghost")
            settings_btn.clicked.connect(lambda _=False, u=SENSOR_URI.get(st.sensor, "ms-settings:privacy"): _open(u))
            live = [name for name, u in uses if u.in_use]
            if grid:
                # one card per sensor: who used it, most recent first
                lines = [f"{name}  ·  {'in use now' if u.in_use else _ago(u.last_start)}" for name, u in uses[:4]]
                if len(uses) > 4:
                    lines.append(f"+ {len(uses) - 4} more")
                s.entry(Entry(SENSOR_ICON.get(st.sensor, "eye"), st.label, f"{len(uses)} app(s) used it",
                              "\n".join(lines), [settings_btn], icon_color=theme.current().text,
                              badge=badge("IN USE NOW", "danger") if live else None,
                              status=("Allowed", "info") if st.allowed else ("Blocked", "muted"),
                              value=str(len(uses)), value_tip="Apps that used it"))
                continue
            head = QFrame()
            hl = QHBoxLayout(head)
            hl.setContentsMargins(20, 12, 16, 6)
            hl.setSpacing(10)
            hl.addWidget(IconLabel(SENSOR_ICON.get(st.sensor, "eye"), theme.current().text, 18))
            hl.addWidget(label(st.label, "strong"))
            hl.addWidget(StatusText("Allowed" if st.allowed else "Blocked", "info" if st.allowed else "muted"))
            hl.addStretch(1)
            hl.addWidget(label(f"{len(uses)} app(s) used it", "caption"))
            hl.addWidget(settings_btn)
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
                sub = f"{when}  ·  {u.path}" + ("" if u.exists else "  ·  no longer installed")
                s.attach(Entry("monitor", name, sub, right=right, indent=26,
                               badge=badge("IN USE NOW", "danger") if u.in_use else None,
                               app_path="" if u.packaged else u.path))
            if len(uses) > 6:
                more = label(f"+ {len(uses) - 6} more in Windows Settings", "caption")
                more.setContentsMargins(72, 0, 0, 8)
                s.card.add(more)
        if not apps:
            self._empty(s, "No app has used the camera, microphone, location or screen capture.")
        self.tabs.set_count("sensors", apps)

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
        self.tabs.set_count("network", len(items))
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
            if n.exposed_ports:
                parts.append("listening on " + ", ".join(map(str, n.exposed_ports[:5])))
            right = []
            if n.path:
                right.append(_icon_btn("external", "Show in File Explorer", _reveal(n.path)))
            right.append(_icon_btn("copy", "Copy remote addresses", lambda _=False, n=n: QGuiApplication.clipboard()
                                   .setText("\n".join(f"{a}:{p}" for a, p in n.remotes))))
            if n.path and n.path.lower().endswith(".exe"):
                right.append(self._fw_button(n.path, f.desc if f and f.desc else n.name))
            s.entry(Entry("globe", title, "  ·  ".join(parts), right=right,
                          reasons=[x for x in n.reasons if x[0] != watchdog.OK], badge=_level_badge(n.level),
                          app_path=n.path, value=f"{len(n.remotes)}",
                          value_tip="Internet connections:\n" + ("\n".join(f"{a}:{p}" for a, p in n.remotes[:30])
                                                                  or "none")))
        if len(items) > 40:
            s.footer(label(f"{len(items) - 40} more not shown. Search to narrow the list.", "caption"))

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
        self.tabs.set_count("startup", len(items))
        if not items:
            self._empty(s, "Nothing here needs review." if mode == "review" else "No entries.")
        for a in items[:150]:
            pub = a.publisher or ("Microsoft" if a.extra.get("microsoft_path") else "Unknown publisher")
            sub = f"{KIND_TEXT.get(a.kind, a.kind)}  ·  {pub}  ·  {a.command}"
            right = []
            if a.kind in ("run", "startup") and a.extra.get("approved"):
                t = button("Enable" if not a.enabled else "Disable")
                t.setToolTip("Same switch as Task Manager > Startup apps. Reversible.")
                t.clicked.connect(lambda _=False, a=a: self._toggle(a))
                right.append(t)
            if a.exe and os.path.isabs(a.exe):
                right.append(_icon_btn("external", "Show in File Explorer", _reveal(a.exe)))
            right.append(_icon_btn("copy", "Copy command", lambda _=False, a=a: QGuiApplication.clipboard()
                                   .setText(a.command)))
            name = a.name if a.kind != "task" else a.extra.get("task", a.name)
            s.entry(Entry("power", name, sub, right=right, reasons=a.reasons, badge=_level_badge(a.level),
                          app_path=a.exe, status=None if a.enabled else ("Disabled", "muted")))
        if len(items) > 150:
            s.footer(label(f"{len(items) - 150} more not shown. Search to narrow the list.", "caption"))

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

    # ----------------------------------------------------------- tools / ext / checks / changes
    def _render_tools(self, r):
        s = self.s_tools
        s.clear()
        tools = [t for t in r.tools if self._matches(t.name, *t.running, *t.installed)]
        self.tabs.set_count("remote", len(tools))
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
            s.entry(Entry("eye", t.name, "  ·  ".join(bits), right=right, reasons=reasons,
                          badge=badge(*LEVEL_TEXT[t.level]), app_path=path))

    def _render_ext(self, r):
        s = self.s_ext
        s.clear()
        extensions = [e for e in r.extensions if self._matches(e.name, e.browser, e.profile, e.id)]
        self.tabs.set_count("extensions", len(extensions))
        if not extensions:
            self._empty(s, "No browser extensions found.")
            return
        for e in extensions:
            bits = [f"{e.browser} · {e.profile}", f"v{e.version}"]
            right = [_icon_btn("external", "Open the extension's folder", _reveal(e.path))]
            s.entry(Entry("puzzle", e.name, "  ·  ".join(bits), right=right, reasons=e.reasons if e.enabled else [],
                          badge=_level_badge(e.level) if e.enabled else None, app_path="",
                          status=None if e.enabled else ("Disabled", "muted")))

    def _render_checks(self, r):
        s = self.s_checks
        s.clear()
        icon = {watchdog.OK: "check-circle", watchdog.INFO: "info", watchdog.WARN: "alert", watchdog.DANGER: "x-circle"}
        state = {watchdog.OK: "ok", watchdog.INFO: "info", watchdog.WARN: "warn", watchdog.DANGER: "danger"}
        checks = [c for c in r.checks if self._matches(c.title, c.detail)]
        self._check_issues = sum(1 for c in checks if c.level in (watchdog.WARN, watchdog.DANGER))
        self._set_protection_count()
        if not checks:
            self._empty(s, "No network or protection checks available.")
        for c in checks:
            right = []
            if c.action:
                b = button("Open", "external", "ghost")
                b.clicked.connect(lambda _=False, a=c.action: _open(a))
                right.append(b)
            s.entry(Entry(icon[c.level], c.title, desc=c.detail, right=right,
                          icon_color=theme.state_color(state[c.level]), badge=_level_badge(c.level)))

    # ----------------------------------------------------------- firewall
    def _fw_state(self) -> firewall.FirewallState | None:
        return self.state.tool_results.get("firewall")

    def _fw_busy(self) -> bool:
        return self.state.tool_running("firewall-change")

    def _fw_tool(self, key: str) -> None:
        if key not in ("firewall", "firewall-change"):
            return
        if key == "firewall-change" and not self._fw_busy():
            if error := self.state.tool_errors.pop("firewall-change", None):
                QMessageBox.warning(self, "Firewall", error)
            elif isinstance(self.state.tool_results.get("firewall-change"), firewall.FirewallState):
                self.state.tool_results["firewall"] = self.state.tool_results.pop("firewall-change")
        self._render_firewall()
        if self.state.watchdog is not None:
            self._render_net(self.state.watchdog)
            self._hero_chips()

    def _fw_button(self, path: str, name: str) -> QWidget:
        st = self._fw_state()
        blocked = st.block_for(path) if st else None
        if blocked and blocked.directions:
            b = button("Blocked", "shield-check", "ghost", tooltip="Allow it again on the Firewall & protection tab")
            b.clicked.connect(lambda: self.tabs.select("protection"))
        else:
            b = button("Block", "shield", tooltip="Stop this program from using the network")
            b.clicked.connect(lambda _=False: self._fw_block(path, name))
        b.setEnabled(not self._fw_busy() and st is not None)
        return b

    def _fw_pick(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a program to block", os.environ.get("ProgramFiles", ""),
                                              "Programs (*.exe)")
        if path:
            self._fw_block(os.path.normpath(path), os.path.basename(path))

    def _fw_block(self, path: str, name: str) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Block in firewall")
        box.setIcon(QMessageBox.Question)
        box.setText(f"Block {name} from the network?")
        box.setInformativeText(f"{path}\n\nDriveShift adds Windows Firewall rules for this program. Windows asks for "
                               "administrator permission. You can allow it again on the Firewall & protection tab.")
        both = box.addButton("Block all traffic", QMessageBox.AcceptRole)
        out = box.addButton("Block outgoing only", QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(both)
        box.exec()
        picked = box.clickedButton()
        if picked not in (both, out):
            return
        directions = firewall.DIRECTIONS if picked is both else (firewall.OUTBOUND,)
        try:
            ops = firewall.block_ops(path, directions, self._fw_state())
        except firewall.FirewallError as exc:
            QMessageBox.warning(self, "Firewall", str(exc))
            return
        if not ops:
            QMessageBox.information(self, "Firewall", f"{name} is already blocked.")
            return
        self._fw_apply(ops)

    def _fw_allow(self, block: firewall.AppBlock) -> None:
        if QMessageBox.question(self, "Allow in firewall", f"Remove DriveShift's block rules for {block.name}?\n\n"
                                f"{block.program}") == QMessageBox.Yes:
            self._fw_apply(firewall.allow_ops(block))

    def _fw_apply(self, ops: list[dict]) -> None:
        self.state.run_tool("firewall-change", firewall.apply, ops)

    def _set_protection_count(self) -> None:
        n = getattr(self, "_fw_issues", 0) + getattr(self, "_check_issues", 0)
        self.tabs.set_count("protection", n or None)

    def _render_firewall(self) -> None:
        st = self._fw_state()
        busy = self._fw_busy()
        self.fw_block_btn.setEnabled(st is not None and not busy)
        s, a = self.s_fw, self.s_fw_apps
        s.clear()
        a.clear()
        if busy:
            s.message("Waiting for the firewall change. Approve the Windows permission prompt if it is open.",
                      "shield", "info")
        if st is None:
            if error := self.state.tool_errors.get("firewall"):
                s.message(f"Could not read the firewall · {error}", "alert", "warn")
            else:
                s.message("Reading the firewall...", "search", "info")
            return
        if not st.available:
            s.message("Windows did not report the firewall state. The Windows Defender Firewall service may be "
                      "stopped or managed by other security software.", "alert", "warn")
        off = [p for p in st.profiles if not p.enabled]
        self._fw_issues = len(off)
        self._set_protection_count()
        for p in st.profiles:
            inbound = "Unexpected incoming connections are blocked" if p.inbound == "Block" else \
                "Incoming connections are allowed by default"
            outbound = "programs may connect out" if p.outbound == "Allow" else "outgoing traffic is blocked by default"
            right = []
            if not p.enabled:
                on = button("Turn on", "shield-check", "primary")
                on.setEnabled(not busy)
                on.clicked.connect(lambda _=False, n=p.name: self._fw_apply(firewall.profile_on_ops([n])))
                right.append(on)
            s.entry(Entry("shield-check" if p.enabled else "alert", FW_PROFILES.get(p.name, p.name),
                          desc=f"{inbound}; {outbound}." if p.enabled else
                          "Off. Programs on this kind of network are not filtered at all.",
                          icon_color=theme.state_color("ok" if p.enabled else "danger"),
                          status=("On", "ok") if p.enabled else ("Off", "danger"), right=right))
        if not st.blocks:
            a.message("No program is blocked yet. Use Block a program…, or the Block button on the Online tab.",
                      "shield", "muted")
        for b in st.blocks:
            dirs = b.directions
            what = "all traffic" if len(dirs) == 2 else "outgoing traffic" if dirs == [firewall.OUTBOUND] else \
                "incoming traffic" if dirs else "rule turned off"
            allow = button("Allow again", "undo")
            allow.setEnabled(not busy)
            allow.clicked.connect(lambda _=False, b=b: self._fw_allow(b))
            exists = os.path.exists(os.path.expandvars(b.program))
            a.entry(Entry("shield", b.name, b.program, app_path=b.program if exists else None,
                          status=(f"Blocked · {what}", "danger" if dirs else "muted"),
                          desc="" if exists else "This program is no longer on disk.",
                          right=[_icon_btn("external", "Show in File Explorer", _reveal(b.program)), allow]
                          if exists else [allow]))

    def _render_changes(self):
        s = self.watchdog_delta
        s.clear()
        changes = self.state.watchdog_changes
        if changes is None:
            s.message("The security snapshot could not be saved.", "info", "info")
            self.tabs.set_count("changes", None)
            return
        if changes.previous is None:
            s.message("Baseline saved. Scan again to compare changes.", "info", "info")
            self.tabs.set_count("changes", None)
            return
        items = [i for i in (*changes.sensors, *changes.added) if self._matches(i)]
        self.tabs.set_count("changes", len(items))
        s.message(f"{len(items)} change(s) observed since {_when(changes.previous)}.", "info", "info")
        for item in items[:30]:
            s.entry(Entry("history", item))
        if len(items) > 30:
            s.footer(label(f"{len(items) - 30} more changes recorded.", "caption"))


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


PRIVACY_TABS = [("traces", "Activity traces"), ("sharing", "Data sharing"), ("tools", "Privacy profiles"),
                ("share", "Safe sharing"), ("backups", "Backups")]


class PrivacyPage(Page):
    def __init__(self, state: AppState):
        super().__init__(state, "Privacy", "The traces Windows keeps about what you do, and the switches that share "
                                           "data with Microsoft and advertisers.")
        self.refresh_btn = button("Refresh", "refresh")
        self.refresh_btn.clicked.connect(self.start)
        self.actions.addWidget(self.refresh_btn)
        self.status = PageHero("fingerprint")
        self.status.set("Reading what Windows records about you...", "info")
        self.body.addWidget(self.status)
        self.tabs = TabSet(self.body, state.settings, "privacy", PRIVACY_TABS, plain={"tools", "share"})
        self.tabs.mode_changed.connect(lambda _m: self._rerender())
        m, t = self.tabs.mode, self.tabs.layout
        self.s_traces = Section(t("traces"), "Activity traces", "Clearing keeps a backup: registry traces are exported "
                                "to a .reg file and file traces are moved, so every clear can be undone from the "
                                "Backups tab.", mode=m, min_tile=280)
        self.s_settings = Section(t("sharing"), "Data sharing", "Per-user switches can be turned off here and restored "
                                  "later. Machine-wide ones open the matching Windows Settings page.", mode=m,
                                  min_tile=280)
        profile = QComboBox()
        profile.addItems(list(privacy_tools.PROFILES))
        profile.setAccessibleName("Privacy profile")
        preview = button("Preview profile", "shield")
        preview.clicked.connect(lambda: self._preview_profile(profile.currentText()))
        self.restore_profile = button("Restore profile settings", "undo", "ghost")
        self.restore_profile.clicked.connect(self._restore_profile)
        self.s_profiles = Section(t("tools"), "Privacy profiles", "Turn off a group of per-user settings at once. "
                                  "You review the list before anything changes, and it can be restored.", mode=m)
        self.s_profiles.add(hbox(profile, preview, self.restore_profile, None, margins=(16, 8, 16, 8)))
        self.restore_profile.setEnabled(privacy_tools.has_profile_backup())
        self.secret_scan = button("Choose folder", "search")
        self.secret_scan.clicked.connect(self._secret_scan)
        self.s_secrets = Section(t("share"), "Secrets in a folder", "Before you share a folder, scan its configuration "
                                 "files. Results show paths and possible secret types, never the values.",
                                 self.secret_scan, mode=lambda: "list")
        t("share").addWidget(InspectPanel(self, ["share"], min_height=480), 1)
        bf = button("Open folder", "external", "ghost")
        bf.clicked.connect(lambda: open_in_explorer(privacy.backup_dir()))
        self.s_backups = Section(t("backups"), "Backups", "Everything DriveShift cleared, ready to put back.", bf,
                                 mode=m)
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
        self.status.set_text(f"Windows keeps {records:,} records of your activity",
                             f"Spread over {places} places on this PC. Clearing always keeps a backup you can restore.",
                             "warn" if records else "ok")
        biggest = max(traces, key=lambda t: t.count, default=None)
        self.status.set_chips([
            ("history", "Activity records", f"{records:,}", "warn" if records else "ok"),
            ("folder", "Places with traces", str(places), "info"),
            ("globe", "Data sharing on", f"{len(on)} of {len(settings)}", "warn" if on else "ok"),
            ("eye", "Largest trace", f"{biggest.title} · {biggest.count:,}" if biggest and biggest.count else "None",
             "info" if biggest and biggest.count else "ok"),
            ("undo", "Backups to restore", str(len(backups)), "info" if backups else "muted"),
        ])
        self._rerender()
        self.restore_profile.setEnabled(privacy_tools.has_profile_backup())

    def _rerender(self):
        if self.state.privacy is not None:
            traces, settings, backups = self.state.privacy
            self._render_traces(traces)
            self._render_settings(settings)
            self._render_backups(backups)
        self._secret_changed("secrets")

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
            self.s_secrets.entry(Entry("lock", kind, path,
                                       right=[_icon_btn("external", "Show in File Explorer", _reveal(path))]))
        if len(hits) > 50:
            self.s_secrets.footer(label("Showing the first 50 findings.", "caption"))

    def _render_traces(self, traces):
        s = self.s_traces
        s.clear()
        self.tabs.set_count("traces", sum(1 for t in traces if t.count))
        for t in sorted(traces, key=lambda t: (t.empty, not t.clear)):
            stat = []
            if t.count:
                stat.append(f"{t.count:,} entr{'y' if t.count == 1 else 'ies'}")
            if t.size:
                stat.append(human_size(t.size))
            right = []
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
            s.entry(Entry(t.icon, t.title, "  ·  ".join(stat) or "Empty",
                          t.description + (f"  {t.note}" if t.note else ""), right,
                          value=f"{t.count:,}" if t.count else "", value_tip="Entries Windows keeps"))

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
        self.tabs.set_count("sharing", sum(1 for st in settings if st.state == "on"))
        for st in settings:
            right = []
            if st.switchable and st.state == "on":
                b = button("Turn off")
                b.clicked.connect(lambda _=False, st=st: self._turn_off(st))
                right.append(b)
            if st.switchable and privacy.can_restore(st):
                r = button("Restore", "undo", "ghost")
                r.setToolTip("Put back the value it had before DriveShift changed it")
                r.clicked.connect(lambda _=False, st=st: self._restore(st))
                right.append(r)
            right.append(_icon_btn("external", "Open in Windows Settings", lambda _=False, u=st.uri: _open(u)))
            s.entry(Entry("lock", st.title, "", st.description + (f"  {st.machine}" if st.machine else ""), right,
                          status={"on": ("On", "warn"), "off": ("Off", "ok")}.get(st.state, ("Unknown", "muted"))))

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
        self.tabs.set_count("backups", len(items))
        if not items:
            s.message("No backups yet. Clearing a trace creates one here.", "info", "info")
            return
        for b in items[:30]:
            r = button("Restore", "undo")
            r.clicked.connect(lambda _=False, b=b: self._restore_backup(b))
            s.entry(Entry("save", b.trace_id, f"{_when(b.when)}  ·  {b.path}", right=[r]))

    def _restore_backup(self, b):
        if QMessageBox.question(self, "Restore backup", f"Put back the '{b.trace_id}' entries saved on "
                                f"{_when(b.when)}?") != QMessageBox.Yes:
            return
        ok = privacy.restore_backup(b)
        self.window().show_toast("Restored" if ok else "Restore failed", "ok" if ok else "danger")
        self.start()
