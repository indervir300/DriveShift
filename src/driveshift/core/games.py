"""Find installed games across launchers and the hidden data each game leaves behind.

Launchers: Steam, Epic Games, GOG, Ubisoft Connect, EA app, Battle.net, Riot, Rockstar, Xbox app,
plus anything else registered with a games publisher in Windows' uninstall list.

Hidden data: per-game shader caches, Steam Workshop content, Unreal/Unity save and crash folders in
AppData, Saved Games, Documents\\My Games, AppData\\LocalLow, crash dumps and logs. Each data folder is
classified so the UI can tell users what is safe to clean (caches, logs, crash dumps), what must never be
deleted (saves, settings) and what can be moved.
"""

from __future__ import annotations

import glob
import json
import os
import re
import winreg
from dataclasses import dataclass, field

from . import links, snapshots
from .appdata import data_dir
from .fsutil import folder_size
from .winapi import list_drives, system_drive

# Data kinds -------------------------------------------------------------------------------------
SAVES = "saves"            # never cleaned
SETTINGS = "settings"      # never cleaned
SHADERS = "shaders"        # rebuilt automatically
WORKSHOP = "workshop"      # mods; re-downloaded by the launcher
CRASHES = "crashes"        # crash reports and dumps
LOGS = "logs"
CACHE = "cache"
DATA = "data"              # mixed: shown, not cleaned

KIND_TEXT = {
    SAVES: "Saves", SETTINGS: "Settings", SHADERS: "Shader cache", WORKSHOP: "Workshop mods",
    CRASHES: "Crash reports", LOGS: "Logs", CACHE: "Cache", DATA: "Game data",
}
CLEAN_SAFE = {SHADERS, CRASHES, LOGS, CACHE}
CLEAN_NOTE = {
    SHADERS: "The game compiles shaders again; the first minutes may stutter.",
    CRASHES: "Old crash reports and dumps. Nothing the game needs.",
    LOGS: "Old log files. Nothing the game needs.",
    CACHE: "Rebuilt by the game when needed.",
}

LAUNCHER_PROCESSES = {
    "Steam": ["steam.exe", "steamwebhelper.exe"],
    "Epic Games": ["EpicGamesLauncher.exe"],
    "GOG": ["GalaxyClient.exe"],
    "Ubisoft Connect": ["upc.exe", "UbisoftConnect.exe"],
    "EA app": ["EADesktop.exe", "EABackgroundService.exe"],
    "Battle.net": ["Battle.net.exe", "Agent.exe"],
    "Riot": ["RiotClientServices.exe", "RiotClientUx.exe"],
    "Rockstar": ["Launcher.exe", "RockstarService.exe"],
    "Xbox": ["XboxPcApp.exe", "GamingServices.exe"],
}

PUBLISHERS = re.compile(r"Blizzard|Electronic Arts|Riot Games|Rockstar|Ubisoft|CD PROJEKT|Bethesda|Activision|"
                        r"Bandai|Capcom|SEGA|Square Enix|Warner Bros|2K|Paradox|Devolver|Focus Entertainment|"
                        r"Kojima|FromSoftware|Sony Interactive|PlayStation PC|miHoYo|HoYoverse|Konami|Koei", re.I)
NOT_GAMES = re.compile(r"launcher|connect|prerequisite|redist|runtime|anticheat|anti-cheat|easyanticheat|"
                       r"battleye|vanguard|origin|ea app|battle\.net|update|helper|service|driver|sdk|"
                       r"unreal engine|directx|vcredist|\.net", re.I)


@dataclass
class GameData:
    kind: str
    path: str
    size: int = 0
    note: str = ""

    @property
    def clean_safe(self) -> bool:
        return self.kind in CLEAN_SAFE

    @property
    def label(self) -> str:
        return KIND_TEXT.get(self.kind, self.kind)


@dataclass
class Game:
    name: str
    launcher: str
    install_path: str
    app_id: str = ""
    size: int = 0                    # install size
    reported_size: int = 0           # what the launcher says (fast, before measuring)
    data: list[GameData] = field(default_factory=list)
    is_link: bool = False
    link_target: str = ""
    artwork: tuple[str, ...] = ()
    icon_path: str = ""
    extra_storage: list[GameData] = field(default_factory=list)
    storage_change: int | None = None

    @property
    def key(self) -> str:
        return os.path.normcase(self.install_path or f"{self.launcher}:{self.name}")

    @property
    def drive(self) -> str:
        where = self.link_target or self.install_path
        return os.path.splitdrive(where)[0].upper()

    @property
    def on_system(self) -> bool:
        return self.drive == system_drive() and not self.is_link

    @property
    def processes(self) -> list[str]:
        return LAUNCHER_PROCESSES.get(self.launcher, [])

    @property
    def data_size(self) -> int:
        return sum(d.size for d in self.data)

    @property
    def cleanable_size(self) -> int:
        return sum(d.size for d in self.data if d.clean_safe)


