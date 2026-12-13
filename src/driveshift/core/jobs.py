"""The operations DriveShift performs: move + link, restore, repair and clean.

A job is described by a plain dict (``spec``) so it can be handed to an
elevated copy of DriveShift through a JSON file when administrator rights are
needed. Progress goes through a :class:`Reporter`; cancellation is polled
through a callable.

Move algorithm (every step before "link" is fully reversible):

1. Re-run the safety checks.
2. Copy the folder to the target with robocopy (links copied as links).
3. Rename the original to ``<name>.driveshift-old-xxxx`` - this fails if any
   program has a file open, and freezes the source from then on.
4. Run a second robocopy /MIR pass to pick up changes made during the copy.
5. Verify the copy file by file (relative path, size, timestamp).
6. Create the junction (or symlink) at the original path and check it.
7. Only now delete the renamed original.

If anything fails before step 7, the original is renamed back and the copy is
removed, leaving the system exactly as it was.
"""

from __future__ import annotations

import json
import os
import time
import traceback
import uuid
from typing import Callable

from . import history, links, robocopy, safety
from .fsutil import Cancelled, build_manifest, compare_manifests, delete_tree, folder_size, human_size, is_dir_empty
from .winapi import is_admin


class JobFailed(Exception):
    pass


class Reporter:
    """Receives progress from a running job. Subclassed by the GUI and the
    elevated file-based runner; the base class prints (used by the CLI)."""

    def phase(self, text: str) -> None:
        print(f"== {text}")

    def progress(self, done: int, total: int, current: str = "") -> None:
        pass

    def log(self, text: str, level: str = "info") -> None:
        print(f"[{level}] {text}")


CancelFn = Callable[[], bool]


def _never() -> bool:
    return False


def _suffix(kind: str) -> str:
    return f".driveshift-{kind}-{uuid.uuid4().hex[:6]}"


def default_target_for(source: str, target_root: str) -> str:
    """Mirror the original path under the target root, e.g.
    C:\\Users\\me\\AppData\\Local\\npm-cache -> D:\\DriveShift\\C\\Users\\me\\AppData\\Local\\npm-cache.
    Mirroring keeps every relocated folder unique and self-explaining."""
    drive, rest = os.path.splitdrive(os.path.abspath(source))
    letter = drive.rstrip(":").replace("\\", "") or "root"
    return os.path.join(target_root, letter, rest.lstrip("\\/"))


