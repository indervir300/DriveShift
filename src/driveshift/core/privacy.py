"""Privacy: the activity traces Windows keeps about you, and the data-collection switches.

Traces are shown first (what is recorded, with real entries), and can be cleared. Clearing is careful:
  * registry traces are exported with reg.exe to a .reg backup before the key is emptied,
  * file traces (Recent items, jump lists) are moved into a backup folder, not deleted,
  * caches (thumbnail cache) are deleted; files Windows holds open are skipped,
  * traces Windows owns (Timeline, BAM, Recall) are only shown, with the Windows setting that clears them.
Every backup can be restored from the Privacy page (or by double-clicking the .reg file).

Settings that live in the user's own registry hive can be switched off here; the previous values are
saved and "Restore" puts them back. Machine-wide settings open the matching Windows Settings page.
"""

from __future__ import annotations

import codecs
import ctypes
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import winreg
from dataclasses import dataclass, field

from .appdata import data_dir
from .sysinfo import filetime_to_unix, reg_get, reg_subkeys, reg_values
from .winapi import CREATE_NO_WINDOW

HKCU, HKLM = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
EXPLORER = r"Software\Microsoft\Windows\CurrentVersion\Explorer"


def backup_dir() -> str:
    d = os.path.join(data_dir(), "privacy-backups")
    os.makedirs(d, exist_ok=True)
    return d


@dataclass
class Entry:
    text: str
    detail: str = ""
    when: float = 0.0
    count: int = 0


@dataclass
class Trace:
    id: str
    title: str
    description: str
    icon: str
    entries: list[Entry] = field(default_factory=list)
    count: int = 0
    size: int = 0
    clear: str = ""              # "registry" | "files" | "cache" | "" (view only)
    keys: list[str] = field(default_factory=list)     # HKCU-relative keys for registry clearing
    paths: list[str] = field(default_factory=list)    # files / globs for file clearing
    setting: str = ""            # ms-settings URI that manages it
    note: str = ""
    caution: str = ""            # side effect of clearing, shown in the confirmation

    @property
    def empty(self) -> bool:
        return not self.count and not self.size


# =============================================================================== decoding helpers
KNOWN_FOLDERS = {
    "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}": os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32"),
    "{6D809377-6AF0-444B-8957-A3773F02200E}": os.environ.get("ProgramW6432", r"C:\Program Files"),
    "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}": os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    "{F38BF404-1D43-42F2-9305-67DE0B28FC23}": os.environ.get("WINDIR", r"C:\Windows"),
    "{D65231B0-B2F1-4857-A4CE-A8E7C6EA7D27}": os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "SysWOW64"),
    "{0139D44E-6AFE-49F2-8690-3DAFCAE6FFB8}": "Start menu (all users)",
    "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}": "Start menu",
    "{9E3995AB-1F9C-4F13-B827-48B24B6C7174}": "Pinned",
}


def _known(path: str) -> str:
    for guid, real in KNOWN_FOLDERS.items():
        if path.upper().startswith(guid):
            return real + path[len(guid):]
    return path


def _utf16_first(data: bytes) -> str:
    if not isinstance(data, bytes):
        return str(data)
    end = 0
    while end + 1 < len(data) and data[end:end + 2] != b"\0\0":
        end += 2
    return data[:end].decode("utf-16-le", errors="replace")


def _device_to_drive() -> dict[str, str]:
    out = {}
    buf = ctypes.create_unicode_buffer(1024)
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if ctypes.windll.kernel32.QueryDosDeviceW(f"{letter}:", buf, 1024):
            out[buf.value.lower()] = f"{letter}:"
    return out


def _count_files(pattern: str) -> tuple[int, int]:
    n = size = 0
    for p in glob.glob(pattern):
        try:
            if os.path.isfile(p):
                n += 1
                size += os.path.getsize(p)
        except OSError:
            pass
    return n, size


def _ago(t: float) -> str:
    return time.strftime("%d %b %Y %H:%M", time.localtime(t)) if t else ""


