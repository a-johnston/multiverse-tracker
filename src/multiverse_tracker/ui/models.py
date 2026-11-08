"""Shared model-based views and palette, with stable identity refreshes."""

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QPersistentModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QTableView

from multiverse_tracker import fuzzy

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
        self._all_rows: list[Row] = []
        self._tiebreak = list(range(len(columns)))
        self._query = ""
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
        if role == Qt.ItemDataRole.DisplayRole:
            return self.display_value(row, index.column())
        if role == Qt.ItemDataRole.EditRole:
            return row.get(self.columns[index.column()][0], "")
        if role == Qt.ItemDataRole.ForegroundRole and row.get("group") in PALETTE:
            return QColor(PALETTE[row["group"]])

    def display_value(self, row: Row, column: int) -> Any:
        return row.get(self.columns[column][0], "")

    def sort_value(self, row: Row, column: int) -> Any:
        return row.get(self.columns[column][0], "")

    def set_tiebreak(self, order: list[int]) -> None:
        self._tiebreak = order
        self._refresh()

    def set_filter(self, query: str) -> None:
        self._query = query
        self._refresh()

    def replace(self, rows: Iterable[Row]) -> None:
        self._all_rows = list(rows)
        self._refresh()

    def _refresh(self) -> None:
        rows = [
            row
            for row in self._all_rows
            if not self._query
            or fuzzy.match(self._query, [" ".join(str(self.display_value(row, c)) for c in range(len(self.columns)))], limit=1)
        ]
        if self.sort_column is not None:
            column = self.sort_column
            rows.sort(key=lambda row: tuple(self.sort_value(row, c) for c in self._tiebreak if c != column))
            rows.sort(key=lambda row: self.sort_value(row, column), reverse=self.sort_order == Qt.SortOrder.DescendingOrder)
        if rows == self.rows:
            return
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.sort_column, self.sort_order = column, order
        self._refresh()


def table(model: RowsModel) -> QTableView:
    view = QTableView()
    view.setModel(model)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    header = view.horizontalHeader()
    header.setStretchLastSection(True)
    header.setSectionsMovable(True)
    header.sectionMoved.connect(lambda *_: model.set_tiebreak([header.logicalIndex(i) for i in range(header.count())]))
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