# ---------------------------------------------------------------------- move
def run_move(spec: dict, rep: Reporter, cancel: CancelFn = _never) -> dict:
    source = os.path.normpath(spec["source"])
    target = os.path.normpath(spec["target"])
    merge = bool(spec.get("merge"))
    threads = int(spec.get("threads", 8))
    hist = history.HistoryEntry(op="move", source=source, target=target, entry_id=spec.get("entry_id", ""),
                                elevated=is_admin())

    rep.phase("Measuring folder")
    size = folder_size(source, cancel)
    rep.log(f"{human_size(size.bytes)} in {size.files:,} files")
    hist.bytes, hist.files = size.bytes, size.files

    rep.phase("Safety checks")
    pre = safety.preflight_move(source, target, size.bytes, spec.get("processes"), merge=merge)
    for c in pre.checks:
        rep.log(f"{c.title}{': ' + c.detail if c.detail else ''}", c.level)
    if pre.blocked:
        raise JobFailed("Safety checks failed: " + "; ".join(c.title for c in pre.checks if c.level == safety.BLOCK))
    link_type = spec.get("link_type") or pre.link_type

    keep_target = merge or (os.path.isdir(target) and not is_dir_empty(target))
    old = source + _suffix("old")
    renamed = False
    linked = False
    try:
        rep.phase("Copying")
        os.makedirs(target, exist_ok=True)
        copied = 0

        def on_file(nbytes: int, name: str) -> None:
            nonlocal copied
            copied += nbytes
            rep.progress(min(copied, size.bytes), size.bytes, name)

        code = robocopy.run(source, target, merge_keep_newer=merge, threads=threads,
                            on_file=on_file, on_error=lambda t: rep.log(t, "warn"), cancel=cancel)
        if code >= robocopy.ROBOCOPY_FAILURE:
            raise JobFailed(f"robocopy reported errors (exit code {code}); nothing was changed.")
        rep.progress(size.bytes, size.bytes, "")

        rep.phase("Locking original")
        try:
            os.rename(source, old)
            renamed = True
        except OSError as exc:
            raise JobFailed(f"A program started using the folder during the copy ({exc.strerror}). "
                            "Close it and try again; nothing was changed.") from exc

        rep.phase("Copying changes made during the copy")
        code = robocopy.run(old, target, mirror=not merge, merge_keep_newer=merge, threads=threads,
                            on_error=lambda t: rep.log(t, "warn"), cancel=cancel)
        if code >= robocopy.ROBOCOPY_FAILURE:
            raise JobFailed(f"robocopy second pass failed (exit code {code}).")

        rep.phase("Verifying copy")
        src_m = build_manifest(old, cancel)
        dst_m = build_manifest(target, cancel)
        problems = compare_manifests(src_m, dst_m, exact=not merge,
                                     check_mtime=bool(spec.get("check_mtime", True)) and not merge,
                                     keep_newer=merge)
        if problems:
            for p in problems:
                rep.log(p, "error")
            raise JobFailed(f"Verification found {len(problems)} difference(s); the move was rolled back.")
        rep.log(f"Verified {len(src_m.files):,} files, {len(src_m.links)} links", "ok")

        if cancel():
            raise Cancelled()
        rep.phase("Creating link")
        link_type = links.create_link(source, target, link_type)
        linked = True
        os.listdir(source)  # resolves through the new link
        rep.log(f"{link_type.capitalize()} created: {source} -> {target}", "ok")
        hist.link_type = link_type
    except BaseException as exc:
        rep.phase("Rolling back")
        _rollback_move(source, target, old, renamed, linked, keep_target, rep)
        hist.status = "cancelled" if isinstance(exc, Cancelled) else "failed"
        hist.message = "Cancelled by user" if isinstance(exc, Cancelled) else str(exc)
        history.append(hist, spec.get("history_path"))
        raise

    # Point of no return: the copy is verified and the link works.
    rep.phase("Removing original")
    result = delete_tree(old, on_progress=lambda b, n: rep.progress(b, size.bytes, n))
    if result.failed:
        hist.status = "partial"
        hist.message = (f"Moved and linked, but {len(result.failed)} item(s) of the old copy could not be "
                        f"deleted. Delete {old} manually later.")
        rep.log(hist.message, "warn")
    else:
        hist.message = f"Freed {human_size(size.bytes)} on {os.path.splitdrive(source)[0]}"
    history.append(hist, spec.get("history_path"))
    return {"status": hist.status, "message": hist.message, "bytes": size.bytes, "history_id": hist.id}


def _rollback_move(source: str, target: str, old: str, renamed: bool, linked: bool,
                   keep_target: bool, rep: Reporter) -> None:
    try:
        if linked and links.is_link(source):
            links.remove_link(source)
        if renamed and os.path.isdir(old) and not os.path.lexists(source):
            os.rename(old, source)
            rep.log("Original folder restored", "ok")
        if not keep_target and os.path.isdir(target):
            r = delete_tree(target)
            if r.failed:
                rep.log(f"Could not fully remove the partial copy at {target}", "warn")
            else:
                rep.log("Partial copy removed", "ok")
    except OSError as exc:
        rep.log(f"Rollback problem: {exc}. Original data is at {old if renamed else source}.", "error")