# =============================================================================== traces
def trace_program_launches() -> Trace:
    base = EXPLORER + r"\UserAssist"
    entries = []
    keys = []
    for guid in reg_subkeys(HKCU, base):
        key = f"{base}\\{guid}\\Count"
        keys.append(key)
        for name, (data, _t) in reg_values(HKCU, key).items():
            dec = codecs.decode(name, "rot13")
            if dec.startswith("UEME_") or not isinstance(data, bytes) or len(data) < 68:
                continue
            count = int.from_bytes(data[4:8], "little")
            focus_ms = int.from_bytes(data[12:16], "little")
            last = filetime_to_unix(int.from_bytes(data[60:68], "little"))
            path = _known(dec)
            if not count and not last:
                continue
            label = os.path.splitext(os.path.basename(path))[0] if "\\" in path else path
            detail = path + (f"  ·  in focus {focus_ms // 60000} min" if focus_ms >= 60000 else "")
            entries.append(Entry(label, detail, last, count))
    entries.sort(key=lambda e: e.when, reverse=True)
    tracking = reg_get(HKCU, EXPLORER + r"\Advanced", "Start_TrackProgs", 1)
    return Trace("userassist", "Programs you launched",
                 "Explorer counts every program you start, how long it had focus and when you last ran it. "
                 "The names are stored ROT13-scrambled, so most tools do not show them.", "play",
                 entries, len(entries), clear="registry", keys=keys, setting="ms-settings:privacy-general",
                 note="" if tracking else "Recording is switched off.",
                 caution="Start's 'Most used' list starts empty again.")


def trace_bam() -> Trace:
    import getpass  # noqa: F401  (keeps PyInstaller from dropping it)
    sid = _current_sid()
    key = rf"SYSTEM\CurrentControlSet\Services\bam\State\UserSettings\{sid}"
    dev = _device_to_drive()
    entries = []
    for name, (data, _t) in reg_values(HKLM, key).items():
        if not isinstance(data, bytes) or len(data) < 8 or not name.startswith("\\"):
            continue
        path = name
        low = name.lower()
        for d, letter in dev.items():
            if low.startswith(d + "\\"):
                path = letter + name[len(d):]
                break
        entries.append(Entry(os.path.basename(path), path, filetime_to_unix(int.from_bytes(data[:8], "little"))))
    entries.sort(key=lambda e: e.when, reverse=True)
    return Trace("bam", "Last time each program ran",
                 "The Background Activity Moderator service records when every program last ran, including "
                 "command-line tools. Windows clears entries older than about a week.", "clock", entries,
                 len(entries), note="Kept by a Windows service; it cannot be cleared from here." if entries else
                 "Only readable as administrator (Settings > Restart as administrator).")


def _current_sid() -> str:
    try:
        out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True,
                             creationflags=CREATE_NO_WINDOW, timeout=10).stdout
        return out.strip().split(",")[-1].strip('"')
    except (OSError, subprocess.SubprocessError):
        return ""


def trace_recent_files() -> Trace:
    recent = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Recent")
    entries = []
    for p in glob.glob(os.path.join(recent, "*.lnk")):
        try:
            entries.append(Entry(os.path.splitext(os.path.basename(p))[0], "", os.path.getmtime(p)))
        except OSError:
            pass
    entries.sort(key=lambda e: e.when, reverse=True)
    return Trace("recent", "Recently opened files and folders",
                 "A shortcut for every document and folder you opened, used by Quick access and 'Recent'.",
                 "file", entries, len(entries), clear="files", paths=[os.path.join(recent, "*.lnk")],
                 setting="ms-settings:privacy-general", caution="Quick access 'Recent' becomes empty.")


def trace_jump_lists() -> Trace:
    recent = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Recent")
    pats = [os.path.join(recent, "AutomaticDestinations", "*"), os.path.join(recent, "CustomDestinations", "*")]
    n = size = 0
    for pat in pats:
        a, b = _count_files(pat)
        n, size = n + a, size + b
    return Trace("jumplists", "Jump lists",
                 "Each program's list of recent files on the taskbar and Start (right-click an icon). "
                 "They keep file paths even after the files are deleted.", "history", [], n, size, clear="files",
                 paths=pats, caution="Pinned items in jump lists are removed too.")


def _mru_strings(key: str) -> list[Entry]:
    vals = reg_values(HKCU, key)
    order = vals.get("MRUList", ("", 0))[0]
    items = []
    for name, (v, _t) in vals.items():
        if name in ("MRUList", "MRUListEx"):
            continue
        text = v.removesuffix("\\1") if isinstance(v, str) else _utf16_first(v)
        if text:
            items.append((order.find(name) if isinstance(order, str) and name in order else 99, Entry(text)))
    return [e for _, e in sorted(items, key=lambda x: x[0])]


