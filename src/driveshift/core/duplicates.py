"""Find byte-identical files and revalidate copies before sending them to the Recycle Bin."""

from __future__ import annotations

import hashlib
import os
import stat
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .fsutil import Cancelled
from .links import FILE_ATTRIBUTE_REPARSE_POINT
from .safety import is_within, norm, protected_trees
from .storage_tools import project_candidates
from .winapi import DRIVE_FIXED, drive_type, has_named_streams

_EXCLUDED_FOLDERS = {"$recycle.bin", "system volume information", "windowsapps", "wpsystem", "program files",
                     "program files (x86)", "config.msi", ".git", ".hg", ".svn"}
_DEVELOPER_CACHES = {"node_modules", "bower_components", ".pnpm-store", "site-packages", "dist-packages",
                     "__pycache__", ".venv", ".tox", ".nox",
                     ".pytest_cache", ".ruff_cache", ".mypy_cache", ".gradle", ".dart_tool", ".next", ".nuxt",
                     ".svelte-kit", ".turbo", ".angular", ".parcel-cache"}
_PROJECT_OUTPUT_NAMES = {"build", "dist", "target", "bin", "obj", "library", "temp", "intermediate",
                         "deriveddatacache"}
_SHELL_CONNECTED_FILES = {".htm", ".html"}


def _identity(st: os.stat_result) -> tuple[int, int, int, int, int]:
    # Windows lstat and fstat can report different creation times for the same file.
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink


def _reparse(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


@dataclass(frozen=True)
class FileCopy:
    path: str
    info: os.stat_result
    recyclable: bool


@dataclass(frozen=True)
class DuplicateGroup:
    digest: bytes
    copies: tuple[FileCopy, ...]

    @property
    def size(self) -> int:
        return self.copies[0].info.st_size

    @property
    def potential_bytes(self) -> int:
        return self.size * min(len(self.copies) - 1, sum(copy.recyclable for copy in self.copies))


@dataclass(frozen=True)
class DuplicateReport:
    files: int
    skipped: int
    groups: tuple[DuplicateGroup, ...]


@dataclass(frozen=True)
class RecycleResult:
    moved: tuple[FileCopy, ...]
    failures: tuple[tuple[str, str], ...]


def _protected_paths() -> tuple[str, ...]:
    return tuple(norm(path) for path, _reason in protected_trees())


def _protected(path: str, protected: tuple[str, ...]) -> bool:
    return (any(part.casefold() in _EXCLUDED_FOLDERS for part in Path(path).parts)
            or any(is_within(path, folder) for folder in protected))


def _real_path(path: str, protected: tuple[str, ...]) -> bool:
    if _protected(path, protected):
        return False
    # Check ancestors as well. A selected folder, or one modified since the scan, may be a junction.
    return all(not _reparse(os.lstat(part)) for part in (path, *Path(path).parents))


def _is_developer_output(folder: Path) -> bool:
    name = folder.name.casefold()
    parent = folder.parent
    if name in _DEVELOPER_CACHES:
        return True
    if name == "vendor":
        return (parent / "composer.json").is_file() or (parent / "go.mod").is_file()
    if name in ("venv", "env"):
        return (folder / "pyvenv.cfg").is_file()
    if (parent.name.casefold(), name) in {(".yarn", "cache"), (".yarn", "unplugged"), (".npm", "_cacache"),
                                         (".m2", "repository"), (".nuget", "packages"), (".cargo", "registry"),
                                         (".cargo", "git")}:
        return True
    if name.startswith("cmake-build-"):
        return (folder / "CMakeCache.txt").is_file()
    if name not in _PROJECT_OUTPUT_NAMES:
        return False
    if name in ("build", "dist") and (parent / "package.json").is_file():
        return True
    if (folder / "CMakeCache.txt").is_file():
        return True
    roots = (parent, parent.parent) if name == "build" and parent.name.casefold() == "app" else (parent,)
    return any(norm(str(folder)) in map(norm, project_candidates(str(root))) for root in roots)


def _fixed_drive(path: str) -> bool:
    drive = os.path.splitdrive(path)[0]
    return len(drive) == 2 and drive[1] == ":" and drive_type(drive + os.sep) == DRIVE_FIXED


def _can_recycle(path: str, st: os.stat_result, fixed: bool) -> bool:
    # Explorer may move a companion resource folder with an HTML document.
    return (fixed and bool(st.st_ino) and st.st_nlink == 1
            and os.path.splitext(path)[1].lower() not in _SHELL_CONNECTED_FILES)


def _check_cancel(cancel: Callable[[], bool] | None) -> None:
    if cancel and cancel():
        raise Cancelled()


def _unchanged(copy: FileCopy, protected: tuple[str, ...]) -> os.stat_result:
    if not _real_path(copy.path, protected):
        raise OSError("File now points to a link or protected location.")
    current = os.lstat(copy.path)
    if (not stat.S_ISREG(current.st_mode) or _identity(current) != _identity(copy.info)
            or current.st_ctime_ns != copy.info.st_ctime_ns):
        raise OSError("File changed after the scan. Run another scan before recycling it.")
    return current


def _digest(copy: FileCopy, protected: tuple[str, ...], cancel: Callable[[], bool] | None = None) -> bytes:
    _unchanged(copy, protected)
    if has_named_streams(copy.path):
        raise OSError("File has additional NTFS data streams.")
    digest = hashlib.blake2b()
    with open(copy.path, "rb") as source:
        if _identity(os.fstat(source.fileno())) != _identity(copy.info):
            raise OSError("File changed while opening it.")
        while chunk := source.read(1024 * 1024):
            _check_cancel(cancel)
            digest.update(chunk)
        if _identity(os.fstat(source.fileno())) != _identity(copy.info):
            raise OSError("File changed while reading it.")
    _unchanged(copy, protected)
    return digest.digest()


def find_duplicates(roots: Iterable[str], progress: Callable[[str, int], None] | None = None,
                    cancel: Callable[[], bool] | None = None) -> DuplicateReport:
    protected = _protected_paths()
    directories = list(dict.fromkeys(os.path.abspath(path) for path in roots))
    if not directories:
        raise ValueError("Choose at least one folder to scan.")
    developer_output = cache(_is_developer_output)
    excluded_roots: set[str] = set()
    for path in directories:
        folder = Path(path)
        if any(developer_output(part) for part in (folder, *folder.parents)):
            excluded_roots.add(norm(path))
        elif not _real_path(path, protected) or not os.path.isdir(path):
            raise ValueError(f"Choose a regular folder outside protected locations: {path}")

    sizes: dict[int, list[str]] = defaultdict(list)
    seen_dirs: set[str] = set()
    files = skipped = 0
    last_update = 0.0

    def update(phase: str, count: int) -> None:
        nonlocal last_update
        now = time.monotonic()
        if progress and now - last_update >= 0.15:
            progress(phase, count)
            last_update = now

    while directories:
        _check_cancel(cancel)
        folder = directories.pop()
        key = norm(folder)
        if key in seen_dirs:
            continue
        seen_dirs.add(key)
        try:
            if key in excluded_roots or not _real_path(folder, protected) or developer_output(Path(folder)):
                skipped += 1
                continue
            with os.scandir(folder) as entries:
                for entry in entries:
                    _check_cancel(cancel)
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if _reparse(info):
                            skipped += 1
                        elif stat.S_ISDIR(info.st_mode):
                            directories.append(entry.path)
                        elif stat.S_ISREG(info.st_mode):
                            files += 1
                            if info.st_size > 0:
                                sizes[info.st_size].append(entry.path)
                    except OSError:
                        skipped += 1
            update("Reading folders", files)
        except OSError:
            skipped += 1

    matches: dict[bytes, list[FileCopy]] = defaultdict(list)
    fixed_drives: dict[str, bool] = {}
    hashed = 0
    last_update = 0.0
    for size, paths in sizes.items():
        if len(paths) < 2:
            continue
        seen_ids: set[tuple[int, int]] = set()
        for path in sorted(paths, key=os.path.normcase):
            _check_cancel(cancel)
            try:
                info = os.lstat(path)
                key = info.st_dev, info.st_ino
                if info.st_size != size or _reparse(info) or not stat.S_ISREG(info.st_mode):
                    skipped += 1
                    continue
                if info.st_ino and key in seen_ids:
                    continue
                drive = os.path.splitdrive(path)[0]
                if drive not in fixed_drives:
                    fixed_drives[drive] = _fixed_drive(path)
                copy = FileCopy(path, info, _can_recycle(path, info, fixed_drives[drive]))
                matches[_digest(copy, protected, cancel)].append(copy)
                if info.st_ino:
                    seen_ids.add(key)
                hashed += 1
                update("Checking file contents", hashed)
            except OSError:
                skipped += 1

    groups = [DuplicateGroup(digest, tuple(copies)) for digest, copies in matches.items() if len(copies) > 1]
    groups.sort(key=lambda group: (-group.potential_bytes, -group.size, group.copies[0].path.casefold()))
    _check_cancel(cancel)
    return DuplicateReport(files, skipped, tuple(groups))


def recycle_copies(groups: tuple[DuplicateGroup, ...], selected: frozenset[str],
                   move_to_bin: Callable[[str], None]) -> RecycleResult:
    """Recheck the contents and require at least one unselected copy to remain in each group."""
    protected = _protected_paths()
    developer_output = cache(_is_developer_output)
    moved, failures = [], []
    for group in groups:
        targets = [copy for copy in group.copies if copy.path in selected]
        if not targets:
            continue
        keepers = [copy for copy in group.copies if copy.path not in selected]
        keeper = None
        for copy in keepers:
            try:
                if any(developer_output(folder) for folder in Path(copy.path).parents):
                    continue
                if _digest(copy, protected) == group.digest:
                    keeper = copy
                    break
            except OSError:
                continue
        if keeper is None:
            failures.extend((copy.path, "No unchanged copy could be kept.") for copy in targets)
            continue
        for copy in targets:
            try:
                if any(developer_output(folder) for folder in Path(copy.path).parents):
                    raise OSError("Dependency and generated project folders are excluded from recycling.")
                current = _unchanged(copy, protected)
                if not copy.recyclable or not _can_recycle(copy.path, current, _fixed_drive(copy.path)):
                    raise OSError("This file is ineligible for the Recycle Bin action.")
                if _digest(copy, protected) != group.digest:
                    raise OSError("File contents changed after the scan.")
                _unchanged(keeper, protected)
                _unchanged(copy, protected)
                move_to_bin(copy.path)
                moved.append(copy)
            except OSError as exc:
                failures.append((copy.path, str(exc)))
    return RecycleResult(tuple(moved), tuple(failures))
