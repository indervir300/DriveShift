"""Windows Defender Firewall: profile status, and per-program block rules that DriveShift manages.

Reading works as a normal user. A change (block, allow again, turn a profile on) needs administrator rights, so
it runs in one elevated PowerShell (a single UAC prompt) unless DriveShift already runs as administrator.
Every rule DriveShift adds is put in the rule group ``DriveShift``: the app only lists and removes rules from that
group, and they stay easy to find in "Windows Defender Firewall with Advanced Security" (wf.msc).
DriveShift never turns the firewall off.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass, field

from . import sysinfo
from .winapi import IS_WINDOWS, is_admin, shell_runas

GROUP = "DriveShift"
INBOUND, OUTBOUND = "Inbound", "Outbound"
DIRECTIONS = (OUTBOUND, INBOUND)
CREATE_NO_WINDOW = 0x08000000


class FirewallError(Exception):
    pass


@dataclass
class Profile:
    name: str            # Domain, Private, Public
    enabled: bool
    inbound: str         # default action for unsolicited inbound traffic: Block / Allow
    outbound: str


@dataclass
class Rule:
    id: str              # the rule's unique Name, used to remove it
    display: str
    program: str
    direction: str
    action: str
    enabled: bool


@dataclass
class AppBlock:
    program: str
    rules: list[Rule] = field(default_factory=list)

    @property
    def directions(self) -> list[str]:
        return sorted({r.direction for r in self.rules if r.enabled and r.action == "Block"},
                      key=DIRECTIONS.index)

    @property
    def name(self) -> str:
        return os.path.basename(self.program) or self.program


@dataclass
class FirewallState:
    profiles: list[Profile]
    blocks: list[AppBlock]
    available: bool = True     # False when Windows returned nothing (service stopped, query failed)

    @property
    def all_on(self) -> bool:
        return bool(self.profiles) and all(p.enabled for p in self.profiles)

    def block_for(self, program: str) -> AppBlock | None:
        key = _key(program)
        return next((b for b in self.blocks if _key(b.program) == key), None)


_READ = r"""
$p = @(Get-NetFirewallProfile | ForEach-Object {
  @{ name = [string]$_.Name; enabled = [string]$_.Enabled;
     inbound = [string]$_.DefaultInboundAction; outbound = [string]$_.DefaultOutboundAction } })
$r = @(Get-NetFirewallRule -Group 'DriveShift' | ForEach-Object {
  $f = $_ | Get-NetFirewallApplicationFilter
  @{ id = [string]$_.Name; display = [string]$_.DisplayName; program = [string]$f.Program;
     direction = [string]$_.Direction; action = [string]$_.Action; enabled = [string]$_.Enabled } })
