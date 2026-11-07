"""Shared model-based views and palette, with stable identity refreshes."""

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QPersistentModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QTableView

PALETTE = {
    "default": "#dddddd",
    "hinted": "#AF99EF",
    "excluded": "#999999",
    "excluded_glitched": "#8f8fb5",
    "hinted_glitched": "#c080df",
    "glitched": "#6495ED",
    "unconnected": "#FF7700",
    "plum": "#AF99EF",
    "red": "#EE0000",
    "green": "#00FF7F",
    "yellow": "#FAFAD2",
    "blue": "#6495ED",
    "cyan": "#00EEEE",
    "magenta": "#EE00EE",
    "white": "#FFFFFF",
    "orange": "#FF7700",
    "slateblue": "#6D8BE8",
    "salmon": "#FA8072",
}


# Qt roles and IPC rows contain heterogeneous, extensible values.
type Row = dict[str, Any]
type ModelIndex = QModelIndex | QPersistentModelIndex


class RowsModel(QAbstractTableModel):
    def __init__(self, columns: Sequence[tuple[str, str]], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.columns = columns
        self.rows: list[Row] = []
        self.sort_column: int | None = None
        self.sort_order = Qt.SortOrder.AscendingOrder

    def rowCount(self, parent: ModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: ModelIndex | None = None) -> int:
        return len(self.columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> str | None:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.columns[section][1]

    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return row.get(self.columns[index.column()][0], "")
        if role == Qt.ItemDataRole.ForegroundRole and row.get("group") in PALETTE:
            return QColor(PALETTE[row["group"]])

    def replace(self, rows: Iterable[Row]) -> None:
        rows = list(rows)
        if self.sort_column is not None:
            key = self.columns[self.sort_column][0]
            rows.sort(
                key=lambda row: row.get(key, ""),
                reverse=self.sort_order == Qt.SortOrder.DescendingOrder,
            )
        if rows == self.rows:
            return
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.sort_column, self.sort_order = column, order
        self.replace(self.rows)


def table(model: QAbstractTableModel) -> QTableView:
    view = QTableView()
    view.setModel(model)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.horizontalHeader().setStretchLastSection(True)
    return view


def refresh(view: QTableView, model: RowsModel, rows: Iterable[Row], identity: Callable[[Row], object]) -> None:
    selected = view.currentIndex()
    key = identity(model.rows[selected.row()]) if selected.isValid() else None
    scroll = view.verticalScrollBar().value()
    model.replace(rows)
    if key is not None:
        for i, row in enumerate(model.rows):
            if identity(row) == key:
                view.selectRow(i)
                break
    view.verticalScrollBar().setValue(scroll)
