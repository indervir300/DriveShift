"""Command-line interface. Run ``driveshift --help``.

Without a sub-command the GUI starts. The hidden ``--job FILE`` option is
used by the GUI to run one operation in an elevated helper process.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from . import __version__


def _ensure_console() -> None:
    """The packaged app is a windowed program; for CLI commands write to the
    console it was started from (or to a log file when there is none)."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    stream = None
    if sys.platform == "win32":
        import ctypes

        if ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            try:
                stream = open("CONOUT$", "w", encoding="utf-8", errors="replace")
                stream.write("\n")
            except OSError:
                stream = None
    if stream is None:
        from .core.appdata import data_dir

        stream = open(os.path.join(data_dir(), "cli-output.log"), "a", encoding="utf-8")
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream


def _cmd_scan(args) -> int:
    from .core import scanner
    from .core.catalog import load_catalog
    from .core.fsutil import human_size
    from .core.winapi import list_drives

    drives = list_drives()
    items = scanner.discover(load_catalog())
    scanner.measure(items)
    items.sort(key=lambda i: i.size, reverse=True)
    if args.json:
        import json

        payload = {
            "drives": [{"letter": d.letter, "label": d.label, "filesystem": d.filesystem,
                        "free_bytes": d.free, "total_bytes": d.total} for d in drives],
            "items": [{"name": it.name, "path": it.path, "status": it.status, "bytes": it.size,
                       "files": it.files, "category": it.category, "link_target": it.link_target}
                      for it in items],
            "on_system_bytes": sum(i.size for i in items if i.status == scanner.ON_SYSTEM),
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    for d in drives:
        print(f"{d.letter} {d.label or '':<14} {d.filesystem:<6} {human_size(d.free):>10} free of {human_size(d.total)}")
    print()
    for it in items:
        extra = f" -> {it.link_target}" if it.link_target else ""
        print(f"{human_size(it.size):>10}  {it.status:<10} {it.name:<36} {it.path}{extra}")
    print(f"\nOn system drive: {human_size(sum(i.size for i in items if i.status == scanner.ON_SYSTEM))}")
    return 0


def _settings():
    from .core.appdata import Settings

    return Settings.load()


def _cmd_move(args) -> int:
    from .core import jobs

    root = args.to or _settings().target_root
    if not root:
        print("No target given (--to D:\\DriveShift) and no default target drive found.")
        return 2
    source = os.path.abspath(args.source)
    target = args.target or jobs.default_target_for(source, root)
    threads = max(1, min(128, args.threads))
    spec = {"kind": "move", "source": source, "target": target, "processes": args.process or [],
            "threads": threads}
    print(f"Moving {source} -> {target}")
    result = jobs.run_job(spec, jobs.Reporter())
    print(result["message"])
    return 0 if result["status"] in ("ok", "partial") else 1


def _cmd_restore(args) -> int:
    from .core import history, jobs, links

    source = os.path.abspath(args.source)
    target = links.link_target(source)
    if not target:
        rec = [h for h in history.active_moves() if os.path.normcase(h.source) == os.path.normcase(source)]
        target = rec[-1].target if rec else None
    if not target:
        print("This path is not a link and no relocation is recorded for it.")
        return 2
    result = jobs.run_job({"kind": "restore", "source": source, "target": target,
                           "processes": args.process or []}, jobs.Reporter())
    print(result["message"])
    return 0 if result["status"] in ("ok", "partial") else 1


def _cmd_verify(args) -> int:
    from .core import verify

    bad = 0
    for st in verify.verify_all():
        flag = "OK " if st.state == verify.HEALTHY else "!! "
        bad += st.state != verify.HEALTHY
        print(f"{flag}{st.source} -> {st.target}: {st.description}")
    return 1 if bad else 0


def _cmd_history(args) -> int:
    from .core import history
    from .core.fsutil import human_size

    limit = max(1, args.limit)
    for h in history.load()[-limit:]:
        print(f"{h.when}  {h.op:<8} {h.status:<10} {human_size(h.bytes):>10}  {h.source}  {h.message}")
    return 0


def _cmd_secrets(args) -> int:
    from .core import privacy_tools

    try:
        hits, scanned = privacy_tools.secret_check(args.path)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        import json

        print(json.dumps({"scanned_files": scanned,
                          "findings": [{"path": p, "kind": k} for p, k in hits]}, ensure_ascii=False))
        return 1 if hits else 0
    print(f"Scanned {scanned:,} file(s); {len(hits):,} likely secret pattern(s) found.")
    for path, kind in hits:
        print(f"  {kind:<30} {path}")
    return 1 if hits else 0


def _cmd_clean(args) -> int:
    from .core import jobs, safety
    from .core.fsutil import folder_size, human_size

    source = os.path.abspath(args.source)
    pre = safety.preflight_clean(source, args.process or [])
    if pre.blocked:
        print("Safety checks failed: " + "; ".join(c.title for c in pre.checks if c.level == safety.BLOCK),
              file=sys.stderr)
        return 1
    size = folder_size(source)
    if not args.yes:
        print(f"Would clean {human_size(size.bytes)} ({size.files:,} files) inside {source}.")
        print("Re-run with --yes to delete its contents (the folder itself is kept).")
        return 0
    result = jobs.run_job({"kind": "clean", "source": source, "processes": args.process or []}, jobs.Reporter())
    print(result["message"])
    return 0 if result["status"] in ("ok", "partial") else 1


def _cmd_games(args) -> int:
    from .core import games
    from .core.fsutil import human_size

    res = games.discover()
    games.measure(res)
    if args.json:
        import json
        from dataclasses import asdict

        print(json.dumps(asdict(res), ensure_ascii=False))
        return 0
    print("Launchers: " + (", ".join(res.launchers) or "none"))
    for g in sorted(res.games, key=lambda g: g.size, reverse=True):
        print(f"{human_size(g.size):>10}  {g.launcher:<16} {g.name}  [{g.install_path}]")
        for d in g.data:
            if d.size:
                print(f"{'':>12}{d.label:<14} {human_size(d.size):>10}  {d.path}")
    for o in res.orphans:
        print(f"{human_size(o.size):>10}  (not installed)  {o.note}  [{o.path}]")
    return 0


def _cmd_analyze(args) -> int:
    from .core import analyzer
    from .core.fsutil import human_size

    a = analyzer.analyze(args.path)
    if args.json:
        import json

        print(json.dumps({"path": a.root.path, "bytes": a.root.size, "files": a.scanned_files,
                          "seconds": a.seconds, "skipped": a.skipped,
                          "largest_entries": [{"path": n.path, "bytes": n.size} for n in a.root.children[:args.top]],
                          "largest_files": [{"path": f.path, "bytes": f.size} for f in a.files[:args.top]],
                          "untouched": [{"path": n.path, "bytes": n.size} for n in a.cold[:args.top]]},
                         ensure_ascii=False))
        return 0
    print(f"{human_size(a.root.size)} in {a.scanned_files:,} files ({a.seconds:.0f} s, {a.skipped} folders skipped)")
    print("\nLargest folders:")
    for c in a.root.children[:args.top]:
        print(f"  {human_size(c.size):>10}  {c.path}")
    print("\nLargest files:")
    for f in a.files[:args.top]:
        print(f"  {human_size(f.size):>10}  {f.path}")
    print(f"\nUntouched for {analyzer.COLD_DAYS}+ days:")
    for n in a.cold[:args.top]:
        print(f"  {human_size(n.size):>10}  {n.path}")
    return 0


def _cmd_doctor(args) -> int:
    from .core import health
    from .core.fsutil import human_size

    data = health.read_health()
    if args.json:
        print(health.report_json(health.redacted_report(data)), end="")
    else:
        memory = data["memory"]
        print(f"Memory commit: {human_size(memory['used'])} of {human_size(memory['limit'])}" if memory else
              "Memory commit: unavailable")
        for kind in ("missing", "duplicates", "relative"):
            print(f"PATH {kind}: {len(data['path'][kind])}")
        print(f"Physical drives reported: {len(data['disks'])}")
    return 0


def _cmd_insights(args) -> int:
    from .core import insights
    from .core.fsutil import human_size

    for i in insights.collect():
        size = human_size(i.size) if i.size is not None else ("admin only" if i.unreadable else "-")
        print(f"{size:>12}  {i.title}")
    return 0


def _cmd_watchdog(args) -> int:
    from .core import watchdog as w

    r = w.full_report(lambda s: print("  " + s + "...", file=sys.stderr))
    mark = {w.DANGER: "!!", w.WARN: " !", w.INFO: " i", w.OK: "  "}
    print("\nCamera / microphone / location / screen (most recent first):")
    for s in r.sensors:
        for u in s.uses[:3]:
            when = "IN USE NOW" if u.in_use else time.strftime("%Y-%m-%d %H:%M", time.localtime(u.last_start))
            print(f"  {s.label:28} {when:16} {u.app}")
    print("\nPrograms online:")
    for n in r.network:
        if n.remotes or n.level != w.OK:
            print(f"{mark[n.level]} {n.name:28} {len(n.remotes):3} conn  ports {n.exposed_ports or '-'}")
    groups = [("Starts automatically", [a for a in r.autoruns if a.level in (w.WARN, w.DANGER)]),
              ("Remote access / monitoring", r.tools), ("Browser extensions", [e for e in r.extensions
                                                                                if e.enabled and e.level != w.OK])]
    for title, items in groups:
        print(f"\n{title}:" + ("" if items else " nothing to review"))
        for it in items:
            print(f"{mark[it.level]} {it.name}")
            for _l, why in getattr(it, "reasons", []):
                print(f"      {why}")
    print("\nProtection:")
    for c in r.checks:
        print(f"{mark[c.level]} {c.title}: {c.detail}")
    return 0


def _cmd_privacy(args) -> int:
    from .core import privacy
    from .core.fsutil import human_size

    for t in privacy.traces():
        size = f"  {human_size(t.size)}" if t.size else ""
        print(f"{t.count:>8,}{size:>11}  {t.title}")
    print("\nData sharing:")
    for s in privacy.settings():
        print(f"  {s.state:8} {s.title}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(prog="driveshift", description="Move heavy folders off your system drive "
                                     "and leave a junction behind.")
    parser.add_argument("--version", action="version", version=f"DriveShift {__version__}")
    parser.add_argument("--job", help=argparse.SUPPRESS)
    parser.add_argument("--tray", action="store_true", help="start minimized to the notification area")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="start the graphical app (default)")
    p = sub.add_parser("scan", help="list known heavy folders and their sizes")
    p.add_argument("--json", action="store_true", help="write scan data as JSON")
    p = sub.add_parser("move", help="move a folder and link it")
    p.add_argument("source")
    p.add_argument("--to", help="target root folder, e.g. D:\\DriveShift")
    p.add_argument("--target", help="exact target folder (default: mirrored path under --to)")
    p.add_argument("--process", action="append", help="process name that must not be running (repeatable)")
    p.add_argument("--threads", type=int, default=8)
    p = sub.add_parser("restore", help="move a relocated folder back and remove the link")
    p.add_argument("source")
    p.add_argument("--process", action="append")
    p = sub.add_parser("clean", help="empty the contents of a cache folder (safe checks apply)")
    p.add_argument("source")
    p.add_argument("--process", action="append", help="process name that must not be running (repeatable)")
    p.add_argument("--yes", action="store_true", help="confirm deletion (default is dry-run preview)")
    sub.add_parser("verify", help="check all relocations")
    p = sub.add_parser("history", help="show the operation log")
    p.add_argument("--limit", type=int, default=50)
    p = sub.add_parser("secrets", help="scan a folder for likely secret patterns without showing values")
    p.add_argument("path")
    p.add_argument("--json", action="store_true", help="write findings as JSON")
    p = sub.add_parser("games", help="list installed games and their hidden data")
    p.add_argument("--json", action="store_true", help="write scan data as JSON")
    p = sub.add_parser("analyze", help="deep space analysis of a drive or folder")
    p.add_argument("path", nargs="?", default=os.environ.get("SystemDrive", "C:") + "\\")
    p.add_argument("--top", type=int, default=15)
    p.add_argument("--json", action="store_true", help="write scan data as JSON")
    p = sub.add_parser("doctor", help="run read-only Windows health and PATH checks")
    p.add_argument("--json", action="store_true", help="write a redacted health report as JSON")
    sub.add_parser("insights", help="show hidden system space")
    sub.add_parser("watchdog", help="what uses the camera/mic, goes online or starts by itself")
    sub.add_parser("privacy", help="activity traces Windows keeps and data-sharing switches")
    args = parser.parse_args(argv)

    if args.job:
        from .core.jobs import run_job_file

        return run_job_file(args.job)
    handlers = {"scan": _cmd_scan, "move": _cmd_move, "restore": _cmd_restore, "clean": _cmd_clean,
                "verify": _cmd_verify, "history": _cmd_history,
                "secrets": _cmd_secrets, "games": _cmd_games, "analyze": _cmd_analyze,
                "insights": _cmd_insights, "watchdog": _cmd_watchdog, "privacy": _cmd_privacy, "doctor": _cmd_doctor}
    if args.cmd in handlers:
        _ensure_console()
        return handlers[args.cmd](args)
    from .ui.app import run_gui

    return run_gui(tray=args.tray)
