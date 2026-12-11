# DriveShift roadmap

Everything DriveShift could do next. The focus is on what Windows hides from normal users, and often from
developers too: data that Windows records but never shows, space it never reports, and programs that run without
asking.

**Ground rules that every feature keeps**

- Read first, change only on request. Every change is reversible: a backup, a restore point or an undo entry in
  History.
- Links over deletion. Recycle Bin or a backup folder over permanent delete.
- Plain words. Each finding says *why* it was flagged. DriveShift points at what is unusual and never claims "malware".
- Nothing leaves the PC unless the user clicks for it (for example a VirusTotal hash lookup).
- Runs as a normal user. Elevation is per action, and the action says why it needs it.

Status: ✅ done · ★ next (highest value) · ○ later

---

## 0. Done so far

| Area | What exists |
|---|---|
| ✅ Move and link | robocopy move with file-by-file verify, a junction left behind, rollback, undo, verify/repair, history |
| ✅ Catalog | 50+ known space hogs (Unreal Zen/DDC, npm, Gradle, pip, Docker, ...), data-driven JSON |
| ✅ Games | Steam, Epic, GOG, Ubisoft, Xbox and registry games; hidden saves, shader caches, crash dumps; orphaned saves |
| ✅ Space map | Treemap, largest files, untouched folders, file types, hidden heavy AppData |
| ✅ Hidden system space | Recycle Bin, hiberfil, page file, Windows.old, WER, dumps, Delivery Optimization, WinSxS, driver store, installer caches, restore points |
| ✅ Growth tracking | Snapshots, "grew since last week", free-space trend, tray low-space warning |
| ✅ Watchdog | Camera/mic/location/screen-capture log, programs online, exposed ports, autoruns plus heuristics, remote-access and monitoring tools, browser extensions, hosts/proxy/RDP/Defender |
| ✅ Privacy | UserAssist, BAM, Timeline, recent files, jump lists, MRUs, ShellBags, thumbnails, Office, notifications, browser history, Recall; clear with backup; data-sharing switches |

---

## 1. Storage: the space nobody sees

- ★ **Duplicate finder.** Group files by size, then a 64 KB partial hash, then a full BLAKE2 hash. Actions:
  replace copies with hard links (zero bytes lost), or send extras to the Recycle Bin. Skips system and program
  folders by default.
- ★ **"What filled my drive?"** A timeline of new and grown files since yesterday or last week, from snapshots and
  the NTFS USN change journal (`FSCTL_QUERY_USN_JOURNAL`). Shows exactly which program wrote 20 GB overnight.
- ★ **NTFS compression advisor.** `compact /EXE:LZX` for rarely used program folders, and CompactOS for Windows
  itself. Typically 30–50 % back with no move. Reversible with `compact /U`.
- ★ **Scheduled rules.** For example "when the npm cache passes 5 GB, move it to D: on Sunday" or "empty the
  shader caches monthly". Runs from the tray, logged in History.
- ○ **Direct MFT scan.** Read the `$MFT` (admin) for a WizTree-speed full-drive scan of 1M files in about 3 s,
  instead of walking folders.
- ○ **Alternate Data Streams.** Find hidden NTFS streams, which are invisible in Explorer: `Zone.Identifier`,
  bloated `:$DATA` streams, and data hidden by malware.
- ○ **Sparse and compressed files.** Show *size on disk* against *size*. Spot sparse VM disks and inflated sparse
  files.
- ○ **Hard-link awareness.** Count WinSxS-style hard links once. Explain why Explorer double-counts them.
- ○ **Volume Shadow Copies.** List restore points and shadow copies with their real sizes, and the
  `vssadmin resize shadowstorage` cap.
