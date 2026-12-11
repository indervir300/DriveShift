"""Space that Windows keeps out of sight, with a safe action for each.

Every insight says what the space is, whether it is safe to reclaim, and offers the gentlest way:
open the Windows setting that manages it, run Windows' own tool (DISM, powercfg) elevated, or empty a
folder through DriveShift's checked clean job. Nothing here runs without the user clicking and confirming.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable

from .catalog import CatalogEntry
from .fsutil import folder_size
from .winapi import recycle_bin_size, system_drive

# actions
CLEAN = "clean"          # empty folder contents via the clean job
COMMAND = "command"      # run an elevated Windows command after confirmation
OPEN = "open"            # open the Windows setting / tool that manages it
RECYCLE = "recycle"      # empty the Recycle Bin
INFO = "info"


@dataclass
class Insight:
    id: str
    title: str
    description: str
    icon: str
    action: str = INFO
    action_label: str = ""
    paths: list[str] = field(default_factory=list)
    size: int | None = None              # None: could not be measured
    unreadable: bool = False
    command: tuple[str, str] | None = None   # (exe, params) for COMMAND
    uri: str = ""                        # for OPEN
    confirm: str = ""                    # confirmation text for COMMAND/RECYCLE/CLEAN
    admin: bool = False
    safety: str = "safe"                 # safe | caution | info
    clean_note: str = ""

    @property
    def present(self) -> bool:
        return self.size is None and self.unreadable or bool(self.size)

    def as_entry(self) -> CatalogEntry:
        """A synthetic catalog entry so the existing clean pipeline (checks, confirm, history) applies."""
        return CatalogEntry(id=f"insight-{self.id}", name=self.title, category="system", paths=self.paths,
                            admin=self.admin, clean_safe=True, clean_note=self.clean_note, move=False)


def _windir() -> str:
    return os.environ.get("WINDIR", r"C:\Windows")


def _root() -> str:
    return system_drive() + "\\"


def _file_size(path: str) -> int:
    """Size of a locked system file (hiberfil.sys) from its directory entry, without opening it."""
    folder, name = os.path.split(path)
    try:
        for e in os.scandir(folder):
            if e.name.lower() == name.lower():
                return e.stat(follow_symlinks=False).st_size
    except OSError:
        pass
    return 0


def _measure(paths: list[str], cancel=None) -> tuple[int | None, bool]:
    total, unreadable, any_exists = 0, False, False
    for p in paths:
        if not os.path.exists(p):
            continue
        any_exists = True
        try:
            if not os.listdir(p) and not os.access(p, os.W_OK):
                pass
        except PermissionError:
            unreadable = True
            continue
        except OSError:
            continue
        try:
            total += folder_size(p, cancel).bytes
        except OSError:
            unreadable = True
    if not any_exists:
        return 0, False
    return (None if unreadable and total == 0 else total), unreadable


def collect(cancel: Callable[[], bool] | None = None) -> list[Insight]:
    win, root = _windir(), _root()
    pdata = os.environ.get("ProgramData", os.path.join(root, "ProgramData"))
    out: list[Insight] = []

    rb, rb_items = recycle_bin_size(None)
    out.append(Insight("recycle-bin", "Recycle Bin", f"{rb_items} deleted item(s) still taking space on all drives.",
                       "trash", RECYCLE, "Empty Recycle Bin", size=rb,
                       confirm="Permanently delete everything in the Recycle Bin on all drives?"))

    hib = _file_size(os.path.join(root, "hiberfil.sys"))
    out.append(Insight(
        "hibernation", "Hibernation file",
        "hiberfil.sys holds memory contents for hibernate and Fast Startup. Turning hibernation off deletes it; "
        "Windows then starts with a normal cold boot.",
        "moon", COMMAND, "Turn off hibernation...", size=hib, command=("powercfg.exe", "/hibernate off"),
        confirm="Turn off hibernation and Fast Startup? Windows deletes hiberfil.sys. You can turn it back on with "
                "'powercfg /hibernate on'.", admin=True, safety="caution"))

    page = _file_size(os.path.join(root, "pagefile.sys")) + _file_size(os.path.join(root, "swapfile.sys"))
    out.append(Insight(
        "pagefile", "Page file", "Virtual memory used when RAM is full. Keep it; you can place it on another drive "
        "in Performance Options > Advanced > Virtual memory.", "database", OPEN, "Open virtual memory settings",
        size=page, uri="SystemPropertiesPerformance.exe", safety="info"))

    old = [os.path.join(root, n) for n in ("Windows.old", "$Windows.~BT", "$Windows.~WS", "$WinREAgent")]
    size, unread = _measure(old, cancel)
    out.append(Insight(
        "windows-old", "Previous Windows installation",
        "Files kept after a Windows upgrade so you can go back. Windows removes them after 10 days; Storage settings "
        "can remove them now.", "history", OPEN, "Open Storage settings", paths=old, size=size, unreadable=unread,
        uri="ms-settings:storagesense", safety="caution"))

    wer = [os.path.join(pdata, "Microsoft", "Windows", "WER", n) for n in ("ReportArchive", "ReportQueue", "Temp")]
    size, unread = _measure(wer, cancel)
    out.append(Insight(
        "wer", "Windows error reports", "Crash and problem reports already sent (or waiting) to Microsoft.",
        "alert", CLEAN, "Clean...", paths=wer, size=size, unreadable=unread, admin=True,
        clean_note="Problem reports only; nothing Windows needs."))

    dumps = [os.path.join(win, "Minidump"), os.path.join(win, "LiveKernelReports")]
    size, unread = _measure(dumps, cancel)
    out.append(Insight(
        "dumps", "Memory dumps and kernel reports",
        "Written when Windows or a driver crashes or hangs (GPU driver resets often leave several GB here).",
        "file-text", CLEAN, "Clean...", paths=dumps, size=size, unreadable=unread, admin=True,
        clean_note="Crash dumps; only useful for diagnosing an old crash."))

    do = os.path.join(win, "ServiceProfiles", "NetworkService", "AppData", "Local", "Microsoft", "Windows",
                      "DeliveryOptimization", "Cache")
    size, unread = _measure([do], cancel)
    out.append(Insight(
        "delivery-optimization", "Delivery Optimization cache",
        "Update pieces Windows shares with other PCs. Safe to clear; Windows downloads again what it needs.",
        "refresh", COMMAND, "Clear cache...", paths=[do], size=size, unreadable=unread,
        command=("powershell.exe", "-NoProfile -Command Delete-DeliveryOptimizationCache -Force"),
        confirm="Clear the Delivery Optimization cache?", admin=True))

    out.append(Insight(
        "component-store", "Windows component store (WinSxS)",
        "Superseded versions of Windows components kept after updates. DISM removes the ones no longer needed. "
        "This takes several minutes in a console window.", "sparkles", COMMAND, "Clean up components...",
        size=None, command=("cmd.exe", "/k Dism.exe /Online /Cleanup-Image /StartComponentCleanup"),
        confirm="Run DISM component cleanup? It runs in a console window and can take 5-15 minutes. Updates "
                "installed so far can no longer be uninstalled.", admin=True, safety="caution"))

    out.append(Insight(
        "reserved-storage", "Reserved storage",
        "Windows sets aside about 7 GB so updates always have room. Turning it off frees that space, but large "
        "updates may then fail when the drive is nearly full.", "shield", COMMAND, "Turn off reserved storage...",
        size=None, command=("cmd.exe", "/k Dism.exe /Online /Set-ReservedStorageState /State:Disabled"),
        confirm="Turn off reserved storage? Windows may need it for future updates; turn it back on with "
                "'DISM /Online /Set-ReservedStorageState /State:Enabled'.", admin=True, safety="caution"))

    drivers = os.path.join(win, "System32", "DriverStore", "FileRepository")
    size, unread = _measure([drivers], cancel)
    out.append(Insight(
        "driver-store", "Driver store",
        "Every driver version ever installed, including old GPU drivers. Disk Cleanup's 'Device driver packages' "
        "removes the unused ones safely.", "wrench", COMMAND, "Open Disk Cleanup", paths=[drivers],
        size=size, unreadable=unread, command=("cleanmgr.exe", "/d " + system_drive()), admin=True, safety="info"))

    leftovers = [os.path.join(root, n) for n in ("NVIDIA", "AMD")]
    size, unread = _measure(leftovers, cancel)
    out.append(Insight(
        "driver-installers", "Extracted driver installers",
        "Driver setup files unpacked by NVIDIA and AMD installers. Not needed after installation.", "drive",
        CLEAN, "Clean...", paths=[p for p in leftovers if os.path.isdir(p)], size=size, unreadable=unread,
        admin=True, clean_note="Installer files only; the installed drivers are not touched."))

    installer = os.path.join(win, "Installer")
    size, unread = _measure([installer], cancel)
    out.append(Insight(
        "installer-cache", "Windows Installer cache",
        "Needed to repair, update and uninstall programs. Never delete it by hand.", "shield-check", INFO,
        paths=[installer], size=size, unreadable=unread, safety="info"))

    search = os.path.join(pdata, "Microsoft", "Search", "Data")
    size, unread = _measure([search], cancel)
    out.append(Insight(
        "search-index", "Search index",
        "The Windows Search database. If it grew very large, rebuild it from Indexing Options > Advanced.",
        "search", OPEN, "Open Indexing Options", paths=[search], size=size, unreadable=unread,
        uri="control.exe srchadmin.dll", safety="info"))

    out.append(Insight(
        "restore-points", "System Restore and shadow copies",
        "Restore points live in the hidden System Volume Information folder and can use several percent of the "
        "drive. Choose how much space they may use in System Protection > Configure.", "undo", OPEN,
        "Open System Protection", size=None, uri="SystemPropertiesProtection.exe", safety="info"))
    return out


def run_command(ins: Insight) -> int | None:
    from .winapi import shell_runas
    exe, params = ins.command
    return shell_runas(exe, params, show=exe in ("cmd.exe", "powershell.exe") or exe == "cleanmgr.exe")
