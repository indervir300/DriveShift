<p align="center"><img src="docs/logo.png" width="96" alt="DriveShift logo"></p>

<h1 align="center">DriveShift</h1>

<p align="center"><b>Keep your Windows system drive healthy.</b><br>
Find what fills your disks, move heavy folders to another drive behind a junction, and see what Windows keeps out
of sight.</p>

---

Package caches, SDKs, emulator images and shader caches quietly fill up `C:`. Most tools have no "move my data"
button, and moving folders by hand breaks things. DriveShift finds those folders, moves them to a bigger drive, and
puts a **directory junction** at the original path. Programs still open `C:\Users\you\.gradle` and land on
`D:\DriveShift\C\Users\you\.gradle` without noticing.

It also shows what fills each drive, cleans the caches programs rebuild by themselves, and reports on privacy and
background activity. All of this ships as one portable `.exe`.

![DriveShift overview](docs/screenshot-dashboard.png)

| Large folders                        | Moving a folder                            | Light theme                               |
| ------------------------------------ | ------------------------------------------ | ----------------------------------------- |
| ![Folders](docs/screenshot-scan.png) | ![Move progress](docs/screenshot-move.png) | ![Light theme](docs/screenshot-light.png) |

| Drives · Space map                      | Games                               | Hidden system space                   |
| --------------------------------------- | ----------------------------------- | ------------------------------------- |
| ![Space map](docs/screenshot-space.png) | ![Games](docs/screenshot-games.png) | ![System](docs/screenshot-system.png) |

| Security                                  | Privacy                                 |
| ----------------------------------------- | --------------------------------------- |
| ![Watchdog](docs/screenshot-watchdog.png) | ![Privacy](docs/screenshot-privacy.png) |

## Contents

