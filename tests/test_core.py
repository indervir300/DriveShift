"""Round-trip tests on throw-away folders.

The source lives in pytest's temp dir (on the system drive) and the target on
another drive, so the move is a real cross-volume move. Set DRIVESHIFT_TEST_TARGET
to choose the target root (default: <first other fixed drive>\\DriveShiftTest).
"""

from __future__ import annotations

import os
import shutil
import uuid

import pytest

from driveshift.core import history, jobs, links, safety, verify
from driveshift.core.appdata import default_target_root
from driveshift.core.fsutil import build_manifest, compare_manifests, delete_tree


def _target_root() -> str | None:
    env = os.environ.get("DRIVESHIFT_TEST_TARGET")
    if env:
        return env
    root = default_target_root()
    return os.path.join(os.path.splitdrive(root)[0] + "\\", "DriveShiftTest") if root else None


TARGET_ROOT = _target_root()
pytestmark = pytest.mark.skipif(not TARGET_ROOT, reason="needs a second fixed drive")


class Quiet(jobs.Reporter):
    def __init__(self):
        self.phases, self.logs = [], []

    def phase(self, text):
        self.phases.append(text)

    def log(self, text, level="info"):
        self.logs.append((level, text))


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("DRIVESHIFT_HOME", str(tmp_path / "home"))
    yield


@pytest.fixture
def sample(tmp_path):
    """A small folder with nested files, an empty dir, a read-only file and an
    internal junction pointing outside the folder."""
    src = tmp_path / "Cache"
    (src / "sub" / "deeper").mkdir(parents=True)
    (src / "empty").mkdir()
    (src / "a.txt").write_text("hello")
    (src / "sub" / "ü b.bin").write_bytes(os.urandom(300_000))
    (src / "sub" / "deeper" / "c.dat").write_bytes(b"x" * 1234)
    ro = src / "readonly.txt"
    ro.write_text("ro")
    os.chmod(ro, 0o444)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("must survive")
    links.create_junction(str(src / "inner-link"), str(outside))
    return src


@pytest.fixture
def target():
    path = os.path.join(TARGET_ROOT, uuid.uuid4().hex[:8], "Cache")
    yield path
    base = os.path.dirname(path)
    if os.path.exists(base):
        delete_tree(base)
    if os.path.isdir(TARGET_ROOT) and not os.listdir(TARGET_ROOT):
        os.rmdir(TARGET_ROOT)


def test_move_link_and_restore_round_trip(sample, target, tmp_path):
    before = build_manifest(str(sample))
    rep = Quiet()
    result = jobs.run_job({"kind": "move", "source": str(sample), "target": target}, rep)
    assert result["status"] == "ok", rep.logs

    assert links.link_kind(str(sample)) == "junction"
    assert links.same_path(links.link_target(str(sample)), target)
    assert (sample / "a.txt").read_text() == "hello"                     # readable through the link
    assert links.is_link(os.path.join(target, "inner-link"))             # inner junction kept as a link
    assert (tmp_path / "outside" / "keep.txt").exists()
    assert not compare_manifests(before, build_manifest(target), check_mtime=True)
    assert not [p for p in os.listdir(tmp_path) if ".driveshift-" in p]  # old copy removed

    status = verify.verify_all()
    assert [s.state for s in status] == [verify.HEALTHY]

    rep = Quiet()
    result = jobs.run_job({"kind": "restore", "source": str(sample), "target": target}, rep)
    assert result["status"] == "ok", rep.logs
    assert links.link_kind(str(sample)) is None
    assert not os.path.exists(target)
    assert not compare_manifests(before, build_manifest(str(sample)))
    assert (tmp_path / "outside" / "keep.txt").read_text() == "must survive"
    assert history.active_moves() == []
    ops = [(h.op, h.status) for h in history.load()]
    assert ops == [("move", "ok"), ("restore", "ok")]


