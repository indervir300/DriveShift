"""Watchdog: what on this PC watches, listens, phones home or starts by itself.

Everything here only reads. Each finding carries plain-language reasons so the user can judge;
DriveShift never labels a program as malware, it points at what is unusual:

  * sensors     - which apps used the camera, microphone, location or screen capture, and when
                  (Windows' own CapabilityAccessManager log), and whether one is using it right now
  * network     - programs with live internet connections and ports open to the network
  * autoruns    - Run keys, Startup folders, scheduled tasks, services, Winlogon/IFEO hijacks
  * tools       - remote-access and monitoring/keylogging software, installed or running
  * extensions  - browser extensions that can read every site, your history or cookies
  * tampering   - hosts file, proxy, Defender status, Remote Desktop
"""

from __future__ import annotations

import glob
import json
import os
import re
import time
import winreg
from dataclasses import dataclass, field

from . import sysinfo
from .sysinfo import filetime_to_unix, reg_get, reg_subkeys, reg_values

OK, INFO, WARN, DANGER = "ok", "info", "warn", "danger"
RANK = {DANGER: 0, WARN: 1, INFO: 2, OK: 3}

HKCU, HKLM = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
W64, W32 = winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY


def _env(name: str) -> str:
    return os.environ.get(name, "")


def worst(levels) -> str:
    levels = list(levels)
    return min(levels, key=lambda l: RANK.get(l, 9)) if levels else OK


# ================================================================================ command heuristics
_SUSPECT_DIRS = [("\\appdata\\local\\temp\\", "Runs from the Temp folder"), ("\\windows\\temp\\", "Runs from Windows\\Temp"),
                 ("\\downloads\\", "Runs from the Downloads folder"), ("\\users\\public\\", "Runs from the Public folder"),
                 ("\\$recycle.bin\\", "Runs from the Recycle Bin"), ("\\programdata\\", None)]
_LOLBINS = re.compile(r"\b(mshta|wscript|cscript|regsvr32|rundll32|certutil|bitsadmin|msiexec)(\.exe)?\b", re.I)


