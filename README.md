<p align="center"><img src="docs/logo.png" width="96" alt="DriveShift logo"></p>

<h1 align="center">DriveShift</h1>

<p align="center"><b>Keep your Windows system drive healthy.</b><br>
Move heavy developer and tool folders to another drive and leave a junction behind, so every program keeps working.</p>

---

Package caches, SDKs, emulator images and shader caches quietly fill up `C:`. Most tools have no "move my
data" button, and moving folders by hand breaks things. DriveShift finds those folders, moves them to a
bigger drive, and puts a **directory junction** at the original path. Programs still open
`C:\Users\you\.gradle` and land on `D:\DriveShift\C\Users\you\.gradle` without noticing.

![DriveShift overview](docs/screenshot-dashboard.png)

| Folders | Moving a folder | Light theme |
|---|---|---|
| ![Folders](docs/screenshot-scan.png) | ![Move progress](docs/screenshot-move.png) | ![Light theme](docs/screenshot-light.png) |

| Space map | Games | Hidden system space |
|---|---|---|
| ![Space map](docs/screenshot-space.png) | ![Games](docs/screenshot-games.png) | ![System](docs/screenshot-system.png) |

| Watchdog | Privacy |
|---|---|
| ![Watchdog](docs/screenshot-watchdog.png) | ![Privacy](docs/screenshot-privacy.png) |

## Features

- **Scan.** Measures every drive and finds 50+ known space hogs: Unreal Engine Zen/DDC, npm/pnpm/Yarn/Bun,
  pip/uv/Poetry/Conda, Python installs, Hugging Face/Ollama models, Flutter Pub cache and `.dartServer`,
  Gradle/Maven/Android SDK/AVDs, NuGet, Go, Cargo/rustup, VS Code/Cursor extensions, Playwright/Puppeteer/Cypress
  browsers, Docker/WSL disks, NVIDIA/AMD/DirectX shader caches, Temp and more. You can also add any folder.
- **Move and link.** robocopy copies the folder (links inside it stay links). The copy is verified file by file,
  then a junction is created (or a symbolic link when the target is a network drive). The original is deleted
  only after all of that succeeds. You get live progress, speed and time left, and you can cancel at any time.
- **Rollback.** A failure or cancel before the final step puts everything back exactly as it was.
- **Safety checks.** Before anything changes, DriveShift checks free space on the target (with a margin), that the
  folder is not already a link, that related programs are closed (for example UnrealEditor, zenserver, java,
  node), and that no files are open. Windows, Program Files, the user profile root and other system paths are
  refused. Risky locations such as ProgramData, OneDrive and Store app data get a warning.
- **Undo.** Any move can be undone: the data is copied back, verified, and the link removed.
- **Verify and repair.** The Links page checks every relocation and repairs the usual problems: a missing link,
  a folder a program recreated (its contents are merged back), a link pointing to the wrong place, or a dangling
  link. It can also search any folder for broken links.
- **History.** Every operation is logged (`%LOCALAPPDATA%\DriveShift\history.jsonl`).
- **Optional cleaning.** Caches that programs rebuild by themselves can be emptied. This is never the default:
  you get a clear warning and must tick a confirmation box.
- **Elevation only when needed.** DriveShift runs as a normal user. If one operation needs admin rights (for
  example a ProgramData folder), only that operation runs in an elevated helper after the UAC prompt, and progress
  still shows live.
- **Games.** Reads the libraries of Steam (all library folders), Epic Games, GOG, Ubisoft Connect, the Xbox app,
  and games registered by EA, Battle.net, Riot, Rockstar and other publishers. For every game it finds the data
  normal users never see: Steam shader caches and Workshop mods, Steam Cloud saves, Unreal games' `Saved` folders in
  AppData (split into saves, settings, logs, crash reports and caches), Unity data in `LocalLow`, `Saved Games` and
  `Documents`. Saves and settings are never offered for cleaning. Saves left by uninstalled games are listed too.
  Games on the system drive can be moved with a link like any folder.
- **Space map.** A full pass over a drive or folder (about 20-45 s for a typical system drive; links are never
  followed). It shows a two-level treemap you can click into, the largest files, folders untouched for 6+ months,
  a breakdown by file type, and how much space the scan could not read (restore points, protected system files).
  Right-click any block to open it, move it or add it to the Folders list.
