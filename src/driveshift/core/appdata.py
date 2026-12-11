"""Where DriveShift keeps its settings, history log and job files."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field

from .winapi import list_drives, system_drive


def data_dir() -> str:
    override = os.environ.get("DRIVESHIFT_HOME")
    base = override or os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "DriveShift")
    os.makedirs(base, exist_ok=True)
    return base


def history_path() -> str:
    return os.path.join(data_dir(), "history.jsonl")


def jobs_dir() -> str:
    path = os.path.join(data_dir(), "jobs")
    os.makedirs(path, exist_ok=True)
    return path


def user_catalog_dir() -> str:
    """Extra catalog files (*.json) dropped here are merged with the built-in one."""
    return os.path.join(data_dir(), "catalog.d")


def resource_path(*parts: str) -> str:
    """Path to a bundled resource, both from source and inside a PyInstaller build."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "driveshift", *parts)
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), *parts)


def default_target_root() -> str:
    """Best guess for where relocated folders go: the fixed NTFS drive
    (other than the system drive) with the most free space."""
    best = None
    for d in list_drives():
        if d.letter.upper() == system_drive() or d.type_name != "fixed":
            continue
        if best is None or d.free > best.free:
            best = d
    return os.path.join(best.root, "DriveShift") if best else ""


@dataclass
class Settings:
    theme: str = "dark"                # dark | light
    target_root: str = ""
    robocopy_threads: int = 8
    check_timestamps: bool = True
    show_missing: bool = False
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "Settings":
        path = os.path.join(data_dir(), "settings.json")
        s = cls()
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
            for key, value in raw.items():
                if hasattr(s, key):
                    setattr(s, key, value)
        except (OSError, ValueError):
            pass
        if not s.target_root:
            s.target_root = default_target_root()
        return s

    def save(self) -> None:
        path = os.path.join(data_dir(), "settings.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(asdict(self), fh, indent=2)
        os.replace(tmp, path)
