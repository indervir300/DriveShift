"""Folder sizes, safe recursive deletion and copy verification.

Every walker here treats junctions and symbolic links as leaf entries and
never follows them: following a link while deleting could wipe data that
lives somewhere else entirely.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from typing import Callable, Iterator

FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class Cancelled(Exception):
    """Raised when the user cancels a running operation."""


def _is_reparse(entry: os.DirEntry) -> bool:
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return entry.is_symlink()
    return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT) or stat.S_ISLNK(st.st_mode)


@dataclass
class SizeResult:
    bytes: int = 0
    files: int = 0
    dirs: int = 0
    links: int = 0
    errors: int = 0


def folder_size(path: str, cancel: Callable[[], bool] | None = None) -> SizeResult:
    """Total size of regular files under *path* (links are counted, not followed)."""
    result = SizeResult()
    stack = [path]
    while stack:
        if cancel and cancel():
            raise Cancelled()
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if _is_reparse(entry):
                            result.links += 1
                        elif entry.is_dir(follow_symlinks=False):
                            result.dirs += 1
                            stack.append(entry.path)
                        else:
                            result.bytes += entry.stat(follow_symlinks=False).st_size
                            result.files += 1
                    except OSError:
                        result.errors += 1
        except OSError:
            result.errors += 1
    return result


def is_dir_empty(path: str) -> bool:
    try:
        with os.scandir(path) as it:
            return next(it, None) is None
    except FileNotFoundError:
        return True


# ------------------------------------------------------------------ manifest
@dataclass
class Manifest:
    files: dict[str, tuple[int, float]] = field(default_factory=dict)  # rel -> (size, mtime)
    links: set[str] = field(default_factory=set)
    dirs: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)

    @property
    def total_bytes(self) -> int:
        return sum(s for s, _ in self.files.values())


def build_manifest(root: str, cancel: Callable[[], bool] | None = None) -> Manifest:
    m = Manifest()
    stack = [""]
    while stack:
        if cancel and cancel():
            raise Cancelled()
        rel = stack.pop()
        full = os.path.join(root, rel) if rel else root
        try:
            with os.scandir(full) as it:
                for entry in it:
                    erel = os.path.join(rel, entry.name) if rel else entry.name
                    key = erel.lower()
                    try:
                        if _is_reparse(entry):
                            m.links.add(key)
                        elif entry.is_dir(follow_symlinks=False):
                            m.dirs.add(key)
                            stack.append(erel)
                        else:
                            st = entry.stat(follow_symlinks=False)
                            m.files[key] = (st.st_size, st.st_mtime)
                    except OSError as exc:
                        m.errors.append(f"{erel}: {exc}")
        except OSError as exc:
            m.errors.append(f"{rel or '.'}: {exc}")
    return m


def compare_manifests(source: Manifest, copy: Manifest, *, exact: bool = True,
                      check_mtime: bool = True, keep_newer: bool = False) -> list[str]:
    """Problems found when checking *copy* against *source* (empty list = OK)."""
    problems: list[str] = []
    for rel, (size, mtime) in source.files.items():
        other = copy.files.get(rel)
        if other is None:
            problems.append(f"missing file: {rel}")
        elif keep_newer and other[1] > mtime + 2.0:
            pass  # merge mode (/XO): target intentionally kept a newer version
        elif other[0] != size:
            problems.append(f"size differs: {rel} ({size} vs {other[0]})")
        elif check_mtime and abs(other[1] - mtime) > 2.0:
            problems.append(f"timestamp differs: {rel}")
        if len(problems) >= 50:
            problems.append("... (more differences omitted)")
            return problems
    for rel in source.dirs - copy.dirs:
        problems.append(f"missing folder: {rel}")
    for rel in source.links - copy.links:
        problems.append(f"missing link: {rel}")
    if exact:
        extra = set(copy.files) - set(source.files)
        for rel in list(extra)[:20]:
            problems.append(f"unexpected extra file in copy: {rel}")
    if source.errors:
        problems.extend(f"unreadable in source: {e}" for e in source.errors[:20])
    if copy.errors:
        problems.extend(f"unreadable in copy: {e}" for e in copy.errors[:20])
    return problems


# ------------------------------------------------------------------ deletion
@dataclass
class DeleteResult:
    bytes: int = 0
    files: int = 0
    failed: list[str] = field(default_factory=list)


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)  # clear read-only
        os.unlink(path)


def _rmdir(path: str) -> None:
    try:
        os.rmdir(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)  # clear read-only
        os.rmdir(path)


def _iter_entries(path: str) -> Iterator[os.DirEntry]:
    with os.scandir(path) as it:
        yield from list(it)


def delete_tree(path: str, *, keep_root: bool = False,
                cancel: Callable[[], bool] | None = None,
                on_progress: Callable[[int, str], None] | None = None) -> DeleteResult:
    """Delete *path* recursively, never following links. Locked files are skipped
    and reported in ``failed`` rather than aborting the whole operation."""
    result = DeleteResult()

    def remove_dir_contents(d: str) -> bool:
        clean = True
        try:
            entries = list(_iter_entries(d))
        except OSError as exc:
            result.failed.append(f"{d}: {exc}")
            return False
        for entry in entries:
            if cancel and cancel():
                raise Cancelled()
            try:
                if _is_reparse(entry):
                    # A link: remove the link itself, never its target.
                    if entry.is_dir(follow_symlinks=False) or _is_dir_link(entry.path):
                        _rmdir(entry.path)
                    else:
                        _unlink(entry.path)
                elif entry.is_dir(follow_symlinks=False):
                    if remove_dir_contents(entry.path):
                        _rmdir(entry.path)
                    else:
                        clean = False
                else:
                    size = entry.stat(follow_symlinks=False).st_size
                    _unlink(entry.path)
                    result.bytes += size
                    result.files += 1
                    if on_progress and result.files % 200 == 0:
                        on_progress(result.bytes, entry.path)
            except OSError as exc:
                clean = False
                if len(result.failed) < 500:
                    result.failed.append(f"{entry.path}: {exc.strerror or exc}")
        return clean

    if not os.path.lexists(path):
        return result
    if _path_is_link(path):
        if not keep_root:
            if _is_dir_link(path):
                _rmdir(path)
            else:
                _unlink(path)
        return result
    if remove_dir_contents(path) and not keep_root:
        try:
            _rmdir(path)
        except OSError as exc:
            result.failed.append(f"{path}: {exc}")
    return result


def _path_is_link(path: str) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT) or stat.S_ISLNK(st.st_mode)


def _is_dir_link(path: str) -> bool:
    try:
        return stat.S_ISDIR(os.stat(path).st_mode)
    except OSError:
        # Broken link: junctions are always directories; try rmdir first.
        return True


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
