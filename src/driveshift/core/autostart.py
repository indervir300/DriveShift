"""Start DriveShift with Windows (per user, HKCU Run key), minimized to the notification area."""

from __future__ import annotations

import subprocess
import winreg

from .winapi import self_command

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "DriveShift"


def command() -> str:
    exe, lead = self_command()
    return subprocess.list2cmdline([exe] + lead + ["--tray"])


def is_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            winreg.QueryValueEx(k, NAME)
            return True
    except OSError:
        return False


def set_enabled(on: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(k, NAME)
            except FileNotFoundError:
                pass