def split_command(cmd: str) -> tuple[str, str]:
    """('C:\\path\\prog.exe', 'args') from a command line, expanding %VARS%."""
    cmd = os.path.expandvars((cmd or "").strip())
    if not cmd:
        return "", ""
    if cmd.startswith('"'):
        end = cmd.find('"', 1)
        if end > 0:
            return cmd[1:end], cmd[end + 1:].strip()
    m = re.match(r"(.+?\.(exe|com|bat|cmd|ps1|vbs|js|lnk|scr|dll|pif))(\s|$)(.*)", cmd, re.I)
    if m:
        return m.group(1), m.group(4).strip()
    parts = cmd.split(" ", 1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def resolve_exe(path: str) -> str:
    if not path:
        return ""
    if os.path.isabs(path):
        return path
    for d in [os.path.join(_env("WINDIR"), "System32"), _env("WINDIR")] + _env("PATH").split(os.pathsep):
        for cand in (path, path + ".exe"):
            full = os.path.join(d, cand)
            if d and os.path.isfile(full):
                return full
    return path


def command_reasons(exe: str, args: str) -> list[tuple[str, str]]:
    """(level, reason) pairs from the command line alone."""
    out: list[tuple[str, str]] = []
    low = (exe + " " + args).lower()
    name = os.path.basename(exe).lower()
    for frag, reason in _SUSPECT_DIRS:
        if frag in exe.lower() and reason:
            out.append((WARN, reason))
    if name in ("powershell.exe", "pwsh.exe", "powershell"):
        if re.search(r"\s-(e|ec|enc|encodedcommand)\s", " " + args.lower() + " "):
            out.append((DANGER, "Runs a hidden, encoded PowerShell command"))
        if re.search(r"-w(indowstyle)?\s+h(idden)?", args.lower()):
            out.append((WARN, "Starts PowerShell with a hidden window"))
        if re.search(r"downloadstring|downloadfile|invoke-webrequest|iwr |iex[ (]|invoke-expression|frombase64", low):
            out.append((DANGER, "Downloads or evaluates code from the internet"))
    elif _LOLBINS.search(name):
        if re.search(r"https?://|javascript:|vbscript:", low):
            out.append((DANGER, f"{name} loads a script from the internet"))
        elif name in ("mshta.exe", "wscript.exe", "cscript.exe", "mshta"):
            out.append((WARN, f"Runs a script through {name}"))
    if re.search(r"\.(vbs|js|jse|hta|scr|pif)(\"|\s|$)", low):
        out.append((WARN, "Starts a script file"))
    return out


def facts_reasons(f: sysinfo.FileFacts | None, missing_ok: bool = False) -> list[tuple[str, str]]:
    if f is None:
        return []
    if not f.exists:
        return [] if missing_ok else [(INFO, "The file it points to no longer exists (leftover entry)")]
    if f.status == "HashMismatch":
        return [(DANGER, "Digital signature is broken (file was modified after signing)")]
    if f.status == "NotSigned":
        return [(WARN, "Not digitally signed")]
    if f.status and f.status != "Valid":
        return [(INFO, f"Signature could not be verified ({f.status})")]
    return []


# ================================================================================ sensors
SENSORS = {
    "webcam": ("Camera", "camera"), "microphone": ("Microphone", "mic"), "location": ("Location", "location"),
    "graphicsCaptureProgrammatic": ("Screen capture", "screen"),
    "graphicsCaptureWithoutBorder": ("Screen capture (no border)", "screen"),
    "userNotificationListener": ("Reads your notifications", "bell"),
    "humanPresence": ("Presence sensor", "eye"),
}
CONSENT = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"


@dataclass
class SensorUse:
    sensor: str              # webcam, microphone, ...
    label: str
    app: str                 # display name
    path: str                # exe path or package family name
    last_start: float
    last_stop: float
    packaged: bool

    @property
    def in_use(self) -> bool:
        return self.last_start > 0 and self.last_stop < self.last_start

    @property
    def exists(self) -> bool:
        return self.packaged or os.path.exists(self.path)


@dataclass
class SensorState:
    sensor: str
    label: str
    allowed: bool            # global switch for the user
    uses: list[SensorUse] = field(default_factory=list)


def _pkg_name(family: str) -> str:
    base = family.split("_")[0]
    base = re.sub(r"^(Microsoft\.Windows|Microsoft|MicrosoftWindows)\.", "", base)
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", base).replace(".", " ")


def sensors() -> list[SensorState]:
    out = []
    for key, (label, _icon) in SENSORS.items():
        base = CONSENT + "\\" + key
        value = reg_get(HKCU, base, "Value", "Allow")
        st = SensorState(key, label, str(value).lower() != "deny")
        for sub in reg_subkeys(HKCU, base):
            if sub == "NonPackaged":
                for np in reg_subkeys(HKCU, base + "\\NonPackaged"):
                    v = reg_values(HKCU, base + "\\NonPackaged\\" + np)
                    s, e = v.get("LastUsedTimeStart", (0, 0))[0], v.get("LastUsedTimeStop", (0, 0))[0]
                    path = np.replace("#", "\\")
                    st.uses.append(SensorUse(key, label, os.path.splitext(os.path.basename(path))[0], path,
                                             filetime_to_unix(s), filetime_to_unix(e), False))
            else:
                v = reg_values(HKCU, base + "\\" + sub)
                s, e = v.get("LastUsedTimeStart", (0, 0))[0], v.get("LastUsedTimeStop", (0, 0))[0]
                if not s:
                    continue
                st.uses.append(SensorUse(key, label, _pkg_name(sub), sub, filetime_to_unix(s), filetime_to_unix(e),
                                         True))
        st.uses.sort(key=lambda u: (not u.in_use, -u.last_start))
        out.append(st)
    return out


def describe_app(path: str, facts: dict[str, sysinfo.FileFacts]) -> str:
    f = facts.get(path)
    if f and (f.desc or f.product):
        return f.desc or f.product
    return os.path.splitext(os.path.basename(path))[0]


# ================================================================================ network
@dataclass
class NetProcess:
    pid: int
    name: str
    path: str
    remotes: list[tuple[str, int]] = field(default_factory=list)   # public endpoints
    local_peers: int = 0
    exposed_ports: list[int] = field(default_factory=list)
    facts: sysinfo.FileFacts | None = None
    reasons: list[tuple[str, str]] = field(default_factory=list)

    @property
    def level(self) -> str:
        return worst(l for l, _ in self.reasons) if self.reasons else OK


def network() -> list[NetProcess]:
    procs = sysinfo.processes()
    conns = sysinfo.tcp_connections()
    by: dict[int, NetProcess] = {}
    for c in conns:
        if c.pid in (0,):
            continue
        p = procs.get(c.pid)
        np = by.setdefault(c.pid, NetProcess(c.pid, p.name if p else f"PID {c.pid}", p.path if p else ""))
        if c.state == "established":
            if sysinfo.is_private(c.remote):
                np.local_peers += 1
            elif (c.remote, c.rport) not in np.remotes:
                np.remotes.append((c.remote, c.rport))
        elif c.exposed and c.lport not in np.exposed_ports:
            np.exposed_ports.append(c.lport)
    items = [n for n in by.values() if n.remotes or n.exposed_ports]
    facts = sysinfo.file_facts([n.path for n in items if n.path])
    for n in items:
        n.facts = facts.get(n.path)
        n.reasons = [r for r in facts_reasons(n.facts, missing_ok=True)]
        n.reasons += [r for r in command_reasons(n.path, "") if r[0] != INFO]
        if n.exposed_ports and n.path and n.facts and n.facts.exists and not n.facts.microsoft:
            n.reasons.append((INFO, "Accepts connections from the network on port " +
                              ", ".join(map(str, sorted(n.exposed_ports)[:4]))))
        n.exposed_ports.sort()
        n.remotes.sort()
    items.sort(key=lambda n: (RANK[n.level], -len(n.remotes)))
    return items


# ================================================================================ autoruns
@dataclass
class Autorun:
    kind: str            # run, startup, task, service, winlogon, ifeo, appinit, wmi
    location: str        # registry key / folder / task path
    name: str
    command: str
    exe: str = ""
    args: str = ""
    enabled: bool = True
    scope: str = "user"  # user | machine
    facts: sysinfo.FileFacts | None = None
    reasons: list[tuple[str, str]] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    @property
    def level(self) -> str:
        return worst(l for l, _ in self.reasons) if self.reasons else OK

    @property
    def microsoft(self) -> bool:
        return bool(self.facts and self.facts.microsoft)

    @property
    def publisher(self) -> str:
        if self.facts and self.facts.signer:
            return self.facts.signer
        if self.facts and self.facts.company:
            return self.facts.company + " (unsigned)"
        return ""


RUN_KEYS = [
    (HKCU, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, "user", "Run"),
    (HKCU, r"Software\Microsoft\Windows\CurrentVersion\RunOnce", 0, "user", None),
    (HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", W64, "machine", "Run"),
    (HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce", W64, "machine", None),
    (HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", W32, "machine", "Run32"),
    (HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer\Run", W64, "machine", None),
    (HKCU, r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer\Run", 0, "user", None),
]
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"


def _approved(root, sub: str, name: str) -> bool:
    data = reg_get(root, APPROVED + "\\" + sub, name)
    if isinstance(data, bytes) and data:
        return data[0] % 2 == 0          # 02/06 enabled, 03/07 disabled (as Task Manager writes it)
    return True


def _run_entries() -> list[Autorun]:
    out = []
    for root, key, view, scope, approved in RUN_KEYS:
        for name, (value, _t) in reg_values(root, key, view).items():
            if not isinstance(value, str) or not name:
                continue
            exe, args = split_command(value)
            hive = "HKCU" if root == HKCU else "HKLM"
            enabled = _approved(root, approved, name) if approved else True
            out.append(Autorun("run", f"{hive}\\{key}" + (" (32-bit)" if view == W32 else ""), name, value,
                               resolve_exe(exe), args, enabled, scope,
                               extra={"root": hive, "approved": approved, "view": view}))
    return out


def _startup_folders() -> list[Autorun]:
    out = []
    for folder, scope, root in ((os.path.join(_env("APPDATA"), r"Microsoft\Windows\Start Menu\Programs\Startup"), "user",
                                 HKCU),
                                (os.path.join(_env("ProgramData"), r"Microsoft\Windows\Start Menu\Programs\StartUp"),
                                 "machine", HKLM)):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            if n.lower() == "desktop.ini":
                continue
            p = os.path.join(folder, n)
            out.append(Autorun("startup", folder, os.path.splitext(n)[0], p, p, "",
                               _approved(root, "StartupFolder", n), scope,
                               extra={"root": "HKCU" if root == HKCU else "HKLM", "approved": "StartupFolder",
                                      "value": n}))
    return out


_TASKS_PS = r"""
$r = foreach ($t in Get-ScheduledTask) {
  foreach ($a in $t.Actions) {
    if ($a.Execute -or $a.ClassId) {
      [pscustomobject]@{ path = $t.TaskPath; name = $t.TaskName; state = [string]$t.State; exe = [string]$a.Execute;
        args = [string]$a.Arguments; com = [string]$a.ClassId; author = [string]$t.Author;
        hidden = [bool]$t.Settings.Hidden; desc = [string]$t.Description }
    }
  }
}
@($r) | ConvertTo-Json -Depth 3 -Compress
"""


def _tasks() -> list[Autorun]:
    res = sysinfo.powershell(_TASKS_PS) or []
    if isinstance(res, dict):
        res = [res]
    out = []
    for t in res:
        exe = os.path.expandvars((t.get("exe") or "").strip('"'))
        if not exe:
            continue
        tpath = (t.get("path") or "\\") + (t.get("name") or "")
        a = Autorun("task", t.get("path") or "\\", t.get("name") or "", f"{exe} {t.get('args') or ''}".strip(),
                    resolve_exe(exe), t.get("args") or "", (t.get("state") or "") != "Disabled",
                    "machine", extra={"task": tpath, "hidden": t.get("hidden"), "author": t.get("author") or "",
                                      "microsoft_path": tpath.lower().startswith("\\microsoft\\")})
        if t.get("hidden") and not a.extra["microsoft_path"]:
            a.reasons.append((INFO, "Marked as hidden in Task Scheduler"))
        out.append(a)
    return out


def _services() -> list[Autorun]:
    out = []
    base = r"SYSTEM\CurrentControlSet\Services"
    for name in reg_subkeys(HKLM, base):
        v = reg_values(HKLM, base + "\\" + name)
        typ = v.get("Type", (0, 0))[0]
        start = v.get("Start", (4, 0))[0]
        img = v.get("ImagePath", ("", 0))[0]
        if not isinstance(typ, int) or not (typ & 0x30) or start not in (2,) or not isinstance(img, str):
            continue                      # Win32 services that start automatically
        exe, args = split_command(img)
        if exe.lower().startswith("\\systemroot\\"):
            exe = os.path.join(_env("WINDIR"), exe[12:])
        exe = resolve_exe(exe)
        display = v.get("DisplayName", (name, 0))[0]
        if isinstance(display, str) and display.startswith("@"):
            display = name
        out.append(Autorun("service", base + "\\" + name, str(display or name), img, exe, args, True, "machine",
                           extra={"service": name}))
    return out


ACCESSIBILITY = {"sethc.exe", "utilman.exe", "osk.exe", "narrator.exe", "magnify.exe", "displayswitch.exe",
                 "atbroker.exe"}


def _hijacks() -> list[Autorun]:
    out = []
    wl = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
    shell = reg_get(HKLM, wl, "Shell", "explorer.exe", W64)
    if isinstance(shell, str) and shell.strip().lower() not in ("explorer.exe", ""):
        a = Autorun("winlogon", "HKLM\\" + wl, "Shell", shell, *split_command(shell), scope="machine")
        a.reasons.append((DANGER, "Windows starts something other than Explorer as the desktop shell"))
        out.append(a)
    ui = reg_get(HKLM, wl, "Userinit", "", W64)
    if isinstance(ui, str) and ui:
        parts = [p.strip() for p in ui.split(",") if p.strip()]
        extra = [p for p in parts if not p.lower().endswith("userinit.exe")]
        if extra:
            a = Autorun("winlogon", "HKLM\\" + wl, "Userinit", ui, *split_command(extra[0]), scope="machine")
            a.reasons.append((DANGER, "Runs an extra program at every sign-in through Userinit"))
            out.append(a)
    ifeo = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options"
    for exe in reg_subkeys(HKLM, ifeo, W64):
        dbg = reg_get(HKLM, ifeo + "\\" + exe, "Debugger", None, W64)
        if isinstance(dbg, str) and dbg.strip():
            a = Autorun("ifeo", "HKLM\\" + ifeo + "\\" + exe, exe, dbg, *split_command(dbg), scope="machine")
            if exe.lower() in ACCESSIBILITY:
                a.reasons.append((DANGER, f"Replaces the sign-in screen tool {exe}: a known backdoor technique"))
            else:
                a.reasons.append((WARN, f"Every start of {exe} launches this program instead"))
            out.append(a)
    for view in (W64, W32):
        dlls = reg_get(HKLM, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows", "AppInit_DLLs", "", view)
        if isinstance(dlls, str) and dlls.strip():
            a = Autorun("appinit", "AppInit_DLLs", "AppInit_DLLs", dlls, *split_command(dlls), scope="machine")
            a.reasons.append((WARN, "A DLL is loaded into every program that uses user32.dll"))
            out.append(a)
    return out


_WMI_PS = r"""
$c = Get-CimInstance -Namespace root\subscription -ClassName __EventConsumer
@($c | ForEach-Object { [pscustomobject]@{ name = [string]$_.Name; cls = [string]$_.CimClass.CimClassName;
  cmd = [string]($_.CommandLineTemplate + $_.ScriptText) } }) | ConvertTo-Json -Compress
"""


def _wmi() -> list[Autorun]:
    res = sysinfo.powershell(_WMI_PS, timeout=60) or []
    if isinstance(res, dict):
        res = [res]
    out = []
    for c in res:
        if c.get("name") in ("SCM Event Log Consumer",):
            continue
        a = Autorun("wmi", "WMI root\\subscription", c.get("name") or "?", c.get("cmd") or c.get("cls") or "",
                    *split_command(c.get("cmd") or ""), scope="machine")
        a.reasons.append((WARN, "Permanent WMI event subscription: runs code when a system event happens"))
        out.append(a)
    return out


def startup_entries() -> list[Autorun]:
    """Read startup registrations without signing or command-line analysis."""
    return _run_entries() + _startup_folders() + _tasks() + _services()


def autoruns(include_wmi: bool = True) -> list[Autorun]:
    items = startup_entries() + _hijacks()
    if include_wmi:
        items += _wmi()
    paths = [a.exe for a in items if a.exe]
    paths += [a.command for a in items if a.kind == "startup"]
    facts = sysinfo.file_facts(paths)
    for a in items:
        if a.kind == "startup":
            f = facts.get(a.command)
            if f and f.target:
                a.exe, a.args = f.target, f.args
                facts.update(sysinfo.file_facts([a.exe]))
        a.facts = facts.get(a.exe)
        a.reasons += command_reasons(a.exe, a.args)
        if a.exe and not os.path.isabs(a.exe):
            pass
        elif a.kind != "task" or not a.extra.get("microsoft_path"):
            a.reasons += facts_reasons(a.facts)
        # Microsoft-signed system services and tasks are noise unless something else is off
    return items


# ================================================================================ monitoring tools
REMOTE = {
    "TeamViewer": ["teamviewer.exe", "teamviewer_service.exe"], "AnyDesk": ["anydesk.exe"],
    "RustDesk": ["rustdesk.exe"], "Chrome Remote Desktop": ["remoting_host.exe"],
    "VNC": ["winvnc.exe", "tvnserver.exe", "vncserver.exe", "uvnc_service.exe", "winvnc4.exe"],
    "Splashtop": ["srservice.exe", "srmanager.exe"], "ScreenConnect / ConnectWise": ["screenconnect.clientservice.exe",
                                                                                     "screenconnect.windowsclient.exe"],
    "LogMeIn": ["logmein.exe", "lmiguardiansvc.exe"], "Ammyy Admin": ["aa_v3.exe", "ammyy_admin.exe"],
    "Radmin": ["rserver3.exe"], "Remote Utilities": ["rutserv.exe", "rfusclient.exe"], "MeshCentral": ["meshagent.exe"],
    "NoMachine": ["nxservice.exe", "nxnode.exe"], "Supremo": ["supremo.exe", "supremoservice.exe"],
    "Zoho Assist": ["zaservice.exe"], "Atera": ["ateraagent.exe"], "NinjaOne": ["ninjarmmagent.exe"],
    "Kaseya": ["agentmon.exe"], "Parsec": ["parsecd.exe"], "DWService": ["dwagent.exe", "dwagsvc.exe"],
    "Action1": ["action1_agent.exe"], "SimpleHelp": ["remote access.exe", "simplegatewayservice.exe"],
}
MONITOR = {
    "Spyrix": ["spyrix", "sfk"], "Refog": ["refog", "mpk.exe"], "Kidlogger": ["kidlogger"],
    "Ardamax Keylogger": ["ardamax", "akv.exe"], "Revealer Keylogger": ["revealer", "rvlkl"],
    "Elite Keylogger": ["elite keylogger"], "Actual Keylogger": ["actual keylogger"], "FlexiSPY": ["flexispy"],
    "mSpy": ["mspy"], "Teramind": ["teramind", "tmagent"], "ActivTrak": ["activtrak", "svctcom.exe"],
    "Hubstaff": ["hubstaff"], "Veriato": ["veriato"], "Work Examiner": ["work examiner", "wemon"],
    "Controlio": ["controlio"], "StaffCop": ["staffcop"], "Kickidler": ["kickidler"], "InterGuard": ["interguard"],
    "Time Doctor": ["time doctor", "timedoctor"], "DeskTime": ["desktime"], "CurrentWare": ["currentware", "bossware"],
    "Insightful": ["insightful", "workpuls"], "EmpMonitor": ["empmonitor"], "SentryPC": ["sentrypc"],
    "Wolfeye": ["wolfeye"], "Qustodio": ["qustodio"], "Net Nanny": ["net nanny", "netnanny"],
    "Norton Family": ["norton family", "nofsvc"], "Kaspersky Safe Kids": ["safe kids", "kidsafe"],
    "Pearl Echo": ["pearl echo"], "Monitask": ["monitask"], "Clever Control": ["clever control"],
}


@dataclass
class ToolHit:
    name: str
    category: str        # remote | monitor
    running: list[str] = field(default_factory=list)
    installed: list[str] = field(default_factory=list)   # display names / paths
    autostart: bool = False

    @property
    def level(self) -> str:
        if self.category == "monitor":
            return DANGER if self.running else WARN
        return WARN if self.running and self.autostart else INFO


def _installed_programs() -> list[tuple[str, str, str]]:
    out = []
    for root, view in ((HKLM, W64), (HKLM, W32), (HKCU, 0)):
        base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
        for sub in reg_subkeys(root, base, view):
            v = reg_values(root, base + "\\" + sub, view)
            name = v.get("DisplayName", ("", 0))[0]
            if isinstance(name, str) and name:
                out.append((name, str(v.get("Publisher", ("", 0))[0] or ""), str(v.get("InstallLocation", ("", 0))[0]
                                                                                  or "")))
    return out


def monitoring_tools(procs=None, autorun_items: list[Autorun] | None = None) -> list[ToolHit]:
    procs = procs or sysinfo.processes(with_paths=True)
    running = {p.name.lower(): p.path for p in procs.values()}
    programs = _installed_programs()
    auto_text = " ".join((a.exe + " " + a.name).lower() for a in (autorun_items or []) if a.enabled)
    hits = []
    for cat, table in (("remote", REMOTE), ("monitor", MONITOR)):
        for name, keys in table.items():
            h = ToolHit(name, cat)
            for k in keys:
                if k.endswith(".exe"):
                    if k in running:
                        h.running.append(running[k] or k)
                    if k in auto_text:
                        h.autostart = True
                else:
                    h.running += [p or n for n, p in running.items() if k in n or (p and k in p.lower())]
                    if k in auto_text:
                        h.autostart = True
                for dn, pub, loc in programs:
                    if (k.replace(".exe", "") in dn.lower()) and dn not in h.installed:
                        h.installed.append(dn)
            if h.running or h.installed:
                hits.append(h)
    hits.sort(key=lambda h: (RANK[h.level], h.name))
    return hits


# ================================================================================ browser extensions
BROWSERS = {
    "Chrome": r"Google\Chrome\User Data", "Edge": r"Microsoft\Edge\User Data",
    "Brave": r"BraveSoftware\Brave-Browser\User Data", "Vivaldi": r"Vivaldi\User Data",
    "Opera": None, "Chromium": r"Chromium\User Data",
}
ALL_SITES = {"<all_urls>", "*://*/*", "http://*/*", "https://*/*", "*://*/", "https://*/", "http://*/"}
RISKY = {
    "debugger": (DANGER, "Can attach a debugger to pages (full control of what you see and type)"),
    "nativeMessaging": (WARN, "Talks to a program installed on this PC"),
    "proxy": (WARN, "Can change your proxy and route your traffic"),
    "webRequestBlocking": (WARN, "Can intercept and change web requests"),
    "webRequest": (INFO, "Can watch web requests"),
    "cookies": (WARN, "Can read your cookies (sign-in sessions)"),
    "history": (WARN, "Can read your browsing history"),
    "clipboardRead": (WARN, "Can read your clipboard"),
    "management": (WARN, "Can manage your other extensions"),
    "desktopCapture": (WARN, "Can record your screen"),
    "tabCapture": (INFO, "Can record tab content"),
    "privacy": (INFO, "Can change browser privacy settings"),
    "downloads": (INFO, "Can see and start downloads"),
}


@dataclass
class Extension:
    browser: str
    profile: str
    id: str
    name: str
    version: str
    path: str
    enabled: bool
    store: bool
    permissions: list[str] = field(default_factory=list)
    reasons: list[tuple[str, str]] = field(default_factory=list)

    @property
    def level(self) -> str:
        return worst(l for l, _ in self.reasons) if self.reasons else OK


def _ext_name(manifest: dict, folder: str) -> str:
    name = manifest.get("name", "")
    if name.startswith("__MSG_"):
        key = name[6:-2]
        for loc in (manifest.get("default_locale") or "en", "en", "en_US"):
            try:
                with open(os.path.join(folder, "_locales", loc, "messages.json"), encoding="utf-8-sig") as f:
                    msgs = json.load(f)
                for k, v in msgs.items():
                    if k.lower() == key.lower():
                        return v.get("message", name)
            except (OSError, ValueError):
                continue
    return name


def _ext_states(profile: str) -> dict:
    states = {}
    for fn in ("Secure Preferences", "Preferences"):
        try:
            with open(os.path.join(profile, fn), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        for eid, s in ((data.get("extensions") or {}).get("settings") or {}).items():
            states.setdefault(eid, s)
    return states


def browser_extensions() -> list[Extension]:
    la = _env("LOCALAPPDATA")
    roots = {b: os.path.join(la, rel) for b, rel in BROWSERS.items() if rel}
    roots["Opera"] = os.path.join(_env("APPDATA"), r"Opera Software\Opera Stable")
    out = []
    for browser, root in roots.items():
        if not os.path.isdir(root):
            continue
        profiles = [root] if browser == "Opera" else [p for p in glob.glob(os.path.join(root, "*"))
                                                      if os.path.isdir(os.path.join(p, "Extensions"))]
        for prof in profiles:
            states = _ext_states(prof)
            for eid in os.listdir(os.path.join(prof, "Extensions")) if os.path.isdir(os.path.join(prof, "Extensions")) \
                    else []:
                versions = sorted(glob.glob(os.path.join(prof, "Extensions", eid, "*")))
                if not versions:
                    continue
                folder = versions[-1]
                try:
                    with open(os.path.join(folder, "manifest.json"), encoding="utf-8-sig") as f:
                        man = json.load(f)
                except (OSError, ValueError):
                    continue
                st = states.get(eid, {})
                if st.get("location") in (5, 10):     # component / external component
                    continue
                disabled = st.get("state") == 0 or bool(st.get("disable_reasons"))
                perms = [p for p in (man.get("permissions") or []) + (man.get("host_permissions") or [])
                         + (man.get("optional_host_permissions") or [])[:0] if isinstance(p, str)]
                for cs in man.get("content_scripts") or []:
                    perms += [m for m in cs.get("matches", []) if isinstance(m, str)]
                ext = Extension(browser, os.path.basename(prof), eid, _ext_name(man, folder) or eid,
                                man.get("version", ""), folder, not disabled,
                                bool(st.get("from_webstore", True)) and st.get("location") != 4, sorted(set(perms)))
                if any(p in ALL_SITES for p in perms):
                    ext.reasons.append((WARN, "Can read and change everything on every website"))
                for p in perms:
                    if p in RISKY:
                        ext.reasons.append(RISKY[p])
                if st.get("location") == 4:
                    ext.reasons.append((WARN, "Loaded unpacked (not from the store)"))
                elif not st.get("from_webstore", True) and st:
                    ext.reasons.append((INFO, "Not installed from the browser's store"))
                out.append(ext)
    out.sort(key=lambda e: (not e.enabled, RANK[e.level], e.name.lower()))
    return out


# ================================================================================ tampering / protection
@dataclass
class Check:
    id: str
    title: str
    detail: str
    level: str
    action: str = ""         # "open:<uri>" | "file:<path>"


def tampering() -> list[Check]:
    out = []
    hosts = os.path.join(_env("WINDIR"), r"System32\drivers\etc\hosts")
    entries = []
    try:
        with open(hosts, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if line and not re.search(r"\b(localhost|localhost\.localdomain)\b", line):
                    entries.append(line)
    except OSError:
        pass
    if entries:
        popular = [e for e in entries if re.search(r"google|microsoft|windowsupdate|bank|paypal|facebook|apple|"
                                                     r"amazon|steam|epicgames|github|defender|virustotal", e, re.I)
                   and not e.startswith(("0.0.0.0", "127.0.0.1"))]
        out.append(Check("hosts", f"Hosts file has {len(entries)} custom entr{'y' if len(entries) == 1 else 'ies'}",
                         "; ".join(entries[:4]) + (" ..." if len(entries) > 4 else ""),
                         DANGER if popular else INFO, "file:" + hosts))
    else:
        out.append(Check("hosts", "Hosts file is clean", "No site is redirected.", OK, "file:" + hosts))
    inet = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    proxy_on = reg_get(HKCU, inet, "ProxyEnable", 0)
    proxy = reg_get(HKCU, inet, "ProxyServer", "")
    pac = reg_get(HKCU, inet, "AutoConfigURL", "")
    if proxy_on or pac:
        local = bool(re.match(r"^(127\.|localhost)", str(proxy or "")))
        out.append(Check("proxy", "Web traffic goes through a proxy",
                         f"{proxy or ''} {('script: ' + pac) if pac else ''}".strip() +
                         (" (a program on this PC)" if local else ""), WARN, "open:ms-settings:network-proxy"))
    else:
        out.append(Check("proxy", "No proxy", "Web traffic goes straight to the internet.", OK,
                         "open:ms-settings:network-proxy"))
    rdp = reg_get(HKLM, r"SYSTEM\CurrentControlSet\Control\Terminal Server", "fDenyTSConnections", 1)
    out.append(Check("rdp", "Remote Desktop is " + ("on" if rdp == 0 else "off"),
                     "Others on the network can sign in to this PC remotely." if rdp == 0 else
                     "Nobody can sign in remotely with Remote Desktop.", WARN if rdp == 0 else OK,
                     "open:ms-settings:remotedesktop"))
    ra = reg_get(HKLM, r"SYSTEM\CurrentControlSet\Control\Remote Assistance", "fAllowToGetHelp", 0)
    if ra == 1:
        out.append(Check("assist", "Remote Assistance invitations are allowed",
                         "Someone you invite can view or control this PC.", INFO, "open:SystemPropertiesRemote.exe"))
    mp = sysinfo.powershell("Get-MpComputerStatus | Select-Object AntivirusEnabled,RealTimeProtectionEnabled,"
                            "IsTamperProtected,AntivirusSignatureAge | ConvertTo-Json -Compress", timeout=40)
    if isinstance(mp, dict):
        rt = mp.get("RealTimeProtectionEnabled")
        age = mp.get("AntivirusSignatureAge") or 0
        lvl = DANGER if rt is False else (WARN if age and age > 7 else OK)
        txt = ("Real-time protection is on" if rt else "Real-time protection is OFF") + \
              (f"; definitions are {age} days old" if age else "") + \
              ("; tamper protection on" if mp.get("IsTamperProtected") else "")
        out.append(Check("defender", "Microsoft Defender", txt, lvl, "open:windowsdefender:"))
    excl = sysinfo.reg_values(HKLM, r"SOFTWARE\Microsoft\Windows Defender\Exclusions\Paths", W64)
    if excl:
        out.append(Check("excl", f"Defender skips {len(excl)} folder(s)", "; ".join(list(excl)[:4]), WARN,
                         "open:windowsdefender://threatsettings"))
    return out


# ================================================================================ actions
def set_startup_enabled(a: Autorun, on: bool) -> None:
    """Enable/disable a Run-key or Startup-folder entry the way Task Manager does (reversible)."""
    if a.kind not in ("run", "startup") or not a.extra.get("approved"):
        raise ValueError("Only Run-key and Startup-folder entries can be switched here")
    root = HKCU if a.extra.get("root") == "HKCU" else HKLM
    key = APPROVED + "\\" + a.extra["approved"]
    name = a.extra.get("value") or a.name
    data = (b"\x02" if on else b"\x03") + b"\x00" * 3 + (b"\x00" * 8 if on else
                                                       int((time.time() + 11644473600) * 1e7).to_bytes(8, "little"))
    with winreg.CreateKeyEx(root, key, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, data)


def startup_switch_needs_admin(a: Autorun) -> bool:
    return a.extra.get("root") == "HKLM"


@dataclass
class Report:
    sensors: list[SensorState]
    network: list[NetProcess]
    autoruns: list[Autorun]
    tools: list[ToolHit]
    extensions: list[Extension]
    checks: list[Check]
    facts: dict[str, sysinfo.FileFacts]
    seconds: float
    installed: list[tuple[str, str, str]] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        items = [n.level for n in self.network] + [a.level for a in self.autoruns] + \
                [t.level for t in self.tools] + [e.level for e in self.extensions if e.enabled] + \
                [c.level for c in self.checks]
        return {lvl: items.count(lvl) for lvl in (DANGER, WARN, INFO, OK)}


def full_report(progress=None) -> Report:
    t0 = time.monotonic()
    step = progress or (lambda s: None)
    step("Reading camera, microphone and location history")
    sens = sensors()
    step("Checking network connections")
    net = network()
    step("Reading startup entries, tasks and services")
    auto = autoruns()
    step("Looking for remote-access and monitoring software")
    procs = sysinfo.processes()
    tools = monitoring_tools(procs, auto)
    step("Reading browser extensions")
    exts = browser_extensions()
    step("Checking for tampering")
    checks = tampering()
    paths = [u.path for s in sens for u in s.uses if not u.packaged]
    facts = sysinfo.file_facts(paths)
    return Report(sens, net, auto, tools, exts, checks, facts, time.monotonic() - t0, _installed_programs())
