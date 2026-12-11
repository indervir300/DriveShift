"""Find catalog folders on this PC and measure them."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable, Iterable

from . import history, links
from .catalog import Catalog, CatalogEntry
from .fsutil import Cancelled, folder_size
from .winapi import system_drive

ON_SYSTEM = "on-system"     # real folder on the system drive: candidate to move
LINKED = "linked"           # already a working link to another drive
BROKEN = "broken"           # link whose target is missing
ELSEWHERE = "elsewhere"     # real folder already on another drive


@dataclass
class ScanItem:
    path: str
    entry: CatalogEntry | None
    status: str
    size: int = 0
    files: int = 0
    link_target: str = ""
    error: str = ""

    @property
    def name(self) -> str:
        return self.entry.name if self.entry else os.path.basename(self.path) or self.path

    @property
    def key(self) -> str:
        return os.path.normcase(self.path)


def classify(path: str) -> tuple[str, str]:
    kind = links.link_kind(path)
    if kind in ("junction", "symlink"):
        target = links.link_target(path) or ""
        return (BROKEN if not os.path.isdir(target) else LINKED), target
    drive = os.path.splitdrive(os.path.abspath(path))[0].upper()
    return (ON_SYSTEM if drive == system_drive() else ELSEWHERE), ""


def discover(catalog: Catalog) -> list[ScanItem]:
    """Cheap pass: which catalog folders exist (no sizes yet)."""
    items: list[ScanItem] = []
    seen: set[str] = set()
    for entry in catalog.entries:
        for path in entry.resolve() + _broken_candidates(entry):
            key = os.path.normcase(path)
            if key in seen:
                continue
            seen.add(key)
            status, target = classify(path)
            items.append(ScanItem(path, entry, status, link_target=target))
    return items


def _broken_candidates(entry: CatalogEntry) -> list[str]:
    """resolve() skips broken links (isdir is False); report them too."""
    from .catalog import expand

    out = []
    for pattern in entry.paths:
        p = expand(pattern)
        if p and not any(c in p for c in "*?[") and links.is_link(p) and not os.path.isdir(p):
            out.append(p)
    return out


def custom_item(path: str, catalog: Catalog | None = None) -> ScanItem:
    status, target = classify(path)
    entry = None
    if catalog:
        key = os.path.normcase(os.path.normpath(path))
        for e in catalog.entries:
            if any(os.path.normcase(p) == key for p in e.resolve()):
                entry = e
                break
    return ScanItem(os.path.normpath(path), entry, status, link_target=target)


def measure(items: Iterable[ScanItem], on_item: Callable[[ScanItem], None] | None = None,
            cancel: Callable[[], bool] | None = None, workers: int = 6) -> None:
    """Fill in sizes in parallel. Linked folders are measured at their target."""
    items = list(items)

    def work(item: ScanItem) -> ScanItem:
        where = item.link_target if item.status == LINKED else item.path
        if item.status == BROKEN:
            return item
        try:
            r = folder_size(where, cancel)
            item.size, item.files = r.bytes, r.files
        except Cancelled:
            raise
        except OSError as exc:
            item.error = str(exc)
        return item

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(work, it) for it in items]
        for fut in as_completed(futures):
            try:
                item = fut.result()
            except Cancelled:
                for f in futures:
                    f.cancel()
                raise
            if on_item:
                on_item(item)


def history_links() -> list[ScanItem]:
    """Relocations recorded in the history that are not in the catalog scan."""
    out = []
    for h in history.active_moves():
        status, target = classify(h.source) if os.path.lexists(h.source) else (BROKEN, "")
        out.append(ScanItem(h.source, None, status, link_target=target or h.target))
    return out