# ------------------------------------------------------------------- restore
def run_restore(spec: dict, rep: Reporter, cancel: CancelFn = _never) -> dict:
    source = os.path.normpath(spec["source"])
    target = os.path.normpath(spec["target"])
    threads = int(spec.get("threads", 8))
    hist = history.HistoryEntry(op="restore", source=source, target=target, undo_of=spec.get("undo_of", ""),
                                entry_id=spec.get("entry_id", ""), elevated=is_admin())

    rep.phase("Measuring folder")
    size = folder_size(target, cancel)
    hist.bytes, hist.files = size.bytes, size.files

    rep.phase("Safety checks")
    pre = safety.preflight_restore(source, target, size.bytes, spec.get("processes"))
    for c in pre.checks:
        rep.log(f"{c.title}{': ' + c.detail if c.detail else ''}", c.level)
    if pre.blocked:
        raise JobFailed("Safety checks failed: " + "; ".join(c.title for c in pre.checks if c.level == safety.BLOCK))

    tmp = source + _suffix("restore")
    old_link_target = links.link_target(source) if links.is_link(source) else None
    old_link_kind = links.link_kind(source) if old_link_target else None
    link_removed = False
    try:
        rep.phase("Copying back")
        copied = 0

        def on_file(nbytes: int, name: str) -> None:
            nonlocal copied
            copied += nbytes
            rep.progress(min(copied, size.bytes), size.bytes, name)

        code = robocopy.run(target, tmp, threads=threads, on_file=on_file,
                            on_error=lambda t: rep.log(t, "warn"), cancel=cancel)
        if code >= robocopy.ROBOCOPY_FAILURE:
            raise JobFailed(f"robocopy reported errors (exit code {code}); nothing was changed.")

        rep.phase("Removing link")
        if old_link_target:
            links.remove_link(source)
            link_removed = True
        elif os.path.isdir(source) and is_dir_empty(source):
            os.rmdir(source)

        rep.phase("Copying changes made during the copy")
        code = robocopy.run(target, tmp, mirror=True, threads=threads,
                            on_error=lambda t: rep.log(t, "warn"), cancel=cancel)
        if code >= robocopy.ROBOCOPY_FAILURE:
            raise JobFailed(f"robocopy second pass failed (exit code {code}).")

        rep.phase("Verifying copy")
        problems = compare_manifests(build_manifest(target, cancel), build_manifest(tmp, cancel),
                                     check_mtime=bool(spec.get("check_mtime", True)))
        if problems:
            for p in problems:
                rep.log(p, "error")
            raise JobFailed(f"Verification found {len(problems)} difference(s); nothing was changed.")
        if cancel():
            raise Cancelled()
        rep.phase("Putting folder back")
        os.rename(tmp, source)
    except BaseException as exc:
        rep.phase("Rolling back")
        try:
            if link_removed and not os.path.lexists(source):
                links.create_link(source, old_link_target, old_link_kind)
                rep.log("Link restored", "ok")
            if os.path.isdir(tmp):
                delete_tree(tmp)
        except OSError as rexc:
            rep.log(f"Rollback problem: {rexc}", "error")
        hist.status = "cancelled" if isinstance(exc, Cancelled) else "failed"
        hist.message = "Cancelled by user" if isinstance(exc, Cancelled) else str(exc)
        history.append(hist, spec.get("history_path"))
        raise

    rep.phase("Removing relocated copy")
    result = delete_tree(target, on_progress=lambda b, n: rep.progress(b, size.bytes, n))
    if result.failed:
        hist.status = "partial"
        hist.message = f"Moved back, but {target} could not be fully deleted; remove it manually."
        rep.log(hist.message, "warn")
    else:
        hist.message = f"Moved {human_size(size.bytes)} back to {source}"
        _prune_mirror_parents(source, target)
    history.append(hist, spec.get("history_path"))
    return {"status": hist.status, "message": hist.message, "bytes": size.bytes, "history_id": hist.id}


def _prune_mirror_parents(source: str, target: str) -> None:
    """After a restore, remove the empty folders of the mirrored path that the
    move created above the target (D:\\DriveShift\\C\\Users\\...). Only applies when
    the target follows the mirror layout of default_target_for(); stops at the
    first non-empty folder and never goes above the drive-letter folder."""
    drive, rest = os.path.splitdrive(os.path.normpath(source))
    rest = rest.strip("\\/")
    tnorm = os.path.normcase(os.path.normpath(target))
    suffix = os.path.normcase(os.path.join(drive.rstrip(":"), rest))
    if not drive or not tnorm.endswith(os.sep + suffix):
        return
    letter_dir = os.path.normpath(target)[: len(tnorm) - len(suffix) + 1]  # ...\C
    stop = os.path.normcase(letter_dir)
    parent = os.path.dirname(os.path.normpath(target))
    while len(os.path.normcase(parent)) >= len(stop):
        try:
            if os.listdir(parent):
                return
            os.rmdir(parent)
        except OSError:
            return
        parent = os.path.dirname(parent)


