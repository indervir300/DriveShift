"""Pre-flight checks run before any folder is moved, restored or cleaned."""

from __future__ import annotations

import fnmatch
import os
import sys
import uuid
from dataclasses import dataclass

from . import links
from .appdata import data_dir
from .winapi import (DRIVE_FIXED, DRIVE_REMOTE, DRIVE_REMOVABLE, developer_mode_enabled, drive_type,
                     free_space, is_admin, running_process_names, system_drive, volume_info, volume_root)

OK, INFO, WARN, BLOCK = "ok", "info", "warn", "block"

# 2% of the size plus 1 GiB stays free on the receiving drive.
SPACE_MARGIN_RATIO = 0.02
SPACE_MARGIN_BYTES = 1 << 30


@dataclass
class Check:
    level: str
    title: str
    detail: str = ""


@dataclass
class Preflight:
    checks: list[Check]
    needs_admin: bool = False
    link_type: str = "junction"

    @property
    def blocked(self) -> bool:
        return any(c.level == BLOCK for c in self.checks)

    @property
    def warnings(self) -> list[Check]:
        return [c for c in self.checks if c.level == WARN]


def norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def is_within(path: str, parent: str) -> bool:
    p, q = norm(path), norm(parent)
    return p == q or p.startswith(q.rstrip("\\/") + os.sep)


def _env(name: str, fallback: str = "") -> str:
    return os.environ.get(name, fallback)


def protected_trees() -> list[tuple[str, str]]:
    """Folders whose whole subtree must never be moved: (path, reason)."""
    sysroot = _env("SystemRoot", system_drive() + "\\Windows")
    pf = _env("ProgramFiles", system_drive() + "\\Program Files")
    pf86 = _env("ProgramFiles(x86)", system_drive() + "\\Program Files (x86)")
    pdata = _env("ProgramData", system_drive() + "\\ProgramData")
    local = _env("LOCALAPPDATA")
    appdata = _env("APPDATA")
    sd = system_drive() + "\\"
    trees = [
        (sysroot, "Windows system folder"),
        (pf, "installed programs (Program Files)"),
        (pf86, "installed programs (Program Files (x86))"),
        (_env("ProgramW6432", pf), "installed programs (Program Files)"),
        (os.path.join(pdata, "Microsoft") if pdata else "", "Windows data in ProgramData"),
        (os.path.join(sd, "System Volume Information"), "system restore data"),
        (os.path.join(sd, "$Recycle.Bin"), "recycle bin"),
        (os.path.join(sd, "Recovery"), "recovery environment"),
        (os.path.join(sd, "Boot"), "boot files"),
        (os.path.join(sd, "EFI"), "boot files"),
        (os.path.join(sd, "$WinREAgent"), "recovery environment"),
        (os.path.join(sd, "Config.Msi"), "installer rollback data"),
        (os.path.join(local, "Microsoft", "Windows") if local else "", "Windows shell data"),
        (os.path.join(appdata, "Microsoft", "Windows") if appdata else "", "Windows shell data"),
        (data_dir(), "DriveShift's own data"),
    ]
    if getattr(sys, "frozen", False):
        trees.append((os.path.dirname(sys.executable), "DriveShift itself"))
    return [(p, r) for p, r in trees if p]


def protected_exact() -> list[tuple[str, str]]:
    """Folders that must not be moved themselves (their children may be)."""
    profile = _env("USERPROFILE")
    local = _env("LOCALAPPDATA")
    appdata = _env("APPDATA")
    users = os.path.dirname(profile) if profile else system_drive() + "\\Users"
    items = [
        (users, "the Users folder"),
        (profile, "your user profile"),
        (os.path.join(users, "Default"), "the default user profile"),
        (os.path.join(users, "Public"), "the public profile"),
        (os.path.join(profile, "AppData") if profile else "", "the AppData root"),
        (local, "the AppData\\Local root"),
        (appdata, "the AppData\\Roaming root"),
        (os.path.join(profile, "AppData", "LocalLow") if profile else "", "the AppData\\LocalLow root"),
        (os.path.join(local, "Packages") if local else "", "the Store apps root"),
        (os.path.join(local, "Programs") if local else "", "the per-user programs root"),
        (os.path.join(local, "Temp") if local else "", "the Temp folder (clean it instead)"),
        (_env("TEMP"), "the Temp folder (clean it instead)"),
        (_env("ProgramData"), "the ProgramData root"),
        (_env("OneDrive"), "your OneDrive folder"),
    ]
    if profile:
        for known in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"):
            items.append((os.path.join(profile, known),
                          f"the {known} library (use its Properties > Location tab instead)"))
    return [(p, r) for p, r in items if p]


