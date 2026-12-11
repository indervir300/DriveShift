"""Low-level, read-only system queries for the Watchdog: processes with paths, TCP connections,
Authenticode signatures and file metadata (through one batched PowerShell call), registry helpers."""

from __future__ import annotations

import ctypes
import json
import os
import socket
import struct
import subprocess
import tempfile
import winreg
from ctypes import wintypes
from dataclasses import dataclass, field

from .winapi import CREATE_NO_WINDOW

k32 = ctypes.windll.kernel32
iphlp = ctypes.windll.iphlpapi


# ------------------------------------------------------------------------------------ registry
def reg_values(root, key: str, view: int = 0) -> dict:
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
            out, i = {}, 0
            while True:
                try:
                    n, v, t = winreg.EnumValue(k, i)
                except OSError:
                    return out
                out[n] = (v, t)
                i += 1
    except OSError:
        return {}


def reg_subkeys(root, key: str, view: int = 0) -> list[str]:
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
            out, i = [], 0
            while True:
                try:
                    out.append(winreg.EnumKey(k, i))
                except OSError:
                    return out
                i += 1
    except OSError:
        return []


def reg_get(root, key: str, name: str, default=None, view: int = 0):
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


def filetime_to_unix(ft: int) -> float:
    return (ft - 116444736000000000) / 1e7 if ft else 0.0