def trace_run_dialog() -> Trace:
    key = EXPLORER + r"\RunMRU"
    e = _mru_strings(key)
    return Trace("runmru", "Run dialog history", "Commands typed into Win+R.", "play", e, len(e), clear="registry",
                 keys=[key])


def trace_typed_paths() -> Trace:
    key = EXPLORER + r"\TypedPaths"
    vals = reg_values(HKCU, key)
    e = [Entry(v) for n, (v, _t) in sorted(vals.items()) if isinstance(v, str)]
    return Trace("typedpaths", "File Explorer address bar", "Paths typed into File Explorer's address bar.",
                 "folder", e, len(e), clear="registry", keys=[key])


def trace_search() -> Trace:
    key = EXPLORER + r"\WordWheelQuery"
    vals = reg_values(HKCU, key)
    e = [Entry(_utf16_first(v)) for n, (v, _t) in vals.items() if n != "MRUListEx" and isinstance(v, bytes)]
    return Trace("search", "File Explorer searches", "Words searched for in File Explorer.", "search", e, len(e),
                 clear="registry", keys=[key])


def trace_recent_docs() -> Trace:
    key = EXPLORER + r"\RecentDocs"
    names = []
    for n, (v, _t) in reg_values(HKCU, key).items():
        if n != "MRUListEx" and isinstance(v, bytes):
            names.append(Entry(_utf16_first(v)))
    exts = reg_subkeys(HKCU, key)
    return Trace("recentdocs", "Recent documents by type",
                 f"Names of opened files, grouped by {len(exts)} file types.", "file-text", names[:200],
                 len(names), clear="registry", keys=[key])


def trace_dialogs() -> Trace:
    base = EXPLORER + r"\ComDlg32"
    progs = []
    for n, (v, _t) in reg_values(HKCU, base + r"\LastVisitedPidlMRU").items():
        if n != "MRUListEx" and isinstance(v, bytes):
            progs.append(Entry(_utf16_first(v), "last folder used in its Open/Save dialog"))
    n_files = sum(len(reg_values(HKCU, base + r"\OpenSavePidlMRU\\" + s)) for s in
                  reg_subkeys(HKCU, base + r"\OpenSavePidlMRU"))
    return Trace("dialogs", "Open and Save dialogs",
                 f"Files picked in Open/Save dialogs ({n_files} recorded) and the last folder each program used.",
                 "folder-plus", progs, len(progs) + n_files, clear="registry",
                 keys=[base + r"\OpenSavePidlMRU", base + r"\LastVisitedPidlMRU", base + r"\CIDSizeMRU"])


def trace_shellbags() -> Trace:
    base = r"Software\Classes\Local Settings\Software\Microsoft\Windows\Shell"

    def count(key: str) -> int:
        subs = reg_subkeys(HKCU, key)
        return len(subs) + sum(count(key + "\\" + s) for s in subs[:400])

    n = count(base + r"\BagMRU")
    return Trace("shellbags", "Folders you browsed (ShellBags)",
                 "Explorer remembers every folder you opened, including on USB drives and network shares that are "
                 "long gone, to restore view settings.", "eye-off", [], n, clear="registry",
                 keys=[base + r"\BagMRU", base + r"\Bags"],
                 caution="Folders forget their view settings (icon size, sort order).")