def classify_path(path: str) -> list[Check]:
    """Policy checks that depend only on the path itself."""
    checks: list[Check] = []
    p = norm(path)
    drive, rest = os.path.splitdrive(p)
    if rest.strip("\\/") == "":
        return [Check(BLOCK, "Drive roots cannot be moved",
                      "Pick a folder. System files such as pagefile.sys and hiberfil.sys always stay put.")]
    for tree, reason in protected_trees():
        if is_within(p, tree):
            return [Check(BLOCK, "Protected location", f"{path} is inside {reason}. DriveShift never moves this.")]
    for exact, reason in protected_exact():
        if p == norm(exact):
            return [Check(BLOCK, "Protected folder", f"This is {reason}; move individual folders inside it instead.")]
    name = os.path.basename(p).lower()
    if name in ("pagefile.sys", "hiberfil.sys", "swapfile.sys"):
        return [Check(BLOCK, "System file", "Paging and hibernation files are managed by Windows.")]
    pdata = _env("ProgramData")
    if pdata and is_within(p, pdata):
        checks.append(Check(WARN, "Shared program data",
                            "Folders in ProgramData are used by services for all users; make sure the "
                            "owning program is closed and supports this."))
    local = _env("LOCALAPPDATA")
    if local and is_within(p, os.path.join(local, "Packages")):
        checks.append(Check(WARN, "Store app data",
                            "Microsoft Store apps may not follow links in their package folder."))
    onedrive = _env("OneDrive")
    if onedrive and is_within(p, onedrive):
        checks.append(Check(WARN, "Inside OneDrive",
                            "Online-only files would be downloaded during the move, and OneDrive does not sync links."))
    return checks


def running_matches(patterns: list[str]) -> list[str]:
    if not patterns:
        return []
    names = running_process_names()
    hits = set()
    for pattern in patterns:
        pat = pattern.lower()
        if pat.endswith(".exe"):
            pat = pat[:-4]
        for n in names:
            if fnmatch.fnmatch(n, pat):
                hits.add(n)
    return sorted(hits)


def can_write(folder: str) -> bool:
    """True if we can create and remove a folder inside *folder* (or its nearest existing parent)."""
    probe = folder
    while probe and not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return False
        probe = parent
    test = os.path.join(probe, f".driveshift-{uuid.uuid4().hex[:8]}")
    try:
        os.mkdir(test)
        os.rmdir(test)
        return True
    except OSError:
        return False


def rename_test(path: str) -> str | None:
    """Rename the folder away and back. Fails when a program holds files open in it.
    Returns an error message, or None when the folder is free to move."""
    tmp = path.rstrip("\\/") + f".driveshift-lockcheck-{uuid.uuid4().hex[:6]}"
    try:
        os.rename(path, tmp)
    except PermissionError as exc:
        if not can_write(os.path.dirname(path)):
            return None  # just no rights here; elevated run will check again
        return f"A program is using files in this folder ({exc.strerror})."
    except OSError as exc:
        return f"The folder cannot be renamed ({exc.strerror or exc})."
    try:
        os.rename(tmp, path)
    except OSError as exc:  # extremely unlikely; leave a clear message
        return f"Lock check could not rename the folder back from {tmp}: {exc}"
    return None