# -------------------------------------------------------------------- repair
def run_repair(spec: dict, rep: Reporter, cancel: CancelFn = _never) -> dict:
    """Repair a relocation. spec['action'] is one of:
    relink   - recreate a missing link (original path missing or empty folder)
    retarget - the link points somewhere else; point it at the recorded target
    merge    - a program recreated a real folder; merge it into the target and relink
    recreate - the target is gone; create an empty target folder so the link works
    unlink   - give up: remove the dangling link and leave an empty normal folder
    """
    action = spec["action"]
    source = os.path.normpath(spec["source"])
    target = os.path.normpath(spec.get("target") or "")
    hist = history.HistoryEntry(op="unlink" if action == "unlink" else "repair", source=source, target=target,
                                entry_id=spec.get("entry_id", ""), message=action, elevated=is_admin())
    try:
        if action == "merge":
            spec = dict(spec, merge=True)
            result = run_move(spec, rep, cancel)
            hist.message = "merge: " + result["message"]
            hist.status = result["status"]
            history.append(hist, spec.get("history_path"))
            return result
        rep.phase(f"Repair: {action}")
        if action == "relink":
            if not os.path.isdir(target):
                raise JobFailed(f"Target {target} does not exist; nothing to link to.")
            if os.path.lexists(source):
                if links.is_link(source):
                    links.remove_link(source)
                elif os.path.isdir(source) and is_dir_empty(source):
                    os.rmdir(source)
                else:
                    raise JobFailed("The original path holds data; use 'merge' instead.")
            os.makedirs(os.path.dirname(source), exist_ok=True)
            kind = links.create_link(source, target, spec.get("link_type"))
            hist.link_type = kind
        elif action == "retarget":
            if not os.path.isdir(target):
                raise JobFailed(f"Target {target} does not exist.")
            old_target = links.link_target(source) if links.is_link(source) else None
            old_kind = links.link_kind(source) if old_target else None
            if links.is_link(source):
                links.remove_link(source)
            try:
                kind = links.create_link(source, target, spec.get("link_type"))
            except BaseException:
                if old_target and not os.path.lexists(source):
                    try:
                        links.create_link(source, old_target, old_kind)
                    except OSError:
                        pass
                raise
            hist.link_type = kind
        elif action == "recreate":
            os.makedirs(target, exist_ok=True)
            if not os.path.lexists(source):
                links.create_link(source, target, spec.get("link_type"))
        elif action == "unlink":
            if links.is_link(source):
                links.remove_link(source)
            os.makedirs(source, exist_ok=True)
        else:
            raise JobFailed(f"Unknown repair action {action}")
        hist.message = f"{action}: done"
        rep.log(hist.message, "ok")
    except BaseException as exc:
        hist.status = "failed"
        hist.message = f"{action}: {exc}"
        history.append(hist, spec.get("history_path"))
        raise
    history.append(hist, spec.get("history_path"))
    return {"status": "ok", "message": hist.message, "bytes": 0, "history_id": hist.id}


# --------------------------------------------------------------------- clean
def run_clean(spec: dict, rep: Reporter, cancel: CancelFn = _never) -> dict:
    """Delete the *contents* of a cache folder (the folder itself and any link stay)."""
    path = os.path.normpath(spec["source"])
    processes = spec.get("processes")
    if project_root := spec.get("project_root"):
        from .storage_tools import project_candidates

        outputs = {safety.norm(candidate): details for candidate, details in project_candidates(project_root).items()}
        match = outputs.get(safety.norm(path))
        if match is None:
            raise JobFailed("This folder is no longer recognized as project output. Scan the project again.")
        processes = list(match[1])
    real = links.link_target(path) if not project_root and links.is_link(path) else path
    hist = history.HistoryEntry(op="clean", source=path, target=real if real != path else "",
                                entry_id=spec.get("entry_id", ""), elevated=is_admin())
    rep.phase("Safety checks")
    pre = safety.preflight_clean(path, processes, bool(spec.get("admin")))
    for c in pre.checks:
        rep.log(f"{c.title}{': ' + c.detail if c.detail else ''}", c.level)
    if pre.blocked:
        raise JobFailed("Safety checks failed: " + "; ".join(c.title for c in pre.checks if c.level == safety.BLOCK))
    rep.phase("Measuring")
    size = folder_size(real, cancel)
    rep.phase("Deleting")
    try:
        result = delete_tree(real, keep_root=True, cancel=cancel,
                             on_progress=lambda b, n: rep.progress(b, size.bytes, n))
    except Cancelled:
        hist.status = "cancelled"
        hist.message = "Cancelled by user (some files were already deleted)"
        history.append(hist, spec.get("history_path"))
        raise
    hist.bytes, hist.files = result.bytes, result.files
    if result.failed:
        hist.status = "partial"
        hist.message = f"Freed {human_size(result.bytes)}; {len(result.failed)} item(s) in use were skipped"
        for f in result.failed[:15]:
            rep.log(f, "warn")
    else:
        hist.message = f"Freed {human_size(result.bytes)}"
    rep.log(hist.message, "ok")
    history.append(hist, spec.get("history_path"))
    return {"status": hist.status, "message": hist.message, "bytes": result.bytes, "history_id": hist.id}


