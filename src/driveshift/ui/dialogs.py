"""Operation dialog (review → run → result) and the delete confirmation."""

from __future__ import annotations

import html
import os
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QMessageBox,
                               QPlainTextEdit, QProgressBar, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from ..core import jobs, links, safety
from ..core.appdata import Settings
from ..core.fsutil import folder_size, human_size
from ..core.winapi import is_admin
from . import theme
from .icons import IconLabel
from .widgets import (Callout, Card, ElidedLabel, Spinner, button, clear_layout, divider, hbox, label,
                      set_button_icon, vbox)
from .winstyle import apply_title_bar
from .workers import FuncWorker, JobController

CHECK_ICON = {safety.OK: ("check-circle", "ok"), safety.INFO: ("shield", "info"), safety.WARN: ("alert", "warn"),
              safety.BLOCK: ("x-circle", "danger")}

STEPS = {
    "move": [("Check", ("Measuring folder", "Safety checks")),
             ("Copy", ("Copying",)),
             ("Verify", ("Locking original", "Copying changes made during the copy", "Verifying copy")),
             ("Link", ("Creating link",)),
             ("Finish", ("Removing original",))],
    "restore": [("Check", ("Measuring folder", "Safety checks")),
                ("Copy back", ("Copying back",)),
                ("Verify", ("Removing link", "Copying changes made during the copy", "Verifying copy")),
                ("Restore", ("Putting folder back",)),
                ("Finish", ("Removing relocated copy",))],
    "clean": [("Check", ("Safety checks", "Measuring")), ("Delete", ("Deleting",))],
    "repair": [("Check", ("Measuring folder", "Safety checks")), ("Repair", ("Repair:", "Copying", "Locking original",
                                                                             "Copying changes made during the copy",
                                                                             "Verifying copy", "Creating link",
                                                                             "Removing original"))],
}

PHASE_TEXT = {
    "Measuring folder": "Measuring the folder", "Safety checks": "Running safety checks",
    "Copying": "Copying files", "Locking original": "Freezing the original folder",
    "Copying changes made during the copy": "Copying late changes", "Verifying copy": "Verifying every file",
    "Creating link": "Creating the link", "Removing original": "Removing the original copy",
    "Copying back": "Copying files back", "Removing link": "Removing the link",
    "Putting folder back": "Putting the folder back", "Removing relocated copy": "Removing the relocated copy",
    "Measuring": "Measuring", "Deleting": "Deleting files", "Rolling back": "Rolling back changes",
}


class Stepper(QWidget):
    """Horizontal step indicator: done ✓ / active / pending / failed."""

    def __init__(self, names: list[str], parent=None):
        super().__init__(parent)
        self.names = names
        self.active = 0
        self.failed = False
        self.finished = False
        self.setFixedHeight(54)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_active(self, idx: int) -> None:
        self.active = max(0, min(idx, len(self.names) - 1))
        self.update()

    def finish(self, ok: bool) -> None:
        self.finished = ok
        self.failed = not ok
        if ok:
            self.active = len(self.names)
        self.update()

    def paintEvent(self, _):
        pal = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = len(self.names)
        r = 11
        w = self.width()
        xs = [r + 40 + i * (w - 2 * (r + 40)) / max(n - 1, 1) for i in range(n)] if n > 1 else [w / 2]
        cy = r + 2
        for i in range(n - 1):
            done = i < self.active
            p.setPen(QPen(QColor(pal.success if done else pal.border_strong), 2))
            p.drawLine(QPointF(xs[i] + r + 4, cy), QPointF(xs[i + 1] - r - 4, cy))
        font = QFont(self.font())
        for i, (x, name) in enumerate(zip(xs, self.names)):
            rect = QRectF(x - r, cy - r, 2 * r, 2 * r)
            if i < self.active:
                state = "done"
            elif i == self.active and self.failed:
                state = "failed"
            elif i == self.active:
                state = "active"
            else:
                state = "pending"
            if state == "done":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(pal.success))
                p.drawEllipse(rect)
                pen = QPen(QColor("#ffffff"), 2)
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                p.setPen(pen)
                path = QPainterPath(QPointF(x - 4.5, cy + 0.2))
                path.lineTo(QPointF(x - 1.2, cy + 3.4))
                path.lineTo(QPointF(x + 4.8, cy - 3.2))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
            elif state == "failed":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(pal.danger))
                p.drawEllipse(rect)
                pen = QPen(QColor("#ffffff"), 2)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(x - 3.5, cy - 3.5), QPointF(x + 3.5, cy + 3.5))
                p.drawLine(QPointF(x + 3.5, cy - 3.5), QPointF(x - 3.5, cy + 3.5))
            else:
                active = state == "active"
                p.setPen(QPen(QColor(pal.accent if active else pal.border_strong), 2))
                p.setBrush(QColor(pal.accent if active else pal.surface))
                p.drawEllipse(rect.adjusted(1, 1, -1, -1))
                font.setPixelSize(11)
                font.setWeight(QFont.DemiBold)
                p.setFont(font)
                p.setPen(QColor(pal.on_accent if active else pal.text3))
                p.drawText(rect, Qt.AlignCenter, str(i + 1))
            font.setPixelSize(12)
            font.setWeight(QFont.DemiBold if state in ("active", "failed") else QFont.Normal)
            p.setFont(font)
            p.setPen(QColor(pal.text if state in ("active", "done", "failed") else pal.text3))
            p.drawText(QRectF(x - 60, cy + r + 6, 120, 18), Qt.AlignHCenter | Qt.AlignTop, name)


