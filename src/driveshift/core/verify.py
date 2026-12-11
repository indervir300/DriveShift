"""Check that every relocation is still healthy and suggest repairs."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable

from . import history, links
from .fsutil import Cancelled, is_dir_empty

HEALTHY = "healthy"
LINK_MISSING = "link-missing"
REPLACED = "replaced"           # a program recreated a real folder at the original path
WRONG_TARGET = "wrong-target"
TARGET_MISSING = "target-missing"
UNTRACKED = "untracked"          # a link not created by DriveShift (found by folder scan)

DESCRIPTIONS = {
    HEALTHY: "Link works",
    LINK_MISSING: "Link is missing (data is safe on the target)",
    REPLACED: "A program recreated the folder on the original drive",
    WRONG_TARGET: "Link points to a different folder",
    TARGET_MISSING: "Broken: the relocated data is gone",
    UNTRACKED: "Link not created by DriveShift",
}

# Repair actions offered for each state, best first.
REPAIRS = {
    HEALTHY: [],
    LINK_MISSING: ["relink"],
    REPLACED: ["merge", "relink"],
    WRONG_TARGET: ["retarget"],
    TARGET_MISSING: ["recreate", "unlink"],
    UNTRACKED: [],
}

ACTION_LABELS = {
    "relink": "Recreate link",
    "merge": "Merge into target & relink",
    "retarget": "Point link at target",
    "recreate": "Create empty target",
    "unlink": "Remove link",
}


@dataclass
class LinkStatus:
    source: str
    target: str
    state: str
    link_type: str = ""
    actual_target: str = ""
    history_id: str = ""
    entry_id: str = ""
    repairs: list[str] = field(default_factory=list)
    external: bool = False   # found on disk, not in DriveShift's history

    @property
    def description(self) -> str:
        text = DESCRIPTIONS.get(self.state, self.state)
        return text + " (made outside DriveShift)" if self.external else text

    @property
    def healthy(self) -> bool:
        return self.state in (HEALTHY, UNTRACKED) and os.path.isdir(self.actual_target or self.target)


def check(source: str, target: str) -> LinkStatus:
    kind = links.link_kind(source)
    actual = links.link_target(source) if kind in ("junction", "symlink") else ""
    if kind in ("junction", "symlink"):
        if not links.same_path(actual, target):
            state = WRONG_TARGET if os.path.isdir(target) else (HEALTHY if os.path.isdir(actual) else TARGET_MISSING)
        elif not os.path.isdir(target):
            state = TARGET_MISSING
        else:
            state = HEALTHY
    elif not os.path.lexists(source):
        state = LINK_MISSING if os.path.isdir(target) else TARGET_MISSING
    elif os.path.isdir(source):
        if not os.path.isdir(target):
            state = TARGET_MISSING
        elif is_dir_empty(source):
            state = LINK_MISSING
        else:
            state = REPLACED
    else:
        state = TARGET_MISSING
    repairs = list(REPAIRS[state])
    if state == TARGET_MISSING and kind not in ("junction", "symlink"):
        repairs = []  # nothing to fix at the original path
    return LinkStatus(source, target, state, kind or "", actual, repairs=repairs)


def verify_all() -> list[LinkStatus]:
    out = []
    for h in history.active_moves():
        st = check(h.source, h.target)
        st.history_id, st.entry_id = h.id, h.entry_id
        if not st.link_type:
            st.link_type = h.link_type
        out.append(st)
    return out


def scan_folder_for_links(root: str, max_depth: int = 4, cancel: Callable[[], bool] | None = None,
                          only_broken: bool = False) -> list[LinkStatus]:
    """Find junctions/symlinks under *root* (not following them)."""
    tracked = {os.path.normcase(h.source) for h in history.active_moves()}
    found: list[LinkStatus] = []
    stack = [(root, 0)]
    while stack:
        if cancel and cancel():
            raise Cancelled()
        current, depth = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue
        for entry in entries:
            path = entry.path
            kind = links.link_kind(path)
            if kind in ("junction", "symlink"):
                target = links.link_target(path) or ""
                broken = not os.path.isdir(target)
                if only_broken and not broken:
                    continue
                if os.path.normcase(path) in tracked and not broken:
                    continue
                st = LinkStatus(path, target, TARGET_MISSING if broken else UNTRACKED, kind, target)
                st.repairs = ["unlink"] if broken else []
                found.append(st)
            elif depth < max_depth:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append((path, depth + 1))
                except OSError:
                    pass
    return found
