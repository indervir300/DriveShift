"""Tests for games detection helpers, the space analyzer, growth snapshots and the treemap layout."""

import os
import time

from driveshift.core import analyzer, games, snapshots

VDF = r'''
"libraryfolders"
{
    "0"
    {
        "path"      "D:\\Steam"
        "apps"
        {
            "228980"    "190933479"
        }
    }
    "1"
    {
        "path"      "E:\\SteamLibrary"
    }
}
'''


def test_parse_vdf():
    d = games.parse_vdf(VDF)
    libs = d["libraryfolders"]
    assert libs["0"]["path"] == "D:\\Steam"
    assert libs["0"]["apps"]["228980"] == "190933479"
    assert libs["1"]["path"] == "E:\\SteamLibrary"


def test_parse_acf():
    acf = '"AppState"\n{\n "appid" "1259420"\n "name" "Days Gone"\n "installdir" "Days Gone"\n "SizeOnDisk" "123"\n}'
    st = games.parse_vdf(acf)["AppState"]
    assert st["name"] == "Days Gone" and st["SizeOnDisk"] == "123"


def test_name_matching():
    assert games._match("Little Nightmares Enhanced Edition", "Little Nightmares Enhanced Edition")
    assert games._match("Rise of the Tomb Raider", "Rise of the Tomb Raider")
    assert games._match("Days Gone", "DaysGone")
    assert not games._match("Days Gone", "BendGame")
    assert not games._match("God of War", "Microsoft")


def test_unreal_saved_split(tmp_path):
    saved = tmp_path / "Saved"
    for n in ("SaveGames", "Config", "Crashes", "Logs", "webcache_4430", "Other"):
        (saved / n).mkdir(parents=True)
    kinds = {os.path.basename(d.path): d.kind for d in games._split_unreal_saved(str(saved))}
    assert kinds["SaveGames"] == games.SAVES and kinds["Config"] == games.SETTINGS
    assert kinds["Crashes"] == games.CRASHES and kinds["Logs"] == games.LOGS
    assert kinds["webcache_4430"] == games.CACHE and kinds["Other"] == games.DATA
    # saves and settings are never offered for cleaning
    safe = {os.path.basename(d.path) for d in games._split_unreal_saved(str(saved)) if d.clean_safe}
    assert "SaveGames" not in safe and "Config" not in safe


def _write(path, size, age_days=0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"\0" * size)
    if age_days:
        t = time.time() - age_days * 86400
        os.utime(path, (t, t))


def test_analyzer_tree_and_files(tmp_path, monkeypatch):
    monkeypatch.setattr(analyzer, "COLD_MIN", 1000)
    _write(str(tmp_path / "big" / "a.bin"), 300_000)
    _write(str(tmp_path / "big" / "sub" / "b.mp4"), 200_000)
    _write(str(tmp_path / "old" / "c.zip"), 50_000, age_days=400)
    _write(str(tmp_path / "small.txt"), 10)
    a = analyzer.analyze(str(tmp_path))
    assert a.root.size == 550_010
    assert a.scanned_files == 4
    names = [c.name for c in a.root.children]
    assert names[0] == "big"
    big = a.root.find(str(tmp_path / "big"))
    assert big is not None and big.size == 500_000
    assert a.types["Video"][0] == 200_000 and a.types["Archives"][0] == 50_000
    assert [os.path.basename(c.path) for c in a.cold] == ["old"]


def test_analyzer_does_not_follow_links(tmp_path):
    from driveshift.core import links
    _write(str(tmp_path / "real" / "x.bin"), 100_000)
    os.makedirs(tmp_path / "scan")
    _write(str(tmp_path / "scan" / "y.bin"), 1_000)
    links.create_link(str(tmp_path / "scan" / "link"), str(tmp_path / "real"), "junction")
    a = analyzer.analyze(str(tmp_path / "scan"))
    assert a.root.size == 1_000


def test_snapshots_growth(tmp_path):
    p = str(tmp_path / "snaps.jsonl")
    t0 = time.time() - 2 * 86400
    snapshots.record({"a": 100 * 2**20, "b": 50 * 2**20}, {"C:": 10 * 2**30}, p, now=t0)
    snapshots.record({"a": 130 * 2**20, "b": 50 * 2**20}, {"C:": 9 * 2**30}, p, now=t0 + 600)  # replaces
    snaps = snapshots.load(p)
    assert len(snaps) == 1
    base = snapshots.baseline(snaps)
    g = snapshots.growth({"a": 200 * 2**20, "b": 50 * 2**20}, base)
    assert g == {"a": 70 * 2**20}
    assert snapshots.free_trend(snaps, "C:") == [(t0 + 600, 9 * 2**30)]


def test_squarify_fills_area():
    from PySide6.QtCore import QRectF

    from driveshift.ui.treemap import squarify
    rects = squarify([60, 25, 10, 5], QRectF(0, 0, 400, 200))
    area = sum(r.width() * r.height() for r in rects)
    assert abs(area - 80_000) < 1
    for r, v in zip(rects, [60, 25, 10, 5]):
        assert abs(r.width() * r.height() - 80_000 * v / 100) < 1