@dataclass
class Library:
    launcher: str
    path: str
    games: int = 0


# ---------------------------------------------------------------------------------- registry utils
def _reg_value(root, key: str, name: str, view: int = 0):
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _reg_subkeys(root, key: str, view: int = 0) -> list[str]:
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


def _reg_values(root, key: str, view: int = 0) -> dict:
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
            out, i = {}, 0
            while True:
                try:
                    n, v, _ = winreg.EnumValue(k, i)
                except OSError:
                    return out
                out[n] = v
                i += 1
    except OSError:
        return {}


# ------------------------------------------------------------------------------------- Valve KV
_KV_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])')


def parse_vdf(text: str) -> dict:
    """Minimal parser for Valve KeyValues (libraryfolders.vdf, appmanifest_*.acf)."""
    stack: list[dict] = [{}]
    key: str | None = None
    for m in _KV_TOKEN.finditer(text):
        s, brace = m.group(1), m.group(2)
        if brace == "{":
            new: dict = {}
            stack[-1][key or ""] = new
            stack.append(new)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif key is None:
            key = s.replace("\\\\", "\\")
        else:
            stack[-1][key] = s.replace("\\\\", "\\")
            key = None
    return stack[0]


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


# ------------------------------------------------------------------------------------- launchers
def steam_root() -> str | None:
    p = _reg_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath")
    if not p:
        p = _reg_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")
    return os.path.normpath(p) if p and os.path.isdir(p) else None


def _steam_artwork(root: str, app_id: str) -> tuple[str, ...]:
    if not app_id.isascii() or not app_id.isdecimal():
        return ()
    cache = os.path.join(root, "appcache", "librarycache")
    app_cache = os.path.join(cache, app_id)
    # Steam has used flat files, app folders and content-hash subfolders.
    subfolders = sorted(folder for folder in glob.glob(os.path.join(app_cache, "*")) if os.path.isdir(folder))
    paths = []
    for name in ("header.jpg", "library_header.jpg", "library_hero.jpg", "library_hero_2x.jpg",
                 "library_600x900.jpg", "library_capsule.jpg", "library_600x900_2x.jpg", "icon.jpg"):
        candidates = [os.path.join(app_cache, name), os.path.join(cache, f"{app_id}_{name}")]
        candidates.extend(os.path.join(folder, name) for folder in subfolders)
        paths.extend(path for path in candidates if os.path.isfile(path))
    return tuple(paths)


def _install_icon(install_path: str, value: object) -> str:
    """Accept an executable or icon file identified by launcher metadata inside the install."""
    if not isinstance(value, str) or not value.strip():
        return ""
    # DisplayIcon can be quoted and end with a resource index.
    value = re.sub(r",\s*-?\d+$", "", value.strip()).strip('"')
    root = os.path.normcase(os.path.abspath(install_path))
    path = os.path.abspath(os.path.join(root, os.path.expandvars(value)))
    try:
        if os.path.commonpath([root, os.path.normcase(path)]) == root:
            if os.path.splitext(path)[1].lower() in (".exe", ".ico") and os.path.isfile(path):
                return path
    except ValueError:  # paths on different drives
        pass
    return ""


def steam_games() -> tuple[list[Game], list[Library]]:
    root = steam_root()
    if not root:
        return [], []
    vdf = parse_vdf(_read(os.path.join(root, "steamapps", "libraryfolders.vdf")))
    lib_paths = []
    for v in (vdf.get("libraryfolders") or {}).values():
        if isinstance(v, dict) and v.get("path"):
            lib_paths.append(os.path.normpath(v["path"]))
    if not lib_paths:
        lib_paths = [root]
    games, libs = [], []
    for lib in dict.fromkeys(lib_paths):
        apps = os.path.join(lib, "steamapps")
        found = 0
        for acf in glob.glob(os.path.join(apps, "appmanifest_*.acf")):
            st = parse_vdf(_read(acf)).get("AppState") or {}
            name, inst, appid = st.get("name"), st.get("installdir"), st.get("appid", "")
            if not name or not inst or name.startswith("Steamworks Common") or "Redistributable" in name:
                continue
            path = os.path.join(apps, "common", inst)
            if not os.path.isdir(path):
                continue
            g = Game(name, "Steam", path, appid, reported_size=int(st.get("SizeOnDisk") or 0),
                     artwork=_steam_artwork(root, appid))
            for kind, sub in ((SHADERS, "shadercache"), (WORKSHOP, os.path.join("workshop", "content"))):
                d = os.path.join(apps, sub, appid)
                if appid and os.path.isdir(d):
                    g.data.append(GameData(kind, d))
            cd = os.path.join(apps, "compatdata", appid)
            if appid and os.path.isdir(cd):
                g.data.append(GameData(DATA, cd, note="Proton prefix"))
            if appid.isascii() and appid.isdecimal():
                for relative in ("downloading", "temp"):
                    stage = os.path.join(apps, relative, appid)
                    if os.path.isdir(stage) and not links.link_kind(stage):
                        g.extra_storage.append(GameData(DATA, stage, note="Steam update staging"))
            games.append(g)
            found += 1
        libs.append(Library("Steam", lib, found))
    return games, libs


