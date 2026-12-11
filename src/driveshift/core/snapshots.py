"""Growth tracking: a small snapshot of folder sizes and free space after every scan.

Snapshots are kept in snapshots.jsonl in the data folder (at most one per hour, last 120 kept). The UI
compares the newest scan with a snapshot about a day or more old to show which folders are growing
and how free space on the system drive has changed over time.
"""

from __future__ import annotations

import json
import os
import time

from .appdata import data_dir

MAX_SNAPSHOTS = 120
MIN_GAP = 3600


def path() -> str:
    return os.path.join(data_dir(), "snapshots.jsonl")


def load(p: str | None = None) -> list[dict]:
    p = p or path()
    out = []
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def record(sizes: dict[str, int], free: dict[str, int], p: str | None = None, now: float | None = None) -> bool:
    """Append a snapshot unless the last one is under an hour old (then it is replaced)."""
    p = p or path()
    now = now or time.time()
    snaps = load(p)
    snap = {"t": now, "free": free, "sizes": {k: v for k, v in sizes.items() if v >= 1024 * 1024}}
    if snaps and now - snaps[-1].get("t", 0) < MIN_GAP:
        snaps[-1] = snap
    else:
        snaps.append(snap)
    snaps = snaps[-MAX_SNAPSHOTS:]
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for s in snaps:
            f.write(json.dumps(s, separators=(",", ":")) + "\n")
    os.replace(tmp, p)
    return True


def baseline(snaps: list[dict], min_age: float = 20 * 3600, now: float | None = None) -> dict | None:
    """Newest snapshot at least *min_age* old, else the oldest one (if it is not the current scan)."""
    now = now or time.time()
    old = [s for s in snaps if now - s.get("t", now) >= min_age]
    if old:
        return old[-1]
    if len(snaps) >= 2:
        return snaps[0]
    return None


def growth(current: dict[str, int], base: dict | None) -> dict[str, int]:
    if not base:
        return {}
    prev = base.get("sizes", {})
    return {k: v - prev[k] for k, v in current.items() if k in prev and abs(v - prev[k]) >= 1024 * 1024}


def free_trend(snaps: list[dict], drive: str) -> list[tuple[float, int]]:
    return [(s["t"], s["free"][drive]) for s in snaps if drive in s.get("free", {})]