def target_drive_checks(target: str, size: int, source: str) -> tuple[list[Check], str, bool]:
    """Checks for the receiving side. Returns (checks, link_type, needs_admin)."""
    checks: list[Check] = []
    needs_admin = False
    vol = volume_root(target)
    dtype = drive_type(vol)
    if not os.path.exists(vol):
        return [Check(BLOCK, "Target drive not found", vol)], "junction", False
    if norm(volume_root(source)) == norm(vol):
        checks.append(Check(BLOCK, "Same drive",
                            "The target is on the same drive as the folder, so no space would be freed."))
    _, fs = volume_info(vol)
    link_type = links.preferred_link_type(target)
    if dtype == DRIVE_REMOTE:
        checks.append(Check(WARN, "Network drive",
                            "A symbolic link will be used. Programs break while the network is unavailable, "
                            "and some refuse to use network paths."))
        if not is_admin() and not developer_mode_enabled():
            needs_admin = True
            checks.append(Check(INFO, "Administrator rights needed", "Creating a symbolic link needs elevation."))
    elif dtype == DRIVE_REMOVABLE:
        checks.append(Check(WARN, "Removable drive",
                            "If this drive is unplugged, programs using the folder will fail."))
    elif dtype != DRIVE_FIXED:
        checks.append(Check(WARN, "Unusual drive type", f"Drive type {dtype}."))
    if fs and fs.upper() not in ("NTFS", "REFS"):
        checks.append(Check(WARN, f"{fs} file system",
                            "NTFS is recommended: other file systems lose permissions and may limit file sizes."))
    need = int(size * (1 + SPACE_MARGIN_RATIO)) + SPACE_MARGIN_BYTES
    free = free_space(target)
    from .fsutil import human_size
    if free < need:
        checks.append(Check(BLOCK, "Not enough free space on the target",
                            f"Needs {human_size(need)} (size + safety margin), {human_size(free)} free."))
    else:
        checks.append(Check(OK, "Enough free space on the target",
                            f"{human_size(free)} free, {human_size(size)} needed."))
    if not can_write(target):
        if is_admin():
            checks.append(Check(BLOCK, "Target is not writable", target))
        else:
            needs_admin = True
            checks.append(Check(INFO, "Administrator rights needed", f"Writing to {target} needs elevation."))
    return checks, link_type, needs_admin


def preflight_move(source: str, target: str, size: int, processes: list[str] | None = None,
                   *, merge: bool = False, lock_test: bool = True) -> Preflight:
    checks: list[Check] = []
    needs_admin = False
    source = os.path.normpath(source)
    if not os.path.lexists(source):
        return Preflight([Check(BLOCK, "Folder not found", source)])
    kind = links.link_kind(source)
    if kind in ("junction", "symlink"):
        return Preflight([Check(BLOCK, "Already a link",
                                f"{source} already points to {links.link_target(source)}. "
                                "Use the Moved folders page to check or undo it.")])
    if kind == "reparse":
        checks.append(Check(WARN, "Special folder", "This folder is a reparse point (for example a cloud placeholder)."))
    if not os.path.isdir(source):
        return Preflight([Check(BLOCK, "Not a folder", source)])
    checks += classify_path(source)
    if any(c.level == BLOCK for c in checks):
        return Preflight(checks)
    _, src_fs = volume_info(volume_root(source))
    if src_fs and src_fs.upper() not in ("NTFS", "REFS"):
        checks.append(Check(BLOCK, "Unsupported source file system",
                            f"{volume_root(source)} uses {src_fs}. Directory junctions and symbolic links "
                            "require NTFS or ReFS."))
    for tree, reason in protected_trees():
        if is_within(target, tree):
            checks.append(Check(BLOCK, "Protected target location",
                                f"{target} is inside {reason}. Choose another destination."))
            break
    if is_within(target, source) or is_within(source, target):
        checks.append(Check(BLOCK, "Target overlaps the folder", "The target cannot be inside the folder or vice versa."))
    if os.path.exists(target):
        if links.is_link(target):
            checks.append(Check(BLOCK, "Target is a link", target))
        elif not os.path.isdir(target):
            checks.append(Check(BLOCK, "Target exists and is a file", target))
        elif os.listdir(target) and not merge:
            checks.append(Check(BLOCK, "Target folder is not empty",
                                f"{target} already has files. Choose another target folder."))
    tchecks, link_type, t_admin = target_drive_checks(target, size, source)
    checks += tchecks
    needs_admin |= t_admin
    parent = os.path.dirname(source)
    if not can_write(parent):
        if is_admin():
            checks.append(Check(BLOCK, "Folder location is not writable", parent))
        else:
            needs_admin = True
            checks.append(Check(INFO, "Administrator rights needed", f"Changing {parent} needs elevation."))
    running = running_matches(processes or [])
    if running:
        checks.append(Check(BLOCK, "Related programs are running",
                            "Close these first: " + ", ".join(running)))
    elif processes:
        checks.append(Check(OK, "Related programs are closed", ", ".join(processes[:6])))
    if lock_test and not any(c.level == BLOCK for c in checks):
        err = rename_test(source)
        if err:
            checks.append(Check(BLOCK, "Folder is in use", err))
        else:
            checks.append(Check(OK, "No open files detected"))
    return Preflight(checks, needs_admin, link_type)


