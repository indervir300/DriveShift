# DriveShift roadmap

DriveShift helps people understand what is filling their Windows drives, recover space safely, and see what apps are doing on their PC.

## Already shipped

- Folder discovery, verified moves with junctions, move rollback and restore, link repair, and operation history.
- A built-in catalog of developer and app caches, plus support for local `catalog.d` entries.
- Space map with largest files, untouched folders, file types, hidden system space, folder growth snapshots, and low-space alerts.
- Games across common launchers, with detected saves, shader caches, Workshop content, orphaned save folders, local artwork, and search.
- Watchdog with recorded sensor activity, live network connections, startup items, browser extensions, app icons, and search.
- Privacy trace cleanup with backups and reversible privacy switches.
- **What filled my drive?** Overview compares two saved scans, ranks folders by bytes added, and links to Folders or Space map.
- **Exact duplicate finder.** Choose folders to scan, review content matches, and send selected extra copies to the Recycle Bin. Existing hard links count as one file. Dependency folders and recognized project output are excluded.
- **Folder budgets.** Set limits in Tools, check the largest contributors, and receive threshold-crossing alerts while the tray is enabled.
- **Project-aware cleanup.** Preview exact rebuildable folders for Unreal, Unity, Node, Python, Rust, .NET, Android, and Flutter projects. Confirm each cleanup through the existing review dialog.
- **Game storage tracking.** Compare an install with its previous saved baseline, inspect recognized mod and Steam update folders, and see launcher-specific move guidance.
- **Watchdog snapshots and alerts.** Compare two recorded scans, see new startup items and browser extensions, and opt in to tray notifications about those changes and recorded camera or microphone use.
- **Explain my PC and Program Passport.** Review changes on Overview and inspect recorded information about an observed app in Watchdog.
- **Privacy profiles and local secret checks.** Preview Balanced or Strict changes, restore saved values, and scan chosen folders for likely secret types without exposing values.
- **System and developer tools.** PATH doctor, Windows health checks, redacted local report export, and JSON output for game scans, space analysis, and health checks.
- **Release and app quality.** Windows CI, GUI smoke checks, accessible controls, copyable diagnostics, a release signing script, and a manual GitHub update check that verifies the running build's signer.
- **Inspect.** Review likely app leftovers and see how a project uses disk space by category. DriveShift saves a local Windows app inventory at launch, checks it every ten minutes while running, and looks for remaining folders or startup entries when an app registration disappears or a previously present install folder goes missing. The first check establishes the baseline. Search by name for apps removed before that baseline.
- **Safe Share.** Review metadata in supported photos and Office files, then export verified copies as a ZIP with optional filename anonymization. Office files with review flags stay out of the export.

## Release activation

Publishing and an end-to-end signed update depend on a public GitHub release and a trusted code-signing certificate. Attach the signed `DriveShift.exe` to the stable version tag matching the executable. The desktop update check stages verified updates for manual installation.

## Deferred for research

These ideas need a prototype or clearer platform support before they enter the build order.

| Area | Ideas to revisit |
| --- | --- |
| Storage | Fast NTFS metadata scanning, alternate data streams, physical size accounting for sparse or compressed files, NTFS compression advice, shadow-copy reporting, and vendor-specific VM and WSL disk compaction. |
| Storage intelligence | Growth forecasts, similar-media suggestions, an SSD migration wizard, recoverable move rules, and per-app relocation adapters. |
| Watchdog | Selected-folder activity monitoring, per-app traffic trends, more uninstall evidence sources, deeper firewall and browser audits, Firefox support, drivers, Windows event logs, and sensor history. |
| Privacy | More source-specific traces, broader Safe Share format support, and supported permission summaries. |
| Games | Crash history and deeper mod, shader-cache, and launcher data. |
| App and automation | Installer, command palette, translations, native notifications, local search, weekly digest, rules import/export, and opt-in LAN or local API features. |

## Out of scope

- Versioned game-save backups.
- Cloud Storage, Folder Compare, and Repair Handoff.
- Recoverable cache cleanup, scheduled cleanup, and VirusTotal integration.
- Automatic permanent deletion, automatic hard-link replacement, and background actions that move or clean system and program folders without review.
- Raw changes to protected Windows app folders, servicing stores, or launcher manifests to force a game move.
- One-click SSD wiping, irreversible Windows Update cleanup, and blanket “undo everything” guarantees.
- Claims to reconstruct every old uninstall, name the process behind a past file change from the NTFS journal alone, detect every screen capture or keyboard hook, or prove data theft from upload volume.
- Global clipboard or keystroke surveillance, secret collection, and automatic uploads of files, credentials, or diagnostics.
- Guarantees that signing removes SmartScreen warnings or that a drive scan finishes in a fixed time.

## Delivery rules

- Read first and make changes only after a user-requested action or opt-in rule. Preview destructive actions and describe the available recovery path.
- Show which findings come from Windows records, which are estimates, and when permissions or missing history limit coverage.
- Keep diagnostics and scan data local by default. Request elevation for the specific operation that needs it.
- Run long jobs in background workers owned by `AppState` so progress survives theme changes. Use throwaway files and registry keys for tests.
- Rebuild and verify `dist/DriveShift.exe` after each completed code change.
