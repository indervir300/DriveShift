"""Thin ctypes wrappers around the Win32 calls DriveShift needs.

Everything here degrades gracefully when not on Windows so the pure-Python
parts of the code base can still be imported (for example by linters).
"""

from __future__ import annotations

import ctypes
import os
import string
import subprocess
import sys
from ctypes import wintypes
from dataclasses import dataclass

IS_WINDOWS = sys.platform == "win32"

# Hide console windows of child processes (robocopy, cmd) in the GUI build.
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0

DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4
DRIVE_CDROM = 5
DRIVE_RAMDISK = 6
DRIVE_TYPE_NAMES = {
    0: "unknown",
    1: "no root",
    DRIVE_REMOVABLE: "removable",
    DRIVE_FIXED: "fixed",
    DRIVE_REMOTE: "network",
    DRIVE_CDROM: "optical",
    DRIVE_RAMDISK: "RAM disk",
}


def oem_codepage() -> str:
    """Code page console programs such as robocopy write to a pipe with."""
    if IS_WINDOWS:
        return "cp%d" % ctypes.windll.kernel32.GetOEMCP()
    return "utf-8"


def is_admin() -> bool:
    if not IS_WINDOWS:
        return os.geteuid() == 0  # type: ignore[attr-defined]
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def system_drive() -> str:
    return os.environ.get("SystemDrive", "C:").upper()


@dataclass
class DriveInfo:
    letter: str          # "C:"
    root: str            # "C:\\"
    label: str
    filesystem: str
    drive_type: int
    total: int
    free: int

    @property
    def used(self) -> int:
        return self.total - self.free

    @property
    def type_name(self) -> str:
        return DRIVE_TYPE_NAMES.get(self.drive_type, "unknown")

    @property
    def is_system(self) -> bool:
        return self.letter.upper() == system_drive()


def drive_type(root: str) -> int:
    if not IS_WINDOWS:
        return DRIVE_FIXED
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))


def volume_info(root: str) -> tuple[str, str]:
    """Return (label, filesystem) for a volume root like 'D:\\'."""
    if not IS_WINDOWS:
        return "", ""
    label = ctypes.create_unicode_buffer(261)
    fs = ctypes.create_unicode_buffer(261)
    serial = wintypes.DWORD()
    maxlen = wintypes.DWORD()
    flags = wintypes.DWORD()
    old = ctypes.windll.kernel32.SetErrorMode(1)  # no "insert disk" popups
    try:
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root), label, 261, ctypes.byref(serial),
            ctypes.byref(maxlen), ctypes.byref(flags), fs, 261)
    finally:
        ctypes.windll.kernel32.SetErrorMode(old)
    if not ok:
        return "", ""
    return label.value, fs.value


def volume_root(path: str) -> str:
    """Mount point (volume root) containing *path*, e.g. 'C:\\'."""
    if IS_WINDOWS:
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetVolumePathNameW(ctypes.c_wchar_p(os.path.abspath(path)), buf, 1024):
            return buf.value
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    return drive + "\\"


def list_drives() -> list[DriveInfo]:
    import shutil

    drives: list[DriveInfo] = []
    if not IS_WINDOWS:
        return drives
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << i):
            continue
        root = f"{letter}:\\"
        dtype = drive_type(root)
        if dtype in (0, 1, DRIVE_CDROM):
            continue
        label, fs = volume_info(root)
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        drives.append(DriveInfo(f"{letter}:", root, label, fs, dtype, usage.total, usage.free))
    return drives


def free_space(path: str) -> int:
    import shutil

    probe = path
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    return shutil.disk_usage(probe or path).free


# ----------------------------------------------------------------- processes
class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def running_process_names() -> set[str]:
    """Lower-case executable names (without .exe) of all running processes."""
    names: set[str] = set()
    if not IS_WINDOWS:
        return names
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return names
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            exe = entry.szExeFile.lower()
            if exe.endswith(".exe"):
                exe = exe[:-4]
            names.add(exe)
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return names