def preflight_restore(source: str, target: str, size: int, processes: list[str] | None = None) -> Preflight:
    """Checks before moving a relocated folder back to its original place."""
    checks: list[Check] = []
    needs_admin = False
    kind = links.link_kind(source)
    if kind not in ("junction", "symlink"):
        if os.path.exists(source):
            checks.append(Check(BLOCK, "Original path is not a link",
                                f"{source} is a normal folder now. Use the Moved folders page to repair."))
        else:
            checks.append(Check(WARN, "Link is missing", "The data will be moved back and the folder recreated."))
    elif not links.same_path(links.link_target(source), target):
        checks.append(Check(WARN, "Link points elsewhere",
                            f"It points to {links.link_target(source)}, not {target}."))
    if not os.path.isdir(target):
        checks.append(Check(BLOCK, "Relocated data not found", target))
        return Preflight(checks)
    free = free_space(os.path.dirname(source) or source)
    need = int(size * (1 + SPACE_MARGIN_RATIO)) + SPACE_MARGIN_BYTES
    from .fsutil import human_size
    if free < need:
        checks.append(Check(BLOCK, "Not enough free space to move back",
                            f"Needs {human_size(need)}, {human_size(free)} free on {volume_root(source)}."))
    else:
        checks.append(Check(OK, "Enough free space to move back", f"{human_size(free)} free."))
    if not can_write(os.path.dirname(source)):
        if is_admin():
            checks.append(Check(BLOCK, "Original location is not writable", os.path.dirname(source)))
        else:
            needs_admin = True
            checks.append(Check(INFO, "Administrator rights needed", "Writing the original location needs elevation."))
    running = running_matches(processes or [])
    if running:
        checks.append(Check(BLOCK, "Related programs are running", "Close these first: " + ", ".join(running)))
    return Preflight(checks, needs_admin)


def _cleanable_protected_paths() -> list[str]:
    """Narrow allowlist of system/temp cache folders that DriveShift explicitly offers to clean."""
    sysroot = _env("SystemRoot", system_drive() + "\\Windows")
    pdata = _env("ProgramData", system_drive() + "\\ProgramData")
    local = _env("LOCALAPPDATA")
    allowed = [
        _env("TEMP"),
        os.path.join(local, "Temp") if local else "",
        os.path.join(sysroot, "SoftwareDistribution", "Download") if sysroot else "",
        os.path.join(sysroot, "Minidump") if sysroot else "",
        os.path.join(sysroot, "LiveKernelReports") if sysroot else "",
    ]
    if pdata:
        for sub in ("ReportArchive", "ReportQueue", "Temp"):
            allowed.append(os.path.join(pdata, "Microsoft", "Windows", "WER", sub))
    return [p for p in allowed if p]


def preflight_clean(path: str, processes: list[str] | None = None, admin: bool = False) -> Preflight:
    checks: list[Check] = []
    needs_admin = False
    real = links.link_target(path) if links.is_link(path) else path
    if not real or not os.path.isdir(real):
        return Preflight([Check(BLOCK, "Folder not found", path)])
    p = norm(real)
    if os.path.splitdrive(p)[1].strip("\\/") == "":
        return Preflight([Check(BLOCK, "Refusing to clean a drive root", real)])
    if is_within(p, data_dir()):
        return Preflight([Check(BLOCK, "Protected location",
                                f"{real} is inside DriveShift's own data. DriveShift never cleans this.")])
    if getattr(sys, "frozen", False) and is_within(p, os.path.dirname(sys.executable)):
        return Preflight([Check(BLOCK, "Protected location",
                                f"{real} is inside DriveShift itself. DriveShift never cleans this.")])
    allow_protected = any(is_within(p, allowed) for allowed in _cleanable_protected_paths())
    if not allow_protected:
        for tree, reason in protected_trees():
            if is_within(p, tree):
                return Preflight([Check(BLOCK, "Protected location",
                                        f"{real} is inside {reason}. DriveShift never cleans this.")])
        for exact, reason in protected_exact():
            if p == norm(exact):
                return Preflight([Check(BLOCK, "Protected folder",
                                        f"This is {reason}; DriveShift never cleans this folder.")])
    running = running_matches(processes or [])
    if running:
        checks.append(Check(BLOCK, "Related programs are running", "Close these first: " + ", ".join(running)))
    if admin and not is_admin():
        needs_admin = True
        checks.append(Check(INFO, "Administrator rights needed", "This cache belongs to the system."))
    elif not can_write(real):
        if is_admin():
            checks.append(Check(BLOCK, "Folder is not writable", real))
        else:
            needs_admin = True
            checks.append(Check(INFO, "Administrator rights needed", f"Deleting in {real} needs elevation."))
    return Preflight(checks, needs_admin)