- ○ **System Volume Information breakdown** (admin): what is inside the folder that Windows hides.
- ○ **Developer caches, deeper:**
  - NuGet, Cargo, Go mod, Maven `.m2`, Gradle wrapper dists
  - Android SDK images and AVDs
  - Xcode-like simulator caches on Windows (Android emulators)
  - JetBrains caches and logs (`%LOCALAPPDATA%\JetBrains\*\caches`)
  - VS Code extensions and workspaceStorage
  - Visual Studio `.vs` folders and ComponentModelCache
  - Unreal `Intermediate`/`Saved`/`DerivedDataCache` per project
  - Unity `Library` folders
  - Conda pkgs, Hugging Face models, Ollama and LM Studio models, pip wheels, Playwright browsers, Electron
    caches
- ○ **Stale project detector.** `node_modules`, `target/`, `build/`, `.venv` and `bin/obj` folders in projects not
  touched for 90 days. One click deletes the regenerable folders and keeps the source.
- ○ **Docker/WSL deep view.** Size of each WSL distro's `ext4.vhdx`, one-click compact (`Optimize-VHD` /
  `diskpart compact vdisk`), dangling Docker images and volumes.
- ○ **VM disk compaction.** Hyper-V, VirtualBox and VMware disks that grew and never shrank.
- ○ **Cloud placeholders.** OneDrive, Google Drive and Dropbox files that are "always keep on this device" and
  could be made online-only.
- ○ **Email stores.** Outlook `.ost`/`.pst` sizes, Thunderbird profiles.
- ○ **Messenger media.** WhatsApp Desktop, Telegram, Discord, Teams and Slack caches and downloaded media.
- ○ **Font cache, icon cache, Windows Search index rebuild,** with sizes and safe reset.
- ○ **Language packs, Features on Demand and optional features.** List installed ones with sizes and remove
  unused ones (DISM).
- ○ **Old drivers in the driver store.** List versions per device and remove superseded ones
  (`pnputil /delete-driver`). Never the one in use.
- ○ **Windows Update leftovers.** `SoftwareDistribution\Download`, superseded components (`DISM /ResetBase`, with
  a clear warning that updates can no longer be uninstalled afterwards).

## 2. Games

- ★ **Save-game backups.** Zip every detected save folder to another drive on a schedule. Keep N versions and
  restore per game. Covers saves that cloud sync misses (LocalLow, Saved Games, Documents\My Games).
- ★ **Move a game properly.** Use Steam's own library move, fix Epic manifests, and handle Xbox `WindowsApps`
  through the app's own move. Use a junction only when the launcher has no native move.
- ○ **Game size over time.** Patch growth per game, leftover update staging folders (Steam `downloading`,
  `temp`).
- ○ **Uninstalled-game leftovers.** Saves, configs, mods, crash dumps and anti-cheat drivers left behind
  (EasyAntiCheat, BattlEye, Vanguard, FACEIT).
- ○ **Anti-cheat drivers.** List kernel-level anti-cheat drivers, whether they run at boot (Vanguard) and which
  game installed them.
- ○ **Mod folders.** Nexus, Vortex, MO2 and Thunderstore staging folders, which are often enormous.
- ○ **Shader caches per GPU vendor.** Reset after a driver update (NVIDIA DXCache/GLCache, AMD, Intel,
  `D3DSCache`), per game where possible.
- ○ **Launcher overhead.** Which launchers run at startup and keep services running (Epic, EA, Ubisoft, Battle.net,
  Rockstar), with their RAM use.
- ○ **Steam deep data.** Workshop content per game, `shadercache`, `depotcache`, `htmlcache`, unused Proton/runtime
  folders.

## 3. Watchdog: what runs, watches and talks

- ★ **Live alerts.** A tray notification when:
  - an app starts using the camera, microphone or screen capture (ConsentStore polling or a registry change
    notification);
  - a new startup entry, scheduled task, service or browser extension appears;
  - a program starts listening on a network port.
- ★ **Install diff ("what did this installer add?").** Snapshot autoruns, services, drivers, tasks, extensions,
  firewall rules, file associations and PATH before an install, then show exactly what changed afterwards, with
  undo where possible.
