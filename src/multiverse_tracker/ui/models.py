"""Shared model-based views and palette, with stable identity refreshes."""

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QPersistentModelIndex, Qt, QTimer
from PySide6.QtGui import QColor, QShowEvent
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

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
        self._texts: list[str] = []  # what the filter matches for each of _all_rows
        self._filtered: list[Row] = []  # _all_rows that pass the filter, in arrival order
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
        if role == Qt.ItemDataRole.ToolTipRole:
            value = self.display_value(row, index.column())
            return None if value is None or value == "" else str(value)
        if role == Qt.ItemDataRole.EditRole:
            return row.get(self.columns[index.column()][0], "")
        if role == Qt.ItemDataRole.ForegroundRole and row.get("group") in PALETTE:
            return QColor(PALETTE[row["group"]])

    def display_value(self, row: Row, column: int) -> Any:
        return row.get(self.columns[column][0], "")

    def sort_value(self, row: Row, column: int) -> Any:
        return row.get(self.columns[column][0], "")

    # Filtering and ordering are separate passes: a new filter or new rows change which rows show, but
    # sorting and moving columns only reorder them, so they reuse the filtered rows.

    def set_tiebreak(self, order: list[int]) -> None:
        self._tiebreak = order
        self._order()

    def set_filter(self, query: str) -> None:
        self._query = query
        self._filter()

    def replace(self, rows: Iterable[Row]) -> None:
        self._all_rows = list(rows)
        # Rows only change through here, so their filter text is built once per update rather than on
        # every keystroke.
        self._texts = [self.filter_text(row) for row in self._all_rows]
        self._filter()

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.sort_column, self.sort_order = column, order
        self._order()

    def filter_text(self, row: Row) -> str:
        """The text the filter matches a row against: every column as displayed."""
        return " ".join(str(self.display_value(row, c)) for c in range(len(self.columns)))

    def _filter(self) -> None:
        # One matcher per pass, so rows of the same shape share a scoring run without its memo
        # outliving this pass.
        matcher = fuzzy.Matcher(self._query)
        if matcher:
            self._filtered = [row for row, text in zip(self._all_rows, self._texts, strict=True) if matcher.test(text)]
        else:
            self._filtered = self._all_rows
        self._order()

    def _order(self) -> None:
        # Always from the filtered rows in arrival order, so ties land the same however the user got
        # to this sort.
        rows = list(self._filtered)
        if self.sort_column is not None:
            column = self.sort_column
            rows.sort(key=lambda row: tuple(self.sort_value(row, c) for c in self._tiebreak if c != column))
            rows.sort(key=lambda row: self.sort_value(row, column), reverse=self.sort_order == Qt.SortOrder.DescendingOrder)
        if rows == self.rows:
            return
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class TrackerTable(QTableView):
    """Fit readable defaults on first show; then leave widths alone until asked."""

    def __init__(self, model: RowsModel, samples: Sequence[str] = ()) -> None:
        super().__init__()
        self.setModel(model)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionsMovable(True)
        header.sectionMoved.connect(lambda *_: model.set_tiebreak([header.logicalIndex(i) for i in range(header.count())]))
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(lambda _: self.fit_columns())
        header.setToolTip("Right-click to fit columns to the pane. Drag column dividers to resize manually.")
        metrics = header.fontMetrics()
        self._minimums = [max(header.minimumSectionSize(), metrics.horizontalAdvance(label) + 16) for _, label in model.columns]
        self._defaults = [
            max(self._minimums[i], metrics.horizontalAdvance(samples[i] if i < len(samples) else label) + 26)
            for i, (_, label) in enumerate(model.columns)
        ]
        self._initial_fit = True
        self._use_defaults()

    def _use_defaults(self) -> None:
        for index, width in enumerate(self._defaults):
            self.setColumnWidth(index, width)

    def restore_header(self, state: bytes) -> None:
        header = self.horizontalHeader()
        if header.restoreState(state):
            if header.stretchLastSection():
                # Old Hints/Checks headers gave the last column all extra space. Keep order and sort, not those widths.
                header.setStretchLastSection(False)
                self._use_defaults()
            else:
                self._initial_fit = False

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._initial_fit:
            QTimer.singleShot(0, self, self._fit_on_show)

    def _fit_on_show(self) -> None:
        if self.isVisible() and self._initial_fit:
            self._initial_fit = False
            self.fit_columns()

    def fit_columns(self) -> None:
        """Scale visible, adjustable columns to the viewport, leaving action columns alone."""
        header = self.horizontalHeader()
        available = self.viewport().width()
        widths = {}
        for visual in range(header.count()):
            index = header.logicalIndex(visual)
            if self.isColumnHidden(index):
                continue
            if header.sectionResizeMode(index) == QHeaderView.ResizeMode.Interactive:
                widths[index] = max(1, header.sectionSize(index))
            else:
                available -= header.sectionSize(index)
        if not widths:
            return
        available = max(available, sum(self._minimums[i] for i in widths))
        # Pin columns that would be too narrow before scaling the rest (or scroll if even the minima don't fit).
        while widths:
            total = sum(widths.values())
            small = [i for i, width in widths.items() if width * available < self._minimums[i] * total]
            if not small:
                cumulative = previous = 0
                for i, width in widths.items():
                    cumulative += width * available
                    edge = cumulative // total
                    header.resizeSection(i, edge - previous)
                    previous = edge
                break
            for i in small:
                header.resizeSection(i, self._minimums[i])
                available -= self._minimums[i]
                del widths[i]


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
