"""Watchdog heuristics and Privacy clear/restore, on throwaway keys and folders only."""

import codecs
import os
import winreg

import pytest

from driveshift.core import privacy, watchdog
from driveshift.core.sysinfo import FileFacts

TEST_KEY = r"Software\DriveShiftTest"


def _facts(status, exists=True):
    return FileFacts(exists=exists, status=status)


def test_split_command():
    assert watchdog.split_command('"C:\\A B\\app.exe" --tray') == ("C:\\A B\\app.exe", "--tray")
    assert watchdog.split_command("C:\\Tools\\x.exe -q") == ("C:\\Tools\\x.exe", "-q")


def test_command_reasons_flag_encoded_powershell():
    r = watchdog.command_reasons("C:\\Windows\\powershell.exe", "-w hidden -enc AAAA")
    levels = [l for l, _ in r]
    assert watchdog.DANGER in levels and watchdog.WARN in levels
    assert watchdog.command_reasons("C:\\Windows\\System32\\mshta.exe", "https://x/y.hta")[0][0] == watchdog.DANGER
    temp = os.path.join(os.environ["LOCALAPPDATA"], "Temp", "a.exe")
    assert any("Temp" in t for _, t in watchdog.command_reasons(temp, ""))
    assert watchdog.command_reasons("C:\\Program Files\\App\\app.exe", "--tray") == []


def test_facts_reasons():
    assert watchdog.facts_reasons(_facts("Valid")) == []
    assert watchdog.facts_reasons(_facts("NotSigned"))[0][0] == watchdog.WARN
    assert watchdog.facts_reasons(_facts("HashMismatch"))[0][0] == watchdog.DANGER
    assert watchdog.facts_reasons(_facts("", exists=False))[0][0] == watchdog.INFO
    assert watchdog.facts_reasons(_facts("", exists=False), missing_ok=True) == []


def test_worst():
    assert watchdog.worst([watchdog.INFO, watchdog.DANGER, watchdog.OK]) == watchdog.DANGER
    assert watchdog.worst([]) == watchdog.OK


def test_startup_approved_bytes(monkeypatch):
    monkeypatch.setattr(watchdog, "APPROVED", TEST_KEY + r"\Approved")
    a = watchdog.Autorun("run", "HKCU\\Run", "TestEntry", "x.exe", extra={"root": "HKCU", "approved": "Run"})
    try:
        watchdog.set_startup_enabled(a, False)
        assert watchdog._approved(winreg.HKEY_CURRENT_USER, "Run", "TestEntry") is False
        watchdog.set_startup_enabled(a, True)
        assert watchdog._approved(winreg.HKEY_CURRENT_USER, "Run", "TestEntry") is True
    finally:
        privacy._reg_delete_tree(winreg.HKEY_CURRENT_USER, TEST_KEY)


def test_rot13_userassist_name():
    assert codecs.decode("{1NP14R77-02R7-4R5Q-O744-2RO1NR5198O7}\\abgrcnq.rkr", "rot13").endswith("notepad.exe")
    assert privacy._known("{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\notepad.exe").lower().endswith(
        "system32\\notepad.exe")


def test_registry_trace_clear_and_restore(tmp_path, monkeypatch):
    monkeypatch.setattr(privacy, "backup_dir", lambda: str(tmp_path))
    key = TEST_KEY + r"\RunMRU"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, "a", 0, winreg.REG_SZ, "notepad\\1")
        winreg.SetValueEx(k, "MRUList", 0, winreg.REG_SZ, "a")
    try:
        t = privacy.Trace("runmru", "Test", "", "play", count=1, clear="registry", keys=[key])
        res = privacy.clear_trace(t)
        assert os.path.exists(res["backup"])
        with pytest.raises(FileNotFoundError):
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, key)
        (b,) = privacy.backups()
        assert b.kind == "reg" and privacy.restore_backup(b)
        assert privacy._mru_strings(key)[0].text == "notepad"
    finally:
        privacy._reg_delete_tree(winreg.HKEY_CURRENT_USER, TEST_KEY)


def test_file_trace_moves_then_restores(tmp_path, monkeypatch):
    backups = tmp_path / "backups"
    backups.mkdir()
    monkeypatch.setattr(privacy, "backup_dir", lambda: str(backups))
    src = tmp_path / "Recent"
    src.mkdir()
    (src / "doc.lnk").write_bytes(b"x")
    t = privacy.Trace("recent", "Test", "", "file", count=1, clear="files", paths=[str(src / "*.lnk")])
    res = privacy.clear_trace(t)
    assert res["cleared"] == 1 and not (src / "doc.lnk").exists()
    (b,) = privacy.backups()
    assert privacy.restore_backup(b) and (src / "doc.lnk").read_bytes() == b"x"


def test_setting_turn_off_and_restore(tmp_path, monkeypatch):
    monkeypatch.setattr(privacy, "backup_dir", lambda: str(tmp_path))
    key = TEST_KEY + r"\Setting"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, "Enabled", 0, winreg.REG_DWORD, 1)
    try:
        s = privacy.Setting("t", "T", "", "ms-settings:", [(key, "Enabled", 0), (key, "Missing", 0)])
        assert privacy._read_state(s) == "on"
        privacy.turn_off(s)
        assert privacy._read_state(s) == "off" and privacy.can_restore(s)
        privacy.restore_setting(s)
        assert privacy.reg_get(winreg.HKEY_CURRENT_USER, key, "Enabled") == 1
        assert privacy.reg_get(winreg.HKEY_CURRENT_USER, key, "Missing") is None
    finally:
        privacy._reg_delete_tree(winreg.HKEY_CURRENT_USER, TEST_KEY)


def test_extension_scoring(tmp_path, monkeypatch):
    la = tmp_path / "la"
    ext = la / r"Google\Chrome\User Data\Default\Extensions\abc\1.0"
    ext.mkdir(parents=True)
    (ext / "manifest.json").write_text('{"name":"Spy","version":"1.0","permissions":["<all_urls>","cookies",'
                                       '"debugger"]}', encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(la))
    monkeypatch.setenv("APPDATA", str(tmp_path / "ra"))
    (e,) = watchdog.browser_extensions()
    assert e.name == "Spy" and e.level == watchdog.DANGER
    assert any("every website" in t for _, t in e.reasons)
