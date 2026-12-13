"""Create, inspect and remove directory junctions and symbolic links."""

from __future__ import annotations

import os
import stat
import subprocess

from .winapi import CREATE_NO_WINDOW, DRIVE_FIXED, DRIVE_RAMDISK, DRIVE_REMOVABLE, drive_type, volume_root

IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003  # junction
IO_REPARSE_TAG_SYMLINK = 0xA000000C
FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class LinkError(OSError):
    pass


def _lstat(path: str):
    try:
        return os.lstat(path)
    except OSError:
        return None


def is_reparse_point(path: str) -> bool:
    st = _lstat(path)
    return bool(st and getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def link_kind(path: str) -> str | None:
    """'junction', 'symlink', 'reparse' (other, e.g. OneDrive placeholder) or None."""
    st = _lstat(path)
    if st is None:
        return None
    if not getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
        return "symlink" if stat.S_ISLNK(st.st_mode) else None
    tag = getattr(st, "st_reparse_tag", 0)
    if tag == IO_REPARSE_TAG_MOUNT_POINT:
        return "junction"
    if tag == IO_REPARSE_TAG_SYMLINK:
        return "symlink"
    return "reparse"


def is_link(path: str) -> bool:
    return link_kind(path) in ("junction", "symlink")


def clean_path(path: str) -> str:
    """Strip the \\\\?\\ and \\??\\ prefixes Windows puts on link targets."""
    for prefix in ("\\\\?\\UNC\\", "\\??\\UNC\\"):
        if path.startswith(prefix):
            return "\\\\" + path[len(prefix):]
    for prefix in ("\\\\?\\", "\\??\\"):
        if path.startswith(prefix):
            return path[len(prefix):]
    return path


def link_target(path: str) -> str | None:
    try:
        target = clean_path(os.readlink(path))
    except (OSError, ValueError):
        return None
    if not os.path.isabs(target):
        target = os.path.normpath(os.path.join(os.path.dirname(path), target))
    return target


def same_path(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.normpath(clean_path(a))) == os.path.normcase(os.path.normpath(clean_path(b)))


def is_broken(path: str) -> bool:
    target = link_target(path)
    return target is None or not os.path.isdir(target)


def junction_possible(target: str) -> bool:
    """Junctions can only point at local volumes (fixed, removable, RAM disks)."""
    return drive_type(volume_root(target)) in (DRIVE_FIXED, DRIVE_REMOVABLE, DRIVE_RAMDISK)


def preferred_link_type(target: str) -> str:
    return "junction" if junction_possible(target) else "symlink"


def _cleanup_stray_dir(path: str) -> None:
    """Remove an empty non-link directory left behind by a failed junction attempt."""
    if os.path.isdir(path) and not is_link(path):
        try:
            os.rmdir(path)
        except OSError:
            pass


def create_junction(link: str, target: str) -> None:
    if os.path.lexists(link):
        raise LinkError(f"Cannot create junction, path exists: {link}")
    target = os.path.abspath(target)
    try:
        import _winapi  # CPython's own junction helper (used by its test-suite)

        _winapi.CreateJunction(target, os.path.abspath(link))
    except (ImportError, AttributeError, OSError):
        _cleanup_stray_dir(link)
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", link, target],
            capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
        if result.returncode != 0 or not is_link(link):
            _cleanup_stray_dir(link)
            raise LinkError(f"mklink /J failed: {result.stdout.strip()} {result.stderr.strip()}")


def create_symlink(link: str, target: str) -> None:
    if os.path.lexists(link):
        raise LinkError(f"Cannot create symbolic link, path exists: {link}")
    try:
        os.symlink(os.path.abspath(target), link, target_is_directory=True)
    except OSError as exc:
        raise LinkError(
            f"Could not create a symbolic link ({exc}). Symbolic links need administrator "
            "rights or Windows Developer Mode.") from exc


def create_link(link: str, target: str, kind: str | None = None) -> str:
    kind = kind or preferred_link_type(target)
    if kind == "junction":
        create_junction(link, target)
    else:
        create_symlink(link, target)
    if not same_path(link_target(link), target):
        raise LinkError(f"The new link at {link} does not resolve to {target}")
    return kind


def remove_link(path: str) -> None:
    """Remove a junction / directory symlink without touching its target."""
    if not is_link(path):
        raise LinkError(f"Not a link: {path}")
    os.rmdir(path)