def trace_timeline() -> Trace:
    dbs = glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "ConnectedDevicesPlatform", "*",
                                 "ActivitiesCache.db"))
    entries, total, size = [], 0, 0
    for db in dbs:
        try:
            size += sum(os.path.getsize(p) for p in glob.glob(db + "*"))
            tmp = os.path.join(tempfile.mkdtemp(prefix="driveshift-"), "a.db")
            for p in glob.glob(db + "*"):
                shutil.copy2(p, tmp + p[len(db):])
            con = sqlite3.connect(tmp)
            try:
                total += con.execute("select count(*) from Activity").fetchone()[0]
                groups: dict[str, list] = {}
                for app, last in con.execute("select AppId, LastModifiedTime from Activity"):
                    name = ""
                    try:
                        ids = json.loads(app)
                        pref = {i.get("platform"): i.get("application") for i in ids if i.get("application")}
                        name = next((pref[k] for k in ("x_exe_path", "windows_win32", "windows_universal",
                                                       "packageId") if pref.get(k)), "")
                    except (ValueError, TypeError, AttributeError):
                        pass
                    if not name or name in ("microsoft.default.default", "dek.encrypted.settings"):
                        name = "Windows (system activity)"
                    g = groups.setdefault(name, [0, 0.0])
                    g[0] += 1
                    g[1] = max(g[1], float(last or 0))
                for name, (n, last) in sorted(groups.items(), key=lambda kv: -kv[1][0])[:40]:
                    label = name.split("!")[0]
                    label = os.path.splitext(os.path.basename(label.replace("/", "\\")))[0] or label
                    if "_" in label and "." in label:
                        label = label.split("_")[0].split(".")[-1]
                    entries.append(Entry(label, name, last, n))
            finally:
                con.close()
                shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
        except (OSError, sqlite3.Error):
            continue
    return Trace("timeline", "Activity history (Timeline)",
                 "A database of apps, files and sites you used, kept by the Connected Devices Platform.",
                 "history", entries, total, size, setting="ms-settings:privacy-activityhistory",
                 note="Clear it with 'Clear history' in Windows Settings > Privacy > Activity history.")


def trace_thumbnails() -> Trace:
    pat = os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Microsoft\Windows\Explorer\thumbcache_*.db")
    n, size = _count_files(pat)
    return Trace("thumbs", "Thumbnail cache",
                 "Small copies of pictures and videos you looked at in Explorer. They stay after the originals "
                 "are deleted.", "eye-off", [], n, size, clear="cache", paths=[pat],
                 caution="Explorer rebuilds thumbnails as you browse; files in use are skipped.")


def trace_notifications() -> Trace:
    db = os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Microsoft\Windows\Notifications\wpndatabase.db")
    size = 0
    if os.path.exists(db):
        for p in glob.glob(db + "*"):
            try:
                size += os.path.getsize(p)
            except OSError:
                pass
    return Trace("notifications", "Notification history",
                 "Text of notifications (messages, mail previews) is kept in a database until it is cleaned.",
                 "bell", [], 1 if size else 0, size, setting="ms-settings:notifications",
                 note="Clear notifications from the notification center (Win+N > Clear all).")


def trace_recall() -> Trace:
    root = os.path.join(os.environ.get("LOCALAPPDATA", ""), "CoreAIPlatform.00")
    size, n = 0, 0
    for dp, _dn, fn in os.walk(root):
        for f in fn:
            try:
                size += os.path.getsize(os.path.join(dp, f))
                n += 1
            except OSError:
                pass
    return Trace("recall", "Recall snapshots",
                 "Windows Recall saves screenshots of your screen every few seconds and makes their text "
                 "searchable.", "monitor", [], n, size, setting="ms-settings:privacy-recall",
                 note="Not on this PC." if not n else "Delete snapshots in Settings > Privacy > Recall & snapshots.")


def trace_office() -> Trace:
    entries, keys = [], []
    for ver in reg_subkeys(HKCU, r"Software\Microsoft\Office"):
        for app in reg_subkeys(HKCU, rf"Software\Microsoft\Office\{ver}"):
            for sub in ("File MRU", "Place MRU"):
                k = rf"Software\Microsoft\Office\{ver}\{app}\{sub}"
                vals = reg_values(HKCU, k)
                if vals:
                    keys.append(k)
                    for n, (v, _t) in vals.items():
                        if isinstance(v, str) and "*" in v:
                            entries.append(Entry(v.split("*", 1)[-1], f"{app} {ver}"))
                for user in reg_subkeys(HKCU, rf"Software\Microsoft\Office\{ver}\{app}\User MRU"):
                    k2 = rf"Software\Microsoft\Office\{ver}\{app}\User MRU\{user}\{sub}"
                    vals = reg_values(HKCU, k2)
                    if vals:
                        keys.append(k2)
                        entries += [Entry(v.split("*", 1)[-1], f"{app} {ver}") for n, (v, _t) in vals.items()
                                    if isinstance(v, str) and "*" in v]
    return Trace("office", "Office recent documents", "Documents opened in Word, Excel, PowerPoint and other "
                 "Office apps.", "file-text", entries, len(entries), clear="registry", keys=keys)


