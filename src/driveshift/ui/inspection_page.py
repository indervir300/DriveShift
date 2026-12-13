"""App leftovers, project footprint and Safe Share panels, embedded in the System, Projects and Privacy pages."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QMessageBox, QStackedWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import inspection, safe_share
from ..core.winapi import open_in_explorer
from .pages import make_table
from .widgets import Card, ElidedLabel, SearchField, Segmented, button, hbox, label


_SCAN_TABS = {"leftovers": "Leftovers", "footprint": "Project footprint"}
_TABS = [*_SCAN_TABS.items(), ("share", "Safe Share")]
_HELP = {
    "leftovers": "DriveShift checks Windows app registrations at launch and every 10 minutes. The first check saves a baseline.",
    "footprint": "See where a project spends space across source, dependencies, assets, build output, and caches.",
}


def _open_location(path: str) -> None:
    if path and os.path.isabs(path):
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        open_in_explorer(folder)


def _vertical(widget: QWidget) -> QVBoxLayout:
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(12)
    return layout


class InspectPanel(QWidget):
    """Leftovers, project footprint and Safe Share tools, embedded in the page they belong to.

    ``kinds`` picks the tools to show; with more than one a small tab bar switches between them. ``page`` owns the
    signal connections, so they are dropped with the page when the theme rebuilds the window."""

    def __init__(self, page, kinds: list[str], min_height: int = 0):
        super().__init__()
        self.page = page
        self.state = page.state
        self.kinds = list(kinds)
        outer = _vertical(self)
        if min_height:
            self.setMinimumHeight(min_height)
        names = dict(_TABS)
        self.tabs = Segmented([(k, names[k]) for k in self.kinds])
        if len(self.kinds) > 1:
            outer.addLayout(hbox(self.tabs, None))
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.panes = {}
        self.inputs = {}
        self.controls = {}
        for key in self.kinds:
            if key == "share":
                self._share_pane()
            else:
                self._scan_pane(key)
        self.tabs.changed.connect(self._select_tab)
        last = self.state.inspect_inputs.get(("view", 0))
        self._select_tab(last if last in self.kinds else self.kinds[0])
        page.listen(self.state.tool_changed, self._tool_changed)
        for key in self.kinds:
            if key == "share":
                self._refresh_share()
            else:
                self._refresh_scan(key)

    def _select_tab(self, key: str) -> None:
        self.state.inspect_inputs[("view", 0)] = key
        self.tabs.set_value(key)
        self.stack.setCurrentWidget(self.panes[key])

    def _pane(self, key: str) -> QVBoxLayout:
        widget = self.panes[key] = QWidget()
        self.stack.addWidget(widget)
        return _vertical(widget)

    def _folder_input(self, key: str, position: int, prompt: str):
        initial = self.state.inspect_inputs.get((key, position), "")
        value = ElidedLabel(initial or "Choose a folder", "secondary")
        value.setAccessibleName(prompt)
        choose = button("Browse", "folder", "ghost")
        self.inputs[(key, position)] = value, choose

        def select():
            path = QFileDialog.getExistingDirectory(self, prompt, self.state.inspect_inputs.get((key, position), ""))
            if not path:
                return
            path = os.path.normpath(path)
            self.state.inspect_inputs[(key, position)] = path
            value.setText(path)
            value.setToolTip(path)
            self.state.tool_results.pop(key, None)
            self.state.tool_errors.pop(key, None)
            self._refresh_scan(key)

        choose.clicked.connect(select)
        value.setToolTip(initial)
        row = QHBoxLayout()
        title = label(prompt, "label")
        title.setMinimumWidth(88)
        row.addWidget(title)
        row.addWidget(value, 1)
        row.addWidget(choose)
        return row

    def _scan_pane(self, key: str):
        lay = self._pane(key)
        form = Card((16, 12, 16, 12), 8)
        form.add(label(_HELP[key], "secondary", wrap=True))
        option = None
        if key == "leftovers":
            name = SearchField("Search by app name (optional)")
            name.setAccessibleName("Application name to inspect")
            name.setText(self.state.inspect_inputs.get((key, 0), ""))
            name.textChanged.connect(lambda text: self._change_app_name(text))
            self.inputs[(key, 0)] = name, None
            option = QCheckBox("Check startup entries, tasks, and services")
            form.add(name)
            self.auto_scan = button("Check now", "refresh", "primary")
            self.auto_scan.clicked.connect(self._check_leftovers)
            name.returnPressed.connect(lambda: self._run_scan("leftovers"))
        else:
            form.add(self._folder_input(key, 0, "Project folder"))
        if option is not None:
            option.setChecked(bool(self.state.inspect_inputs.get((key, 2), True)))
            option.toggled.connect(lambda checked: self.state.inspect_inputs.__setitem__((key, 2), checked))
        run = button("Search by name" if key == "leftovers" else "Run inspection", "search",
                     "secondary" if key == "leftovers" else "primary")
        run.clicked.connect(lambda: self._run_scan(key))
        cancel = button("Cancel", variant="ghost")
        cancel.clicked.connect(lambda: self.state.cancel_tool(self._result_key(key)))
        form.add(hbox(*([option] if option else []), None, cancel, run,
                      *([self.auto_scan] if key == "leftovers" else [])))
        lay.addWidget(form)

        status = label("", "secondary", wrap=True)
        lay.addWidget(status)
        filter_box = QComboBox()
        filter_box.setAccessibleName("Filter inspection results by status")
        search = SearchField("Search results")
        search.setAccessibleName("Search inspection results")
        export = button("Export report", "save", "ghost")
        export.clicked.connect(lambda: self._export_report(key))
        lay.addLayout(hbox(search, filter_box, None, export))

        table = make_table(["Item", "Status", "Details"], stretch=[0, 2])
        table.setAccessibleName(f"{_SCAN_TABS[key]} inspection results")
        table.setFocusPolicy(Qt.StrongFocus)
        table.setAlternatingRowColors(True)
        lay.addWidget(table, 1)
        reveal = button("Open folder", "external", "ghost")
        reveal.clicked.connect(lambda: self._reveal(table))
        lay.addLayout(hbox(None, reveal))
        self.controls[key] = run, cancel, status, search, filter_box, export, table, reveal, option
        search.textChanged.connect(lambda: self._fill_scan(key))
        filter_box.currentIndexChanged.connect(lambda _: self._fill_scan(key))
        table.itemSelectionChanged.connect(lambda: self._actions_for_row(table, reveal))
        table.cellDoubleClicked.connect(lambda *_: self._reveal(table))

    def _change_app_name(self, text: str) -> None:
        self.state.inspect_inputs[("leftovers", 0)] = text
        if not text.strip():
            self.state.inspect_inputs[("leftovers", "mode")] = "leftovers-auto"
        self._refresh_scan("leftovers")

    def _result_key(self, key: str) -> str:
        return self.state.inspect_inputs.get(("leftovers", "mode"), "leftovers-auto") if key == "leftovers" else key

    def _check_leftovers(self) -> None:
        self.state.inspect_inputs[("leftovers", "mode")] = "leftovers-auto"
        self.state.start_leftover_scan()
        self._refresh_scan("leftovers")

    def _run_scan(self, key: str):
        inputs = self.state.inspect_inputs
        value = inputs.get((key, 0), "")
        option = bool(inputs.get((key, 2), True))
        if key == "leftovers":
            if not value.strip():
                self._check_leftovers()
                return
            self.state.inspect_inputs[("leftovers", "mode")] = "leftovers"
            fn, args = inspection.uninstall_leftovers, (value, option)
        else:
            fn, args = inspection.project_footprint, (value,)
        self.state.tool_results.pop(key, None)
        self.state.run_tool(key, fn, *args, cancellable=True)

    def _tool_changed(self, key: str):
        if key == "leftovers-auto":
            key = "leftovers"
        if key in self.controls:
            self._refresh_scan(key)
        elif key in ("share-review", "share-export") and "share" in self.panes:
            self._refresh_share()

    def _refresh_scan(self, key: str):
        run, cancel, _, search, filter_box, export, table, _, option = self.controls[key]
        result_key = self._result_key(key)
        busy = self.state.tool_running(result_key)
        value = self.state.inspect_inputs.get((key, 0), "").strip()
        ready = bool(value)
        run.setEnabled(not self.state.tool_running(key) and ready)
        if key == "leftovers":
            self.auto_scan.setEnabled(not self.state.tool_running("leftovers-auto"))
        cancel.setVisible(busy)
        cancel.setEnabled(busy and not self.state.tool_cancelling(result_key))
        for (scope, _), (field, choose) in self.inputs.items():
            if scope == key:
                field.setEnabled(not self.state.tool_running(key))
                if choose:
                    choose.setEnabled(not busy)
        if option is not None:
            option.setEnabled(not busy)
        report = self.state.tool_results.get(result_key)
        previous = filter_box.currentText()
        filter_box.blockSignals(True)
        filter_box.clear()
        filter_box.addItem("All statuses")
        if report:
            filter_box.addItems(sorted({row.state for row in report.rows}))
        index = filter_box.findText(previous)
        filter_box.setCurrentIndex(max(0, index))
        filter_box.blockSignals(False)
        for control in (search, filter_box, table):
            control.setEnabled(bool(report) and not busy)
        export.setEnabled(bool(report) and not busy)
        self._fill_scan(key)

    def _fill_scan(self, key):
        _, _, status, search, filter_box, _, table, reveal, _ = self.controls[key]
        result_key = self._result_key(key)
        report = self.state.tool_results.get(result_key)
        rows = []
        if self.state.tool_running(result_key):
            text = "Cancelling…" if self.state.tool_cancelling(result_key) else "Inspecting…"
        elif error := self.state.tool_errors.get(result_key):
            text = error
        elif report:
            text = report.summary
            term = search.text().strip().casefold()
            category = filter_box.currentText() if filter_box.currentIndex() > 0 else ""
            rows = [row for row in report.rows if (not category or row.state == category) and
                    (not term or term in f"{row.name} {row.detail} {row.path}".casefold())]
            if len(rows) > 3000:
                text += " · Showing the first 3,000 filtered rows. Export includes the full report."
        else:
            text = "Waiting for the first app inventory." if result_key == "leftovers-auto" else "Choose inputs to start."
        status.setText(text)
        table.setUpdatesEnabled(False)
        table.clearContents()
        table.setRowCount(min(len(rows), 3000))
        for number, row in enumerate(rows[:3000]):
            for col, value in enumerate((row.name, row.state, row.detail)):
                item = QTableWidgetItem(value)
                item.setToolTip(value if col else row.path or value)
                if col == 0:
                    item.setData(Qt.UserRole, row.path)
                table.setItem(number, col, item)
        table.setUpdatesEnabled(True)
        self._actions_for_row(table, reveal)

    @staticmethod
    def _location(table) -> str:
        item = table.item(table.currentRow(), 0)
        return item.data(Qt.UserRole) or "" if item else ""

    def _actions_for_row(self, table, reveal):
        reveal.setEnabled(os.path.isabs(self._location(table)))

    def _reveal(self, table):
        _open_location(self._location(table))

    def _export_report(self, key: str):
        report = self.state.tool_results.get(self._result_key(key))
        if report:
            self._save_text(report.to_json(), f"DriveShift-{key}.json", "JSON (*.json)")

    def _save_text(self, content: str, suggested: str, dialog_filter: str):
        dest, _ = QFileDialog.getSaveFileName(self, "Save DriveShift report", suggested, dialog_filter)
        if dest:
            try:
                with open(dest, "w", encoding="utf-8") as target:
                    target.write(content)
            except OSError as exc:
                QMessageBox.warning(self, "Could not save report", str(exc))

    def _share_pane(self):
        lay = self._pane("share")
        form = Card((16, 12, 16, 12), 8)
        form.add(label("Export reviewed copies", "section"))
        form.add(label("Review metadata in JPEG, PNG, WebP, DOCX, XLSX, or PPTX. The ZIP preserves visible content and leaves your originals intact.",
                       "secondary", wrap=True))
        self.share_choose = button("Review files", "folder-plus")
        self.share_choose.clicked.connect(self._review_files)
        self.share_cancel = button("Cancel", variant="ghost")
        self.share_cancel.clicked.connect(self._cancel_share)
        self.share_anonymous = QCheckBox("Replace filenames in the ZIP")
        self.share_anonymous.setChecked(True)
        self.share_export = button("Export ZIP", "save", "primary")
        self.share_export.clicked.connect(self._export_share)
        form.add(hbox(self.share_choose, self.share_anonymous, None, self.share_cancel, self.share_export))
        lay.addWidget(form)
        self.share_status = label("", "secondary", wrap=True)
        lay.addWidget(self.share_status)
        self.share_table = make_table(["Include", "File", "Metadata or review status"], stretch=[1, 2])
        self.share_table.setAccessibleName("Safe Share reviewed files")
        self.share_table.setFocusPolicy(Qt.StrongFocus)
        self.share_table.itemChanged.connect(self._share_selection)
        lay.addWidget(self.share_table, 1)

    def _review_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose files for Safe Share", "",
                                                "Supported files (*.jpg *.jpeg *.png *.webp *.docx *.xlsx *.pptx)")
        if paths:
            self.state.tool_results.pop("share-export", None)
            self.state.tool_errors.pop("share-export", None)
            self.state.tool_results.pop("share-review", None)
            self.state.run_tool("share-review", safe_share.review_files, tuple(paths), cancellable=True)

    def _cancel_share(self):
        for key in ("share-review", "share-export"):
            if self.state.tool_running(key):
                self.state.cancel_tool(key)

    def _selected_share(self):
        return tuple(item.data(Qt.UserRole) for row in range(self.share_table.rowCount())
                     if (item := self.share_table.item(row, 0)) and item.data(Qt.UserRole)
                     and item.checkState() == Qt.Checked)

    def _share_selection(self, *_):
        busy = self.state.tool_running("share-export") or self.state.tool_running("share-review")
        self.share_export.setEnabled(not busy and bool(self._selected_share()))

    def _refresh_share(self):
        busy = self.state.tool_running("share-review") or self.state.tool_running("share-export")
        cancelling = self.state.tool_cancelling("share-review") or self.state.tool_cancelling("share-export")
        self.share_choose.setEnabled(not busy)
        self.share_anonymous.setEnabled(not busy)
        self.share_cancel.setVisible(busy)
        self.share_cancel.setEnabled(busy and not cancelling)
        self.share_table.setEnabled(not busy)
        items = self.state.tool_results.get("share-review", ())
        error = self.state.tool_errors.get("share-export") or self.state.tool_errors.get("share-review")
        exported = self.state.tool_results.get("share-export")
        count = len(items)
        status = ("Cancelling…" if cancelling else "Working…") if busy else error or (
            f"Verified ZIP saved to {exported}" if exported else f"{count} {'file' if count == 1 else 'files'} reviewed"
            if items else "Choose files to review.")
        self.share_status.setText(status)
        self.share_table.blockSignals(True)
        self.share_table.setRowCount(len(items))
        for number, reviewed in enumerate(items):
            existing = self.share_table.item(number, 0)
            was_checked = not existing or existing.data(Qt.UserRole) != reviewed or existing.checkState() == Qt.Checked
            include = QTableWidgetItem()
            if not reviewed.blocked:
                include.setData(Qt.UserRole, reviewed)
                include.setCheckState(Qt.Checked if was_checked else Qt.Unchecked)
            name = QTableWidgetItem(os.path.basename(reviewed.path))
            name.setToolTip(reviewed.path)
            detail = QTableWidgetItem(reviewed.blocked or ", ".join(reviewed.detected) or "No recognized metadata detected")
            detail.setToolTip(detail.text())
            for col, cell in enumerate((include, name, detail)):
                self.share_table.setItem(number, col, cell)
        self.share_table.blockSignals(False)
        self._share_selection()

    def _export_share(self):
        indexes = self._selected_share()
        if not indexes:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Safe Share bundle", "DriveShift-share.zip", "ZIP (*.zip)")
        if path:
            self.state.tool_results.pop("share-export", None)
            self.state.run_tool("share-export", safe_share.export_zip, indexes, path, self.share_anonymous.isChecked(),
                                cancellable=True)