- ★ **VirusTotal hash lookup.** One click per file sends the SHA-256 only, never the file, after the user
  confirms.
- ○ **Data per app.** Windows records bytes sent and received per program in SRUM
  (`C:\Windows\System32\sru\SRUDB.dat`, ESE database, admin). Show "which app used 30 GB of upload this month".
- ○ **SRUM energy and CPU history.** Which apps ran in the background for hours, and their battery use.
- ○ **Who is each connection to.** Reverse DNS plus an offline IP-to-country/ASN table: "Chrome → Google, US",
  "unknown.exe → hosting provider in X". No live lookups by default.
- ○ **DNS cache view.** Domains this PC resolved recently (`DnsGetCacheDataTable`). Reveals tracker and telemetry
  domains.
- ○ **Firewall audit.** Inbound allow rules added by programs (often wide open), rules for programs that no longer
  exist, and disabled profiles.
- ○ **Kernel drivers.** Unsigned, old or known-vulnerable drivers (Microsoft's vulnerable-driver blocklist and the
  LOLDrivers list as offline data). Shows whether HVCI/Memory Integrity is on.
- ○ **Services deep check.** Services running from user-writable folders, unquoted service paths with spaces
  (a classic privilege-escalation risk), and services whose binary permissions let users replace them.
- ○ **More autostart locations,** as in Autoruns:
  - Explorer shell extensions, context-menu handlers, Browser Helper Objects
  - Print monitors, LSA packages, Winsock providers
  - Office add-ins, COM hijacks in HKCU\Classes\CLSID
  - Active Setup, `ShellServiceObjectDelayLoad`
  - Logon scripts, Group Policy scripts
  - Boot Execute (`BootExecute`), KnownDLLs, AppCertDLLs, screen saver path
  - Netsh helper DLLs, Time providers, Terminal Server startup programs
- ○ **Hidden and orphaned tasks.** Tasks hidden from Task Scheduler (missing security descriptor, `SD` value
  removed): a known stealth technique.
- ○ **Process tree view.** Parent and child processes with signatures, command lines and loaded unsigned DLLs.
  Spot `winword.exe → powershell.exe`.
- ○ **Process integrity.** Processes running from Temp or Downloads, processes whose image no longer exists on
  disk, and processes named like system files but in the wrong folder (`svchost.exe` outside System32).
- ○ **Clipboard watchers.** Programs registered as clipboard format listeners (`GetClipboardFormatViewer`,
  enumerating windows).
- ○ **Keyboard hooks.** Detect global low-level keyboard hooks where possible (heuristic via loaded hook DLLs).
- ○ **Accessibility and UI-automation abuse.** Apps registered as assistive technology that can read every window.
- ○ **Certificate store audit.** Root certificates that are not Microsoft-trusted, which antivirus and adware add
  to intercept HTTPS.
- ○ **Browser policy hijacks.** Forced extensions and homepage or search policies under
  `HKLM\SOFTWARE\Policies\Google\Chrome`, Edge and Brave. These show "Managed by your organization" on a home PC.
- ○ **Browser deep check.** Search engine and homepage changes, notification permissions granted to spammy sites,
  saved-password count per browser (count only).
- ○ **Firefox support.** Extensions, policies, `user.js` overrides.
- ○ **Remote access, deeper.** Open RDP/VNC ports, Windows OpenSSH server status, `authorized_keys` files, WinRM
  listeners, shared folders (SMB shares, including admin shares), Wake-on-LAN.
- ○ **Account audit.** Local accounts (hidden accounts, accounts with no password, an enabled Administrator,
  recently created ones), recent sign-ins from the Security log (admin).
- ○ **USB history.** Every USB storage device ever connected, with first and last connection times (USBSTOR,
  `setupapi.dev.log`).