def epic_games() -> tuple[list[Game], list[Library]]:
    pdata = os.environ.get("ProgramData", r"C:\ProgramData")
    games, roots = [], set()
    for item in glob.glob(os.path.join(pdata, "Epic", "EpicGamesLauncher", "Data", "Manifests", "*.item")):
        try:
            m = json.loads(_read(item) or "{}")
        except ValueError:
            continue
        path = m.get("InstallLocation")
        cats = [c.lower() for c in m.get("AppCategories") or []]
        if not path or not os.path.isdir(path) or (cats and "games" not in cats and "addons" not in cats):
            continue
        if "plugins" in cats or "engines" in cats:
            continue
        games.append(Game(m.get("DisplayName") or os.path.basename(path), "Epic Games", os.path.normpath(path),
                          m.get("AppName", ""), reported_size=int(m.get("InstallSize") or 0),
                          icon_path=_install_icon(path, m.get("LaunchExecutable"))))
        roots.add(os.path.dirname(os.path.normpath(path)))
    return games, [Library("Epic Games", r, sum(1 for g in games if os.path.dirname(g.install_path) == r))
                   for r in sorted(roots)]


def gog_games() -> list[Game]:
    out = []
    base = r"SOFTWARE\WOW6432Node\GOG.com\Games"
    for sub in _reg_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
        v = _reg_values(winreg.HKEY_LOCAL_MACHINE, base + "\\" + sub)
        path = v.get("path") or v.get("PATH")
        if path and os.path.isdir(path):
            out.append(Game(v.get("gameName") or v.get("GAMENAME") or sub, "GOG", os.path.normpath(path), sub,
                            icon_path=_install_icon(path, v.get("exe") or v.get("EXE"))))
    return out


def ubisoft_games() -> list[Game]:
    out = []
    base = r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"
    for sub in _reg_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
        path = _reg_value(winreg.HKEY_LOCAL_MACHINE, base + "\\" + sub, "InstallDir")
        if path and os.path.isdir(path):
            path = os.path.normpath(path)
            out.append(Game(os.path.basename(path), "Ubisoft Connect", path, sub))
    return out


def xbox_games() -> tuple[list[Game], list[Library]]:
    games, libs = [], []
    for d in list_drives():
        root = os.path.join(d.root, "XboxGames")
        if not os.path.isdir(root):
            continue
        n = 0
        for entry in os.scandir(root):
            if entry.is_dir() and entry.name not in ("GameSave", ".GamingRoot"):
                games.append(Game(entry.name, "Xbox", entry.path))
                n += 1
        libs.append(Library("Xbox", root, n))
    return games, libs


def _uninstall_entries() -> list[dict]:
    out = []
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_64KEY),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_32KEY),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0)]
    for root, base, view in keys:
        for sub in _reg_subkeys(root, base, view):
            v = _reg_values(root, base + "\\" + sub, view)
            v["_key"] = sub
            out.append(v)
    return out