@{ profiles = $p; rules = $r } | ConvertTo-Json -Depth 4 -Compress
"""

# Runs elevated. $args[0] is a JSON list of operations, $args[1] receives the error text on failure.
_CHANGE = r"""
$ErrorActionPreference = 'Stop'
try {
  $ops = @(Get-Content -Raw -Encoding UTF8 -LiteralPath $args[0] | ConvertFrom-Json)
  foreach ($op in $ops) {
    switch ($op.op) {
      'block' {
        New-NetFirewallRule -DisplayName $op.display -Group 'DriveShift' -Direction $op.direction -Action Block `
          -Program $op.program -Profile Any -Enabled True | Out-Null }
      'remove' { Remove-NetFirewallRule -Name $op.id }
      'profile-on' { Set-NetFirewallProfile -Name $op.name -Enabled True }
    }
  }
  exit 0
} catch {
  ($_ | Out-String) | Set-Content -Encoding UTF8 -LiteralPath $args[1]
  exit 1
}
"""


def _key(path: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.expandvars(path or "")))


def _default(action: str, inbound: bool) -> str:
    # "NotConfigured" means Windows' built-in default: block unsolicited inbound, allow outbound
    if action in ("Block", "Allow"):
        return action
    return "Block" if inbound else "Allow"


def parse_state(data) -> FirewallState:
    if not isinstance(data, dict):
        return FirewallState([], [], available=False)
    profiles = [Profile(str(p.get("name", "")), str(p.get("enabled")) == "True",
                        _default(str(p.get("inbound", "")), True), _default(str(p.get("outbound", "")), False))
                for p in data.get("profiles") or [] if isinstance(p, dict)]
    blocks: dict[str, AppBlock] = {}
    for r in data.get("rules") or []:
        if not isinstance(r, dict) or not r.get("program") or r.get("program") == "Any":
            continue
        rule = Rule(str(r.get("id", "")), str(r.get("display", "")), str(r["program"]), str(r.get("direction", "")),
                    str(r.get("action", "")), str(r.get("enabled")) == "True")
        blocks.setdefault(_key(rule.program), AppBlock(rule.program)).rules.append(rule)
    order = {"Domain": 0, "Private": 1, "Public": 2}
    profiles.sort(key=lambda p: order.get(p.name, 9))
    return FirewallState(profiles, sorted(blocks.values(), key=lambda b: b.name.casefold()),
                         available=bool(profiles))


def read_state() -> FirewallState:
    if not IS_WINDOWS:
        return FirewallState([], [], available=False)
    return parse_state(sysinfo.powershell(_READ, timeout=40))


def block_ops(program: str, directions=DIRECTIONS, current: FirewallState | None = None) -> list[dict]:
    """Operations that add the missing block rules for *program*."""
    program = os.path.normpath(program)
    if not os.path.isabs(program) or not program.lower().endswith(".exe"):
        raise FirewallError("Choose a program file (.exe) with its full path.")
    existing = current.block_for(program) if current else None
    have = set(existing.directions) if existing else set()
    name = os.path.basename(program)
    return [{"op": "block", "program": program, "direction": d,
             "display": f"DriveShift · Block {name} ({'outgoing' if d == OUTBOUND else 'incoming'})"}
            for d in directions if d in DIRECTIONS and d not in have]


def allow_ops(block: AppBlock) -> list[dict]:
    return [{"op": "remove", "id": r.id} for r in block.rules if r.id]


def profile_on_ops(names) -> list[dict]:
    return [{"op": "profile-on", "name": n} for n in names if n in ("Domain", "Private", "Public")]


def apply(ops: list[dict]) -> FirewallState:
    """Run *ops* with administrator rights, then return the fresh state. Raises FirewallError."""
    if not ops:
        return read_state()
    if not IS_WINDOWS:
        raise FirewallError("The firewall can only be changed on Windows.")
    folder = tempfile.mkdtemp(prefix="driveshift-fw-")
    script, payload, errors = (os.path.join(folder, n) for n in ("change.ps1", "ops.json", "error.txt"))
    try:
        with open(script, "w", encoding="utf-8-sig") as f:
            f.write(_CHANGE)
        with open(payload, "w", encoding="utf-8") as f:
            json.dump(ops, f)
        args = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script, payload, errors]
        if is_admin():
            try:
                code = subprocess.run(["powershell.exe", *args], capture_output=True, timeout=120,
                                      creationflags=CREATE_NO_WINDOW).returncode
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise FirewallError(f"Could not run PowerShell: {exc}") from exc
        else:
            code = shell_runas("powershell.exe", subprocess.list2cmdline(args), show=False, wait=True)
        if code is None:
            raise FirewallError("Administrator permission was declined, so nothing changed.")
        if code != 0:
            detail = ""
            try:
                with open(errors, encoding="utf-8-sig") as f:
                    detail = f.read().strip().splitlines()[0]
            except (OSError, IndexError):
                pass
            raise FirewallError(detail or f"Windows refused the change (exit code {code}).")
    finally:
        for p in (script, payload, errors):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(folder)
        except OSError:
            pass
    return read_state()
