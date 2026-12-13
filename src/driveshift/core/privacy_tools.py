"""Previewable per-user privacy profiles and bounded, local secret checks."""

from __future__ import annotations

import base64
import json
import os
import re
import winreg
from pathlib import Path

from . import links, privacy

PROFILES = {
    "Balanced": ("adid", "tailored", "silentapps", "suggestions", "typinginsights"),
    "Strict": tuple(s.id for s in privacy.SETTINGS if s.values),
}


def profile_preview(name: str, current: list[privacy.Setting]) -> list[privacy.Setting]:
    return [s for s in current if s.id in PROFILES[name] and s.switchable and s.state == "on"]


def _profile_path() -> str:
    return os.path.join(privacy.backup_dir(), "profile-values.json")


def _load_profile() -> list[dict]:
    try:
        with open(_profile_path(), encoding="utf-8") as source:
            entries = json.load(source)
    except FileNotFoundError:
        return []
    targets = {(key, name): [off, winreg.REG_DWORD] for setting in privacy.SETTINGS
               for key, name, off in setting.values}
    if not isinstance(entries, list):
        raise ValueError("The saved profile does not match the supported privacy settings.")
    for row in entries:
        if not isinstance(row, dict) or not all(isinstance(row.get(field), str) for field in ("key", "name")):
            raise ValueError("The saved profile contains an invalid registry entry.")
        target = targets.get((row["key"], row["name"]))
        if target is None or row.get("target") != target or not isinstance(row.get("before"), list) or len(row["before"]) != 2:
            raise ValueError("The saved profile does not match the supported privacy settings.")
    return entries


def _save_profile(entries: list[dict]) -> None:
    path = _profile_path()
    with open(path + ".tmp", "w", encoding="utf-8") as output:
        json.dump(entries, output)
    os.replace(path + ".tmp", path)


def has_profile_backup() -> bool:
    try:
        return bool(_load_profile())
    except (OSError, ValueError):
        return False


def _read(key: str, name: str) -> list:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            value, kind = winreg.QueryValueEx(handle, name)
    except FileNotFoundError:
        return [None, None]
    if isinstance(value, bytes):
        value = {"binary": base64.b64encode(value).decode("ascii")}
    return [value, kind]


def _write(key: str, name: str, before: list) -> None:
    value, kind = before
    if kind is None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as handle:
                winreg.DeleteValue(handle, name)
        except FileNotFoundError:
            pass
    else:
        if isinstance(value, dict):
            value = base64.b64decode(value["binary"])
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as handle:
            winreg.SetValueEx(handle, name, 0, kind, value)


def apply_profile(settings: list[privacy.Setting]) -> None:
    saved = _load_profile()
    keys = {(row["key"], row["name"]) for row in saved}
    changes = []
    for setting in settings:
        for key, name, off in setting.values:
            before = _read(key, name)
            target = [off, winreg.REG_DWORD]
            if before != target:
                changes.append({"key": key, "name": name, "before": before, "target": target})
    _save_profile(saved + [row for row in changes if (row["key"], row["name"]) not in keys])
    applied = []
    try:
        for row in changes:
            _write(row["key"], row["name"], row["target"])
            applied.append(row)
    except OSError:
        try:
            for row in reversed(applied):
                _write(row["key"], row["name"], row["before"])
            _save_profile(saved)
        except OSError:
            pass  # The backup committed before writing remains available for a restore retry.
        raise


def restore_profile() -> tuple[int, int]:
    restored = skipped = 0
    for row in _load_profile():
        key, name = row["key"], row["name"]
        current = _read(key, name)
        if current == row["target"]:
            _write(key, name, row["before"])
            restored += 1
        elif current != row["before"]:
            skipped += 1
    _save_profile([])
    return restored, skipped


_PATTERNS = {
    "AWS access key ID": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "Stripe secret key": re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9]{16,}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "Slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    "AI provider API key": re.compile(r"\bsk-(?:proj|ant-api\d{2})-[A-Za-z0-9_-]{20,}\b"),
    "Private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"),
    "Likely credential assignment": re.compile(
        r"(?im)^\s*(?:export\s+)?[\w.-]*(?:secret|password|passwd|token|api[_-]?key)[\w.-]*"
        r"\s*[:=]\s*[\"']?(?!\$|<|replace|changeme|your[_-]|example|dummy)[^\s\"'<>#]{8,}"),
}
_TEXT_EXTENSIONS = {".txt", ".json", ".toml", ".yml", ".yaml", ".ini", ".cfg", ".conf", ".env", ".pem", ".key", ".ps1"}
_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "target", "build", "dist", "library"}


def secret_check(root: str) -> tuple[list[tuple[str, str]], int]:
    path = Path(os.path.abspath(root))
    if path == path.parent or not path.is_dir() or any(links.link_kind(str(p)) for p in (path, *path.parents)):
        raise ValueError("Choose a regular project or configuration folder.")
    hits, count = [], 0
    for directory, names, files in os.walk(path):
        names[:] = [n for n in names if n.casefold() not in _SKIP_DIRS
                    and not links.link_kind(os.path.join(directory, n))]
        for name in files:
            low = name.lower()
            candidate = Path(directory) / name
            if not (candidate.suffix.lower() in _TEXT_EXTENSIONS or low.startswith(".env")
                    or low in {".npmrc", ".pypirc", "credentials", "id_rsa", "id_ed25519", ".bash_history"}):
                continue
            try:
                if links.link_kind(str(candidate)) or not candidate.is_file() or candidate.stat().st_size > 1024 * 1024:
                    continue
                with candidate.open("rb") as source:
                    text = source.read(1024 * 1024).decode("utf-8-sig", errors="replace")
                count += 1
                hits.extend((str(candidate), kind) for kind, pattern in _PATTERNS.items() if pattern.search(text))
            except OSError:
                continue
    return hits, count
