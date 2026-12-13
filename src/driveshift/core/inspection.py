"""Read-only leftover evidence for removed apps."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from . import links, watchdog
from .fsutil import Cancelled, folder_size, human_size


@dataclass(frozen=True)
class InspectionRow:
    name: str
    state: str
    detail: str
    path: str = ""


@dataclass(frozen=True)
class Inspection:
    summary: str
    rows: tuple[InspectionRow, ...]

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"


def checkpoint(cancel) -> None:
    if cancel and cancel():
        raise Cancelled("Cancelled.")


def local_path(path: str) -> Path:
    resolved = Path(os.path.abspath(path))
    if any(links.link_kind(str(part)) for part in (resolved, *resolved.parents)):
        raise ValueError(f"Links and offline placeholders are excluded: {path}")
    return resolved


def _name_tokens(value: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", value.casefold()))


def _name_match(query: tuple[str, ...], value: str) -> str:
    tokens = _name_tokens(value)
    if tokens == query:
        return "Exact name match"
    if any(tokens[i:i + len(query)] == query for i in range(len(tokens) - len(query) + 1)):
        return "Name appears in the item"
    return ""


def leftover_directories(cancel=None, unavailable=None):
    candidates = [os.environ.get(key, "") for key in ("LOCALAPPDATA", "APPDATA", "ProgramData", "ProgramFiles", "ProgramFiles(x86)")]
    candidates += [str(Path.home() / "Saved Games"), str(Path.home() / "Documents" / "My Games")]
    for root in dict.fromkeys(path for path in candidates if path and os.path.isdir(path)):
        folders = [(root, 0)]
        while folders:
            checkpoint(cancel)
            parent, level = folders.pop()
            try:
                local_path(parent)
                with os.scandir(parent) as entries:
                    for entry in entries:
                        checkpoint(cancel)
                        if not entry.is_dir(follow_symlinks=False) or links.link_kind(entry.path):
                            continue
                        yield Path(entry.path)
                        if level == 0:
                            folders.append((entry.path, 1))
            except (OSError, ValueError):
                if unavailable:
                    unavailable()


def uninstall_leftovers(name: str, scan_startup: bool = True, *, cancel=None) -> Inspection:
    query = _name_tokens(name)
    if len("".join(query)) < 3:
        raise ValueError("Enter at least three letters or digits from the application's name.")
    rows = []
    installed = [row for row in watchdog._installed_programs() if _name_match(query, row[0])]
    for title, publisher, directory in installed:
        rows.append(InspectionRow(title, "Still registered", publisher or "Windows uninstall registry entry", directory))

    seen = set()
    skipped = 0

    def count_unavailable():
        nonlocal skipped
        skipped += 1

    for folder in leftover_directories(cancel, count_unavailable):
        evidence = _name_match(query, folder.name)
        if evidence and os.path.normcase(folder) not in seen and os.path.normcase(folder.parent) not in seen:
            seen.add(os.path.normcase(folder))
            size = folder_size(str(folder), cancel)
            detail = f"{evidence} · {human_size(size.bytes)} readable"
            rows.append(InspectionRow(folder.name, "Folder candidate", detail, str(folder)))

    if scan_startup:
        checkpoint(cancel)
        for item in watchdog.autoruns(include_wmi=False):
            checkpoint(cancel)
            evidence = _name_match(query, item.name) or _name_match(query, Path(item.exe).stem)
            if evidence:
                detail = f"{evidence} · {item.kind} · {'enabled' if item.enabled else 'disabled'} · {item.location}"
                if item.exe and os.path.isabs(item.exe) and not os.path.exists(item.exe):
                    detail += " · Executable path missing or inaccessible"
                rows.append(InspectionRow(item.name, "Startup candidate", detail, item.exe))
    summary = f"{len(rows):,} matching records · {len(installed):,} still registered"
    if skipped:
        summary += f" · {skipped:,} locations unavailable"
    return Inspection(summary + " · Review the evidence before taking action.", tuple(rows))
