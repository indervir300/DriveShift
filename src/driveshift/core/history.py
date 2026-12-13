"""Append-only operation log (JSON Lines) and the list of active relocations."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, replace

from .appdata import history_path

_lock = threading.Lock()


@dataclass
class HistoryEntry:
    op: str                         # move | restore | repair | clean | unlink | recycle
    source: str
    target: str = ""
    status: str = "ok"              # ok | failed | cancelled | rolled-back | partial
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    started: float = field(default_factory=time.time)
    finished: float = 0.0
    bytes: int = 0
    files: int = 0
    link_type: str = ""
    entry_id: str = ""
    undo_of: str = ""
    message: str = ""
    elevated: bool = False

    @property
    def when(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.started))


def append(entry: HistoryEntry, path: str | None = None) -> None:
    path = path or history_path()
    if not entry.finished:
        entry.finished = time.time()
    with _lock:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")


def load(path: str | None = None) -> list[HistoryEntry]:
    path = path or history_path()
    entries: list[HistoryEntry] = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except ValueError:
                    continue
                known = {k: v for k, v in raw.items() if k in HistoryEntry.__dataclass_fields__}
                entries.append(HistoryEntry(**known))
    except FileNotFoundError:
        pass
    return entries


def _key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def active_moves(entries: list[HistoryEntry] | None = None) -> list[HistoryEntry]:
    """Successful moves that have not been undone since, newest state per source."""
    entries = entries if entries is not None else load()
    active: dict[str, HistoryEntry] = {}
    for e in entries:
        key = _key(e.source)
        if e.op == "move" and e.status in ("ok", "partial"):
            active[key] = e
        elif e.op in ("restore", "unlink") and e.status in ("ok", "partial"):
            active.pop(key, None)
        elif e.op == "repair" and e.status in ("ok", "partial") and key in active and e.target:
            active[key] = replace(active[key], target=e.target)
    return list(active.values())
