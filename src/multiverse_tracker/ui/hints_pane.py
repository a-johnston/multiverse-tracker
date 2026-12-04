from typing import Any, ClassVar, cast

from PySide6.QtCore import QAbstractItemModel, QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QKeyEvent, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from multiverse_tracker.session.protocol import Hints
from multiverse_tracker.ui.keyboard import enable_enter_activation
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

    def can_edit_priority(self, index: ModelIndex) -> bool:
        if not index.isValid() or index.column() != 2:
            return False
        row = self.rows[index.row()]
        return bool(row.get("can_edit_priority") and not row.get("found"))

    def flags(self, index: ModelIndex) -> Qt.ItemFlag:
        result = super().flags(index)
        if self.can_edit_priority(index):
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
        if role != Qt.ItemDataRole.EditRole or not self.can_edit_priority(index) or value not in PRIORITIES or value == 40:
            return False
        row = self.rows[index.row()]
        if value != row.get("status"):
            self.priority_changed.emit(row["finding_player"], row["location"], value)
        return True  # wait for server confirmation before changing the display


class PriorityComboBox(QComboBox):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.view().installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            watched is self.view()
            and isinstance(event, QKeyEvent)
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Space
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            # Use the popup's native Enter handling to commit the highlighted option.
            QApplication.sendEvent(watched, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
            return True
        return super().eventFilter(watched, event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()  # Let the table scroll instead of changing the priority.


class PriorityDelegate(TrackerCellDelegate):
    def createEditor(self, parent: QWidget, option: QStyleOptionViewItem, index: ModelIndex) -> QComboBox:
        editor = PriorityComboBox(parent)
        editor.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)  # Use the row menu over the dropdown too.
        editor.setPlaceholderText("Unknown")
        for code, label in PRIORITIES.items():
            if code != 40:
                editor.addItem(label, code)
        editor.activated.connect(lambda _: self.commitData.emit(editor))
        return editor

    def setEditorData(self, editor: QWidget, index: ModelIndex) -> None:
        combo = cast(QComboBox, editor)
        combo.setCurrentIndex(combo.findData(index.data(Qt.ItemDataRole.EditRole)))
        combo.setToolTip(index.data(Qt.ItemDataRole.ToolTipRole))

    def setModelData(self, editor: QWidget, model: QAbstractItemModel, index: ModelIndex) -> None:
        model.setData(index, cast(QComboBox, editor).currentData())
        self.setEditorData(editor, index)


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
        self.view.installEventFilter(self)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)  # only the visible priority controls edit
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)
        self.model.modelReset.connect(self._show_priority_editors)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter hints (e.g. from:slot)")
        self.filter.setToolTip(
            "Use finder: (from:), recipient: (to:), priority:, logic:, location:, or item:. Quote multiword values."
        )
        self.filter.textChanged.connect(self._set_filter)
        self.hide_found = QCheckBox("Hide found")
        enable_enter_activation(self.hide_found)
        self.hide_found.toggled.connect(self._refresh)
        controls = QHBoxLayout()
        controls.addWidget(self.filter)
        controls.addWidget(self.hide_found)
        layout = QVBoxLayout(self)
        layout.addLayout(controls)
        layout.addWidget(self.view)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            watched is self.view
            and isinstance(event, QKeyEvent)
            and event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)
        ):
            index = self.view.currentIndex().siblingAtColumn(2)
            if self.model.can_edit_priority(index) and isinstance(editor := self.view.indexWidget(index), QComboBox):
                self.view.scrollTo(index)
                editor.showPopup()
                return True
        return super().eventFilter(watched, event)

    def _context_menu(self, point: QPoint) -> None:
        index = self.view.indexAt(point)
        if not index.isValid():
            return
        row = self.model.rows[index.row()]
        text = f"{row['player_name']}'s {row['item_name']} is at {row['finder_name']}'s {row['location_name']}"
        self.view.selectRow(index.row())
        menu = QMenu(self.view)
        menu.addAction("Copy row", lambda: QApplication.clipboard().setText(text))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.view.viewport().mapToGlobal(point))

    def _set_filter(self, text: str) -> None:
        self.model.set_filter(text)
        self.view.horizontalHeader().setSortIndicatorShown(not text.strip())

    def apply(self, msg: Hints) -> None:
        self._rows = msg.rows
        self._refresh()

    def disable_priority_editing(self) -> None:
        if any(row.get("can_edit_priority") for row in self._rows):
            self.apply(Hints([{**row, "can_edit_priority": False} for row in self._rows]))

    def _show_priority_editors(self) -> None:
        for i in range(self.model.rowCount()):
            index = self.model.index(i, 2)
            if self.model.can_edit_priority(index):
                self.view.openPersistentEditor(index)

    def _refresh(self) -> None:
        rows = (row for row in self._rows if not (self.hide_found.isChecked() and row["found"]))
        refresh(self.view, self.model, rows, lambda row: (row["finding_player"], row["location"]))
