from typing import Any, cast

from PySide6.QtCore import QAbstractItemModel, Qt, Signal
from PySide6.QtWidgets import QComboBox, QLineEdit, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget

from multiverse_tracker.session.protocol import Hints
from multiverse_tracker.ui.models import ModelIndex, Row, RowsModel, TrackerTable, refresh

PRIORITIES = {
    0: "Unspecified",
    10: "No priority",
    20: "Avoid",
    30: "Priority",
    40: "Found",
}


class HintModel(RowsModel):
    priority_changed = Signal(int, int, int)

    def flags(self, index: ModelIndex) -> Qt.ItemFlag:
        result = super().flags(index)
        if index.isValid() and index.column() == 2 and not self.rows[index.row()].get("found"):
            result |= Qt.ItemFlag.ItemIsEditable
        return result

    def display_value(self, row: Row, column: int) -> Any:
        if column == 2:
            return PRIORITIES.get(row.get("status", 0), "Unknown")
        return super().display_value(row, column)

    def sort_value(self, row: Row, column: int) -> Any:
        if column == 2:
            return {30: 0, 0: 1, 10: 2, 20: 3, 40: 4}.get(row.get("status", 0), 5)
        return super().sort_value(row, column)

    def setData(self, index: ModelIndex, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid() or index.column() != 2 or value not in PRIORITIES:
            return False
        row = self.rows[index.row()]
        if row.get("found"):
            return False
        self.priority_changed.emit(row["finding_player"], row["location"], value)
        return True  # wait for server confirmation before changing the display


class PriorityDelegate(QStyledItemDelegate):
    def createEditor(self, parent: QWidget, option: QStyleOptionViewItem, index: ModelIndex) -> QComboBox:
        editor = QComboBox(parent)
        for code, label in PRIORITIES.items():
            if code != 40:
                editor.addItem(label, code)
        return editor

    def setEditorData(self, editor: QWidget, index: ModelIndex) -> None:
        combo = cast(QComboBox, editor)
        combo.setCurrentIndex(combo.findData(index.data(Qt.ItemDataRole.EditRole)))

    def setModelData(self, editor: QWidget, model: QAbstractItemModel, index: ModelIndex) -> None:
        model.setData(index, cast(QComboBox, editor).currentData())


class HintsPane(QWidget):
    status_changed = Signal(int, int, int)

    def __init__(self) -> None:
        super().__init__()
        self.model = HintModel(
            [
                ("finder_name", "Finder"),
                ("player_name", "Recipient"),
                ("status", "Priority"),
                ("logic", "Logic"),
                ("location_name", "Location"),
                ("item_name", "Item"),
            ]
        )
        self.model.priority_changed.connect(self.status_changed)
        self.view = TrackerTable(
            self.model,
            ("Player name", "Player name", "Unspecified", "Not in logic", "A longer location name", "A longer item name"),
        )
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.view.setItemDelegateForColumn(2, PriorityDelegate(self.view))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter")
        self.filter.textChanged.connect(self.model.set_filter)
        layout = QVBoxLayout(self)
        layout.addWidget(self.filter)
        layout.addWidget(self.view)

    def apply(self, msg: Hints) -> None:
        refresh(
            self.view,
            self.model,
            msg.rows,
            lambda row: (row["finding_player"], row["location"]),
        )
