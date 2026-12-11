"""Review-then-run dialog for every operation, and the delete confirmation."""

from __future__ import annotations

import html
import os
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from ..core import jobs, links, safety
from ..core.appdata import Settings
from ..core.fsutil import folder_size, human_size
from ..core.winapi import is_admin
from . import theme
from .theme import Glyph
from .widgets import Banner, Card, ElidedLabel, GlyphLabel, button, muted, refresh_button_icon
from .workers import FuncWorker, JobController

LEVEL_GLYPH = {safety.OK: Glyph.CHECK, safety.INFO: Glyph.SHIELD, safety.WARN: Glyph.WARNING,
               safety.BLOCK: Glyph.BLOCKED}


def level_color(level: str) -> str:
    p = theme.current()
    return {safety.OK: p.success, safety.INFO: p.accent, safety.WARN: p.warning, safety.BLOCK: p.danger,
            "error": p.danger, "warn": p.warning, "ok": p.success}.get(level, p.muted)


class OperationDialog(QDialog):
    """Shows what will happen, runs the safety checks, then runs the job with
    live progress, cancel and a result summary."""

    completed = Signal(dict)

    TITLES = {
        "move": ("Move to another drive", "The folder is copied, verified, and replaced by a link."),
        "restore": ("Move back", "The data is copied back to its original place and the link is removed."),
        "repair": ("Repair link", ""),
        "clean": ("Delete cache contents", "Files are permanently deleted. The folder itself stays."),
    }

    def __init__(self, parent, kind: str, spec: dict, *, size: int = 0, title_suffix: str = "",
                 settings: Settings | None = None, skip_review: bool = False):
        super().__init__(parent)
        self.kind = kind
        self.spec = dict(spec, kind=spec.get("kind", kind))
        self.size = size
        self.settings = settings or Settings.load()
        self.pre: safety.Preflight | None = None
        self._check_worker: FuncWorker | None = None
        self.controller: JobController | None = None
        self.result: dict | None = None
        self._samples: list[tuple[float, int]] = []
        self.setWindowTitle(f"DriveShift - {self.TITLES[kind][0]}")
        self.setMinimumSize(720, 560)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)
        title = QLabel(self.TITLES[kind][0] + (f": {title_suffix}" if title_suffix else ""))
        title.setObjectName("PageTitle")
        title.setStyleSheet("font-size: 16pt;")
        root.addWidget(title)
        if self.TITLES[kind][1]:
            root.addWidget(muted(self.TITLES[kind][1]))

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_review())
        self.stack.addWidget(self._build_progress())

        buttons = QHBoxLayout()
        self.secondary = button("Cancel")
        self.secondary.clicked.connect(self._on_secondary)
        self.primary = button(self._start_text(), Glyph.ARROW, primary=True)
        if kind == "clean":
            self.primary.setProperty("primary", False)
            self.primary.setProperty("danger", True)
        self.primary.setEnabled(False)
        self.primary.clicked.connect(self._start)
        buttons.addStretch(1)
        buttons.addWidget(self.secondary)
        buttons.addWidget(self.primary)
        root.addLayout(buttons)

        if skip_review:
            QTimer.singleShot(0, self._run_checks_then_start)
        else:
            QTimer.singleShot(0, self._run_checks)

    # ------------------------------------------------------------- review
    def _start_text(self) -> str:
        return {"move": "Move && link", "restore": "Move back", "repair": "Repair",
                "clean": "Delete permanently"}[self.kind]

    def _build_review(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        paths = Card(padding=14, spacing=8)
        src_label = {"move": "Folder", "restore": "Link", "repair": "Original path",
                     "clean": "Folder"}[self.kind]
        row = QHBoxLayout()
        row.addWidget(self._caption(src_label))
        self.src_lbl = ElidedLabel(self.spec["source"])
        row.addWidget(self.src_lbl, 1)
        if self.size:
            sz = QLabel(human_size(self.size))
            sz.setObjectName("BigSize")
            row.addWidget(sz)
        paths.add(row)
        if self.kind == "move":
            trow = QHBoxLayout()
            trow.addWidget(self._caption("Move to"))
            self.target_edit = QLineEdit(self.spec.get("target", ""))
            self.target_edit.textChanged.connect(self._target_changed)
            trow.addWidget(self.target_edit, 1)
            browse = button("Change...", Glyph.FOLDER)
            browse.clicked.connect(self._browse_target)
            trow.addWidget(browse)
            paths.add(trow)
            paths.add(muted("DriveShift mirrors the original path under your target folder, so every moved "
                            "folder stays unique and easy to recognise."))
        elif self.spec.get("target"):
            trow = QHBoxLayout()
            trow.addWidget(self._caption("Data on" if self.kind != "clean" else "Real location"))
            trow.addWidget(ElidedLabel(self.spec["target"]), 1)
            paths.add(trow)
        lay.addWidget(paths)

        checks_card = Card(padding=14, spacing=6)
        head = QHBoxLayout()
        t = QLabel("Safety checks")
        t.setObjectName("SectionTitle")
        head.addWidget(t)
        head.addStretch(1)
        self.recheck = button("Check again", Glyph.REFRESH, flat=True)
        self.recheck.clicked.connect(self._run_checks)
        head.addWidget(self.recheck)
        checks_card.add(head)
        self.checks_box = QVBoxLayout()
        self.checks_box.setSpacing(6)
        checks_card.add(self.checks_box)
        lay.addWidget(checks_card)

        self.ack = QCheckBox("I have read the warnings above and want to continue")
        self.ack.setVisible(False)
        self.ack.toggled.connect(self._update_primary)
        lay.addWidget(self.ack)
        self.admin_note = Banner("This step needs administrator rights. Windows will ask for permission once; "
                                 "only this operation runs elevated.", "info", Glyph.SHIELD)
        self.admin_note.setVisible(False)
        lay.addWidget(self.admin_note)
        lay.addStretch(1)
        return w

    @staticmethod
    def _caption(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setObjectName("Muted")
        lab.setFixedWidth(96)
        return lab

    def _browse_target(self) -> None:
        start = os.path.dirname(self.target_edit.text()) or self.settings.target_root
        folder = QFileDialog.getExistingDirectory(self, "Choose a target root folder", start)
        if folder:
            self.target_edit.setText(jobs.default_target_for(self.spec["source"], os.path.normpath(folder)))

    def _target_changed(self, text: str) -> None:
        self.spec["target"] = os.path.normpath(text.strip()) if text.strip() else ""
        self.primary.setEnabled(False)
        if not hasattr(self, "_debounce"):
            self._debounce = QTimer(self)
            self._debounce.setSingleShot(True)
            self._debounce.timeout.connect(self._run_checks)
        self._debounce.start(450)

    def _clear_checks(self) -> None:
        while self.checks_box.count():
            item = self.checks_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _add_check(self, c: safety.Check) -> None:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        icon = GlyphLabel(LEVEL_GLYPH.get(c.level, Glyph.INFO), 11, level_color(c.level))
        icon.setFixedWidth(20)
        h.addWidget(icon, 0, Qt.AlignTop)
        text = QLabel(f"<b>{html.escape(c.title)}</b>" + (
            f"<br><span style='color:{theme.current().muted}'>{html.escape(c.detail)}</span>" if c.detail else ""))
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        h.addWidget(text, 1)
        self.checks_box.addWidget(row)

    def _compute_checks(self) -> safety.Preflight:
        s = self.spec
        procs = s.get("processes") or []
        if self.kind == "move":
            if not s.get("target"):
                return safety.Preflight([safety.Check(safety.BLOCK, "Choose a target folder")])
            if not self.size and os.path.isdir(s["source"]) and not links.is_link(s["source"]):
                self.size = folder_size(s["source"]).bytes
            return safety.preflight_move(s["source"], s["target"], self.size, procs, merge=bool(s.get("merge")))
        if self.kind == "restore":
            if not self.size and os.path.isdir(s["target"]):
                self.size = folder_size(s["target"]).bytes
            return safety.preflight_restore(s["source"], s["target"], self.size, procs)
        if self.kind == "clean":
            if s.get("kind") == "batch":
                checks, admin = [], False
                for sub in s["jobs"]:
                    pf = safety.preflight_clean(sub["source"], sub.get("processes"), bool(sub.get("admin")))
                    admin |= pf.needs_admin
                    for c in pf.checks:
                        checks.append(safety.Check(c.level, f"{sub.get('label', '')}: {c.title}", c.detail))
                if not checks:
                    checks.append(safety.Check(safety.OK, "All folders found and no related programs running"))
                return safety.Preflight(checks, admin)
            return safety.preflight_clean(s["source"], procs, bool(s.get("admin")))
        # repair
        action = s["action"]
        checks = [safety.Check(safety.INFO, f"Action: {action}", s.get("explain", ""))]
        needs_admin = not safety.can_write(os.path.dirname(s["source"])) and not is_admin()
        if action == "merge":
            pf = safety.preflight_move(s["source"], s["target"], folder_size(s["source"]).bytes, procs, merge=True)
            return safety.Preflight(checks + pf.checks, pf.needs_admin or needs_admin, pf.link_type)
        running = safety.running_matches(procs)
        if running:
            checks.append(safety.Check(safety.BLOCK, "Related programs are running", ", ".join(running)))
        return safety.Preflight(checks, needs_admin)

    def _run_checks(self, then_start: bool = False) -> None:
        if self._check_worker and self._check_worker.isRunning():
            return
        self._clear_checks()
        self._add_check(safety.Check(safety.INFO, "Checking...", "Measuring the folder and testing for open files."))
        self.primary.setEnabled(False)
        self.recheck.setEnabled(False)
        self._check_worker = FuncWorker(self._compute_checks, parent=self)
        self._check_worker.result.connect(lambda pre: self._show_checks(pre, then_start))
        self._check_worker.failed.connect(
            lambda msg: self._show_checks(safety.Preflight([safety.Check(safety.BLOCK, "Check failed", msg)])))
        self._check_worker.start()

    def _run_checks_then_start(self) -> None:
        self._run_checks(then_start=True)

    def _show_checks(self, pre: safety.Preflight, then_start: bool = False) -> None:
        self.pre = pre
        self.recheck.setEnabled(True)
        self._clear_checks()
        order = {safety.BLOCK: 0, safety.WARN: 1, safety.INFO: 2, safety.OK: 3}
        for c in sorted(pre.checks, key=lambda c: order.get(c.level, 9)):
            self._add_check(c)
        self.ack.setVisible(bool(pre.warnings) and not pre.blocked)
        self.ack.setChecked(False)
        self.admin_note.setVisible(pre.needs_admin and not is_admin())
        if pre.needs_admin and not is_admin():
            self.primary.setText(f"  {self._start_text().replace('&&', '&&')} as admin")
            self.primary.setProperty("glyph", Glyph.SHIELD)
            refresh_button_icon(self.primary)
        self._update_primary()
        if then_start:
            if pre.blocked:
                self.stack.setCurrentIndex(0)
            else:
                self._start()

    def _update_primary(self) -> None:
        ok = self.pre is not None and not self.pre.blocked and (not self.pre.warnings or self.ack.isChecked())
        self.primary.setEnabled(ok)

    # ------------------------------------------------------------ progress
    def _build_progress(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        card = Card(padding=16, spacing=10)
        self.phase_lbl = QLabel("Starting...")
        self.phase_lbl.setObjectName("SectionTitle")
        card.add(self.phase_lbl)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(10)
        card.add(self.bar)
        self.stats_lbl = muted("", wrap=False)
        card.add(self.stats_lbl)
        self.file_lbl = ElidedLabel("")
        self.file_lbl.setObjectName("Muted")
        card.add(self.file_lbl)
        lay.addWidget(card)
        self.result_banner = Banner("", "ok")
        self.result_banner.setVisible(False)
        lay.addWidget(self.result_banner)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        lay.addWidget(self.log_view, 1)
        return w

    def _start(self) -> None:
        if self.kind == "move" and self.spec.get("target"):
            self.spec["target"] = os.path.normpath(self.spec["target"])
        self.spec.setdefault("threads", self.settings.robocopy_threads)
        self.spec.setdefault("check_mtime", self.settings.check_timestamps)
        if self.pre and self.pre.link_type and self.kind == "move":
            self.spec.setdefault("link_type", self.pre.link_type)
        self.stack.setCurrentIndex(1)
        self.primary.setVisible(False)
        self.secondary.setText("Cancel")
        self.controller = JobController(self)
        self.controller.phase.connect(self._on_phase)
        self.controller.progress.connect(self._on_progress)
        self.controller.log.connect(self._on_log)
        self.controller.done.connect(self._on_done)
        self._t0 = time.monotonic()
        elevated = bool(self.pre and self.pre.needs_admin and not is_admin())
        self.controller.start(self.spec, elevated=elevated)

    def _on_phase(self, text: str) -> None:
        self.phase_lbl.setText(text)
        self._samples.clear()
        if text.startswith(("Copying", "Removing", "Deleting", "Copying back")):
            pass
        else:
            self.bar.setRange(0, 0)
        self._on_log(text, "phase")

    def _on_progress(self, done: int, total: int, current: str) -> None:
        if total <= 0:
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(done * 1000 / total))
        now = time.monotonic()
        self._samples.append((now, done))
        while len(self._samples) > 2 and now - self._samples[0][0] > 4:
            self._samples.pop(0)
        speed = 0.0
        if len(self._samples) >= 2:
            dt = self._samples[-1][0] - self._samples[0][0]
            if dt > 0:
                speed = (self._samples[-1][1] - self._samples[0][1]) / dt
        text = f"{human_size(done)} of {human_size(total)}"
        if speed > 0:
            left = (total - done) / speed
            eta = f"{int(left)} s" if left < 90 else f"{int(left / 60)} min"
            text += f"  -  {human_size(speed)}/s  -  about {eta} left"
        self.stats_lbl.setText(text)
        if current:
            self.file_lbl.setText(current)

    def _on_log(self, text: str, level: str) -> None:
        color = level_color(level)
        safe = html.escape(text)
        if level == "phase":
            self.log_view.appendHtml(f"<b>{safe}</b>")
        else:
            self.log_view.appendHtml(f"<span style='color:{color}'>{safe}</span>")

    def _on_done(self, result: dict) -> None:
        self.result = result
        status = result.get("status")
        kind = {"ok": "ok", "partial": "warn", "cancelled": "warn"}.get(status, "danger")
        self.result_banner.setProperty("kind", kind)
        self.result_banner.style().unpolish(self.result_banner)
        self.result_banner.style().polish(self.result_banner)
        p = theme.current()
        self.result_banner.icon.set_color({"ok": p.success, "warn": p.warning}.get(kind, p.danger))
        self.result_banner.icon.setText({"ok": Glyph.CHECK}.get(kind, Glyph.WARNING))
        head = {"ok": "Done.", "partial": "Done, with warnings.", "cancelled": "Cancelled."}.get(status, "Failed.")
        self.result_banner.set_text(f"<b>{head}</b> {html.escape(result.get('message', ''))}")
        self.result_banner.setVisible(True)
        self.phase_lbl.setText(head)
        self.bar.setRange(0, 1000)
        self.bar.setValue(1000 if status in ("ok", "partial") else 0)
        self.file_lbl.setText("")
        if status in ("ok", "partial") and result.get("bytes"):
            self.stats_lbl.setText(f"{human_size(result['bytes'])} processed in {time.monotonic() - self._t0:.0f} s")
        self.secondary.setText("Close")
        self.secondary.setEnabled(True)
        self.completed.emit(result)

    # --------------------------------------------------------------- close
    def _on_secondary(self) -> None:
        if self.controller and self.controller.running:
            self.secondary.setEnabled(False)
            self.secondary.setText("Cancelling...")
            self.controller.cancel()
            return
        self.accept() if self.result else self.reject()

    def closeEvent(self, e) -> None:
        if self.controller and self.controller.running:
            if QMessageBox.question(self, "DriveShift", "Cancel the running operation? "
                                    "Changes made so far will be rolled back.") == QMessageBox.Yes:
                self.controller.cancel()
            e.ignore()
            return
        super().closeEvent(e)

    def reject(self) -> None:
        if self.controller and self.controller.running:
            self._on_secondary()
            return
        super().reject()


class CleanConfirmDialog(QDialog):
    """Explicit confirmation before anything is deleted."""

    def __init__(self, parent, items: list[tuple[str, str, int, str]]):
        """items: (name, path, size, note)"""
        super().__init__(parent)
        self.setWindowTitle("DriveShift - Confirm permanent deletion")
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)
        total = sum(i[2] for i in items)
        t = QLabel(f"Permanently delete {human_size(total)}?")
        t.setObjectName("PageTitle")
        t.setStyleSheet("font-size: 16pt;")
        lay.addWidget(t)
        lay.addWidget(Banner(
            "<b>This cannot be undone.</b> The files do not go to the Recycle Bin. These caches are rebuilt "
            "or downloaded again when needed, which can make the next start of the related program slower. "
            "Moving a folder to another drive is usually the better choice.", "danger"))
        card = Card(padding=12, spacing=6)
        for name, path, size, note in items:
            row = QHBoxLayout()
            col = QVBoxLayout()
            col.setSpacing(0)
            n = QLabel(f"<b>{html.escape(name)}</b>")
            col.addWidget(n)
            col.addWidget(ElidedLabel(path))
            if note:
                col.addWidget(muted(note))
            row.addLayout(col, 1)
            s = QLabel(human_size(size))
            s.setObjectName("BigSize")
            row.addWidget(s, 0, Qt.AlignTop)
            card.add(row)
        lay.addWidget(card)
        self.confirm = QCheckBox("I understand these files will be permanently deleted")
        lay.addWidget(self.confirm)
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = button("Keep files")
        cancel.clicked.connect(self.reject)
        self.ok = button(f"Delete {human_size(total)}", Glyph.DELETE, danger=True)
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.accept)
        self.confirm.toggled.connect(self.ok.setEnabled)
        btns.addWidget(cancel)
        btns.addWidget(self.ok)
        lay.addLayout(btns)
        cancel.setDefault(True)