- [Features](#features)
- [Download and run](#download-and-run)
- [Developer quick start](#developer-quick-start)
- [Command line](#command-line)
- [Architecture](#architecture)
- [Project layout](#project-layout)
- [How a move works](#how-a-move-works)
- [Where DriveShift stores data](#where-driveshift-stores-data)
- [Testing](#testing)
- [Building the .exe](#building-the-exe)
- [Releasing and signing](#releasing-and-signing)
- [Common development tasks](#common-development-tasks)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)
- [Roadmap](#roadmap), [Contributing](#contributing), [License](#license)

## Features

Each sidebar page, in order:

| Page | What it does |
|---|---|
| **Overview** | A dashboard: the system drive as a usage ring with its free-space trend and a movable/other/free breakdown; **At a glance** tiles for space that can be freed, security alerts, firewall, PC health, privacy traces and moved folders (each opens its page); **Space you can free** (moving folders, rebuildable caches, hidden Windows space, game caches); quick actions; the largest folders; all drives; and **What filled my drive?**: folders that grew over the last day, the last week, since the first scan or between any two saved scans, with grew/shrank totals and before → after sizes. |
| *Storage* | |
| **Drives** | Drive tiles laid out like **This PC** in File Explorer (drive icon, usage bar that turns red past 90%, "free of total"). Click a drive (or **Scan a folder…**) for a **deep scan**, then switch between two views of the same result. **Folder tree** is a size tree you expand level by level, sorted largest first, with share-of-parent bars, file and folder counts and last-changed dates; the largest branch opens automatically. **Space map** is a clickable treemap beside the largest files, folders untouched for 6+ months and a breakdown by file type. Right-click anything to open, copy, rescan, move, or add it to Large folders. |
| **Large folders** | 50+ known space hogs (Unreal Zen/DDC, npm/pnpm/Yarn/Bun, pip/uv/Poetry/Conda, Hugging Face/Ollama models, Gradle/Maven/Android SDK/AVDs, NuGet, Go, Cargo, VS Code/Cursor extensions, Playwright/Cypress browsers, Docker/WSL disks, GPU shader caches, Temp and more). It shows their sizes and growth and offers move, undo and clean. You can add any folder. |
| **Games** | Steam (all libraries), Epic, GOG, Ubisoft Connect, Xbox app, EA, Battle.net, Riot, Rockstar and others. For each game: the hidden data (shader caches, Workshop mods, cloud saves, Unreal `Saved` folders, Unity `LocalLow`), plus saves left by uninstalled games. Saves and settings are never offered for cleaning. |
| **Windows & apps** | Three tabs. **Hidden system space**: Recycle Bin, hibernation and page files, `Windows.old`, crash dumps, Delivery Optimization, WinSxS, reserved storage, driver store, search index, restore points, each with the gentlest fix (the Windows setting that manages it, Windows' own tool such as DISM or powercfg, or a checked clean job). **Heavy app data**: AppData folders no catalog entry knows about. **App leftovers**: files and startup entries left by uninstalled apps. |
| **Clean up** | Empties caches that programs rebuild by themselves. This is never a default action: you get a warning and must tick a confirmation box. |
| *Maintenance* | |
| **PC health** | **Windows health**: summary tiles for drives, memory, battery and crashes, then drive S.M.A.R.T. status, battery wear, programs that crashed in the last 7 days (grouped), and a PATH check, plus a redacted report export. Runs automatically the first time you open it. **Folder limits**: size limits per folder with tray alerts. |
| **Moved folders** | Checks every relocation and repairs missing links, recreated folders (merged back), wrong targets and dangling links. It can also search any folder for broken links. |
| **History** | Every operation, with undo for moves. |
| *Protection* | |
| **Security** | Which apps used the camera, microphone, location or screen capture. Programs with live connections or open ports, each with a **Block** button. Everything that starts automatically, including malware hiding places (Winlogon, IFEO, AppInit, WMI). Remote-access and monitoring tools, browser extensions with broad permissions. **Firewall & protection**: Windows Firewall status per network type (with Turn on), programs blocked by DriveShift (with Allow again), hosts, proxy, RDP and Defender status. Every finding comes with a plain reason. |
| **Privacy** | Activity traces Windows keeps (UserAssist, BAM, Timeline, jump lists, ShellBags, thumbnail cache, Recall snapshots, …), data-sharing switches and privacy profiles. Clearing always makes a backup first, so it can be restored. **Safe sharing** checks a folder for secrets and exports clean copies of photos and Office files with their metadata removed. |
| **Settings / About** | Theme, target drive, robocopy threads, tray and autostart, low-space limit, automatic update check. |

Things that apply everywhere:

- **Safety first:** pre-flight checks (free space with a margin, running processes, open files, protected
  paths) and rollback on failure or cancel. Deleting and measuring never follow links.
- **Admin rights only when needed:** the app runs as a normal user. An operation that needs admin rights runs
  in an elevated helper after the UAC prompt, and its progress still shows live.
- **Scans keep running while you browse:** every running scan is listed in the **activity panel** in the bottom-right
  corner, with live progress, a Cancel button per task, Cancel all, and a link to the page that shows the result.
  A deep scan that finishes while you are on another page shows a toast with a **View** button.
- **Native-feeling UI:** Windows 11 style, a sidebar grouped into Storage, Maintenance and Protection. Long pages
  are split into tabs, and lists can be shown as a grid or a list (remembered per page), dark and light themes with a matching title bar, Lucide
  icons, toasts with Undo, and **Ctrl+K** quick jump to any page, action or folder.
- **Data-driven catalog:** you add a program with a few lines of JSON. No code needed.

## Download and run

Grab `DriveShift.exe` from the releases page and run it. It is a single portable file; it needs no Python and no
installer. It requires Windows 10 (1709+) or 11.

> Close the programs that use a folder before moving it. DriveShift checks for running processes, but it cannot
> see background services you may have set up yourself.

## Developer quick start

**Requirements:** Windows 10/11, Python **3.10+** (CI uses 3.12), Git, and PowerShell. DriveShift calls Win32
APIs through `ctypes`, robocopy, the registry and DISM, so it only runs on Windows.

```powershell
git clone <repo url> DriveShift
cd DriveShift
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt     # runtime deps + pytest + PyInstaller

# run the GUI from source
$env:PYTHONPATH = "src"
.\.venv\Scripts\python -m driveshift

# or the helper script (creates .venv on first run, passes extra args to the CLI)
.\scripts\run.ps1
.\scripts\run.ps1 scan
```

| Dependency | Why |
|---|---|
| `PySide6-Essentials` | Qt 6 GUI (widgets only; the full PySide6 is not needed) |
| `Pillow` | Icon generation and image metadata for Safe Share |
| `pytest` (dev) | Test suite |
| `pyinstaller` (dev) | Builds the single-file `.exe` |

You can also install the package in editable mode (`pip install -e .[dev]`). This gives you the `driveshift` (CLI)
and `driveshift-gui` commands.

**Tip:** point `DRIVESHIFT_HOME` at a scratch folder while developing. Your real settings, history and backups in
`%LOCALAPPDATA%\DriveShift` then stay untouched:

```powershell
$env:DRIVESHIFT_HOME = "$env:TEMP\driveshift-dev"
```

## Command line

The GUI and the CLI share the same engine (`core/`). With no sub-command, the GUI starts.

```powershell
python -m driveshift                                         # GUI (same as "gui"); --tray starts minimized
python -m driveshift scan [--json]                           # sizes of known folders
python -m driveshift move "C:\Users\me\.gradle" --to D:\DriveShift --process java [--threads 8]
python -m driveshift move <src> --target E:\Exact\Folder     # exact target instead of the mirrored path
python -m driveshift restore "C:\Users\me\.gradle"           # undo a move
python -m driveshift clean <folder> [--process x] [--yes]    # dry-run preview unless --yes
python -m driveshift verify                                  # check all relocations
python -m driveshift history [--limit 50]
python -m driveshift games [--json]                          # installed games and their hidden data
python -m driveshift analyze C:\ [--top 15] [--json]         # largest folders, files, untouched folders
python -m driveshift insights                                # hidden system space
python -m driveshift watchdog                                # sensors, online programs, autoruns, extensions
python -m driveshift privacy                                 # activity traces and data-sharing switches
python -m driveshift secrets <folder> [--json]               # likely secrets (values are never printed)
python -m driveshift doctor [--json]                         # redacted Windows health + PATH checks
python -m driveshift --version
```

`--job FILE` is a hidden option. The GUI uses it to run one operation in an elevated helper process (see
[Elevation](#elevation)).

## Architecture

```
  ┌──────────────────────────── ui/ (PySide6) ─────────────────────────────┐
  │  MainWindow: sidebar + QStackedWidget of Page subclasses                │
  │       │                                                                 │
  │       ▼                 Qt signals                                      │
  │  AppState  ◄─────────────────────────  workers.py (QThread)            │
  │  shared results, settings,             ScanWorker, AnalyzeWorker,       │
  │  actions that open dialogs             GamesWorker, FuncWorker,         │
  │                                        JobController (jobs, elevated)   │
  └───────────────────────────────────┬─────────────────────────────────────┘
                                      │ plain function calls
  ┌───────────────────────────── core/ (no Qt) ────────────────────────────┐
  │  scanner, analyzer, games, insights, watchdog, privacy, jobs, safety, … │
  └───────────────────────────────────┬─────────────────────────────────────┘
                                      │
          cli.py (argparse) ──────────┘   also the elevated "--job" helper
```

The ground rules:

1. **`core/` never imports Qt.** The GUI, the CLI, the elevated helper and the tests all use it. Core functions
   take plain arguments and return dataclasses. Long-running ones accept `progress` and `cancel` callables
   (`cancel()` returns `True` to stop, which raises `fsutil.Cancelled`).
2. **The UI never touches the disk on the GUI thread.** Every scan or job runs in a worker from `ui/workers.py`,
   and its results come back through Qt signals.
3. **`AppState` (`ui/state.py`) is the single source of truth.** It holds the catalog, settings, scan results,
   analyses (`analysis`, `drive_analyses`), games, watchdog and privacy reports, and generic tool results. It
   exposes signals such as `items_changed`, `analysis_done` and `tool_changed`, and actions such as
   `start_scan()`, `start_analysis(root)`, `move(item)`, `clean(items)` and `run_tool(key, fn, *args)`. Because
   pages read from it, results survive a page switch and a theme switch. `activities()` lists every running
   task with its progress and cancel callback; the activity panel polls it, so a new background task only needs
   an entry there (tools started with `run_tool` get one automatically; give them a title in `TOOL_INFO`).
4. **Pages are disposable views.** Every page subclasses `ui.pages.Page`, which provides a title header, an
   `actions` row, a `body` layout and an optional scroll area. A page connects to state with `self.listen(signal,
   slot)` so `detach()` can disconnect it. Switching the theme rebuilds every page from scratch, so a page must
   be able to redraw itself from `AppState` in its constructor.
5. **Every disk-changing operation lives in `core/jobs.py`.** It is reversible up to the final step and rolls back
   on failure or cancel. The UI shows it through `OperationDialog` in `ui/dialogs.py` (review → run → result).

### Elevation

DriveShift does not ask for admin rights at start (`uac_admin=False` in the spec). When a job targets an
admin-only path (for example ProgramData), `JobController` writes the job to a file in
`%LOCALAPPDATA%\DriveShift\jobs\` and starts `DriveShift.exe --job <file>` elevated through `winapi.run_elevated`
(UAC prompt). The elevated helper runs the same `core/jobs.py` code and appends progress events to
`<job>.status.jsonl`, which the GUI reads and streams into the operation dialog.

### Scanning engines

| Engine | Used by | Notes |
|---|---|---|
| `scanner.discover` + `measure` | Large folders, Overview | Catalog paths only, measured in parallel (6 threads). |
| `analyzer.analyze` | Drives (tree and map views), `analyze` CLI | One full pass. Keeps a folded size tree: the 48 largest children per folder, tiny items folded into "smaller items", and only files ≥ 64 MB listed by name. Also collects the top 200 files, cold folders and file-type totals. |
| `games.*` | Games | Launcher manifests, registry and VDF files. |
| `insights` / `analyzer.discover_hidden` | Windows & apps | Known Windows locations plus unknown heavy AppData. |

## Project layout

```
DriveShift/
├─ src/driveshift/
│  ├─ __main__.py           python -m driveshift  → cli.main()
│  ├─ cli.py                argparse CLI, GUI launcher, hidden --job elevated helper
│  ├─ core/                 engine: no Qt, used by GUI, CLI, helper and tests
│  │  ├─ appdata.py         data folder (DRIVESHIFT_HOME), Settings, bundled resource paths
│  │  ├─ catalog.py         loads data/catalog.json + user files in catalog.d
│  │  ├─ scanner.py         catalog discovery, link classification, parallel sizing
│  │  ├─ analyzer.py        deep drive/folder analysis: size tree, largest/cold files, file types, hidden app data
│  │  ├─ snapshots.py       growth tracking between scans
│  │  ├─ games.py           launcher libraries and hidden per-game data
│  │  ├─ insights.py        hidden system space and the safe action for each
│  │  ├─ storage_tools.py   folder budgets (size limits for watched folders)
│  │  ├─ inspection.py      leftover evidence for removed apps
│  │  ├─ app_leftovers.py   uninstalled-app leftovers (registration inventory diff)
│  │  ├─ safe_share.py      metadata inspection and clean ZIP export
│  │  ├─ health.py          read-only Windows health and redacted report
│  │  ├─ sysinfo.py         registry, processes, TCP table, signatures (read-only)
│  │  ├─ watchdog.py        sensors, network, autoruns, monitoring tools, extensions, tampering
│  │  ├─ observations.py    watchdog snapshots and change detection
│  │  ├─ privacy.py         activity traces, clear-with-backup, data-sharing switches
│  │  ├─ privacy_tools.py   privacy profiles and the bounded secrets scan
│  │  ├─ safety.py          pre-flight checks and protected-path rules
│  │  ├─ jobs.py            move / restore / repair / clean / batch, with rollback
│  │  ├─ robocopy.py        robocopy runner with per-file progress
│  │  ├─ links.py           junction and symlink helpers
│  │  ├─ fsutil.py          link-safe sizes, manifests (verification), deletion, human_size
│  │  ├─ verify.py          link health and repair suggestions
│  │  ├─ history.py         JSONL operation log
│  │  ├─ updates.py         update check and download from this repository's GitHub releases
│  │  ├─ autostart.py       start with Windows (HKCU Run)
│  │  ├─ firewall.py        Windows Firewall status and DriveShift block rules (rule group "DriveShift")
│  │  └─ winapi.py          ctypes: drives, processes, elevation, Explorer, Recycle Bin
│  ├─ ui/                   PySide6 interface
│  │  ├─ app.py             QApplication setup, run_gui()
│  │  ├─ main_window.py     sidebar (NAV_MAIN / NAV_SECTIONS / NAV_BOTTOM), page stack, tray, toasts, Ctrl+K palette
│  │  ├─ activity.py        bottom-right activity pill and panel (reads AppState.activities())
│  │  ├─ state.py           AppState: shared results, signals, actions
│  │  ├─ workers.py         QThread workers (scan, analyze, games, generic function) and JobController
│  │  ├─ overview.py        Overview dashboard (ring gauge, sparkline, status tiles, quick actions)
│  │  ├─ design.py          shared design blocks: PageHero summary pills, FlowLayout, RingGauge, Sparkline, tiles, tinted badges
│  │  ├─ pages.py           Page base class + Large folders, Moved folders, Clean up, History, Settings, About
│  │  ├─ pages2.py          Games, Windows & apps, the Space map view
│  │  ├─ pages3.py          Security (watchdog), Privacy
│  │  ├─ drives_page.py     Drives: drive tiles + deep scan (folder tree / space map views)
│  │  ├─ sections.py        TabSet, Section and Entry: tabs and list/grid views shared by several pages
│  │  ├─ tools_page.py      PC health (checks, folder limits)
│  │  ├─ inspection_page.py Leftovers and Safe Share panels
│  │  ├─ dialogs.py         OperationDialog (review → run → result), clean confirmation
│  │  ├─ treemap.py         squarified treemap widget
│  │  ├─ widgets.py         Card, StorageBar, Segmented, ElidedLabel, Callout, EmptyState, Toast, helpers
│  │  ├─ theme.py           design tokens (Palette) and the global stylesheet
│  │  ├─ icons.py           inline Lucide SVG icons, IconLabel
│  │  ├─ icon.py            app icon and logo
│  │  ├─ file_icon.py       cached Windows file icons
│  │  ├─ game_artwork.py    local game artwork and fallback tiles
│  │  └─ winstyle.py        dark/light title bar via DWM
│  └─ data/                 catalog.json, catalog.schema.json, driveshift.ico
├─ tests/                   pytest suite (throw-away folders only)
├─ scripts/
│  ├─ build.ps1             venv + deps + tests + PyInstaller build
│  ├─ run.ps1               run from source
│  ├─ sign.ps1              Authenticode-sign the exe
│  ├─ entry.py              PyInstaller entry script
│  ├─ make_icon.py          generates data/driveshift.ico
│  └─ version_info.txt      Windows version resource for the exe
├─ docs/                    logo and screenshots used by this README
├─ .github/workflows/       windows-ci.yml: tests + build on every push/PR
├─ DriveShift.spec          PyInstaller spec (one file, windowed, no UPX, no admin manifest)
├─ pyproject.toml           package metadata, entry points, pytest/ruff config
├─ requirements*.txt        runtime / dev dependencies
├─ AGENTS.md                instructions for AI coding agents working in this repo
├─ CONTRIBUTING.md          catalog format and code rules
└─ ROADMAP.md               planned features
```

## How a move works

1. **Checks:** protected-path rules, link detection, free space (size + 2% + 1 GB), running processes, and an
   open-file test (renaming the folder away and back fails if anything holds a handle in it).
2. **Copy:** `robocopy /E /COPY:DAT /DCOPY:DAT /SJ /SL /MT` to the target. By default the target mirrors the
   original path, for example `D:\DriveShift\C\Users\me\AppData\Local\npm-cache`.
3. **Freeze:** the original is renamed to `<name>.driveshift-old-xxxx`. This fails if a program started using it
   during the copy.
4. **Catch up:** a second `robocopy /MIR` pass picks up anything that changed during the copy.
5. **Verify:** every file's relative path, size and timestamp is compared. Links and empty folders are checked too.
6. **Link:** a junction (or a symbolic link for network targets) is created at the original path and read back.
7. **Clean up:** only now is the renamed original deleted. Locked leftovers are reported, never forced.

Any failure in steps 2–6 renames the original back and removes the partial copy. Undo copies the data back,
verifies it, and removes the link.

## Where DriveShift stores data

Everything lives in `%LOCALAPPDATA%\DriveShift`, or in `%DRIVESHIFT_HOME%` when that variable is set:

| File / folder | Contents |
|---|---|
| `settings.json` | Theme, target root, threads, and `extra` (tray, budgets, custom folders, sidebar state, …) |
| `history.jsonl` | One JSON line per operation; the source of undo and Moved folders verification |
| `snapshots.jsonl` | Folder sizes and free space per scan (at most hourly; the last 120 are kept) |
| `game-snapshots.jsonl` | Game size history |
| `watchdog-snapshots.json` | Watchdog baseline for change alerts |
| `app-inventory.json` | Installed-app baseline for leftover detection |
| `catalog.d\*.json` | Your own catalog entries, merged with the built-in one (same `id` overrides) |
| `jobs\` | Job and status files exchanged with the elevated helper |
| Privacy backup folder | `.reg` exports and moved files from privacy clears, used for restore |

Drive scan results (Drives) are kept only in memory for the current session.

## Testing

```powershell
.\.venv\Scripts\python -m pytest -q                               # tests/conftest.py adds src/ to sys.path
.\.venv\Scripts\python -m pytest tests\test_core.py -k junction -q   # a subset
```

| File | Covers |
|---|---|
| `test_core.py` | Safety rules, links, move/restore/clean round trips, fsutil |
| `test_catalog.py` | Catalog loading, schema, path expansion |
| `test_analysis.py` | Analyzer tree, folding, cold folders, file types |
| `test_inspection.py` | Leftovers, Safe Share |
| `test_watchdog_privacy.py` | Watchdog and privacy parsers |
| `test_fixes_and_features.py`, `test_roadmap_features.py` | Regression tests for later features |

Rules: tests use **throw-away folders only** (pytest's `tmp_path`, or `<second drive>\DriveShiftTest` for
cross-drive moves). Never point a test at real user data. GUI code can be smoke-tested headless with
`$env:QT_QPA_PLATFORM = "offscreen"`, which is what CI does.

## Building the .exe

```powershell
.\scripts\build.ps1               # creates .venv, installs dev deps, runs tests, builds
.\scripts\build.ps1 -SkipTests

# when dependencies are already installed:
python -m PyInstaller --noconfirm --clean DriveShift.spec
```

The output is `dist\DriveShift.exe`: one windowed file, no UPX, and no forced admin manifest. `DriveShift.spec`
bundles `src/driveshift/data` and uses `scripts/version_info.txt` for the file properties. If `driveshift.ico`
is missing, `build.ps1` generates it first.

**Close any running DriveShift.exe before building, including the tray icon.** Windows cannot overwrite a running
exe, so PyInstaller fails with `PermissionError: [WinError 5] Access is denied`.

CI (`.github/workflows/windows-ci.yml`) runs on every push and PR on `windows-latest` with Python 3.12. It runs the
tests, builds the exe, and checks that `DriveShift.exe --version` exits with 0.

## Releasing and signing

1. Bump the version in `pyproject.toml`, `src/driveshift/__init__.py` (`__version__`) and
   `scripts/version_info.txt`.
2. Build. Optionally sign: `scripts\sign.ps1 -Thumbprint <certificate-thumbprint>` (needs Windows SDK SignTool and
   a trusted code-signing certificate).
3. Publish a GitHub release tagged with the version (for example `v1.1.0`) and attach the exe with the exact
   name `DriveShift.exe`.

DriveShift checks the latest release of `indervir300/DriveShift` (`updates.REPO`) shortly after it starts and once
a day while it runs; **Settings → Check for updates** turns this off. When the release is newer than the running
version, a toast appears and **About → Download update** saves the exe to the `updates` folder next to the
settings, checked against the size and SHA-256 that GitHub publishes. The running program is never replaced: the
user starts the new file.

## Common development tasks

### Add a program to the catalog

You only edit JSON: add an entry to `src/driveshift/data/catalog.json`. See [CONTRIBUTING.md](CONTRIBUTING.md) for
the fields. To try an entry without editing the built-in file, drop it into
`%LOCALAPPDATA%\DriveShift\catalog.d\`.

### Add a sidebar page

1. Create `src/driveshift/ui/my_page.py` with a `Page` subclass:

   ```python
   from .pages import Page
   from .widgets import Card, button, label

   class MyPage(Page):
       def __init__(self, state):
           super().__init__(state, "My page", "One-line description.", scroll=True)
           run = button("Run", "play", "primary")
           run.clicked.connect(lambda: state.run_tool("my-tool", my_core_function))
           self.actions.addWidget(run)
           self.card = Card()
           self.body.addWidget(self.card)
           self.listen(state.tool_changed, self._changed)   # use listen(), not .connect()
           self._render()                                   # must redraw from AppState (theme rebuild)

       def on_show(self):            # called every time the page becomes visible
           pass

       def _changed(self, key):
           if key == "my-tool":
               self._render()

       def _render(self):
           result = self.state.tool_results.get("my-tool")
           ...
   ```

2. Put the work itself in `core/` as a plain function with no Qt, and add a test for it.
3. Register the page in `NAV_MAIN` (or `NAV_BOTTOM`) in `ui/main_window.py`:
   `("my", "My page", "<icon name>", MyPage)`. Icon names are the keys of `ICONS` in `ui/icons.py`; add a Lucide
   SVG there if you need a new one. The page then also appears in the Ctrl+K palette.
4. If the page needs custom styling, add it to `theme.stylesheet()` using the palette tokens (`p.surface`,
   `p.accent`, …). Do not hard-code colours, so dark and light themes both work.
5. Open the page with a `PageHero` from `ui/design.py`, as every other page does: a row of rounded pills under
   the title that wraps when it runs out of room. The lead pill holds the verdict in the state colour (its tooltip
   holds the detail); each figure gets a pill of its own. For example,
   `hero.set_text("<b>12 GB</b> found", "detail", "warn")` then
   `hero.set_chips([("drive", "On C:", "8 GB", "warn"), ...])`.

`run_tool` is enough for a one-shot background function. For long scans with progress, add a dedicated worker
and signals to `AppState`, as `start_analysis` does.

### Add a safety rule

Add it to `core/safety.py`, with a test in `tests/test_core.py`.

### Add a CLI command

Add a sub-parser in `cli.main()` and a `_cmd_<name>(args) -> int` function next to the others. Keep the logic in
`core/`.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `PermissionError ... dist\DriveShift.exe` during the build | DriveShift is still running (check the tray icon). Quit it and rebuild. |
| `ModuleNotFoundError: driveshift` | Set `$env:PYTHONPATH = "src"`, use `scripts\run.ps1`, or `pip install -e .` |
| A move says files are open | Close the programs named in the dialog. Some background services also hold handles. |
| Scan shows less than "used" on a drive | Restore points, the page file and protected system files cannot be read as a normal user; the gap is shown as "not readable". |
| Watchdog fields are empty | Some sources (BAM last-run times, WMI subscriptions) are readable only as administrator. |
| Symlink to a network drive fails | Symbolic links need admin rights or Windows Developer Mode. |

## Limitations

- Junctions need an NTFS (or ReFS) source volume and a local target drive. Network targets use symbolic links,
  which need admin rights or Developer Mode.
- Some programs resolve the link and remember the new path. That is harmless, but undoing the move then also
  needs that program's own settings changed back.
- Docker Desktop and WSL have their own built-in move features, which are preferred. The catalog says so.
- Watchdog is a second opinion, not an antivirus: it reads what Windows records and points at what is unusual.
- If the target drive is missing (for example an unplugged USB disk), programs see an error until it is back.

## Roadmap

Planned features, from live camera/mic alerts to a secrets scanner, are listed in [ROADMAP.md](ROADMAP.md).

## Contributing

New catalog entries are the easiest and most useful contribution. Code changes must follow the rules in
[CONTRIBUTING.md](CONTRIBUTING.md): no Qt in `core/`, reversible jobs, link-safe file walking, and tests on
throw-away folders only. Agents working in this repo should also read [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE). Icons from [Lucide](https://lucide.dev) (ISC); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
