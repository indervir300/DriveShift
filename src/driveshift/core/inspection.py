"""Read-only project storage breakdowns and leftover evidence."""

from __future__ import annotations

import json
import os
import re
import stat
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path

from . import links, watchdog
from .storage_tools import is_developer_output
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


def _inventory(root: Path, cancel) -> tuple[dict[str, os.stat_result], list[InspectionRow]]:
    found, skipped = {}, []
    directories = [root]
    while directories:
        checkpoint(cancel)
        folder = directories.pop()
        try:
            local_path(str(folder))
            with os.scandir(folder) as entries:
                for entry in entries:
                    checkpoint(cancel)
                    rel = os.path.relpath(entry.path, root)
                    try:
                        info = entry.stat(follow_symlinks=False)
                        attributes = getattr(info, "st_file_attributes", 0)
                        if stat.S_ISLNK(info.st_mode) or attributes & (0x400 | 0x1000 | 0x40000 | 0x400000):
                            skipped.append(InspectionRow(rel, "Skipped", "Link or offline item", entry.path))
                        elif stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode):
                            found[rel] = info
                            if stat.S_ISDIR(info.st_mode):
                                directories.append(Path(entry.path))
                    except OSError:
                        skipped.append(InspectionRow(rel, "Skipped", "Could not read file attributes", entry.path))
        except (OSError, ValueError):
            skipped.append(InspectionRow(os.path.relpath(folder, root), "Skipped", "Could not read folder", str(folder)))
    return found, skipped


_DEPS = {"node_modules", "bower_components", "site-packages", "dist-packages", "vendor", ".venv", "venv"}
_CACHE = {"__pycache__", ".gradle", ".dart_tool", ".mypy_cache", ".ruff_cache", ".pytest_cache",
          "deriveddatacache", ".pnpm-store", ".turbo", ".parcel-cache"}
_SOURCE_EXT = {".py", ".pyi", ".rs", ".go", ".cs", ".fs", ".vb", ".cpp", ".c", ".h", ".hpp", ".dart",
               ".js", ".ts", ".jsx", ".tsx", ".css", ".html", ".svelte", ".vue", ".kt", ".java", ".csproj",
               ".swift", ".json", ".toml", ".yaml", ".yml", ".md", ".xml", ".ini", ".cfg", ".ps1", ".sh"}
_ASSET_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".mp4", ".wav", ".mp3", ".uasset", ".umap",
              ".fbx", ".blend", ".glb", ".psd", ".unity", ".prefab"}


def project_footprint(path: str, *, cancel=None) -> Inspection:
    root = local_path(path)
    if root == root.parent or not root.is_dir():
        raise ValueError("Choose a project folder.")
    files, skipped = _inventory(root, cancel)
    generated = cache(is_developer_output)

    @cache
    def directory_kind(folder: Path) -> str:
        if folder == root or folder == folder.parent:
            return ""
        parent = directory_kind(folder.parent)
        if parent:
            return parent
        name = folder.name.casefold()
        if name in (".git", ".hg", ".svn"):
            return "Version control"
        if not generated(folder):
            return ""
        if name in _DEPS:
            return "Dependencies"
        if name in _CACHE or "cache" in name:
            return "Caches"
        return "Build output"

    total, counts, categories, top = Counter(), Counter(), defaultdict(Counter), []
    for rel, info in files.items():
        checkpoint(cancel)
        if not stat.S_ISREG(info.st_mode):
            continue
        full = root / rel
        kind = directory_kind(full.parent)
        ext = full.suffix.casefold()
        kind = kind or ("Source & configuration" if ext in _SOURCE_EXT else "Assets" if ext in _ASSET_EXT else "Other")
        total[kind] += info.st_size
        counts[kind] += 1
        categories[kind][Path(rel).parts[0]] += info.st_size
        top.append((info.st_size, rel, kind))
    rows = []
    for kind, size in total.most_common():
        biggest = ", ".join(name for name, _ in categories[kind].most_common(3))
        rows.append(InspectionRow(kind, "Category", f"{human_size(size)} · {counts[kind]:,} files · {biggest}", str(root)))
    rows.extend(InspectionRow(rel, "Largest files", f"{human_size(size)} · {kind}", str(root / rel))
                for size, rel, kind in sorted(top, reverse=True)[:30])
    rows.extend(skipped)
    return Inspection(f"{human_size(sum(total.values()))} in {sum(counts.values()):,} files · {len(skipped):,} skipped",
                      tuple(rows))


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
