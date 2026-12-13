"""Folder budgets: size limits for folders the user wants to watch."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import analyzer, links


@dataclass(frozen=True)
class BudgetReading:
    path: str
    limit: int
    used: int | None
    biggest: tuple[tuple[str, int], ...] = ()
    skipped: int = 0


def _plain_directory(path: Path) -> bool:
    return path.is_dir() and not any(links.link_kind(str(p)) for p in (path, *path.parents))


def read_budgets(limits: dict[str, int], cancel=None) -> list[BudgetReading]:
    out = []
    for path, limit in limits.items():
        if not _plain_directory(Path(path)):
            out.append(BudgetReading(path, limit, None))
            continue
        report = analyzer.analyze(path, cancel=cancel)
        entries = [(n.path, n.size) for n in report.root.children if n.is_dir]
        try:
            with os.scandir(path) as items:
                for item in items:
                    if item.is_file(follow_symlinks=False) and not links.link_kind(item.path):
                        entries.append((item.path, item.stat(follow_symlinks=False).st_size))
        except OSError:
            pass  # An unreadable budget root is reported by the analyzer.
        biggest = tuple(sorted(set(entries), key=lambda row: (-row[1], row[0]))[:5])
        out.append(BudgetReading(path, limit, None if report.root.error else report.root.size, biggest, report.skipped))
    return out