def registry_games(known: set[str]) -> list[Game]:
    """Games registered by other launchers (EA, Battle.net, Riot, Rockstar, standalone installers)."""
    out = []
    for v in _uninstall_entries():
        name, pub = v.get("DisplayName") or "", v.get("Publisher") or ""
        path = v.get("InstallLocation") or ""
        if not name or not path or v.get("SystemComponent") == 1:
            continue
        path = os.path.normpath(path.strip('"'))
        if not os.path.isdir(path) or os.path.normcase(path) in known or NOT_GAMES.search(name):
            continue
        if any(os.path.normcase(path).startswith(k + os.sep) for k in known):
            continue
        launcher = None
        low = (pub + " " + name).lower()
        if v["_key"].lower().startswith("steam app"):
            continue
        if "electronic arts" in low or os.path.basename(os.path.dirname(path)).lower() == "ea games":
            launcher = "EA app"
        elif "blizzard" in low:
            launcher = "Battle.net"
        elif "riot" in low:
            launcher = "Riot"
        elif "rockstar" in low:
            launcher = "Rockstar"
        elif "ubisoft" in low:
            launcher = "Ubisoft Connect"
        elif PUBLISHERS.search(pub):
            launcher = "Other"
        if launcher:
            g = Game(name, launcher, path, reported_size=int(v.get("EstimatedSize") or 0) * 1024,
                     icon_path=_install_icon(path, v.get("DisplayIcon")))
            out.append(g)
            known.add(os.path.normcase(path))
    return out


# ------------------------------------------------------------------------------------- hidden data
def _tokens(s: str) -> set[str]:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return {t for t in re.split(r"[^a-z0-9]+", s.lower()) if len(t) > 2 and t not in
            {"the", "and", "edition", "enhanced", "remastered", "definitive", "game", "games", "steam", "pc"}}


def _match(name: str, folder: str, extra: str = "") -> bool:
    a, b = _tokens(name), _tokens(folder) | _tokens(extra)
    if not a or not b:
        return False
    if re.sub(r"[^a-z0-9]", "", name.lower()) == re.sub(r"[^a-z0-9]", "", folder.lower()):
        return True
    common = a & b
    return len(common) >= max(1, min(len(a), len(b)) - (0 if min(len(a), len(b)) <= 2 else 1))


def _unreal_project_names(install: str) -> list[str]:
    """Unreal games ship <Project>/Binaries/Win64/<Project>-Win64-Shipping.exe; the project name is
    what they use for %LOCALAPPDATA%\\<Project>\\Saved."""
    names = []
    try:
        for e in os.scandir(install):
            if e.is_dir() and os.path.isdir(os.path.join(e.path, "Binaries", "Win64")) and e.name != "Engine":
                names.append(e.name)
    except OSError:
        pass
    return names


def _split_unreal_saved(saved: str) -> list[GameData]:
    """Split an Unreal 'Saved' folder into what is safe and what is not."""
    out = []
    mapping = {"SaveGames": SAVES, "Config": SETTINGS, "Crashes": CRASHES, "Logs": LOGS, "webcache": CACHE,
               "webcache_4147": CACHE, "webcache_4430": CACHE, "D3DShaderCache": SHADERS, "PipelineCaches": SHADERS,
               "ShaderCache": SHADERS}
    try:
        for e in os.scandir(saved):
            if e.is_dir():
                out.append(GameData(mapping.get(e.name, CACHE if e.name.lower().startswith("webcache") else DATA),
                                    e.path))
    except OSError:
        pass
    return out


def data_roots() -> list[tuple[str, str]]:
    home = os.path.expanduser("~")
    la = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    docs = os.path.join(home, "Documents")
    return [(la, "local"), (os.path.join(home, "AppData", "LocalLow"), "locallow"),
            (os.path.join(home, "Saved Games"), "saved"), (os.path.join(docs, "My Games"), "mygames"),
            (os.environ.get("APPDATA", ""), "roaming"), (docs, "docs")]