- ○ **Wi-Fi history.** Saved Wi-Fi profiles. Show networks only; passwords stay hidden.
- ○ **Event log highlights.** Unexpected shutdowns, failed sign-ins, new services installed (7045), audit log
  cleared (1102), Defender detections.
- ○ **Exploit protection status.** Secure Boot, TPM, BitLocker, HVCI, Credential Guard, SmartScreen, UAC level,
  and LSA protection, with one explainer each.

## 4. Privacy: the traces nobody sees

- ★ **Privacy profiles.** "Balanced" and "Strict" presets that apply many switches at once, always after a full
  backup of every value they change, with a one-click restore.
- ★ **Scheduled trace cleaning.** For example weekly: recent files, jump lists, Run box, Explorer searches.
  Backups are kept for N days, then deleted.
- ○ **More traces:**
  - Prefetch (`C:\Windows\Prefetch`, admin): every program run with its last 8 run times
  - Amcache.hve and Shimcache (AppCompatCache): programs that ever existed on the PC
  - SRUM (see Watchdog)
  - Windows Search history and the indexed-content database
  - `IconCache`
  - Explorer "Quick access" pinned and frequent folders
  - `RecentApps`
  - Taskbar feature-usage counters (`FeatureUsage\AppSwitched`, `ShowJumpView`)
  - Cortana/Search `ConnectedSearch` history
  - Windows Error Reporting archives, which contain program names and sometimes memory dumps with personal data
  - Paint, WordPad and Notepad (tabs state!) recent files
  - Media Player recent files, Photos app history
  - Snipping Tool autosaves (`%LOCALAPPDATA%\Packages\Microsoft.ScreenSketch_*\TempState`)
  - Clipboard history database
  - Print spooler leftovers (`C:\Windows\System32\spool\PRINTERS`, copies of printed documents)
  - Temporary Internet Files of WebView2 apps (every Electron/WebView2 app has its own browser cache)
  - `%TEMP%` files left by installers, sometimes holding license keys and logs
  - PowerShell `ConsoleHost_history.txt`: every command ever typed, sometimes with passwords
  - Bash/WSL `.bash_history`, `.python_history`, `.node_repl_history`
  - Git credential helpers, `.npmrc` and `.pypirc` tokens, `.aws`/`.azure`/`.kube`/`.docker/config.json` (flag files
    holding plaintext secrets; never show the secret itself)
  - SSH keys without a passphrase (a flag only)
  - `.env` files in project folders containing keys (a flag only, path only)
- ○ **Secrets scanner for developers.** Find API keys, tokens and passwords sitting in plaintext in shell history,
  config files and project folders (entropy plus known patterns such as AWS, GitHub, Stripe and OpenAI).
  Shows the path and secret type only, never the value. Offers to move the secret into the Windows Credential
  Manager.
- ○ **Telemetry overview.** Microsoft and third-party telemetry services, scheduled tasks (CEIP, Compatibility
  Appraiser, NVIDIA/Adobe/Office telemetry tasks) and endpoints. Reversible off switches; never hosts-file hacks
  by default.
- ○ **App permissions overview.** Every Store app and every desktop app with camera, mic, location, contacts,
  calendar, call-history, email, documents or pictures access, in one table.
- ○ **Metadata scrubber.** Remove EXIF/GPS data from photos and author or company fields from Office and PDF files
  before sharing (drag and drop, copies only).
- ○ **Secure delete (explicit).** Overwrite free space or single files for SSD-aware wiping (TRIM explanation;
  `cipher /w`). Never a default action.
- ○ **"What does Microsoft know".** Links to the Microsoft privacy dashboard and the Diagnostic Data Viewer, with
  an explainer.

## 5. System and performance

- ○ **Startup impact.** Boot and sign-in time per startup item from `Microsoft-Windows-Diagnostics-Performance`
  events (100/101/200).
