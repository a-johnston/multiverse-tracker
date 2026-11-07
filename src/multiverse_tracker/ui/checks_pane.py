from typing import cast

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from multiverse_tracker.engine.snapshot import LocationGroup
from multiverse_tracker.session.protocol import SnapshotMsg
from multiverse_tracker.ui.models import Row, RowsModel, refresh, table


class ChecksPane(QWidget):
    ignore_requested = Signal(int)
    explain_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._entries: list[Row] = []
        self.model = RowsModel([("group", "Group"), ("region", "Region"), ("name", "Location")])
        self.view = table(self.model)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.sort_by = QComboBox()
        self.sort_by.addItems(["Apworld", "Region", "Location"])
        self.hide_excluded = QCheckBox("Hide excluded")
        controls.addWidget(self.sort_by)
        controls.addWidget(self.hide_excluded)
        controls.addStretch()
        layout.addLayout(controls)
        layout.addWidget(self.view)
        self.sort_by.currentIndexChanged.connect(self._refresh)
        self.hide_excluded.toggled.connect(self._refresh)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)

    def apply(self, msg: SnapshotMsg) -> None:
        self._entries = msg.entries
        self._refresh()

    def _refresh(self) -> None:
        priority = {group.value: i for i, group in enumerate(LocationGroup)}
        rows = [row for row in self._entries if not (self.hide_excluded.isChecked() and row["group"].startswith("excluded"))]
        choice = self.sort_by.currentText()
        if choice == "Apworld":
            rows = sorted(rows, key=lambda r: priority[r["group"]])
        else:
            rows = sorted(
                rows,
                key=lambda r: (
                    priority[r["group"]],
                    r["name"] if choice == "Location" else (r["region"], r["name"]),
                ),
            )
        refresh(self.view, self.model, rows, lambda row: (row["id"], row["name"]))

    def selected(self) -> Row | None:
        index = self.view.currentIndex()
        return self.model.rows[index.row()] if index.isValid() else None

    def ignore_selected(self) -> None:
        row = self.selected()
        if row and row["id"] is not None:
            self.ignore_requested.emit(row["id"])

    def explain_selected(self) -> None:
        row = self.selected()
        if row:
            self.explain_requested.emit(row.get("base_name") or row["name"])

    def _menu(self, point: QPoint) -> None:
        index = self.view.indexAt(point)
        if not index.isValid():
            return
        self.view.selectRow(index.row())
        menu = QMenu(self)
        ignore = menu.addAction("Ignore", self.ignore_selected)
        ignore.setEnabled(cast(Row, self.selected())["id"] is not None)
        menu.addAction("Explain", self.explain_selected)
        menu.exec(self.view.viewport().mapToGlobal(point))