def attach_hidden_data(games: list[Game]) -> list[GameData]:
    """Find each game's data folders. Returns unmatched game-like folders (orphans)."""
    roots = data_roots()
    listing: dict[str, list[os.DirEntry]] = {}
    for root, tag in roots:
        try:
            listing[tag] = [e for e in os.scandir(root) if e.is_dir()] if root and os.path.isdir(root) else []
        except OSError:
            listing[tag] = []
    used: set[str] = set()
    for g in games:
        aliases = [g.name] + _unreal_project_names(g.install_path) + [os.path.basename(g.install_path)]
        for tag, entries in listing.items():
            for e in entries:
                if os.path.normcase(e.path) in used:
                    continue
                if tag == "locallow":
                    # LocalLow\<Company>\<Game>
                    try:
                        subs = [s for s in os.scandir(e.path) if s.is_dir()]
                    except OSError:
                        subs = []
                    for s in subs:
                        if any(_match(a, s.name) for a in aliases):
                            g.data.append(GameData(DATA, s.path, note="Unity data (LocalLow)"))
                            used.add(os.path.normcase(s.path))
                    continue
                if not any(_match(a, e.name) for a in aliases):
                    continue
                saved = os.path.join(e.path, "Saved")
                if tag == "local" and os.path.isdir(saved):
                    g.data.extend(_split_unreal_saved(saved))
                elif tag in ("saved", "mygames", "docs"):
                    g.data.append(GameData(SAVES, e.path))
                elif tag in ("local", "roaming"):
                    g.data.append(GameData(DATA, e.path))
                used.add(os.path.normcase(e.path))
    # Steam cloud saves: <steam>\userdata\<account>\<appid>
    root = steam_root()
    if root:
        by_id = {g.app_id: g for g in games if g.launcher == "Steam" and g.app_id}
        for d in glob.glob(os.path.join(root, "userdata", "*", "*")):
            g = by_id.get(os.path.basename(d))
            if g and os.path.isdir(d):
                g.data.append(GameData(SAVES, d, note="Steam Cloud"))
    # Saves left by games that are no longer installed
    orphans: list[GameData] = []
    for tag in ("saved", "mygames"):
        for e in listing.get(tag, []):
            if os.path.normcase(e.path) not in used:
                orphans.append(GameData(SAVES, e.path, note=e.name))
    # Unreal games with no install found (uninstalled leftovers): %LOCALAPPDATA%\<X>\Saved
    for e in listing.get("local", []):
        saved = os.path.join(e.path, "Saved")
        if os.path.normcase(e.path) in used or not os.path.isdir(saved):
            continue
        if e.name in ("UnrealEngine", "UnrealEngineLauncher", "EpicGamesLauncher", "CrashReportClient",
                      "UnrealBuildTool", "Epic Games"):
            continue
        if os.path.isdir(os.path.join(saved, "Config")) or os.path.isdir(os.path.join(saved, "SaveGames")):
            orphans.append(GameData(DATA, e.path, note=e.name))
    return orphans


# ------------------------------------------------------------------------------------- entry point
@dataclass
class GamesResult:
    games: list[Game]
    libraries: list[Library]
    orphans: list[GameData]          # data of games that are not installed any more
    launchers: list[str]


def discover() -> GamesResult:
    games: list[Game] = []
    libs: list[Library] = []
    for fn in (steam_games, epic_games, xbox_games):
        try:
            g, l = fn()
        except OSError:
            continue
        games += g
        libs += l
    for fn in (gog_games, ubisoft_games):
        try:
            games += fn()
        except OSError:
            pass
    known = {g.key for g in games}
    try:
        games += registry_games(known)
    except OSError:
        pass
    # de-duplicate by path, keep first (launcher-specific beats registry)
    seen, uniq = set(), []
    for g in games:
        if g.key in seen:
            continue
        seen.add(g.key)
        if links.is_link(g.install_path):
            g.is_link = True
            g.link_target = links.link_target(g.install_path) or ""
        for name in ("Mods", "~mods"):
            content = os.path.join(g.install_path, name)
            if os.path.isdir(content) and not links.link_kind(content):
                g.extra_storage.append(GameData(DATA, content, note="Mods · included in install size"))
        uniq.append(g)
    orphans = attach_hidden_data(uniq)
    launchers = sorted({g.launcher for g in uniq} | {l.launcher for l in libs})
    return GamesResult(uniq, libs, orphans, launchers)


def measure(result: GamesResult, on_game=None, cancel=None) -> None:
    """Fill in install and data sizes. Calls on_game(game) as each finishes."""
    from concurrent.futures import ThreadPoolExecutor

    def work(g: Game) -> Game:
        try:
            g.size = folder_size(g.link_target or g.install_path, cancel).bytes
        except OSError:
            g.size = g.reported_size
        for d in (*g.data, *g.extra_storage):
            try:
                d.size = folder_size(d.path, cancel).bytes
            except OSError:
                pass
        return g

    with ThreadPoolExecutor(max_workers=4) as pool:
        for g in pool.map(work, result.games):
            if on_game:
                on_game(g)
    for o in result.orphans:
        try:
            o.size = folder_size(o.path, cancel).bytes
        except OSError:
            pass


def record_storage(result: GamesResult) -> None:
    """Compare measured install sizes against the previous saved baseline."""
    p = os.path.join(data_dir(), "game-snapshots.jsonl")
    sizes = {g.key: g.size for g in result.games if g.size > 0}
    saved = snapshots.load(p)
    base = snapshots.baseline(saved) or (saved[-1] if saved else None)
    if base:
        previous = base.get("sizes", {})
        for g in result.games:
            if g.key in sizes and g.key in previous:
                g.storage_change = sizes[g.key] - previous[g.key]
    if sizes:
        snapshots.record(sizes, {}, p=p)