# ------------------------------------------------------------------ elevation
class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", ctypes.c_ulong),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def self_command() -> tuple[str, list[str]]:
    """Executable and leading arguments that start DriveShift again."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    exe = sys.executable
    pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pythonw):
        exe = pythonw
    return exe, ["-m", "driveshift"]


def run_elevated(args: list[str], show: bool = False) -> int | None:
    """Start DriveShift elevated (UAC prompt) with *args*.

    Returns a process handle (int) or None when the user declined UAC.
    """
    exe, lead = self_command()
    params = subprocess.list2cmdline(lead + args)
    info = _SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = exe
    info.lpParameters = params
    info.lpDirectory = _source_root_for_elevation()
    info.nShow = 1 if show else 0
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        return None
    return info.hProcess


def _source_root_for_elevation() -> str | None:
    """When running from source the elevated python must find the package."""
    if getattr(sys, "frozen", False):
        return None
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return here  # .../src


def process_exit_code(handle: int) -> int | None:
    """None while the process still runs, else its exit code."""
    code = wintypes.DWORD()
    if not ctypes.windll.kernel32.GetExitCodeProcess(wintypes.HANDLE(handle), ctypes.byref(code)):
        return -1
    return None if code.value == 259 else code.value  # STILL_ACTIVE


def close_handle(handle: int) -> None:
    ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))


def developer_mode_enabled() -> bool:
    """Developer Mode lets non-admin users create symbolic links."""
    if not IS_WINDOWS:
        return True
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows\CurrentVersion\AppModelUnlock") as key:
            value, _ = winreg.QueryValueEx(key, "AllowDevelopmentWithoutDevLicense")
            return bool(value)
    except OSError:
        return False


def open_in_explorer(path: str) -> None:
    if IS_WINDOWS and os.path.exists(path):
        os.startfile(path)  # type: ignore[attr-defined]


def shell_runas(exe: str, params: str, show: bool = True, wait: bool = False) -> int | None:
    """Run any program elevated (UAC). Returns the exit code when *wait*, else 0; None if declined."""
    info = _SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040
    info.lpVerb = "runas"
    info.lpFile = exe
    info.lpParameters = params
    info.nShow = 1 if show else 0
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        return None
    if not wait:
        close_handle(info.hProcess)
        return 0
    ctypes.windll.kernel32.WaitForSingleObject(wintypes.HANDLE(info.hProcess), 0xFFFFFFFF)
    code = process_exit_code(info.hProcess)
    close_handle(info.hProcess)
    return code


def open_uri(uri: str) -> None:
    """Open ms-settings: pages, control panel applets and similar."""
    if IS_WINDOWS:
        os.startfile(uri)  # type: ignore[attr-defined]


class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


class _WIN32_FIND_STREAM_DATA(ctypes.Structure):
    _fields_ = [("StreamSize", ctypes.c_longlong), ("cStreamName", wintypes.WCHAR * 296)]


if IS_WINDOWS:
    _stream_api = ctypes.WinDLL("kernel32", use_last_error=True)
    _stream_api.FindFirstStreamW.argtypes = (wintypes.LPCWSTR, ctypes.c_int,
                                             ctypes.POINTER(_WIN32_FIND_STREAM_DATA), wintypes.DWORD)
    _stream_api.FindFirstStreamW.restype = wintypes.HANDLE
    _stream_api.FindNextStreamW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_WIN32_FIND_STREAM_DATA))
    _stream_api.FindNextStreamW.restype = wintypes.BOOL
    _stream_api.FindClose.argtypes = (wintypes.HANDLE,)
    _stream_api.FindClose.restype = wintypes.BOOL


def has_named_streams(path: str) -> bool:
    """Check whether a regular file contains data outside its default stream."""
    if not IS_WINDOWS:
        return False
    if not path.startswith("\\\\?\\"):
        path = "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path
    data = _WIN32_FIND_STREAM_DATA()
    handle = _stream_api.FindFirstStreamW(path, 0, ctypes.byref(data), 0)
    if handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        if code in (38, 87):  # no streams, or streams unsupported by the volume
            return False
        raise ctypes.WinError(code)
    try:
        if data.cStreamName != "::$DATA" or _stream_api.FindNextStreamW(handle, ctypes.byref(data)):
            return True
        code = ctypes.get_last_error()
        if code != 38:  # ERROR_HANDLE_EOF
            raise ctypes.WinError(code)
        return False
    finally:
        _stream_api.FindClose(handle)


def recycle_bin_size(root: str | None = None) -> tuple[int, int]:
    """(bytes, items) in the Recycle Bin of *root*, or of all drives."""
    info = _SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(info)
    if ctypes.windll.shell32.SHQueryRecycleBinW(root, ctypes.byref(info)) != 0:
        return 0, 0
    return info.i64Size, info.i64NumItems


def empty_recycle_bin(root: str | None = None) -> bool:
    # SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND; the app asks first
    return ctypes.windll.shell32.SHEmptyRecycleBinW(None, root, 0x7) in (0, -2147418113)