def trace_browsers() -> Trace:
    la = os.environ.get("LOCALAPPDATA", "")
    roots = {"Chrome": r"Google\Chrome\User Data", "Edge": r"Microsoft\Edge\User Data",
             "Brave": r"BraveSoftware\Brave-Browser\User Data", "Vivaldi": r"Vivaldi\User Data"}
    entries, size = [], 0
    for b, rel in roots.items():
        for hist in glob.glob(os.path.join(la, rel, "*", "History")):
            try:
                s = os.path.getsize(hist)
            except OSError:
                continue
            size += s
            entries.append(Entry(f"{b} ({os.path.basename(os.path.dirname(hist))})", hist, os.path.getmtime(hist)))
    for hist in glob.glob(os.path.join(os.environ.get("APPDATA", ""), r"Mozilla\Firefox\Profiles\*\places.sqlite")):
        try:
            size += os.path.getsize(hist)
            mtime = os.path.getmtime(hist)
        except OSError:
            continue
        entries.append(Entry("Firefox", hist, mtime))
    return Trace("browsers", "Browser history databases",
                 "Each browser profile keeps its own history. Clear it inside the browser (Ctrl+Shift+Del) so it "
                 "stays consistent.", "external", entries, len(entries), size,
                 note="Read only here: browsers hold these files open.")


ALL_TRACES = [trace_program_launches, trace_bam, trace_timeline, trace_recent_files, trace_jump_lists,
              trace_recent_docs, trace_dialogs, trace_run_dialog, trace_typed_paths, trace_search, trace_shellbags,
              trace_thumbnails, trace_office, trace_notifications, trace_recall, trace_browsers]


def traces() -> list[Trace]:
    out = []
    for fn in ALL_TRACES:
        try:
            out.append(fn())
        except Exception as exc:  # one broken source must not hide the others
            out.append(Trace(fn.__name__.replace("trace_", ""), fn.__name__, f"Could not read: {exc}", "alert"))
    return out


# =============================================================================== clearing + backups
def _reg_delete_tree(root, key: str) -> None:
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _reg_delete_tree(root, key + "\\" + sub)
        winreg.DeleteKey(root, key)
    except FileNotFoundError:
        pass


