from typing import Any, cast

from PySide6.QtCore import QAbstractItemModel, Qt, Signal
from PySide6.QtWidgets import QComboBox, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget

from multiverse_tracker.session.protocol import Hints
from multiverse_tracker.ui.models import ModelIndex, RowsModel, refresh, table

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
        if index.isValid() and index.column() == 5 and not self.rows[index.row()].get("found"):
            result |= Qt.ItemFlag.ItemIsEditable
        return result

    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if index.isValid() and index.column() == 5 and role == Qt.ItemDataRole.DisplayRole:
            return PRIORITIES.get(self.rows[index.row()].get("status", 0), "Unknown")
        return super().data(index, role)

    def setData(self, index: ModelIndex, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid() or index.column() != 5 or value not in PRIORITIES:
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
                ("item_name", "Item"),
                ("player_name", "Recipient"),
                ("location_name", "Location"),
                ("finder_name", "Finder"),
                ("logic", "Logic"),
                ("status", "Priority"),
            ]
        )
        self.model.priority_changed.connect(self.status_changed)
        self.view = table(self.model)
        self.view.setSortingEnabled(True)
        self.view.setItemDelegateForColumn(5, PriorityDelegate(self.view))
        layout = QVBoxLayout(self)
        layout.addWidget(self.view)

    def apply(self, msg: Hints) -> None:
        refresh(
            self.view,
            self.model,
            msg.rows,
            lambda row: (row["finding_player"], row["location"]),
        )