- **Hidden system space.** Recycle Bin, hibernation file, page file, previous Windows installation, error reports,
  memory dumps and kernel reports, Delivery Optimization cache, WinSxS component store, reserved storage, driver
  store, extracted driver installers, search index and restore points. Each one says what it is and offers the
  gentlest fix: the Windows setting that manages it, Windows' own tool (DISM, powercfg) run elevated, or DriveShift's
  checked clean job. Nothing changes without a click and a confirmation.
- **Heavy app data no catalog knows.** Folders over 500 MB in AppData, LocalLow, ProgramData and the profile's
  dot-folders that have no catalog entry, ready to move.
- **Growth tracking.** Each scan stores a small snapshot. The Folders list shows what grew since the scan about a
  day earlier, and the Overview shows how free space on the system drive changed.
- **Free-space watcher.** Optional: DriveShift stays in the notification area, warns when the system drive falls
  below a limit you choose, and can start with Windows.
- **Watchdog.** Shows what watches you, goes online or starts by itself, with a plain reason for every finding
  (no "malware" verdicts, just what is unusual):
  - every app that used the camera, microphone, location or screen capture, when and for how long, and anything
    using one *right now* (read from Windows' own CapabilityAccessManager log);
  - programs with live internet connections and ports open to the network, with their digital signature;
  - everything that starts automatically: Run keys, Startup folders, scheduled tasks, services, and the hiding
    places malware uses (Winlogon, Image File Execution Options hijacks, AppInit DLLs, WMI subscriptions).
    Unsigned files, encoded or hidden PowerShell, scripts from Temp/Downloads and broken signatures are flagged.
    Run-key and Startup-folder entries can be switched off the same reversible way Task Manager does it;
  - remote-access tools (TeamViewer, AnyDesk, ...) and keyloggers / employee-monitoring software;
  - browser extensions (Chrome, Edge, Brave, Vivaldi, Opera) that can read every site, cookies or history;
  - hosts-file redirects, proxies, Remote Desktop, Defender status and Defender exclusions.
- **Privacy.** The activity traces Windows keeps and most people never see: programs launched (UserAssist, stored
  ROT13-scrambled), last-run times (BAM), Timeline, recent files, jump lists, Open/Save dialog history, Run box,
  Explorer searches, ShellBags (every folder ever opened, USB sticks included), thumbnail cache, Office recent
  files, notification and browser history, Recall snapshots. Clearing always keeps a backup (.reg export or moved
  files) that can be restored. Data-sharing switches (advertising ID, typing insights, silent app installs, ...)
  can be turned off and restored.
- **Native-feeling UI.** Windows 11 style: sidebar navigation, a folder list with a details panel, a step-by-step progress view, toasts with Undo, Lucide line icons, dark and light themes with a matching title bar.
- **Data-driven catalog.** Adding a program means adding a few lines of JSON. No code needed.

## Download and run

Grab `DriveShift.exe` from the releases page and run it. It is a single portable file and needs no Python or
installer. Windows 10 (1709+) or 11 is required.

> Close the programs that use a folder before moving it. DriveShift checks this, but it can only see processes,
> not background services you might have configured yourself.

## Run from source

```powershell
git clone <your fork url> DriveShift
cd DriveShift
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
$env:PYTHONPATH = "src"; .\.venv\Scripts\python -m driveshift
```

or simply `.\scripts\run.ps1`. Python 3.10+ is required.

### Command line

The same engine is available without the GUI:

```powershell
python -m driveshift scan                                   # sizes of known folders
python -m driveshift move "C:\Users\me\.gradle" --to D:\DriveShift --process java
python -m driveshift restore "C:\Users\me\.gradle"          # undo
python -m driveshift verify                                 # check all links
python -m driveshift history
python -m driveshift games                                  # installed games and their hidden data
python -m driveshift analyze C:\ --top 20                  # largest folders, files, untouched folders
python -m driveshift insights                               # hidden system space
python -m driveshift watchdog                               # camera/mic use, online programs, autoruns, extensions
python -m driveshift privacy                                # activity traces and data-sharing switches
python -m driveshift doctor --json                          # redacted Windows health summary
```

## Build the .exe

```powershell
.\scripts\build.ps1          # creates .venv, installs dev deps, runs tests, builds dist\DriveShift.exe
```

The build uses PyInstaller with `DriveShift.spec` (one file, windowed, no UPX, no forced admin manifest).

For a signed release, run `scripts\sign.ps1 -Thumbprint <certificate-thumbprint>` with Windows SDK SignTool
available and a trusted code-signing certificate installed. Publish `DriveShift.exe` as an asset of a public
GitHub release tagged with the same stable version as the executable. In **About → Check for signed update**,
enter the release repository. DriveShift stages the downloaded file only after validating the signature, signer,
and version against the running signed build and release. Installation is manual.

## How a move works

1. **Checks:** protected path rules, link detection, free space (size + 2% + 1 GB), running processes, and an
   open-file test (renaming the folder away and back fails if anything holds a handle in it).
2. **Copy:** `robocopy /E /COPY:DAT /DCOPY:DAT /SJ /SL /MT` to the target. By default the target mirrors the
   original path: `D:\DriveShift\C\Users\me\AppData\Local\npm-cache`.
3. **Freeze:** the original is renamed to `<name>.driveshift-old-xxxx`. This fails if a program started
   using it during the copy.
4. **Catch up:** a second `robocopy /MIR` pass picks up anything that changed during the copy.
5. **Verify:** every file's relative path, size and timestamp is compared. Links and empty folders are checked too.
6. **Link:** a junction is created at the original path and read back.
7. **Clean up:** only now is the renamed original deleted. Locked leftovers are reported, never forced.

Any failure in steps 2–6 renames the original back and removes the partial copy.

Deletion code never follows junctions or symlinks, so cleaning a cache can never reach into the folders a link
points to.

## Project layout

```
src/driveshift/
  core/            engine, no Qt: safe to use from CLI and tests
    catalog.py     loads data/catalog.json (+ user files in %LOCALAPPDATA%\DriveShift\catalog.d)
    scanner.py     discovery and parallel size measurement
    games.py       launcher libraries (Steam VDF, Epic manifests, registry) and hidden game data
    analyzer.py    deep drive analysis: size tree, largest/untouched files, file types, hidden app data
    insights.py    hidden system space and the safe action for each
    snapshots.py   growth tracking between scans
    autostart.py   optional start with Windows (HKCU Run)
    sysinfo.py     read-only Windows queries: registry, processes, TCP table, signatures
    watchdog.py    sensors, network, autoruns, monitoring tools, extensions, tampering
    privacy.py     activity traces, clear-with-backup, data-sharing switches
    safety.py      pre-flight checks and protected-path rules
    jobs.py        move / restore / repair / clean / batch, with rollback
    robocopy.py    robocopy runner with per-file progress
    links.py       junction & symlink helpers
    fsutil.py      sizes, manifests (verification), link-safe deletion
    verify.py      link health and repair suggestions
    history.py     JSONL operation log
    winapi.py      ctypes: drives, processes, elevation
  ui/              PySide6 interface: pages, dialogs, treemap, theme tokens, widgets, SVG icons, workers
  data/            catalog.json, catalog.schema.json, icon
tests/             round-trip tests on throw-away folders
scripts/           build.ps1, run.ps1, make_icon.py
```

## Roadmap

Planned features, from duplicate finding to live camera/mic alerts and a secrets scanner, are listed in
[ROADMAP.md](ROADMAP.md).

## Contributing

New catalog entries are the easiest and most useful contribution. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Limitations

- Junctions need an NTFS (or ReFS) source volume and a local target drive. Network targets use symbolic links,
  which need admin rights or Developer Mode.
- Some programs resolve the link and remember the new path. That is harmless, but undoing the move then needs that
  program's own settings changed back.
- Docker Desktop and WSL have their own built-in "move" features, which are preferred. The catalog says so.
- Watchdog is a second opinion, not an antivirus: it reads what Windows records and points at what is unusual.
  Some sources (last-run times, WMI subscriptions) are only readable as administrator.
- If the target drive is missing (for example an unplugged USB disk), programs see an error until it is back.

## License

[MIT](LICENSE). Icons from [Lucide](https://lucide.dev) (ISC); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
