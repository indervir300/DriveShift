"""Choose folders, review exact duplicates and recycle selected copies."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHeaderView, QMessageBox, QProgressBar, QTreeWidget,
                               QTreeWidgetItem)

from ..core.fsutil import human_size
from ..core.winapi import open_in_explorer
from .pages import Page
from .widgets import Card, EmptyState, button, hbox, label


class DuplicatesPage(Page):
    def __init__(self, state):
        super().__init__(state, "Duplicates", "Find identical files and choose which copies to recycle. "
                         "Dependency folders and recognized build caches are skipped.", scroll=False)
        self.scan = button("Scan folders", "search", "primary")
        self.scan.clicked.connect(state.start_duplicates)
        self.actions.addWidget(self.scan)
        self.cancel = button("Cancel")
        self.cancel.clicked.connect(state.cancel_duplicates)
        self.actions.addWidget(self.cancel)

        scope = Card((14, 10, 14, 10), 6)
        self.scope_label = label("", "strong")
        self.roots = QComboBox()
        self.roots.setAccessibleName("Folders included in the scan")
        self.roots.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.roots.setMinimumWidth(120)
        self.add_root = button("Add folder", "folder-plus")
        self.add_root.clicked.connect(self._add_root)
        self.remove_root = button("Remove", variant="ghost")
        self.remove_root.clicked.connect(self._remove_root)
        row = hbox(self.scope_label, spacing=10)
        row.addWidget(self.roots, 1)
        row.addWidget(self.add_root)
        row.addWidget(self.remove_root)
        scope.add(row)
        self.body.addWidget(scope)

        self.status = label("", "secondary", wrap=True)
        self.body.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Duplicate scan progress")
        self.body.addWidget(self.progress)

        self.tree = QTreeWidget()
        self.tree.setObjectName("DuplicateResults")
        self.tree.setAccessibleName("Duplicate file groups")
        self.tree.setHeaderLabels(["File", "Folder", "Size"])
        self.tree.setUniformRowHeights(True)
        self.tree.setTextElideMode(Qt.ElideMiddle)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Interactive)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tree.setColumnWidth(0, 250)
        self.tree.itemChanged.connect(self._checked)
        self.tree.currentItemChanged.connect(lambda *_: self._selection_status())
        self.body.addWidget(self.tree, 1)
        self.empty = EmptyState("copy", "Scan for duplicates", "Add one or more folders to compare their files.")
        self.body.addWidget(self.empty, 1)

        self.selection = label("", "secondary", wrap=True)
        self.reveal = button("Open folder", "external", "ghost")
        self.reveal.clicked.connect(self._reveal)
        self.recycle = button("Send to Recycle Bin", "trash")
        self.recycle.clicked.connect(self._confirm)
        actions = hbox(spacing=10)
        actions.addWidget(self.selection, 1)
        actions.addWidget(self.reveal)
        actions.addWidget(self.recycle)
        self.body.addLayout(actions)
        self.checked: dict[str, int] = {}

        self.listen(state.duplicates_changed, self._refresh)
        self.listen(state.duplicates_progress, self.status.setText)
        self._set_roots()
        self._refresh()

    def _set_roots(self) -> None:
        self.roots.clear()
        self.roots.addItems(self.state.duplicate_roots)
        self.scope_label.setText(f"Folders ({self.roots.count()})")

    def _add_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder to scan for duplicates")
        if not folder:
            return
        folder = os.path.normpath(folder)
        roots = self.state.duplicate_roots
        if os.path.normcase(folder) not in map(os.path.normcase, roots):
            roots.append(folder)
            self._scope_changed()
        self.roots.setCurrentIndex(self.roots.findText(folder, Qt.MatchFixedString))

    def _remove_root(self) -> None:
        index = self.roots.currentIndex()
        if index >= 0:
            self.state.duplicate_roots.pop(index)
            self._scope_changed()

    def _scope_changed(self) -> None:
        self.state.duplicate_report = None
        self.state.duplicate_status = ""
        self.state.duplicate_failures = ()
        self._set_roots()
        self._refresh()

    def _refresh(self) -> None:
        phase = self.state.duplicate_phase
        report = self.state.duplicate_report
        self.scan.setEnabled(not phase and bool(self.state.duplicate_roots))
        self.add_root.setEnabled(not phase)
        self.remove_root.setEnabled(not phase and self.roots.count() > 0)
        self.cancel.setVisible(phase in ("scan", "cancelling"))
        self.cancel.setEnabled(phase == "scan")
        self.progress.setVisible(bool(phase))
        self.tree.setEnabled(not phase)
        self.tree.setVisible(bool(report and report.groups))
        self.empty.setVisible(not (report and report.groups))
        self.status.setToolTip("\n".join(f"{path}: {reason}" for path, reason in self.state.duplicate_failures[:10]))
        status = self.state.duplicate_status
        if report and not phase:
            size = sum(group.potential_bytes for group in report.groups)
            count = len(report.groups)
            summary = f"{count:,} {'group' if count == 1 else 'groups'} · Up to {human_size(size)} in extra copies"
            if report.skipped:
                summary += f" · {report.skipped:,} skipped"
            status = f"{status} {summary}".strip()
        self.status.setText(status)
        self.status.setVisible(bool(status))
        if report is None:
            title = "Scanning folders" if phase else "Scan for duplicates"
            detail = ("Matching files will appear here when the scan finishes." if phase else
                      "Add one or more folders to compare their files.")
        elif not report.files and report.skipped:
            title, detail = "No eligible files found", "The selected locations were excluded or could not be read."
        else:
            title, detail = "No duplicate groups", "There are no matching copies to review in this scan."
        self.empty.title.setText(title)
        self.empty.description.setText(detail)

        self.tree.blockSignals(True)
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        self.checked.clear()
        for group in report.groups if report else ():
            name = os.path.basename(group.copies[0].path)
            parent = QTreeWidgetItem(self.tree, [name, f"{len(group.copies):,} matching copies", human_size(group.size)])
            for copy in group.copies:
                folder, name = os.path.split(copy.path)
                item = QTreeWidgetItem(parent, [name, folder, human_size(group.size)])
                item.setData(0, Qt.UserRole, copy.path)
                item.setData(2, Qt.UserRole, group.size)
                item.setToolTip(0, copy.path)
                item.setToolTip(1, folder)
                if copy.recyclable:
                    item.setCheckState(0, Qt.Unchecked)
                else:
                    item.setToolTip(0, f"{copy.path}\nKept in place by the Recycle Bin safety checks.")
        if self.tree.topLevelItemCount():
            self.tree.topLevelItem(0).setExpanded(True)
        self.tree.setUpdatesEnabled(True)
        self.tree.blockSignals(False)
        self._selection_status()

    def _checked(self, item: QTreeWidgetItem, column: int) -> None:
        path = item.data(0, Qt.UserRole)
        if column != 0 or not path:
            return
        if item.checkState(0) == Qt.Checked:
            parent = item.parent()
            if all(parent.child(i).checkState(0) == Qt.Checked for i in range(parent.childCount())):
                item.setCheckState(0, Qt.Unchecked)
                self.selection.setText("Keep at least one copy in each group.")
                return
            self.checked[path] = item.data(2, Qt.UserRole)
        else:
            self.checked.pop(path, None)
        self._selection_status()

    def _selection_status(self) -> None:
        self.selection.setText(f"{len(self.checked):,} selected · {human_size(sum(self.checked.values()))}"
                               if self.checked else "Space is recovered when the Recycle Bin is emptied."
                               if self.state.duplicate_report and self.state.duplicate_report.groups else "")
        self.recycle.setEnabled(not self.state.duplicate_phase and bool(self.checked))
        current = self.tree.currentItem()
        self.reveal.setEnabled(not self.state.duplicate_phase and bool(current and current.data(0, Qt.UserRole)))

    def _reveal(self) -> None:
        item = self.tree.currentItem()
        if item and (path := item.data(0, Qt.UserRole)):
            open_in_explorer(os.path.dirname(path))

    def _confirm(self) -> None:
        if not self.checked:
            return
        result = QMessageBox.question(self, "Send selected copies to the Recycle Bin?",
                                      f"DriveShift will recheck and recycle {len(self.checked):,} selected files. "
                                      "At least one matching copy will stay in each group.",
                                      QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if result == QMessageBox.Yes:
            self.state.recycle_duplicates(frozenset(self.checked))
