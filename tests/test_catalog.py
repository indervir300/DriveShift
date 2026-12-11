import json
import os

from driveshift.core.appdata import resource_path
from driveshift.core.catalog import expand, load_catalog
from driveshift.core.safety import BLOCK, classify_path


def test_catalog_entries_are_valid():
    with open(resource_path("data", "catalog.json"), encoding="utf-8") as fh:
        raw = json.load(fh)
    ids = [e["id"] for e in raw["entries"]]
    assert len(ids) == len(set(ids)), "duplicate ids"
    allowed = {"id", "name", "category", "paths", "processes", "risk", "description", "tip", "move", "admin",
               "clean"}
    for e in raw["entries"]:
        assert set(e) <= allowed, (e["id"], set(e) - allowed)
        assert e["category"] in raw["categories"], e["id"]
        assert e["paths"], e["id"]
        for p in e["paths"]:
            assert p.startswith("%") or p[1:3] == ":\\", f"{e['id']}: use %VARS%, not user-specific paths: {p}"
        for proc in e.get("processes", []):
            assert not proc.lower().endswith(".exe"), f"{e['id']}: drop .exe from {proc}"
    assert load_catalog().entries


def test_movable_entries_are_not_protected():
    """A catalog entry offered for moving must not resolve to a refused path."""
    for e in load_catalog().entries:
        if not e.move:
            continue
        for pattern in e.paths:
            p = expand(pattern)
            if p and "*" not in p:
                assert not any(c.level == BLOCK for c in classify_path(p)), (e.id, p)


def test_expand_unknown_variable():
    assert expand("%DRIVESHIFT_SURELY_UNDEFINED%\\x") is None
    assert expand("%USERPROFILE%\\x") == os.path.join(os.environ["USERPROFILE"], "x")