class _Base(QDialog):
    def __init__(self, parent, title: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.root.setSpacing(0)
        self.content = QVBoxLayout()
        self.content.setContentsMargins(28, 24, 28, 20)
        self.content.setSpacing(16)
        self.root.addLayout(self.content, 1)
        self.footer = QFrame()
        self.footer.setObjectName("Footer")
        self.footer_lay = QHBoxLayout(self.footer)
        self.footer_lay.setContentsMargins(28, 14, 28, 14)
        self.footer_lay.setSpacing(8)
        self.root.addWidget(self.footer)

    def showEvent(self, e):
        super().showEvent(e)
        apply_title_bar(self, caption=theme.current().base)


class OperationDialog(_Base):
    completed = Signal(dict)

    TEXT = {
        "move": ("Move to another drive", "The folder is copied and verified, then replaced by a link. "
                                          "Programs keep using the original path."),
        "restore": ("Move back", "The data is copied back to its original location and the link is removed."),
        "repair": ("Repair link", "Fix the link so programs reach the relocated data again."),
        "clean": ("Delete cache contents", "Files are deleted permanently. The folder itself is kept."),
    }

    def __init__(self, parent, kind: str, spec: dict, *, size: int = 0, title_suffix: str = "",
                 settings: Settings | None = None, skip_review: bool = False):
        title, sub = self.TEXT[kind]
        super().__init__(parent, f"{title} - DriveShift")
        self.kind = kind
        self.spec = dict(spec, kind=spec.get("kind", kind))
        self.size = size
        self.settings = settings or Settings.load()
        self.pre: safety.Preflight | None = None
        self._check_worker: FuncWorker | None = None
        self.controller: JobController | None = None
        self.result: dict | None = None
        self._samples: list[tuple[float, int]] = []
        self._t0 = time.monotonic()
        self.setMinimumWidth(680)
        self.setMinimumHeight(540)

        self.title = label(title + (f": {title_suffix}" if title_suffix else ""))
        self.title.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.content.addLayout(vbox(self.title, label(sub, "secondary", wrap=True), spacing=4))
        self.stack = QStackedWidget()
        self.content.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_review())
        self.stack.addWidget(self._build_progress())

        self.details_btn = button("Show details", variant="link")
        self.details_btn.clicked.connect(self._toggle_details)
        self.details_btn.setVisible(False)
        self.footer_lay.addWidget(self.details_btn)
        self.footer_lay.addStretch(1)
        self.secondary = button("Cancel")
        self.secondary.clicked.connect(self._on_secondary)
        self.primary = button(self._start_text(), variant="danger" if kind == "clean" else "primary")
        self.primary.setEnabled(False)
        self.primary.setDefault(True)
        self.primary.clicked.connect(self._start)
        self.footer_lay.addWidget(self.secondary)
        self.footer_lay.addWidget(self.primary)
        QTimer.singleShot(0, lambda: self._run_checks(then_start=skip_review))

    # --------------------------------------------------------------- review
    def _start_text(self) -> str:
        return {"move": "Move and link", "restore": "Move back", "repair": "Repair",
                "clean": "Delete permanently"}[self.kind]

    def _build_review(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        card = Card((18, 14, 18, 14), 10)
        src_caption = {"move": "From", "restore": "Link", "repair": "Folder", "clean": "Folders"}[self.kind]
        size_lbl = label(human_size(self.size) if self.size else "", "size")
        self.size_lbl = size_lbl
        card.add(hbox(self._caption(src_caption), ElidedLabel(self.spec["source"]), size_lbl, spacing=12))
        if self.kind == "move":
            card.add(divider())
            self.target_edit = QLineEdit(self.spec.get("target", ""))
            self.target_edit.textChanged.connect(self._target_changed)
            browse = button("Change")
            browse.clicked.connect(self._browse_target)
            card.add(hbox(self._caption("To"), self.target_edit, browse, spacing=12))
        elif self.spec.get("target"):
            card.add(divider())
            card.add(hbox(self._caption("Data on" if self.kind != "clean" else "Location"),
                          ElidedLabel(self.spec["target"]), spacing=12))
        lay.addWidget(card)

        lay.addWidget(label("Safety checks", "section"))
        self.checks_box = QVBoxLayout()
        self.checks_box.setSpacing(10)
        lay.addLayout(self.checks_box)
        self.ack = QCheckBox("I've read the warnings and want to continue")
        self.ack.setVisible(False)
        self.ack.toggled.connect(self._update_primary)
        lay.addWidget(self.ack)
        self.admin_note = Callout("This operation needs administrator rights. Windows will ask for permission, and "
                                  "only this operation runs elevated.", "info", "shield")
        self.admin_note.setVisible(False)
        lay.addWidget(self.admin_note)
        lay.addStretch(1)
        return w

    @staticmethod
    def _caption(text: str):
        lab = label(text, "label")
        lab.setFixedWidth(60)
        return lab

    def _browse_target(self) -> None:
        start = self.settings.target_root or os.path.dirname(self.target_edit.text())
        folder = QFileDialog.getExistingDirectory(self, "Choose where moved folders go", start)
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

    def _check_row(self, c: safety.Check) -> QWidget:
        ic, st = CHECK_ICON.get(c.level, ("info", "info"))
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        h.addWidget(IconLabel(ic, theme.state_color(st), 16), 0, Qt.AlignTop)
        col = vbox(label(c.title), spacing=2)
        if c.detail:
            col.addWidget(label(c.detail, "caption", wrap=True))
        h.addLayout(col, 1)
        return row

    def _compute_checks(self) -> safety.Preflight:
        s = self.spec
        procs = s.get("processes") or []
        if self.kind == "move":
            if not s.get("target"):
                return safety.Preflight([safety.Check(safety.BLOCK, "Choose where to move the folder")])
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
                    checks += [safety.Check(c.level, f"{sub.get('label', '')}: {c.title}", c.detail) for c in pf.checks]
                if not checks:
                    checks.append(safety.Check(safety.OK, "Related programs are closed"))
                return safety.Preflight(checks, admin)
            return safety.preflight_clean(s["source"], procs, bool(s.get("admin")))
        action = s["action"]
        checks = [safety.Check(safety.INFO, s.get("explain") or action)]
        needs_admin = not safety.can_write(os.path.dirname(s["source"])) and not is_admin()
        if action == "merge":
            pf = safety.preflight_move(s["source"], s["target"], folder_size(s["source"]).bytes, procs, merge=True)
            return safety.Preflight(checks + pf.checks, pf.needs_admin or needs_admin, pf.link_type)
        running = safety.running_matches(procs)
        if running:
            checks.append(safety.Check(safety.BLOCK, "Related programs are running", "Close " + ", ".join(running)))
        return safety.Preflight(checks, needs_admin)

    def _run_checks(self, then_start: bool = False) -> None:
        if self._check_worker and self._check_worker.isRunning():
            return
        clear_layout(self.checks_box)
        self.checks_box.addLayout(hbox(Spinner(16), label("Checking the folder...", "secondary"), None, spacing=12))
        self.primary.setEnabled(False)
        self._check_worker = FuncWorker(self._compute_checks, parent=self)
        self._check_worker.result.connect(lambda pre: self._show_checks(pre, then_start))
        self._check_worker.failed.connect(
            lambda msg: self._show_checks(safety.Preflight([safety.Check(safety.BLOCK, "Check failed", msg)])))
        self._check_worker.start()

    def _show_checks(self, pre: safety.Preflight, then_start: bool = False) -> None:
        self.pre = pre
        if self.size and self.kind != "clean":
            self.size_lbl.setText(human_size(self.size))
        clear_layout(self.checks_box)
        order = {safety.BLOCK: 0, safety.WARN: 1, safety.INFO: 2, safety.OK: 3}
        for c in sorted(pre.checks, key=lambda c: order.get(c.level, 9)):
            self.checks_box.addWidget(self._check_row(c))
        if pre.blocked:
            again = button("Check again", "refresh", "ghost")
            again.clicked.connect(lambda: self._run_checks())
            self.checks_box.addLayout(hbox(again, None))
        self.ack.setVisible(bool(pre.warnings) and not pre.blocked)
        self.ack.setChecked(False)
        elevated = pre.needs_admin and not is_admin()
        self.admin_note.setVisible(elevated)
        if elevated:
            set_button_icon(self.primary, "shield")
        self._update_primary()
        if then_start and not pre.blocked and not pre.warnings:
            self._start()

    def _update_primary(self) -> None:
        ok = self.pre is not None and not self.pre.blocked and (not self.pre.warnings or self.ack.isChecked())
        self.primary.setEnabled(ok)

    # ------------------------------------------------------------- progress
    def _build_progress(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(14)
        self.stepper = Stepper([n for n, _ in STEPS[self.kind]])
        lay.addWidget(self.stepper)
        card = Card((18, 16, 18, 16), 10)
        self.phase_lbl = label("Starting...", "strong")
        self.pct_lbl = label("", "secondary")
        card.add(hbox(self.phase_lbl, None, self.pct_lbl))
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        card.add(self.bar)
        self.stats_lbl = label("", "caption")
        card.add(self.stats_lbl)
        self.file_lbl = ElidedLabel("", "caption")
        card.add(self.file_lbl)
        lay.addWidget(card)
        self.result_box = Callout("", "ok")
        self.result_box.setVisible(False)
        lay.addWidget(self.result_box)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setVisible(False)
        lay.addWidget(self.log_view, 1)
        lay.addStretch(0)
        return w

    def _toggle_details(self) -> None:
        vis = not self.log_view.isVisible()
        self.log_view.setVisible(vis)
        self.details_btn.setText("Hide details" if vis else "Show details")

    def _start(self) -> None:
        if self.controller:
            return
        if self.kind == "move" and self.spec.get("target"):
            self.spec["target"] = os.path.normpath(self.spec["target"])
        self.spec.setdefault("threads", self.settings.robocopy_threads)
        self.spec.setdefault("check_mtime", self.settings.check_timestamps)
        if self.pre and self.pre.link_type and self.kind == "move":
            self.spec.setdefault("link_type", self.pre.link_type)
        self.stack.setCurrentIndex(1)
        self.primary.setVisible(False)
        self.details_btn.setVisible(True)
        self.secondary.setText("Cancel")
        self.controller = JobController(self)
        self.controller.phase.connect(self._on_phase)
        self.controller.progress.connect(self._on_progress)
        self.controller.log.connect(self._on_log)
        self.controller.done.connect(self._on_done)
        self._t0 = time.monotonic()
        self.controller.start(self.spec, elevated=bool(self.pre and self.pre.needs_admin and not is_admin()))

    def _on_phase(self, text: str) -> None:
        self._log(f"— {text}")
        if text == "Rolling back":
            self.stepper.finish(False)
            self.phase_lbl.setText(PHASE_TEXT[text])
            self.bar.setRange(0, 0)
            return
        for i, (_, phases) in enumerate(STEPS[self.kind]):
            if any(text.startswith(ph) for ph in phases):
                self.stepper.set_active(i)
                break
        self.phase_lbl.setText(PHASE_TEXT.get(text, text))
        self._samples.clear()
        self.bar.setRange(0, 0)
        self.pct_lbl.setText("")
        self.stats_lbl.setText("")
        self.file_lbl.setText("")

    def _on_progress(self, done: int, total: int, current: str) -> None:
        if total <= 0:
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(done * 1000 / total))
        self.pct_lbl.setText(f"{done * 100 // total}%")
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
            text += f"  ·  {human_size(speed)}/s  ·  about {eta} left"
        self.stats_lbl.setText(text)
        if current:
            self.file_lbl.setText(current)

    def _log(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def _on_log(self, text: str, level: str) -> None:
        prefix = {"error": "error  ", "warn": "warn   ", "block": "block  ", "ok": "ok     "}.get(level, "       ")
        self._log(prefix + text)

    def _on_done(self, result: dict) -> None:
        self.result = result
        status = result.get("status")
        ok = status in ("ok", "partial")
        self.stepper.finish(ok)
        state = {"ok": "ok", "partial": "warn", "cancelled": "warn"}.get(status, "danger")
        head = {"ok": "Done", "partial": "Done, with warnings", "cancelled": "Cancelled"}.get(status, "Failed")
        self.result_box.set(f"<b>{head}.</b> {html.escape(result.get('message', ''))}", state)
        self.result_box.setVisible(True)
        self.phase_lbl.setText(head)
        self.bar.setRange(0, 1000)
        self.bar.setValue(1000 if ok else 0)
        self.pct_lbl.setText("100%" if ok else "")
        self.file_lbl.setText("")
        self.stats_lbl.setText(f"{human_size(result['bytes'])} in {time.monotonic() - self._t0:.0f} s"
                               if ok and result.get("bytes") else "")
        if not ok and not self.log_view.isVisible():
            self._toggle_details()
        self.secondary.setText("Close")
        self.secondary.setProperty("variant", "primary")
        self.secondary.style().unpolish(self.secondary)
        self.secondary.style().polish(self.secondary)
        self.secondary.setEnabled(True)
        self.completed.emit(result)

    # ---------------------------------------------------------------- close
    def _on_secondary(self) -> None:
        if self.controller and self.controller.running:
            self.secondary.setEnabled(False)
            self.secondary.setText("Cancelling...")
            self.controller.cancel()
            return
        self.accept() if self.result else self.reject()

    def closeEvent(self, e) -> None:
        if self.controller and self.controller.running:
            if QMessageBox.question(self, "DriveShift", "Cancel the running operation? Changes made so far are "
                                    "rolled back.") == QMessageBox.Yes:
                self.controller.cancel()
            e.ignore()
            return
        super().closeEvent(e)

    def reject(self) -> None:
        if self.controller and self.controller.running:
            self._on_secondary()
            return
        super().reject()


class CleanConfirmDialog(_Base):
    def __init__(self, parent, items: list[tuple[str, str, int, str]]):
        total = sum(i[2] for i in items)
        super().__init__(parent, "Delete permanently - DriveShift")
        self.setMinimumWidth(600)
        t = label(f"Permanently delete {human_size(total)}?")
        t.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.content.addWidget(t)
        self.content.addWidget(label(
            "These files skip the Recycle Bin and can't be recovered. The programs that own them rebuild or "
            "download them again when needed, so their next start may be slower.", "secondary", wrap=True))
        card = Card((0, 4, 0, 4), 0)
        for i, (name, path, size, note) in enumerate(items):
            if i:
                card.add(divider())
            row = QHBoxLayout()
            row.setContentsMargins(16, 10, 16, 10)
            row.addLayout(vbox(label(name, "strong"), ElidedLabel(path, "caption"), spacing=2), 1)
            s = label(human_size(size), "size")
            row.addWidget(s)
            card.add(row)
        self.content.addWidget(card)
        self.confirm = QCheckBox("I understand these files can't be recovered")
        self.content.addWidget(self.confirm)
        self.content.addStretch(1)
        self.footer_lay.addStretch(1)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = button(f"Delete {human_size(total)}", variant="danger")
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.accept)
        self.confirm.toggled.connect(self.ok.setEnabled)
        self.footer_lay.addWidget(cancel)
        self.footer_lay.addWidget(self.ok)
        cancel.setDefault(True)
        cancel.setFocus()
