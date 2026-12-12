"""Detect disappeared Windows app registrations and look for remaining files and startups."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import winreg
from dataclasses import asdict, dataclass, replace
from functools import cache
from pathlib import Path

from . import inspection, safety, watchdog
from .appdata import data_dir
from .fsutil import folder_size, human_size
from .winapi import DRIVE_FIXED, drive_type

_UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"


@dataclass(frozen=True)
class RegisteredApp:
    key: str
    name: str
    publisher: str = ""
    location: str = ""
    version: str = ""
    seen_location: bool = False

    @property
    def product(self) -> tuple[str, ...]:
        tokens = inspection._name_tokens(self.name)
        version = inspection._name_tokens(self.version)
        if version and len(version) < len(tokens):
            for offset in range(len(tokens) - len(version) + 1):
                if tokens[offset:offset + len(version)] == version:
                    return tokens[:offset] + tokens[offset + len(version):]
        return tokens


def _value(handle, field: str):
    try:
        return winreg.QueryValueEx(handle, field)[0]
    except FileNotFoundError:
        return None


def _text(handle, field: str) -> str:
    value = _value(handle, field)
    return value.strip() if isinstance(value, str) else ""


def _registrations(cancel=None) -> list[RegisteredApp]:
    """Propagate access and enumeration errors so a partial inventory cannot look like an uninstall."""
    apps = []
    views = (("user", winreg.HKEY_CURRENT_USER, 0),
             ("machine64", winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
             ("machine32", winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY))
    for scope, hive, view in views:
        inspection.checkpoint(cancel)
        try:
            handle = winreg.OpenKey(hive, _UNINSTALL, 0, winreg.KEY_READ | view)
        except FileNotFoundError:
            continue
        with handle:
            count, _, modified = winreg.QueryInfoKey(handle)
            for number in range(count):
                inspection.checkpoint(cancel)
                key = winreg.EnumKey(handle, number)
                with winreg.OpenKey(handle, key, 0, winreg.KEY_READ | view) as entry:
                    name = _text(entry, "DisplayName")
                    if not name or _value(entry, "SystemComponent") == 1 or _value(entry, "ParentKeyName"):
                        continue
                    if _text(entry, "ReleaseType").casefold() in ("update", "security update", "hotfix"):
                        continue
                    location = os.path.expandvars(_text(entry, "InstallLocation").strip('"'))
                    apps.append(RegisteredApp(f"{scope}:{key.casefold()}", name, _text(entry, "Publisher"),
                                              os.path.normpath(location) if location else "",
                                              _text(entry, "DisplayVersion")))
            new_count, _, new_modified = winreg.QueryInfoKey(handle)
            if (new_count, new_modified) != (count, modified):
                raise OSError("App registrations changed during the check. The previous inventory was retained.")
    return apps


def _path_status(path: str) -> bool | None:
    path = Path(path)
    if not path.is_absolute() or path == path.parent or drive_type(path.anchor) != DRIVE_FIXED:
        return None
    try:
        return stat.S_ISDIR(path.stat().st_mode)
    except FileNotFoundError:
        try:
            inspection.local_path(str(path))
        except ValueError:
            return None
        return False if Path(path.anchor).is_dir() else None
    except OSError:
        return None


_REASONS = {"registration": "Previous Windows registration disappeared",
            "directory": "Previously present install folder is missing; Windows still has an app registration"}


def _aliases(app: RegisteredApp) -> set[tuple[str, ...]]:
    names = {app.product, inspection._name_tokens(Path(app.location).name)}
    return {alias for alias in names if len("".join(alias)) >= 4 and alias not in {
        ("program", "files"), ("applications",), ("windows",), ("common",), ("software",)}}


def _safe_folder(path: str) -> bool:
    p = Path(path)
    if not p.is_absolute() or p == p.parent or drive_type(p.anchor) != DRIVE_FIXED or not p.is_dir():
        return False
    if {part.casefold() for part in p.parts} & {"common files", "windowsapps", "$recycle.bin", "system volume information"}:
        return False
    for root, reason in safety.protected_trees():
        if safety.is_within(path, root):
            if not reason.startswith("installed programs") or safety.norm(path) == safety.norm(root):
                return False
    return not any(safety.norm(path) == safety.norm(root) for root, _ in safety.protected_exact())


def _rows(removed, installed, cancel) -> tuple[inspection.InspectionRow, ...]:
    if not removed:
        return ()
    apps = [(app, reason, _aliases(app)) for app, reason in removed]
    rows, seen = [], set()
    active_paths = [app.location for app in installed if _path_status(app.location) is True]

    @cache
    def shared_folder(path: str) -> bool:
        return any(safety.is_within(path, p) or safety.is_within(p, path) for p in active_paths)

    @cache
    def size_of(path: str) -> str:
        return human_size(folder_size(path, cancel).bytes)

    def add_folder(app, reason, path: str, evidence: str):
        key = app.key, safety.norm(path)
        if key in seen or shared_folder(path) or not _safe_folder(path):
            return
        try:
            inspection.local_path(path)
        except ValueError:
            return
        seen.add(key)
        rows.append(inspection.InspectionRow(app.name, "Folder candidate",
                    f"{_REASONS[reason]} · {evidence} · {size_of(path)} readable", path))

    for app, reason, _ in apps:
        inspection.checkpoint(cancel)
        if app.location and reason == "registration":
            add_folder(app, reason, app.location, "Previously registered install folder")
    for folder in inspection.leftover_directories(cancel):
        names = {inspection._name_tokens(folder.name), inspection._name_tokens(folder.parent.name + " " + folder.name)}
        for app, reason, aliases in apps:
            if aliases & names or any("".join(name) == "".join(alias) for alias in aliases for name in names):
                add_folder(app, reason, str(folder), "Folder name matches the previous app record")

    inspection.checkpoint(cancel)
    for item in watchdog.startup_entries():
        inspection.checkpoint(cancel)
        path = item.exe
        names = {inspection._name_tokens(item.name), inspection._name_tokens(Path(path).stem)}
        for app, reason, aliases in apps:
            under_install = os.path.isabs(path) and app.location and safety.is_within(path, app.location)
            if not (under_install or names & aliases):
                continue
            if os.path.isabs(path) and shared_folder(path):
                continue
            evidence = "Points into the former install folder" if under_install else "Startup name matches the previous app record"
            rows.append(inspection.InspectionRow(app.name, "Startup candidate",
                        f"{_REASONS[reason]} · {evidence} · {item.name} ({item.kind})", path))
    return tuple(sorted(rows, key=lambda row: (row.name.casefold(), row.state, row.path.casefold())))


def _read_inventory(path: Path) -> dict | None:
    try:
        with path.open(encoding="utf-8") as source:
            document = json.load(source)
    except FileNotFoundError:
        return None
    if not isinstance(document, dict) or document.get("version") != 1:
        raise ValueError("The saved app inventory has an unsupported format.")
    return document


def _write_inventory(path: Path, installed: list[RegisteredApp], removed) -> None:
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="app-inventory-", suffix=".tmp",
                                         dir=path.parent, delete=False) as target:
            pending = Path(target.name)
            json.dump({"version": 1, "installed": [asdict(app) for app in installed],
                       "removed": [{"app": asdict(app), "reason": reason} for app, reason in removed]}, target,
                      ensure_ascii=False)
        os.replace(pending, path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def scan_leftovers(*, cancel=None, inventory_path: str | None = None) -> inspection.Inspection:
    path = Path(inventory_path) if inventory_path else Path(data_dir()) / "app-inventory.json"
    saved = _read_inventory(path)
    registered = _registrations(cancel)
    previous = [RegisteredApp(**row) for row in saved["installed"]] if saved else []
    before = {app.key: app for app in previous}
    installed, removed = [], {}
    for app in registered:
        inspection.checkpoint(cancel)
        status = _path_status(app.location)
        old = before.get(app.key)
        same_location = old and os.path.normcase(old.location) == os.path.normcase(app.location)
        seen = status is True or bool(same_location and old.seen_location)
        app = replace(app, seen_location=seen)
        installed.append(app)
        if seen and status is False:
            removed[app.key] = app, "directory"
    if not saved:
        _write_inventory(path, installed, ())
        return inspection.Inspection(f"Baseline saved for {len(installed):,} Windows app registrations. Later scans check for leftovers after removal.", ())

    candidates = [RegisteredApp(**row["app"]) for row in saved["removed"] if row["reason"] == "registration"] + previous
    installed_keys = {app.key for app in installed}
    publishers: dict[tuple[str, ...], set[str]] = {}
    for app in installed:
        publishers.setdefault(app.product, set()).add(app.publisher.casefold())
    for app in candidates:
        inspection.checkpoint(cancel)
        matches = publishers.get(app.product, set())
        if app.key not in installed_keys and not (matches and (
                not app.publisher or "" in matches or app.publisher.casefold() in matches)):
            removed[app.key] = app, "registration"
    distinct = {(app.product, app.publisher.casefold(), os.path.normcase(app.location), reason): (app, reason)
                for app, reason in removed.values()}
    rows = _rows(tuple(distinct.values()), installed, cancel)
    inspection.checkpoint(cancel)
    _write_inventory(path, installed, distinct.values())
    detected = len({row.name.casefold() for row in rows})
    return inspection.Inspection(f"{len(distinct):,} changed app records · {len(rows):,} possible leftovers across {detected:,} apps", rows)