def run_batch(spec: dict, rep: Reporter, cancel: CancelFn = _never) -> dict:
    """Run several jobs one after another (used for cleaning several caches)."""
    results = []
    total = 0
    for sub in spec["jobs"]:
        if cancel():
            break
        sub = dict(sub)
        sub.setdefault("history_path", spec.get("history_path"))
        rep.log(f"--- {sub.get('label') or sub['source']}", "info")
        r = run_job(sub, rep, cancel)
        results.append(r)
        total += int(r.get("bytes", 0) or 0)
    failed = [r for r in results if r["status"] not in ("ok", "partial")]
    partial = [r for r in results if r["status"] == "partial"]
    status = ("partial" if partial else "ok") if not failed and len(results) == len(spec["jobs"]) else (
        "cancelled" if cancel() else "partial" if len(failed) < len(results) else "failed")
    verb = "Freed" if spec.get("verb") != "moved" else "Moved"
    return {"status": status, "bytes": total,
            "message": f"{verb} {human_size(total)} in {len(results) - len(failed)} of {len(spec['jobs'])} folder(s)"}


RUNNERS = {"move": run_move, "restore": run_restore, "repair": run_repair, "clean": run_clean,
           "batch": run_batch}


def run_job(spec: dict, rep: Reporter, cancel: CancelFn = _never) -> dict:
    """Run a job and always return a result dict (never raises)."""
    try:
        return RUNNERS[spec["kind"]](spec, rep, cancel)
    except Cancelled:
        rep.log("Cancelled; changes were rolled back.", "warn")
        return {"status": "cancelled", "message": "Cancelled. Changes were rolled back."}
    except JobFailed as exc:
        rep.log(str(exc), "error")
        return {"status": "failed", "message": str(exc)}
    except Exception as exc:  # pragma: no cover - unexpected bug
        rep.log(traceback.format_exc(), "error")
        return {"status": "failed", "message": f"Unexpected error: {exc}"}


# --------------------------------------------------- elevated job (file IPC)
class FileReporter(Reporter):
    """Writes progress as JSON lines; used by the elevated helper process."""

    def __init__(self, path: str):
        self.path = path
        self._last = 0.0

    def _write(self, obj: dict) -> None:
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def phase(self, text: str) -> None:
        self._write({"t": "phase", "text": text})

    def progress(self, done: int, total: int, current: str = "") -> None:
        now = time.monotonic()
        if now - self._last < 0.2 and done < total:
            return
        self._last = now
        self._write({"t": "progress", "done": done, "total": total, "current": current})

    def log(self, text: str, level: str = "info") -> None:
        self._write({"t": "log", "text": text, "level": level})


def run_job_file(job_file: str) -> int:
    """Entry point of ``DriveShift --job <file>`` (normally run elevated)."""
    with open(job_file, encoding="utf-8") as fh:
        spec = json.load(fh)
    rep = FileReporter(spec["status_file"])
    cancel_file = spec.get("cancel_file", "")
    result = run_job(spec, rep, lambda: bool(cancel_file) and os.path.exists(cancel_file))
    rep._write({"t": "done", "result": result})
    return 0 if result.get("status") in ("ok", "partial") else 1