def test_cancel_during_verify_rolls_back(sample, target):
    before = build_manifest(str(sample))

    class CancelAtVerify(Quiet):
        def phase(self, text):
            super().phase(text)
            self.stop = text.startswith("Verifying")

    rep = CancelAtVerify()
    rep.stop = False
    result = jobs.run_job({"kind": "move", "source": str(sample), "target": target}, rep, lambda: rep.stop)
    assert result["status"] == "cancelled"
    assert "Rolling back" in rep.phases
    assert links.link_kind(str(sample)) is None
    assert not compare_manifests(before, build_manifest(str(sample)))
    assert not os.path.exists(target)
    assert history.load()[-1].status == "cancelled"


def test_repair_missing_link_and_replaced_folder(sample, target):
    assert jobs.run_job({"kind": "move", "source": str(sample), "target": target}, Quiet())["status"] == "ok"

    links.remove_link(str(sample))
    assert verify.verify_all()[0].state == verify.LINK_MISSING
    assert jobs.run_job({"kind": "repair", "action": "relink", "source": str(sample), "target": target},
                        Quiet())["status"] == "ok"
    assert verify.verify_all()[0].state == verify.HEALTHY

    # A program recreated the folder with new data while the link was gone.
    links.remove_link(str(sample))
    sample.mkdir()
    (sample / "new.txt").write_text("new")
    assert verify.verify_all()[0].state == verify.REPLACED
    rep = Quiet()
    assert jobs.run_job({"kind": "repair", "action": "merge", "source": str(sample), "target": target},
                        rep)["status"] == "ok", rep.logs
    assert verify.verify_all()[0].state == verify.HEALTHY
    assert (sample / "new.txt").read_text() == "new"
    assert (sample / "a.txt").read_text() == "hello"


def test_clean_keeps_folder_and_never_follows_links(sample, tmp_path):
    result = jobs.run_job({"kind": "clean", "source": str(sample)}, Quiet())
    assert result["status"] == "ok"
    assert sample.is_dir() and os.listdir(sample) == []
    assert (tmp_path / "outside" / "keep.txt").read_text() == "must survive"


def test_safety_refuses_system_paths(tmp_path):
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    for path in [sysroot, os.path.join(sysroot, "System32"), pf, os.path.join(pf, "Common Files"),
                 os.environ["USERPROFILE"], os.environ["LOCALAPPDATA"], "C:\\"]:
        checks = safety.classify_path(path)
        assert any(c.level == safety.BLOCK for c in checks), path


def test_safety_refuses_existing_link_and_same_drive(sample, tmp_path):
    link = tmp_path / "already"
    links.create_junction(str(link), str(sample))
    assert safety.preflight_move(str(link), os.path.join(TARGET_ROOT, "x"), 0).blocked
    same = safety.preflight_move(str(sample), str(tmp_path / "elsewhere"), 0)
    assert any(c.title == "Same drive" for c in same.checks)


def test_safety_blocks_when_target_too_small(sample):
    pre = safety.preflight_move(str(sample), os.path.join(TARGET_ROOT, "big"), 1 << 60, lock_test=False)
    assert any("free space" in c.title.lower() and c.level == safety.BLOCK for c in pre.checks)


def test_manifest_detects_differences(sample, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(sample, copy, ignore=shutil.ignore_patterns("inner-link"))
    links.create_junction(str(copy / "inner-link"), str(tmp_path / "outside"))
    a, b = build_manifest(str(sample)), build_manifest(str(copy))
    assert not compare_manifests(a, b, check_mtime=False)
    (copy / "a.txt").write_text("changed!")
    assert compare_manifests(a, build_manifest(str(copy)), check_mtime=False)


def test_restore_prunes_empty_mirror_folders(sample):
    root = os.path.join(TARGET_ROOT, uuid.uuid4().hex[:8])
    target = jobs.default_target_for(str(sample), root)
    try:
        assert jobs.run_job({"kind": "move", "source": str(sample), "target": target}, Quiet())["status"] == "ok"
        assert jobs.run_job({"kind": "restore", "source": str(sample), "target": target}, Quiet())["status"] == "ok"
        assert os.path.isdir(root) and os.listdir(root) == []   # mirror folders gone, target root kept
    finally:
        delete_tree(root)
        if os.path.isdir(TARGET_ROOT) and not os.listdir(TARGET_ROOT):
            os.rmdir(TARGET_ROOT)
