from typing import Any, cast

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from multiverse_tracker.engine.snapshot import LocationGroup
from multiverse_tracker.session.protocol import SnapshotMsg
from multiverse_tracker.ui.models import Row, RowsModel, TrackerTable, refresh


class ChecksModel(RowsModel):
    def sort_value(self, row: Row, column: int) -> Any:
        if column == 0:
            return LocationGroup(row["group"]).rank
        return super().sort_value(row, column)


class ChecksPane(QWidget):
    ignore_requested = Signal(int)
    explain_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._entries: list[Row] = []
        self.model = ChecksModel([("group", "Group"), ("region", "Region"), ("name", "Location")])
        self.view = TrackerTable(self.model, ("Hinted glitched", "A longer region name", "A longer location name"))
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter")
        self.filter.textChanged.connect(self.model.set_filter)
        self.hide_excluded = QCheckBox("Hide excluded")
        controls.addWidget(self.filter)
        controls.addWidget(self.hide_excluded)
        controls.addStretch()
        layout.addLayout(controls)
        layout.addWidget(self.view)
        self.hide_excluded.toggled.connect(self._refresh)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)

    def apply(self, msg: SnapshotMsg) -> None:
        self._entries = msg.entries
        self._refresh()

    def _refresh(self) -> None:
        rows = [row for row in self._entries if not (self.hide_excluded.isChecked() and row["group"].startswith("excluded"))]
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