# ------------------------------------------------------------------------------------ processes
class _PE32(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


@dataclass
class Proc:
    pid: int
    name: str
    parent: int
    path: str = ""


def process_path(pid: int) -> str:
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        k32.CloseHandle(h)


def processes(with_paths: bool = True) -> dict[int, Proc]:
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    out: dict[int, Proc] = {}
    if snap in (None, wintypes.HANDLE(-1).value):
        return out
    try:
        e = _PE32()
        e.dwSize = ctypes.sizeof(e)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = Proc(e.th32ProcessID, e.szExeFile, e.th32ParentProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    if with_paths:
        for p in out.values():
            if p.pid > 4:
                p.path = process_path(p.pid)
    return out


# ------------------------------------------------------------------------------------ TCP
TCP_STATES = {1: "closed", 2: "listening", 3: "syn-sent", 4: "syn-received", 5: "established", 6: "fin-wait-1",
              7: "fin-wait-2", 8: "close-wait", 9: "closing", 10: "last-ack", 11: "time-wait", 12: "delete-tcb"}


@dataclass
class Conn:
    pid: int
    state: str
    local: str
    lport: int
    remote: str
    rport: int
    v6: bool = False

    @property
    def is_loopback(self) -> bool:
        return self.remote.startswith("127.") or self.remote in ("::1", "0.0.0.0", "::") or \
            self.local.startswith("127.") and self.state == "listening" or self.local == "::1"

    @property
    def exposed(self) -> bool:
        """Listening on all interfaces: reachable from the network (if the firewall allows)."""
        return self.state == "listening" and self.local in ("0.0.0.0", "::")


def _port(v: int) -> int:
    return socket.ntohs(v & 0xFFFF)


def tcp_connections() -> list[Conn]:
    out: list[Conn] = []
    for family, rowsize in ((2, 24), (23, 56)):
        size = wintypes.DWORD(0)
        iphlp.GetExtendedTcpTable(None, ctypes.byref(size), False, family, 5, 0)
        if not size.value:
            continue
        buf = ctypes.create_string_buffer(size.value + 4096)
        size = wintypes.DWORD(len(buf))
        if iphlp.GetExtendedTcpTable(buf, ctypes.byref(size), False, family, 5, 0) != 0:
            continue
        raw = buf.raw
        n = struct.unpack_from("<I", raw, 0)[0]
        for i in range(n):
            off = 4 + i * rowsize
            if family == 2:
                state, laddr, lport, raddr, rport, pid = struct.unpack_from("<IIIIII", raw, off)
                local = socket.inet_ntoa(struct.pack("<I", laddr))
                remote = socket.inet_ntoa(struct.pack("<I", raddr))
                out.append(Conn(pid, TCP_STATES.get(state, str(state)), local, _port(lport), remote, _port(rport)))
            else:
                laddr = raw[off:off + 16]
                lport = struct.unpack_from("<I", raw, off + 20)[0]
                raddr = raw[off + 24:off + 40]
                rport, state, pid = struct.unpack_from("<III", raw, off + 44)
                local = socket.inet_ntop(socket.AF_INET6, laddr)
                remote = socket.inet_ntop(socket.AF_INET6, raddr)
                out.append(Conn(pid, TCP_STATES.get(state, str(state)), local, _port(lport), remote, _port(rport),
                                True))
    return out


def is_private(addr: str) -> bool:
    import ipaddress
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified


# ------------------------------------------------------------------------------------ PowerShell
def powershell(script: str, payload=None, timeout: int = 120) -> object:
    """Run a PowerShell script file (never an encoded command) and parse its JSON output.
    *payload* is written to a temp file whose path the script receives as $args[0]."""
    d = tempfile.mkdtemp(prefix="driveshift-")
    sp = os.path.join(d, "q.ps1")
    ip = os.path.join(d, "in.json")
    with open(sp, "w", encoding="utf-8-sig") as f:
        f.write("$ErrorActionPreference='SilentlyContinue'\n[Console]::OutputEncoding=[Text.Encoding]::UTF8\n" + script)
    with open(ip, "w", encoding="utf-8") as f:
        json.dump(payload if payload is not None else [], f)
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                            sp, ip], capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
        text = r.stdout.decode("utf-8", errors="replace").strip()
        return json.loads(text) if text else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    finally:
        for p in (sp, ip):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(d)
        except OSError:
            pass


_SIG_PS = r"""
$paths = Get-Content -Raw -Encoding UTF8 $args[0] | ConvertFrom-Json
$sh = New-Object -ComObject WScript.Shell
$out = @{}
foreach ($p in $paths) {
  $t = $p; $a = ''
  if ($p -like '*.lnk' -and (Test-Path -LiteralPath $p)) { $l = $sh.CreateShortcut($p); $t = $l.TargetPath; $a = $l.Arguments }
  $r = @{ target = $t; args = $a; exists = $false; status = ''; signer = ''; company = ''; product = ''; desc = '' }
  if ($t -and (Test-Path -LiteralPath $t -PathType Leaf)) {
    $r.exists = $true
    $s = Get-AuthenticodeSignature -LiteralPath $t
    $r.status = [string]$s.Status
    if ($s.SignerCertificate) { $r.signer = ($s.SignerCertificate.Subject -replace '^CN="?([^",]+).*$','$1') }
    $v = (Get-Item -LiteralPath $t).VersionInfo
    $r.company = [string]$v.CompanyName; $r.product = [string]$v.ProductName; $r.desc = [string]$v.FileDescription
  }
  $out[$p] = $r
}
$out | ConvertTo-Json -Depth 3 -Compress
"""


@dataclass
class FileFacts:
    target: str = ""
    args: str = ""
    exists: bool = False
    status: str = ""         # Valid, NotSigned, HashMismatch, UnknownError, ...
    signer: str = ""
    company: str = ""
    product: str = ""
    desc: str = ""

    @property
    def signed(self) -> bool:
        return self.status == "Valid"

    @property
    def microsoft(self) -> bool:
        return self.signed and self.signer.startswith("Microsoft")


_fact_cache: dict[str, FileFacts] = {}


def file_facts(paths: list[str]) -> dict[str, FileFacts]:
    """Signature, signer and version info for many files in one PowerShell call (cached)."""
    uniq: dict[str, str] = {}
    for p in paths:
        if p and os.path.normcase(p) not in _fact_cache:
            uniq.setdefault(os.path.normcase(p), p)
    todo = sorted(uniq.values())
    for i in range(0, len(todo), 150):
        chunk = todo[i:i + 150]
        res = powershell(_SIG_PS, chunk) or {}
        if isinstance(res, dict):
            low = {k.lower(): v for k, v in res.items()}
            for p in chunk:
                r = res.get(p) or low.get(p.lower()) or {}
                _fact_cache[os.path.normcase(p)] = FileFacts(**{k: r.get(k) or ("" if k != "exists" else False)
                                                               for k in FileFacts.__dataclass_fields__})
        else:
            for p in chunk:
                _fact_cache[os.path.normcase(p)] = FileFacts(target=p, exists=os.path.exists(p))
    return {p: _fact_cache.get(os.path.normcase(p), FileFacts(target=p)) for p in paths if p}


def clear_fact_cache() -> None:
    _fact_cache.clear()
