"""Background work for the GUI: scanning and running jobs (in-process or elevated)."""

from __future__ import annotations

import json
import os
import threading
import uuid

from PySide6.QtCore import QFile, QObject, QThread, QTimer, Signal

from ..core import duplicates, history, jobs, scanner
from ..core.appdata import history_path, jobs_dir
from ..core.catalog import Catalog
from ..core.fsutil import Cancelled
from ..core.winapi import close_handle, process_exit_code, run_elevated


class ScanWorker(QThread):
    discovered = Signal(list)          # list[ScanItem] without sizes
    measured = Signal(object)          # ScanItem with size
    finished_scan = Signal()

    def __init__(self, catalog: Catalog, extra_paths: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.catalog = catalog
        self.extra_paths = extra_paths or []
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        items = scanner.discover(self.catalog)
        known = {i.key for i in items}
        for path in self.extra_paths:
            if os.path.lexists(path) and os.path.normcase(os.path.normpath(path)) not in known:
                items.append(scanner.custom_item(path, self.catalog))
                known.add(items[-1].key)
        for h in scanner.history_links():
            if h.key not in known:
                items.append(h)
                known.add(h.key)
        self.discovered.emit(items)
        try:
            scanner.measure(items, on_item=self.measured.emit, cancel=self._stop.is_set)
        except Cancelled:
            pass
        self.finished_scan.emit()


class _SignalReporter(jobs.Reporter):
    def __init__(self, ctrl: "JobController"):
        self.ctrl = ctrl

    def phase(self, text):
        self.ctrl.phase.emit(text)

    def progress(self, done, total, current=""):
        self.ctrl.progress.emit(int(done), int(total), current)

    def log(self, text, level="info"):
        self.ctrl.log.emit(text, level)


class _JobThread(QThread):
    def __init__(self, ctrl: "JobController", spec: dict):
        super().__init__(ctrl)
        self.ctrl = ctrl
        self.spec = spec

    def run(self):
        result = jobs.run_job(self.spec, _SignalReporter(self.ctrl), self.ctrl.is_cancelled)
        self.ctrl.done.emit(result)


class JobController(QObject):
    """Runs one job and re-emits its progress as Qt signals.

    In-process jobs run on a QThread. Elevated jobs run in a second copy of
    DriveShift started through UAC; that process appends JSON lines to a status
    file which is tailed here, and cancellation is requested via a marker file.
    """

    phase = Signal(str)
    progress = Signal("qint64", "qint64", str)   # done bytes, total bytes, current file
    log = Signal(str, str)              # text, level
    done = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel = threading.Event()
        self._thread: _JobThread | None = None
        self._timer: QTimer | None = None
        self._handle = None
        self._status_file = ""
        self._cancel_file = ""
        self._pos = 0
        self._finished = False
        self.done.connect(self._mark_finished)

    def _mark_finished(self, _):
        self._finished = True

    @property
    def running(self) -> bool:
        return not self._finished and (self._thread is not None or self._timer is not None)

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()
        if self._cancel_file:
            try:
                open(self._cancel_file, "w").close()
            except OSError:
                pass

    def start(self, spec: dict, elevated: bool = False) -> bool:
        spec = dict(spec)
        spec.setdefault("history_path", history_path())
        if not elevated:
            self._thread = _JobThread(self, spec)
            self._thread.start()
            return True
        job_id = uuid.uuid4().hex[:10]
        base = os.path.join(jobs_dir(), job_id)
        self._status_file = base + ".status.jsonl"
        self._cancel_file = base + ".cancel"
        spec["status_file"] = self._status_file
        spec["cancel_file"] = self._cancel_file
        job_file = base + ".job.json"
        with open(job_file, "w", encoding="utf-8") as fh:
            json.dump(spec, fh, indent=2)
        open(self._status_file, "w").close()
        self._handle = run_elevated(["--job", job_file])
        if not self._handle:
            self.log.emit("Administrator permission was not granted.", "error")
            self.done.emit({"status": "failed", "message": "Administrator permission was not granted."})
            return False
        self.log.emit("Running with administrator rights in a helper process.", "info")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(150)
        return True

    def _poll(self) -> None:
        finished = self._read_status()
        if finished:
            self._stop_timer()
            return
        code = process_exit_code(self._handle) if self._handle else 1
        if code is not None:
            if not self._read_status():  # final read after exit
                self.done.emit({"status": "failed",
                                "message": f"The elevated helper stopped unexpectedly (exit code {code})."})
            self._stop_timer()

    def _stop_timer(self) -> None:
        if self._timer:
            self._timer.stop()
        if self._handle:
            close_handle(self._handle)
            self._handle = None

    def _read_status(self) -> bool:
        try:
            with open(self._status_file, encoding="utf-8") as fh:
                fh.seek(self._pos)
                data = fh.read()
        except OSError:
            return False
        # Only consume complete lines.
        end = data.rfind("\n")
        if end < 0:
            return False
        chunk = data[: end + 1]
        self._pos += len(chunk.encode("utf-8"))
        for line in chunk.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            t = ev.get("t")
            if t == "phase":
                self.phase.emit(ev["text"])
            elif t == "progress":
                self.progress.emit(int(ev["done"]), int(ev["total"]), ev.get("current", ""))
            elif t == "log":
                self.log.emit(ev["text"], ev.get("level", "info"))
            elif t == "done":
                self.done.emit(ev["result"])
                return True
        return False


class FuncWorker(QThread):
    """Run a plain function off the UI thread and deliver its result."""

    result = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, parent=None, **kwargs):
        super().__init__(parent)
        self.fn, self.args, self.kwargs = fn, args, kwargs

    def run(self):
        try:
            self.result.emit(self.fn(*self.args, **self.kwargs))
        except Exception as exc:  # surfaced in the UI
            self.failed.emit(str(exc))


class DuplicateScanWorker(FuncWorker):
    progress = Signal(str, "qint64")

    def __init__(self, roots: tuple[str, ...], parent=None):
        self._stop = threading.Event()
        super().__init__(duplicates.find_duplicates, roots, parent=parent, progress=self._notify,
                         cancel=self._stop.is_set)

    def _notify(self, phase: str, files: int) -> None:
        self.progress.emit(phase, files)

    def stop(self) -> None:
        self._stop.set()


def move_file_to_bin(path: str) -> None:
    size = os.lstat(path).st_size
    file = QFile(path)
    if not file.moveToTrash():
        raise OSError(file.errorString())
    try:
        history.append(history.HistoryEntry(op="recycle", source=path, bytes=size, files=1))
    except OSError:
        pass


class GamesWorker(QThread):
    found = Signal(object)
    measured = Signal(object)
    finished_all = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self):
        from ..core import games
        try:
            res = games.discover()
        except Exception:  # keep the UI alive on odd registry data
            res = games.GamesResult([], [], [], [])
        self.found.emit(res)
        try:
            games.measure(res, on_game=self.measured.emit, cancel=self._stop.is_set)
        except Cancelled:
            return
        try:
            games.record_storage(res)
        except OSError:
            pass
        self.finished_all.emit(res)


class AnalyzeWorker(QThread):
    progress = Signal("qint64", "qint64", str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, root: str, parent=None):
        super().__init__(parent)
        self.root = root
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self):
        from ..core import analyzer
        try:
            a = analyzer.analyze(self.root, progress=self.progress.emit, cancel=self._stop.is_set)
        except Cancelled:
            self.failed.emit("cancelled")
            return
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.done.emit(a)
