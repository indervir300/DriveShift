"""Local Watchdog comparisons and exact-path app details."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

from . import watchdog
from .appdata import data_dir
from .safety import is_within


@dataclass(frozen=True)
class WatchdogChanges:
    previous: float | None
    current: float
    added: tuple[str, ...]
    sensors: tuple[str, ...]


def compare_watchdog(report: watchdog.Report, path: str | None = None) -> WatchdogChanges:
    p = path or os.path.join(data_dir(), "watchdog-snapshots.json")
    try:
        with open(p, encoding="utf-8") as source:
            saved = json.load(source)
        previous = saved[-1] if isinstance(saved, list) and saved else None
    except (OSError, ValueError):
        previous = None
    entries = {}
    for item in report.autoruns:
        kind = {"run": "Startup", "startup": "Startup", "task": "Scheduled task", "service": "Service"}.get(item.kind)
        if kind:
            key = json.dumps([item.kind, item.location.casefold(), item.name.casefold()])
            entries[key] = f"{kind} · {item.name}"
    for ext in report.extensions:
        key = json.dumps(["extension", ext.browser, ext.profile, ext.id])
        entries[key] = f"Extension · {ext.name} ({ext.browser})"
    sensors = {}
    for sensor in report.sensors:
        if sensor.sensor in ("webcam", "microphone"):
            for use in sensor.uses:
                key = json.dumps([sensor.sensor, use.path.casefold()])
                sensors[key] = [use.last_start, f"{sensor.label} · {use.app}"]
    now = time.time()
    current = {"time": now, "entries": entries, "sensors": sensors}
    with open(p + ".tmp", "w", encoding="utf-8") as target:
        json.dump([previous, current] if previous else [current], target, ensure_ascii=False)
    os.replace(p + ".tmp", p)
    if not previous:
        return WatchdogChanges(None, now, (), ())
    added = tuple(sorted(name for key, name in entries.items() if key not in previous["entries"]))
    used = tuple(sorted(name for key, (stamp, name) in sensors.items()
                        if stamp > previous["time"] and stamp > previous["sensors"].get(key, [0])[0]))
    return WatchdogChanges(previous["time"], now, added, used)


def observed_apps(report: watchdog.Report) -> dict[str, str]:
    out = {os.path.normcase(n.path): n.facts.desc or n.name if n.facts else n.name
           for n in report.network if n.path}
    for item in report.autoruns:
        if os.path.isabs(item.exe):
            out.setdefault(os.path.normcase(item.exe), watchdog.describe_app(item.exe, report.facts))
    for sensor in report.sensors:
        for use in sensor.uses:
            out.setdefault(os.path.normcase(use.path), use.app)
    return out


def program_details(report: watchdog.Report, path: str, tracked: dict[str, int]) -> dict[str, str]:
    key = os.path.normcase(path)
    network = [n for n in report.network if os.path.normcase(n.path) == key]
    startups = [a for a in report.autoruns if os.path.normcase(a.exe) == key]
    use = [u for sensor in report.sensors for u in sensor.uses if os.path.normcase(u.path) == key]
    facts = next((f for p, f in report.facts.items() if os.path.normcase(p) == key), None)
    if not facts:
        facts = next((x.facts for x in [*network, *startups] if x.facts), None)
    matches = [(name, publisher, p) for name, publisher, p in report.installed
               if os.path.isabs(path) and os.path.isabs(p) and is_within(path, p)]
    install = max(matches, key=lambda row: len(row[2]), default=("", "", ""))
    base = [(p, size) for p, size in tracked.items() if install[2] and os.path.normcase(p) == os.path.normcase(install[2])]
    from .fsutil import human_size

    recorded = max((u.last_start for u in use), default=0)
    ports = sorted({port for n in network for port in n.exposed_ports})
    return {
        "Executable or package": path,
        "Installed as": install[0] or "Unavailable",
        "Publisher": (facts.signer or facts.company if facts else "") or install[1] or "Unavailable",
        "Signature": facts.status or "Unavailable" if facts else "Unavailable",
        "Measured install folder": human_size(base[0][1]) if base else "Unavailable",
        "Startup entries": ", ".join(dict.fromkeys(a.name for a in startups)) or "None observed",
        "Sensors recorded": ", ".join(sorted({u.label for u in use})) or "None observed",
        "Latest recorded sensor use": time.strftime("%d %b %Y %H:%M", time.localtime(recorded)) if recorded else "Unavailable",
        "Internet connections at scan": str(sum(len(n.remotes) for n in network)) if network else "None observed",
        "Exposed ports at scan": ", ".join(map(str, ports)) or "None observed",
    }