- ○ **Debloat (opt-in).** Preinstalled Store apps with size and description, removed per user with reinstall
  links. Never removes the Store, frameworks or system apps.
- ○ **Background apps.** Apps allowed to run in the background, plus a RAM/CPU snapshot.
- ○ **Memory pressure.** Commit charge against the commit limit, page-file advice (DriveShift could have
  explained this PC's Unreal crashes), top memory users, and standby-list size.
- ○ **Drive health.** SMART and NVMe health logs (temperature, percentage used, media errors, unsafe shutdowns),
  TRIM status, alignment, and warnings before failure.
- ○ **Battery health** (laptops): design versus full-charge capacity (`powercfg /batteryreport`).
- ○ **Windows Update helper.** Pause, explain pending updates, show failed updates with their error codes in
  plain words.
- ○ **Reliability history.** App crashes and Windows errors over time (`Win32_ReliabilityRecords`).
- ○ **Environment variables and PATH doctor.** Duplicate, dead and over-long PATH entries; which `python`/`node`
  wins on the PATH.
- ○ **File association audit.** Associations hijacked by adware and changed default browser or PDF handlers.
- ○ **Context menu cleanup.** Slow or dead Explorer context-menu handlers, disabled reversibly.

## 6. Developer power tools

- ○ **Full CLI parity.** Every page available as a command, with `--json` output for scripts and CI.
- ○ **Portable rules file.** Export and import move rules and privacy profiles to set up a new PC in one command.
- ○ **Plugin catalog entries.** `catalog.d` entries contributed by the community, with a test command
  (`driveshift catalog check`).
- ○ **Scripting hooks.** Run a script before and after a move (stop a service, restart it).
- ○ **Report export.** A full health report (space, games, security, privacy) as HTML or PDF, to share with a
  helper or for support.
- ○ **Local REST/JSON-RPC** (localhost only, off by default) for automation.

## 7. App quality

- ★ **Signed releases and auto-update.** A code-signing certificate so SmartScreen stops warning; update checks
  against GitHub Releases with a signature check.
- ○ **Installer.** Inno Setup or MSIX alongside the portable exe; an uninstaller that keeps or removes settings and
  backups.
- ○ **Command palette.** Ctrl+K to jump to any page, folder, game or setting.
- ○ **Accessibility.** Full keyboard navigation, screen-reader names, high-contrast theme, a font scale setting.
- ○ **Translations.** Qt Linguist with English, Hindi and Punjabi first.
- ○ **Crash reporter.** Local log plus a "copy diagnostics" button (no automatic upload).
- ○ **Tests.** A GUI smoke test in CI (`pytest-qt`), a Windows runner on GitHub Actions, catalog schema
  validation.
- ○ **Performance.** Lazy page creation, a shared background job queue, cancellable everything.
- ○ **Notifications.** Native Windows toasts (WinRT) instead of tray balloons.

---

## Technical notes for picking this up

- Read-only Windows helpers live in `core/sysinfo.py`:
  - `reg_values`, `reg_subkeys`, `reg_get`
  - `processes`, `tcp_connections`
  - `file_facts`: signatures via a batched PowerShell `-File` script, with JSON output
- Long jobs run in `FuncWorker`s owned by `ui/state.py` (`AppState`), never by pages: pages are rebuilt on theme
  changes. Byte counts in signals must be `"qint64"`.
- New pages go in `ui/pages3.py` (or a new `pages4.py`) and are registered in `ui/main_window.py` `NAV`.
- Tests only touch throwaway keys (`HKCU\Software\DriveShiftTest`) and temp folders. Never real user data.
- Admin-only sources (SRUM, Prefetch, Amcache, Security log, `$MFT`, BAM) should show "Restart as administrator to
  read this" instead of failing silently.
- Build: `python -m PyInstaller --noconfirm --clean DriveShift.spec`. Close any running `dist\DriveShift.exe`
  first (the tray keeps it alive).
