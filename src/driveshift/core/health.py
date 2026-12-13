"""Read-only Windows health queries and a deliberately redacted support report."""

from __future__ import annotations

import json
import ctypes
import os
import platform
import shutil

from .. import __version__
from . import sysinfo
from .winapi import IS_WINDOWS, list_drives


def path_doctor(path: str | None = None) -> dict:
    source = os.environ.get("PATH", "") if path is None else path
    seen, duplicates, missing, relative = set(), [], [], []
    for raw in source.split(os.pathsep):
        item = os.path.expandvars(raw.strip().strip('"'))
        if not item:
            continue
        if not os.path.isabs(item):
            relative.append(item)
            continue
        key = os.path.normcase(os.path.normpath(item))
        if key in seen:
            duplicates.append(item)
        elif not os.path.isdir(item):
            missing.append(item)
        seen.add(key)
    return {"duplicates": duplicates, "missing": missing, "relative": relative,
            "tools": {name: shutil.which(name, path=source) for name in ("python", "node", "git", "dotnet")}}


_HEALTH_QUERY = r"""
$battery = @(Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData | ForEach-Object {
  $b = $_
  $full = Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity |
    Where-Object { $_.InstanceName -eq $b.InstanceName } | Select-Object -First 1
  if ($b.DesignedCapacity -gt 0 -and $full.FullChargedCapacity -gt 0) {
    @{ design = $b.DesignedCapacity; full = $full.FullChargedCapacity }
  }
})
$disks = @(Get-PhysicalDisk | ForEach-Object {
  $d = $_
  $r = $d | Get-StorageReliabilityCounter
  @{ label = [string]$d.FriendlyName; health = [string]$d.HealthStatus;
     temperature = $r.Temperature; wear = $r.Wear }
})
$events = @(Get-WinEvent -FilterHashtable @{LogName='Application'; Level=2; StartTime=(Get-Date).AddDays(-7)} -MaxEvents 12 |
    ForEach-Object { @{ time = $_.TimeCreated.ToString('yyyy-MM-dd HH:mm'); provider = $_.ProviderName; id = $_.Id } })
@{
  batteries = $battery; disks = $disks; events = $events
} | ConvertTo-Json -Depth 4 -Compress
"""


class _PerformanceInformation(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong)] + [
        (name, ctypes.c_size_t) for name in ("CommitTotal", "CommitLimit", "CommitPeak", "PhysicalTotal",
                                           "PhysicalAvailable", "SystemCache", "KernelTotal", "KernelPaged",
                                           "KernelNonpaged", "PageSize")
    ] + [(name, ctypes.c_ulong) for name in ("HandleCount", "ProcessCount", "ThreadCount")]


def memory_commit() -> dict | None:
    if not IS_WINDOWS:
        return None
    info = _PerformanceInformation()
    info.cb = ctypes.sizeof(info)
    query = ctypes.windll.psapi.GetPerformanceInfo
    query.argtypes = (ctypes.POINTER(_PerformanceInformation), ctypes.c_ulong)
    query.restype = ctypes.c_int
    if query(ctypes.byref(info), info.cb) and info.CommitLimit:
        return {"used": info.CommitTotal * info.PageSize, "limit": info.CommitLimit * info.PageSize}
    return None


def read_health() -> dict:
    reported = sysinfo.powershell(_HEALTH_QUERY, timeout=40)
    return {"path": path_doctor(), "memory": memory_commit(), "batteries": [], "disks": [], "events": [],
            **(reported if isinstance(reported, dict) else {})}


def redacted_report(health: dict | None, watchdog_counts: dict | None = None, budget_count: int = 0) -> dict:
    source = health or {}
    paths = source.get("path", {})
    return {
        "driveshift_version": __version__,
        "windows_release": platform.release(),
        "drives": [{"filesystem": d.filesystem, "total_bytes": d.total, "free_bytes": d.free} for d in list_drives()],
        "folder_budgets": budget_count,
        "memory_commit": source.get("memory"),
        "battery_count": len(source.get("batteries", [])),
        "drive_health": [d.get("health") for d in source.get("disks", [])],
        "recent_application_error_sample": len(source.get("events", [])),
        "path_issues": {kind: len(paths.get(kind, [])) for kind in ("duplicates", "missing", "relative")},
        "watchdog_counts": watchdog_counts,
    }


def report_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
