from typing import Any, ClassVar, cast

from PySide6.QtCore import QAbstractItemModel, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QStyleOptionViewItem, QVBoxLayout, QWidget

from multiverse_tracker.session.protocol import Hints
from multiverse_tracker.ui.models import LogicModel, ModelIndex, Row, TrackerCellDelegate, TrackerTable, refresh

PRIORITIES = {
    0: "Unspecified",
    10: "No priority",
    20: "Avoid",
    30: "Priority",
    40: "Found",
}


class HintModel(LogicModel):
    priority_changed = Signal(int, int, int)
    logic_column = 3
    filter_columns: ClassVar[dict[str, int]] = {
        "finder": 0,
        "from": 0,
        "recipient": 1,
        "to": 1,
        "player": 1,
        "priority": 2,
        "logic": 3,
        "location": 4,
        "item": 5,
    }
    rank_filter_matches = True

    def logic_state(self, row: Row) -> tuple[str, str | None]:
        label = "Found" if row.get("found") else row.get("logic", "Unknown")
        return label, {"In logic": "hinted", "Glitched": "hinted_glitched", "Found": "green"}.get(label)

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


class PriorityDelegate(TrackerCellDelegate):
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
        self._rows: list[Row] = []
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
            ("Player name", "Player name", "Unspecified", "", "A longer location name", "A longer item name"),
        )
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.view.setItemDelegateForColumn(2, PriorityDelegate(self.view))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter hints (e.g. from:slot)")
        self.filter.setToolTip(
            "Use finder: (from:), recipient: (to:), priority:, logic:, location:, or item:. Quote multiword values."
        )
        self.filter.textChanged.connect(self._set_filter)
        self.hide_found = QCheckBox("Hide found")
        self.hide_found.toggled.connect(self._refresh)
        controls = QHBoxLayout()
        controls.addWidget(self.filter)
        controls.addWidget(self.hide_found)
        layout = QVBoxLayout(self)
        layout.addLayout(controls)
        layout.addWidget(self.view)

    def _set_filter(self, text: str) -> None:
        self.model.set_filter(text)
        self.view.horizontalHeader().setSortIndicatorShown(not text.strip())

    def apply(self, msg: Hints) -> None:
        self._rows = msg.rows
        self._refresh()

    def _refresh(self) -> None:
        rows = (row for row in self._rows if not (self.hide_found.isChecked() and row["found"]))
        refresh(self.view, self.model, rows, lambda row: (row["finding_player"], row["location"]))