def clear_trace(t: Trace) -> dict:
    """Clear one trace. Returns {'cleared': n, 'skipped': n, 'backup': path}."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if t.clear == "registry":
        path = os.path.join(backup_dir(), f"{stamp}-{t.id}.reg")
        parts = []
        for i, key in enumerate(t.keys):
            tmp = path + f".{i}"
            try:
                r = subprocess.run(["reg", "export", "HKCU\\" + key, tmp, "/y"], capture_output=True,
                                   creationflags=CREATE_NO_WINDOW, timeout=60)
                if r.returncode == 0 and os.path.exists(tmp):
                    with open(tmp, encoding="utf-16") as f:
                        text = f.read()
                    parts.append(text if not parts else text.split("\n", 1)[1])
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        if not parts:
            return {"cleared": 0, "skipped": 0, "backup": ""}
        with open(path, "w", encoding="utf-16") as f:
            f.write("\n".join(parts))
        for key in t.keys:
            _reg_delete_tree(HKCU, key)
            if t.id in ("userassist",):
                winreg.CreateKey(HKCU, key)
        return {"cleared": t.count, "skipped": 0, "backup": path}
    if t.clear in ("files", "cache"):
        dest = os.path.join(backup_dir(), f"{stamp}-{t.id}") if t.clear == "files" else ""
        done = skipped = 0
        for pat in t.paths:
            for p in glob.glob(pat):
                if not os.path.isfile(p):
                    continue
                try:
                    if dest:
                        sub = os.path.join(dest, os.path.basename(os.path.dirname(p)))
                        os.makedirs(sub, exist_ok=True)
                        shutil.move(p, os.path.join(sub, os.path.basename(p)))
                        with open(os.path.join(dest, "origin.txt"), "a", encoding="utf-8") as f:
                            f.write(f"{os.path.dirname(p)}\n")
                    else:
                        os.remove(p)
                    done += 1
                except OSError:
                    skipped += 1
        return {"cleared": done, "skipped": skipped, "backup": dest}
    raise ValueError("This trace cannot be cleared from DriveShift")


@dataclass
class Backup:
    path: str
    trace_id: str
    when: float
    kind: str      # reg | files


def backups() -> list[Backup]:
    out = []
    for p in glob.glob(os.path.join(backup_dir(), "*")):
        base = os.path.basename(p)
        try:
            when = time.mktime(time.strptime(base[:15], "%Y%m%d-%H%M%S"))
        except ValueError:
            continue
        tid = base[16:].rsplit(".", 1)[0] if base.endswith(".reg") else base[16:]
        out.append(Backup(p, tid, when, "reg" if base.endswith(".reg") else "files"))
    return sorted(out, key=lambda b: b.when, reverse=True)


def restore_backup(b: Backup) -> bool:
    if b.kind == "reg":
        r = subprocess.run(["reg", "import", b.path], capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=60)
        return r.returncode == 0
    origins = []
    try:
        with open(os.path.join(b.path, "origin.txt"), encoding="utf-8") as f:
            origins = sorted({l.strip() for l in f if l.strip()})
    except OSError:
        return False
    by_name = {os.path.basename(o): o for o in origins}
    for sub in os.listdir(b.path):
        src = os.path.join(b.path, sub)
        if not os.path.isdir(src) or sub not in by_name:
            continue
        for fn in os.listdir(src):
            target = os.path.join(by_name[sub], fn)
            if not os.path.exists(target):
                shutil.copy2(os.path.join(src, fn), target)
    return True


# =============================================================================== data-collection settings
@dataclass
class Setting:
    id: str
    title: str
    description: str
    uri: str
    values: list[tuple] = field(default_factory=list)   # (key, name, off_value) in HKCU; empty = read-only here
    state: str = "unknown"                               # on | off | unknown
    machine: str = ""                                    # explanation when managed machine-wide

    @property
    def switchable(self) -> bool:
        return bool(self.values)


CDM = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
SETTINGS = [
    Setting("adid", "Advertising ID", "Apps can use an ID to show you personalized ads across apps.",
            "ms-settings:privacy-general", [(r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo", "Enabled", 0)]),
    Setting("trackprogs", "Track app launches", "Windows records which programs you start (the 'Programs you "
            "launched' trace) to improve Start and search.", "ms-settings:privacy-general",
            [(EXPLORER + r"\Advanced", "Start_TrackProgs", 0)]),
    Setting("tailored", "Tailored experiences", "Microsoft uses your diagnostic data for tips, ads and "
            "recommendations.", "ms-settings:privacy-feedback",
            [(r"Software\Microsoft\Windows\CurrentVersion\Privacy", "TailoredExperiencesWithDiagnosticDataEnabled", 0)]),
    Setting("lang", "Website access to your language list", "Websites can read your language list to show "
            "local content.", "ms-settings:privacy-general",
            [(r"Control Panel\International\User Profile", "HttpAcceptLanguageOptOut", 1)]),
    Setting("silentapps", "Silent app installs", "Windows installs suggested apps and games without asking.",
            "ms-settings:privacy-general", [(CDM, "SilentInstalledAppsEnabled", 0)]),
    Setting("suggestions", "Suggestions and ads in Windows", "Suggested content in Settings, Start and the lock "
            "screen, and 'tips and tricks' notifications.", "ms-settings:privacy-general",
            [(CDM, "SubscribedContent-338393Enabled", 0), (CDM, "SubscribedContent-353694Enabled", 0),
             (CDM, "SubscribedContent-353696Enabled", 0), (CDM, "SystemPaneSuggestionsEnabled", 0),
             (CDM, "SubscribedContent-338389Enabled", 0)]),
    Setting("typinginsights", "Typing insights", "Windows analyses your typing to show statistics and "
            "suggestions.", "ms-settings:typing", [(r"Software\Microsoft\Input\Settings", "InsightsEnabled", 0)]),
    Setting("inking", "Inking and typing personalization", "Your typing and handwriting are collected to build "
            "a personal dictionary that can be sent to Microsoft.", "ms-settings:privacy-speechtyping",
            [(r"Software\Microsoft\InputPersonalization", "RestrictImplicitTextCollection", 1),
             (r"Software\Microsoft\InputPersonalization", "RestrictImplicitInkCollection", 1)]),
    Setting("speech", "Online speech recognition", "Voice input is sent to Microsoft's cloud for recognition.",
            "ms-settings:privacy-speech",
            [(r"Software\Microsoft\Speech_OneCore\Settings\OnlineSpeechPrivacy", "HasAccepted", 0)]),
    Setting("clipboard", "Clipboard history", "Everything you copy is kept in a list (Win+V), passwords "
            "included unless the app hides them.", "ms-settings:clipboard",
            [(r"Software\Microsoft\Clipboard", "EnableClipboardHistory", 0)]),
    Setting("feedback", "Feedback requests", "Windows asks for feedback from time to time.",
            "ms-settings:privacy-feedback", [(r"Software\Microsoft\Siuf\Rules", "NumberOfSIUFInPeriod", 0)]),
    Setting("diag", "Optional diagnostic data", "Extra usage data about apps, browsing and features sent to "
            "Microsoft.", "ms-settings:privacy-feedback"),
    Setting("activity", "Activity history", "Windows stores the apps and files you use (the Timeline trace).",
            "ms-settings:privacy-activityhistory"),
    Setting("location", "Location services", "Apps can ask where you are.", "ms-settings:privacy-location"),
]
# Value Windows assumes when a value is missing, if it differs from "on"
DEFAULT_WHEN_MISSING = {("Control Panel\\International\\User Profile", "HttpAcceptLanguageOptOut"): 0,
                        (r"Software\Microsoft\InputPersonalization", "RestrictImplicitTextCollection"): 0,
                        (r"Software\Microsoft\InputPersonalization", "RestrictImplicitInkCollection"): 0,
                        (r"Software\Microsoft\Siuf\Rules", "NumberOfSIUFInPeriod"): None,
                        (r"Software\Microsoft\Clipboard", "EnableClipboardHistory"): 0}


def _read_state(s: Setting) -> str:
    if s.id == "diag":
        v = reg_get(HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection", "AllowTelemetry")
        p = reg_get(HKLM, r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry")
        v = p if p is not None else v
        s.machine = "Machine-wide setting; change it in Windows Settings."
        return "unknown" if v is None else ("on" if int(v) >= 3 else "off")
    if s.id == "activity":
        v = reg_get(HKLM, r"SOFTWARE\Policies\Microsoft\Windows\System", "PublishUserActivities")
        s.machine = "Managed in Windows Settings."
        return "off" if v == 0 else "on"
    if s.id == "location":
        v = reg_get(HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\location",
                    "Value")
        s.machine = "Machine-wide setting; change it in Windows Settings."
        return "off" if str(v).lower() == "deny" else "on"
    on = False
    for key, name, off in s.values:
        v = reg_get(HKCU, key, name)
        if v is None:
            v = DEFAULT_WHEN_MISSING.get((key, name), 1)
            if v is None:
                v = 1
        if v != off:
            on = True
    return "on" if on else "off"


def settings() -> list[Setting]:
    out = []
    for s in SETTINGS:
        c = Setting(s.id, s.title, s.description, s.uri, list(s.values))
        try:
            c.state = _read_state(c)
        except OSError:
            c.state = "unknown"
        out.append(c)
    return out


def _settings_backup_path() -> str:
    return os.path.join(backup_dir(), "settings.json")


def _load_settings_backup() -> dict:
    try:
        with open(_settings_backup_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def turn_off(s: Setting) -> None:
    """Switch a per-user setting off; the previous values are saved once for restore()."""
    store = _load_settings_backup()
    if s.id not in store:
        prev = []
        for key, name, _off in s.values:
            try:
                with winreg.OpenKey(HKCU, key) as k:
                    v, t = winreg.QueryValueEx(k, name)
                prev.append([key, name, v, t])
            except OSError:
                prev.append([key, name, None, None])
        store[s.id] = prev
        with open(_settings_backup_path(), "w", encoding="utf-8") as f:
            json.dump(store, f, indent=1)
    for key, name, off in s.values:
        with winreg.CreateKeyEx(HKCU, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(off))


def can_restore(s: Setting) -> bool:
    return s.id in _load_settings_backup()


def restore_setting(s: Setting) -> None:
    store = _load_settings_backup()
    for key, name, v, t in store.get(s.id, []):
        with winreg.CreateKeyEx(HKCU, key, 0, winreg.KEY_SET_VALUE) as k:
            if v is None:
                try:
                    winreg.DeleteValue(k, name)
                except FileNotFoundError:
                    pass
            else:
                winreg.SetValueEx(k, name, 0, t, v)
    store.pop(s.id, None)
    with open(_settings_backup_path(), "w", encoding="utf-8") as f:
        json.dump(store, f, indent=1)
