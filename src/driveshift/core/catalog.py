"""Load the data-driven catalog of known space-heavy folders."""

from __future__ import annotations

import glob
import json
import os
import re
from dataclasses import dataclass, field

from .appdata import resource_path, user_catalog_dir

RISK_LEVELS = ("low", "medium", "high")


@dataclass
class CatalogEntry:
    id: str
    name: str
    category: str
    paths: list[str]
    processes: list[str] = field(default_factory=list)
    risk: str = "low"
    description: str = ""
    tip: str = ""
    move: bool = True
    admin: bool = False
    clean_safe: bool = False
    clean_note: str = ""

    @property
    def cleanable(self) -> bool:
        return self.clean_safe

    def resolve(self) -> list[str]:
        """Expand environment variables and wildcards into existing folders."""
        found: list[str] = []
        seen: set[str] = set()
        for pattern in self.paths:
            expanded = expand(pattern)
            if expanded is None:
                continue
            candidates = glob.glob(expanded) if any(c in expanded for c in "*?[") else [expanded]
            for c in sorted(candidates):
                normed = os.path.normpath(c)
                key = os.path.normcase(normed)
                if os.path.isdir(normed) and key not in seen:
                    seen.add(key)
                    found.append(normed)
        return found


_VAR = re.compile(r"%([^%]+)%")


def expand(pattern: str) -> str | None:
    """Expand %VAR% references; None if a variable is not defined."""
    missing = False

    def repl(m: re.Match) -> str:
        nonlocal missing
        value = os.environ.get(m.group(1))
        if value is None:
            missing = True
            return m.group(0)
        return value

    result = _VAR.sub(repl, pattern)
    return None if missing else os.path.normpath(result)


@dataclass
class Catalog:
    categories: dict[str, str]
    entries: list[CatalogEntry]

    def by_id(self, entry_id: str) -> CatalogEntry | None:
        return next((e for e in self.entries if e.id == entry_id), None)

    def category_name(self, key: str) -> str:
        return self.categories.get(key, key.replace("-", " ").title())


def _parse_entry(raw: dict) -> CatalogEntry:
    clean = raw.get("clean") or {}
    risk = raw.get("risk", "low")
    if risk not in RISK_LEVELS:
        raise ValueError(f"{raw.get('id')}: risk must be one of {RISK_LEVELS}")
    return CatalogEntry(
        id=raw["id"],
        name=raw["name"],
        category=raw.get("category", "other"),
        paths=list(raw["paths"]),
        processes=list(raw.get("processes", [])),
        risk=risk,
        description=raw.get("description", ""),
        tip=raw.get("tip", ""),
        move=bool(raw.get("move", True)),
        admin=bool(raw.get("admin", False)),
        clean_safe=bool(clean.get("safe", False)),
        clean_note=clean.get("note", ""),
    )


def load_catalog(extra_dirs: list[str] | None = None) -> Catalog:
    builtin = resource_path("data", "catalog.json")
    files = [builtin]
    for d in [user_catalog_dir()] + list(extra_dirs or []):
        if os.path.isdir(d):
            files += sorted(glob.glob(os.path.join(d, "*.json")))
    categories: dict[str, str] = {}
    entries: dict[str, CatalogEntry] = {}
    for path in files:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            parsed_entries = [_parse_entry(raw) for raw in data.get("entries", [])]
        except (OSError, ValueError, KeyError, TypeError):
            if path == builtin:
                raise
            continue
        if isinstance(data.get("categories"), dict):
            categories.update(data["categories"])
        for entry in parsed_entries:
            entries[entry.id] = entry  # later files may override built-ins
    return Catalog(categories, list(entries.values()))
